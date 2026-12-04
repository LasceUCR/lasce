"""The MAG 1-minute archive client, exercised without touching the network.

The keys follow the real GOES-19 S3 archive, where one file holds one day and
lives under one prefix per month of ``GOES-R/GOES-19/MAG/magn-l2-avg1m``.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

import httpx
import pytest

from app.clients import mag, s3_archive
from app.clients.mag import MagDownloader, MagFile, month_prefixes, parse_file_name, parse_object

FILE = "dn_magn-l2-avg1m_g19_d20261014_v2-0-4.nc"
ROOT = "GOES-R/GOES-19/MAG/magn-l2-avg1m/"
SEPTEMBER = f"{ROOT}2026/09/"
OCTOBER = f"{ROOT}2026/10/"
STAMP = "2026-10-15T02:16:07.000Z"
STAMPED = datetime(2026, 10, 15, 2, 16, 7, tzinfo=UTC)


def name(day: date, version: str = "2-0-4", spacecraft: int = 19) -> str:
    return f"dn_magn-l2-avg1m_g{spacecraft}_d{day:%Y%m%d}_v{version}.nc"


def key(day: date, version: str = "2-0-4", spacecraft: int = 19) -> str:
    return (
        f"GOES-R/GOES-{spacecraft}/MAG/magn-l2-avg1m/{day:%Y/%m}/{name(day, version, spacecraft)}"
    )


def listing(*keys: str) -> str:
    contents = "".join(
        f"<Contents><Key>{k}</Key><LastModified>{STAMP}</LastModified>"
        f"<ETag>&quot;e&quot;</ETag><Size>1200000</Size></Contents>"
        for k in keys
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


def serving(
    handler: Callable[[httpx.Request], httpx.Response],
) -> tuple[httpx.AsyncClient, list[str]]:
    requested: list[str] = []

    def recording(request: httpx.Request) -> httpx.Response:
        requested.append(f"{request.method} {request.url}")
        return handler(request)

    return httpx.AsyncClient(transport=httpx.MockTransport(recording)), requested


def test_file_name_gives_the_spacecraft_day_and_version() -> None:
    url = s3_archive.object_url(f"{OCTOBER}{FILE}")
    file = parse_file_name(FILE, url)
    assert file == MagFile(
        name=FILE,
        url=url,
        spacecraft=19,
        day=date(2026, 10, 14),
        version=(2, 0, 4),
    )
    assert file.version_label == "2-0-4"
    assert parse_file_name(FILE) == MagFile(FILE, FILE, 19, date(2026, 10, 14), (2, 0, 4))


@pytest.mark.parametrize(
    "candidate",
    [
        "dn_magn-l2-hires_g19_d20261014_v1-0-3.nc",
        "ops_mag-l1b-flat_g19_d20261014_v0-0-2.nc",
        "dn_magn-l2-avg1m_g19_d20261340_v2-0-4.nc",
        "dn_magn-l2-avg1m_g19_d20261014_v2-0-4.nc.md5",
        "OR_MAG-L1b-GEOF_G18_s20262880103000_e20262880103599_c20262880104003.nc",
    ],
)
def test_anything_that_is_not_a_daily_one_minute_file_is_skipped(candidate: str) -> None:
    assert parse_file_name(candidate) is None


def test_a_listed_object_carries_its_url_timestamp_and_size() -> None:
    obj = s3_archive.S3Object(
        key=f"{OCTOBER}{FILE}", size=1_234_567, last_modified=STAMPED, etag="e"
    )
    file = parse_object(obj)
    assert file is not None
    assert file.name == FILE
    assert file.url == f"{s3_archive.BASE_URL}/{OCTOBER}{FILE}"
    assert file.modified_at == STAMPED
    assert file.size == 1_234_567


def test_a_listed_object_that_is_not_a_daily_file_is_skipped() -> None:
    obj = s3_archive.S3Object(key=f"{OCTOBER}README.txt", size=1, last_modified=STAMPED, etag="e")
    assert parse_object(obj) is None


def test_a_window_crossing_a_month_names_both_prefixes() -> None:
    assert month_prefixes(19, date(2026, 9, 29), date(2026, 10, 2)) == [SEPTEMBER, OCTOBER]


def test_a_window_crossing_the_year_rolls_the_year_over() -> None:
    prefixes = month_prefixes(18, date(2025, 12, 30), date(2026, 1, 1))
    assert prefixes == [
        "GOES-R/GOES-18/MAG/magn-l2-avg1m/2025/12/",
        "GOES-R/GOES-18/MAG/magn-l2-avg1m/2026/01/",
    ]


def test_a_backwards_window_is_rejected() -> None:
    with pytest.raises(ValueError, match="start"):
        month_prefixes(19, date(2026, 10, 2), date(2026, 10, 1))


async def test_a_window_crossing_a_month_lists_exactly_those_two_months() -> None:
    client, prefixes = archive()
    async with client:
        await MagDownloader(client).list_recent(3, today=date(2026, 10, 2))
    assert prefixes == [SEPTEMBER, OCTOBER]


async def test_the_newest_version_of_each_day_wins() -> None:
    day = date(2026, 10, 1)
    client, _ = archive(key(day, "2-0-3"), key(day, "2-0-4"), key(day, "2-0-2"))
    async with client:
        files = await MagDownloader(client).list_recent(3, today=date(2026, 10, 2))
    assert [file.version_label for file in files] == ["2-0-4"]


async def test_days_come_newest_first_across_months() -> None:
    client, _ = archive(key(date(2026, 9, 30)), key(date(2026, 10, 1)), key(date(2026, 9, 29)))
    async with client:
        files = await MagDownloader(client).list_recent(5, today=date(2026, 10, 2))
    assert [file.day for file in files] == [
        date(2026, 10, 1),
        date(2026, 9, 30),
        date(2026, 9, 29),
    ]
    assert files[0].url == s3_archive.object_url(key(date(2026, 10, 1)))
    assert files[0].modified_at == STAMPED


async def test_files_outside_the_window_are_left_out() -> None:
    client, _ = archive(key(date(2026, 9, 20)), key(date(2026, 9, 30)), key(date(2026, 10, 3)))
    async with client:
        files = await MagDownloader(client).list_recent(3, today=date(2026, 10, 2))
    assert [file.day for file in files] == [date(2026, 9, 30)]


async def test_other_spacecraft_and_stray_keys_are_ignored() -> None:
    day = date(2026, 10, 1)
    client, _ = archive(
        key(day),
        key(day, spacecraft=18).replace("GOES-18", "GOES-19"),  # a g18 file filed under GOES-19
        f"{OCTOBER}notes.txt",
        f"{OCTOBER}{name(day)}.md5",
    )
    async with client:
        files = await MagDownloader(client).list_recent(3, today=date(2026, 10, 2))
    assert [(file.spacecraft, file.day) for file in files] == [(19, day)]


async def test_an_empty_listing_gives_no_files() -> None:
    client, _ = archive()
    async with client:
        assert await MagDownloader(client).list_recent(2, today=date(2026, 10, 2)) == []


async def test_a_failing_listing_raises() -> None:
    client, _ = serving(lambda _: httpx.Response(500))
    async with client:
        with pytest.raises(httpx.HTTPStatusError):
            await MagDownloader(client).list_recent(2, today=date(2026, 10, 2))


async def test_list_day_returns_only_that_day() -> None:
    client, prefixes = archive(key(date(2026, 10, 13)), key(date(2026, 10, 14)))
    async with client:
        files = await MagDownloader(client).list_day(date(2026, 10, 13))
    assert [file.day for file in files] == [date(2026, 10, 13)]
    assert prefixes == [OCTOBER]


async def test_the_lookback_must_cover_at_least_one_day() -> None:
    client, _ = archive()
    async with client:
        with pytest.raises(ValueError, match="lookback"):
            await MagDownloader(client).list_recent(0)


def test_an_unknown_spacecraft_is_rejected() -> None:
    with pytest.raises(ValueError, match="Invalid GOES spacecraft"):
        MagDownloader(httpx.AsyncClient(), spacecraft=15)


async def test_fetch_returns_the_bytes_of_the_file() -> None:
    client, requested = serving(lambda _: httpx.Response(200, content=b"netcdf"))
    file = parse_file_name(FILE, s3_archive.object_url(f"{OCTOBER}{FILE}"))
    assert file is not None
    async with client:
        download = await MagDownloader(client).fetch(file)
    assert download.file is file
    assert download.content == b"netcdf"
    assert requested == [f"GET {file.url}"]


async def test_fetch_gives_up_on_an_oversized_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mag, "MAX_FILE_BYTES", 4)
    client, _ = serving(lambda _: httpx.Response(200, content=b"far too large"))
    file = parse_file_name(FILE, s3_archive.object_url(f"{OCTOBER}{FILE}"))
    assert file is not None
    async with client:
        with pytest.raises(ValueError, match="size limit"):
            await MagDownloader(client).fetch(file)


async def test_no_request_is_ever_a_head() -> None:
    day = date(2026, 10, 1)
    client, requested = serving(
        lambda request: (
            httpx.Response(200, text=listing(key(day)))
            if "prefix" in request.url.params
            else httpx.Response(200, content=b"x")
        )
    )
    async with client:
        downloader = MagDownloader(client)
        files = await downloader.list_recent(3, today=date(2026, 10, 2))
        await downloader.fetch(files[0])
    assert requested
    assert not [entry for entry in requested if entry.startswith("HEAD")]
