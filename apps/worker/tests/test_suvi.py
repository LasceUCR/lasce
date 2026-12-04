"""The SUVI archive client, exercised without touching the network.

The file names are real ones from the GOES-19 archive, because the whole point
of :func:`parse_file_name` is that the archive's own spelling decides what a
frame is.
"""

import io
import tarfile
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import httpx
import pytest

from app.clients import s3_archive
from app.clients.suvi import (
    MAX_FILE_BYTES,
    SuviBundle,
    SuviChannel,
    SuviDownloader,
    day_prefix,
    day_prefixes,
    extract_long_frames,
    parse_bundle_key,
    parse_file_name,
)

LONG = "OR_SUVI-L1b-Fe093_G19_s20262610242071_e20262610242081_c20262610242247.fits.gz"
SHORT = "OR_SUVI-L1b-Fe093_G19_s20262610242508_e20262610242508_c20262610243076.fits.gz"
HELIUM = "OR_SUVI-L1b-He303_G19_s20262590000407_e20262590000417_c20262590000579.fits.gz"
OLD = "OR_SUVI-L1b-Fe093_G19_s20262610200071_e20262610200081_c20262610200247.fits.gz"
DIRECTORY = "https://archive.example/frames/"
NOW = datetime(2026, 12, 2, 18, 20, tzinfo=UTC)
PREFIX = "GOES-R/GOES-19/SUVI/OR_SUVI-L1b-Fe131/"


def bundle_key(
    hour: int, day: int = 2, channel: str = "Fe131", spacecraft: int = 19, version: str = "0-0-0"
) -> str:
    doy = 335 + day - 1
    return (
        f"GOES-R/GOES-{spacecraft}/SUVI/OR_SUVI-L1b-{channel}/2026/12/{day:02d}/"
        f"OR_SUVI-L1b-{channel}_G{spacecraft}_s2026{doy}T{hour:02d}00000"
        f"_e2026{doy}T{hour + 1:02d}00000_v{version}.tar.gz"
    )


def member_name(
    minute: int, long: bool = True, channel: str = "Fe131", spacecraft: int = 19
) -> str:
    start = f"2026336{18:02d}{minute:02d}314"
    end = f"2026336{18:02d}{minute:02d}{'324' if long else '314'}"
    return f"OR_SUVI-L1b-{channel}_G{spacecraft}_s{start}_e{end}_c{end}.fits.gz"


def make_tar(members: dict[str, bytes], directories: tuple[str, ...] = ()) -> io.BytesIO:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name in directories:
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            tar.addfile(info)
        for name, content in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    buffer.seek(0)
    return buffer


def bundle_of(key: str | None = None) -> SuviBundle:
    parsed = parse_bundle_key(key or bundle_key(18))
    assert parsed is not None
    return parsed


def test_file_name_gives_the_observation_time_to_the_tenth_of_a_second() -> None:
    file = parse_file_name(LONG)
    assert file is not None
    assert file.channel is SuviChannel.FE093
    assert file.spacecraft == 19
    assert file.start == datetime(2026, 9, 18, 2, 42, 7, 100_000, tzinfo=UTC)
    assert file.end == datetime(2026, 9, 18, 2, 42, 8, 100_000, tzinfo=UTC)


def test_exposure_length_comes_from_the_stamps_alone() -> None:
    long_file, short_file = parse_file_name(LONG), parse_file_name(SHORT)
    assert long_file is not None and long_file.exposure == "long"
    assert short_file is not None and short_file.exposure == "short"


@pytest.mark.parametrize(
    "name",
    [
        "OR_EXIS-L1b-SFXR_G18_s20250051120000_e20250051120599_c20250051121000.nc",
        LONG.replace(".fits.gz", ".fits"),
        LONG[:-20],
        "?C=N;O=D",
        LONG.replace("Fe093", "Fe999"),
        # An end stamp ten seconds after the start is neither exposure length.
        LONG.replace("e20262610242081", "e20262610242171"),
    ],
)
def test_names_that_are_not_suvi_frames_are_skipped(name: str) -> None:
    assert parse_file_name(name) is None


def test_a_parsed_frame_remembers_the_url_it_was_found_at() -> None:
    file = parse_file_name(LONG, DIRECTORY + LONG)
    assert file is not None
    assert file.url == DIRECTORY + LONG


def test_a_bundle_key_gives_channel_spacecraft_hour_and_version() -> None:
    bundle = parse_bundle_key(bundle_key(18, version="1-2-3"))
    assert bundle is not None
    assert bundle.channel is SuviChannel.FE131
    assert bundle.spacecraft == 19
    assert bundle.start == datetime(2026, 12, 2, 18, tzinfo=UTC)
    assert bundle.end == datetime(2026, 12, 2, 19, tzinfo=UTC)
    assert bundle.version == (1, 2, 3)
    assert bundle.name.endswith(".tar.gz")
    assert bundle.url == s3_archive.object_url(bundle.key)


@pytest.mark.parametrize(
    "key",
    [
        PREFIX + "2026/12/02/",
        bundle_key(18).replace(".tar.gz", ".zip"),
        bundle_key(18, channel="Fe999"),
        bundle_key(18).replace("e2026336T1900000", "e2026336T1700000"),
        bundle_key(18).replace("s2026336T1800000", "s2026999T1800000"),
    ],
)
def test_keys_that_are_not_bundles_are_skipped(key: str) -> None:
    assert parse_bundle_key(key) is None


def test_a_day_prefix_is_the_channel_directory_for_that_day() -> None:
    assert day_prefix(SuviChannel.FE131, 19, date(2026, 12, 2)) == PREFIX + "2026/12/02/"


def test_a_window_crossing_midnight_lists_both_days() -> None:
    prefixes = day_prefixes(
        SuviChannel.FE131,
        19,
        datetime(2026, 12, 1, 23, tzinfo=UTC),
        datetime(2026, 12, 2, 1, tzinfo=UTC),
    )
    assert prefixes == [PREFIX + "2026/12/01/", PREFIX + "2026/12/02/"]


def test_a_window_that_runs_backwards_is_rejected() -> None:
    with pytest.raises(ValueError, match="must not follow"):
        day_prefixes(SuviChannel.FE131, 19, NOW, NOW - timedelta(hours=1))


def test_a_spacecraft_that_is_not_a_goes_satellite_is_rejected() -> None:
    with pytest.raises(ValueError, match="Invalid GOES spacecraft"):
        SuviDownloader(httpx.AsyncClient(), spacecraft=20)


def listing(*keys: str) -> str:
    contents = "".join(
        f"<Contents><Key>{key}</Key><LastModified>2026-12-02T01:00:00.000Z</LastModified>"
        f"<ETag>&quot;e&quot;</ETag><Size>1</Size></Contents>"
        for key in keys
    )
    return f"<ListBucketResult>{contents}</ListBucketResult>"


def archive(*keys: str) -> tuple[httpx.AsyncClient, list[str]]:
    """An archive holding ``keys``; the prefixes asked for are recorded."""
    prefixes: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        prefix = request.url.params["prefix"]
        prefixes.append(prefix)
        return httpx.Response(200, text=listing(*(k for k in keys if k.startswith(prefix))))

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), prefixes


async def test_bundles_are_newest_first_and_exclude_hours_before_the_window() -> None:
    client, _ = archive(bundle_key(10), bundle_key(14), bundle_key(16), bundle_key(17))
    async with client:
        bundles = await SuviDownloader(client).list_bundles(
            SuviChannel.FE131, timedelta(hours=3), NOW
        )
    # The window is 15:20-18:20: the 14:00 bundle ends at 15:00, before it opens.
    assert [bundle.start.hour for bundle in bundles] == [17, 16]


async def test_a_bundle_still_overlapping_the_window_start_is_included() -> None:
    client, _ = archive(bundle_key(15))
    async with client:
        bundles = await SuviDownloader(client).list_bundles(
            SuviChannel.FE131, timedelta(hours=3), NOW
        )
    assert [bundle.start.hour for bundle in bundles] == [15]


async def test_only_the_highest_version_of_an_hour_is_returned() -> None:
    client, _ = archive(
        bundle_key(17), bundle_key(17, version="0-1-0"), bundle_key(17, version="0-0-9")
    )
    async with client:
        [bundle] = await SuviDownloader(client).list_bundles(
            SuviChannel.FE131, timedelta(hours=3), NOW
        )
    assert bundle.version == (0, 1, 0)


async def test_other_channels_and_spacecraft_in_the_listing_are_ignored() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=listing(
                bundle_key(17, channel="Fe171"),
                bundle_key(17, spacecraft=18),
                PREFIX + "2026/12/02/notes.txt",
                bundle_key(17),
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        bundles = await SuviDownloader(client).list_bundles(
            SuviChannel.FE131, timedelta(hours=3), NOW
        )
    assert [bundle.channel for bundle in bundles] == [SuviChannel.FE131]
    assert [bundle.spacecraft for bundle in bundles] == [19]


async def test_an_empty_archive_lists_nothing() -> None:
    client, _ = archive()
    async with client:
        assert await SuviDownloader(client).list_bundles(SuviChannel.FE131, now=NOW) == []


async def test_a_window_crossing_midnight_asks_for_both_days() -> None:
    client, prefixes = archive()
    async with client:
        await SuviDownloader(client).list_bundles(
            SuviChannel.FE131, timedelta(hours=6), datetime(2026, 12, 2, 2, tzinfo=UTC)
        )
    assert prefixes == [PREFIX + "2026/12/01/", PREFIX + "2026/12/02/"]


async def test_a_listing_error_fails_the_job() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
    async with client:
        with pytest.raises(httpx.HTTPStatusError):
            await SuviDownloader(client).list_bundles(SuviChannel.FE131, now=NOW)


async def test_a_lookback_that_selects_nothing_is_rejected() -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError, match="positive"):
            await SuviDownloader(client).list_bundles(SuviChannel.FE131, timedelta(0), NOW)


def test_only_long_frames_of_the_bundles_channel_are_extracted_oldest_first() -> None:
    bundle = bundle_of()
    tar = make_tar(
        {
            member_name(30): b"second",
            member_name(10): b"first",
            member_name(11, long=False): b"short",
            member_name(12, channel="Fe171"): b"other channel",
            member_name(13, spacecraft=18): b"other spacecraft",
            "README.txt": b"junk",
        },
        directories=("nested/",),
    )
    frames = extract_long_frames(tar, bundle)
    assert [frame.content for frame in frames] == [b"first", b"second"]
    assert frames[0].file.name == member_name(10)
    assert frames[0].file.url == f"{bundle.url}#{member_name(10)}"


def test_a_member_over_the_size_cap_is_skipped() -> None:
    bundle = bundle_of()
    tar = make_tar({member_name(10): b"x" * (MAX_FILE_BYTES + 1), member_name(20): b"ok"})
    assert [frame.content for frame in extract_long_frames(tar, bundle)] == [b"ok"]


def test_members_are_never_extracted_to_disk() -> None:
    tar = make_tar({member_name(10): b"x"})
    with (
        patch.object(tarfile.TarFile, "extract") as extract,
        patch.object(tarfile.TarFile, "extractall") as extractall,
    ):
        extract_long_frames(tar, bundle_of())
    extract.assert_not_called()
    extractall.assert_not_called()


def test_a_truncated_bundle_is_reported_as_corrupt() -> None:
    data = make_tar({member_name(10): b"x" * 4096}).getvalue()
    with pytest.raises(ValueError, match="Corrupt SUVI bundle"):
        extract_long_frames(io.BytesIO(data[: len(data) // 2]), bundle_of())


def test_bytes_that_are_not_an_archive_are_reported_as_corrupt() -> None:
    with pytest.raises(ValueError, match="Corrupt SUVI bundle"):
        extract_long_frames(io.BytesIO(b"definitely not gzip"), bundle_of())


async def test_download_bundle_streams_it_into_the_file() -> None:
    bundle = bundle_of()
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(200, content=b"bundle bytes")

    buffer = io.BytesIO()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        size = await SuviDownloader(client).download_bundle(bundle, buffer)

    assert size == len(b"bundle bytes")
    assert buffer.read() == b"bundle bytes"
    assert requested == [bundle.url]
