"""The SEISS daily archive client, exercised without touching the network.

The keys follow the real GOES-19 S3 archive, where one file holds one day and
lives under one prefix per month of ``GOES-R/GOES-19/SEISS/<product folder>``.
Most cases use EHIS; what differs per product (folder and file name) is
checked for every product.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

import httpx
import pytest

from app.clients import s3_archive, seiss
from app.clients.seiss import (
    SeissDownloader,
    SeissFile,
    SeissProduct,
    month_prefixes,
    parse_file_name,
    parse_object,
)

EHIS = SeissProduct.EHIS
SGPS = SeissProduct.SGPS
MPSH = SeissProduct.MPSH

FILE = "ops_seis-l1b-ehis_g19_d20261014_v0-0-2.nc"
ROOT = "GOES-R/GOES-19/SEISS/seis-l1b-ehis/"
SEPTEMBER = f"{ROOT}2026/09/"
OCTOBER = f"{ROOT}2026/10/"
STAMP = "2026-12-02T20:19:44.000Z"
STAMPED = datetime(2026, 12, 2, 20, 19, 44, tzinfo=UTC)


def name(day: date, version: str = "0-0-2", spacecraft: int = 19) -> str:
    return f"ops_seis-l1b-ehis_g{spacecraft}_d{day:%Y%m%d}_v{version}.nc"


def key(day: date, version: str = "0-0-2", spacecraft: int = 19) -> str:
    return (
        f"GOES-R/GOES-{spacecraft}/SEISS/seis-l1b-ehis/{day:%Y/%m}/{name(day, version, spacecraft)}"
    )


def listing(*keys: str) -> str:
    contents = "".join(
        f"<Contents><Key>{k}</Key><LastModified>{STAMP}</LastModified>"
        f"<ETag>&quot;e&quot;</ETag><Size>300000</Size></Contents>"
        for k in keys
    )
    return f"<ListBucketResult>{contents}</ListBucketResult>"


def archive(
    *keys: str, product: SeissProduct = EHIS, spacecraft: int = 19
) -> tuple[SeissDownloader, list[str]]:
    """A downloader over an archive holding ``keys``; the prefixes asked for are recorded."""
    prefixes: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        prefix = request.url.params["prefix"]
        prefixes.append(prefix)
        return httpx.Response(200, text=listing(*(k for k in keys if k.startswith(prefix))))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return SeissDownloader(client, product, spacecraft=spacecraft), prefixes


def serving(
    handler: Callable[[httpx.Request], httpx.Response],
) -> tuple[SeissDownloader, list[str]]:
    requested: list[str] = []

    def recording(request: httpx.Request) -> httpx.Response:
        requested.append(f"{request.method} {request.url}")
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(recording))
    return SeissDownloader(client, EHIS), requested


def test_file_name_gives_the_spacecraft_day_and_version() -> None:
    url = s3_archive.object_url(f"{OCTOBER}{FILE}")
    file = parse_file_name(EHIS, FILE, url)
    assert file == SeissFile(
        name=FILE,
        url=url,
        product=EHIS,
        spacecraft=19,
        day=date(2026, 10, 14),
        version=(0, 0, 2),
    )
    assert file.version_label == "0-0-2"
    assert parse_file_name(EHIS, FILE) == SeissFile(
        FILE, FILE, EHIS, 19, date(2026, 10, 14), (0, 0, 2)
    )


def test_an_sgps_file_name_is_read_from_its_l2_name() -> None:
    sgps = "sci_sgps-l2-avg1m_g19_d20261027_v3-0-4.nc"
    file = parse_file_name(SGPS, sgps)
    assert file is not None
    assert (file.product, file.day, file.version_label) == (SGPS, date(2026, 10, 27), "3-0-4")
    # Each product reads only its own files.
    assert parse_file_name(EHIS, sgps) is None
    assert parse_file_name(SGPS, FILE) is None


def test_an_mpsh_file_name_is_read_from_its_l2_name() -> None:
    mpsh = "sci_mpsh-l2-avg1m_g19_d20261027_v2-0-3.nc"
    file = parse_file_name(MPSH, mpsh)
    assert file is not None
    assert (file.product, file.day, file.version_label) == (MPSH, date(2026, 10, 27), "2-0-3")
    assert parse_file_name(SGPS, mpsh) is None


@pytest.mark.parametrize(
    ("product", "folder"),
    [
        (EHIS, "seis-l1b-ehis"),
        (SGPS, "sgps-l2-avg1m"),
        (MPSH, "mpsh-l2-avg1m_science"),
    ],
)
def test_each_product_lists_its_own_archive_folder(product: SeissProduct, folder: str) -> None:
    assert month_prefixes(product, 19, date(2026, 11, 1), date(2026, 11, 2)) == [
        f"GOES-R/GOES-19/SEISS/{folder}/2026/11/"
    ]


@pytest.mark.parametrize(
    "candidate",
    [
        "ops_seis-l1b-mpsl_g19_d20261014_v0-0-2.nc",
        "dn_magn-l2-avg1m_g19_d20261014_v2-0-4.nc",
        "ops_seis-l1b-ehis_g19_d20261340_v0-0-2.nc",
        "ops_seis-l1b-ehis_g19_d20261014_v0-0-2.nc.md5",
        "OR_SEIS-L1b-EHIS_G19_s20262870004020_e20262870009010_c20262870010030.nc",
    ],
)
def test_anything_that_is_not_a_daily_ehis_file_is_skipped(candidate: str) -> None:
    assert parse_file_name(EHIS, candidate) is None


def test_a_listed_object_carries_its_url_timestamp_and_size() -> None:
    obj = s3_archive.S3Object(key=f"{OCTOBER}{FILE}", size=310_000, last_modified=STAMPED, etag="e")
    file = parse_object(EHIS, obj)
    assert file is not None
    assert file.name == FILE
    assert file.url == f"{s3_archive.BASE_URL}/{OCTOBER}{FILE}"
    assert file.modified_at == STAMPED
    assert file.size == 310_000


def test_a_listed_object_of_another_product_is_skipped() -> None:
    sgps = "GOES-R/GOES-19/SEISS/sgps-l2-avg1m/2026/10/sci_sgps-l2-avg1m_g19_d20261014_v3-0-4.nc"
    obj = s3_archive.S3Object(key=sgps, size=1, last_modified=STAMPED, etag="e")
    assert parse_object(EHIS, obj) is None
    assert parse_object(SGPS, obj) is not None


def test_a_window_crossing_a_month_names_both_prefixes() -> None:
    assert month_prefixes(EHIS, 19, date(2026, 9, 29), date(2026, 10, 2)) == [SEPTEMBER, OCTOBER]


def test_a_window_crossing_the_year_rolls_the_year_over() -> None:
    assert month_prefixes(EHIS, 18, date(2025, 12, 30), date(2026, 1, 1)) == [
        "GOES-R/GOES-18/SEISS/seis-l1b-ehis/2025/12/",
        "GOES-R/GOES-18/SEISS/seis-l1b-ehis/2026/01/",
    ]


def test_a_backwards_window_is_rejected() -> None:
    with pytest.raises(ValueError, match="start"):
        month_prefixes(EHIS, 19, date(2026, 10, 2), date(2026, 10, 1))


async def test_a_window_crossing_a_month_lists_exactly_those_two_months() -> None:
    client, prefixes = archive()
    async with client._client:
        await client.list_recent(3, today=date(2026, 10, 2))
    assert prefixes == [SEPTEMBER, OCTOBER]


async def test_a_45_day_window_lists_every_month_it_touches() -> None:
    client, prefixes = archive()
    async with client._client:
        await client.list_recent(45, today=date(2026, 12, 2))
    assert [prefix.rsplit("/", 3)[-3:-1] for prefix in prefixes] == [
        ["2026", "10"],
        ["2026", "11"],
        ["2026", "12"],
    ]


async def test_the_newest_version_of_each_day_wins() -> None:
    day = date(2026, 10, 1)
    client, _ = archive(key(day, "0-0-1"), key(day, "0-0-2"))
    async with client._client:
        files = await client.list_recent(3, today=date(2026, 10, 2))
    assert [file.version_label for file in files] == ["0-0-2"]


async def test_sgps_picks_v3_0_4_over_the_v3_0_3_beside_it() -> None:
    prefix = "GOES-R/GOES-19/SEISS/sgps-l2-avg1m/2026/11/"
    keys = [
        f"{prefix}sci_sgps-l2-avg1m_g19_d20261106_v3-0-3.nc",
        f"{prefix}sci_sgps-l2-avg1m_g19_d20261106_v3-0-4.nc",
        f"{prefix}sci_sgps-l2-avg1m_g19_d20261107_v3-0-4.nc",
    ]
    client, _ = archive(*keys, product=SGPS)
    async with client._client:
        files = await client.list_recent(10, today=date(2026, 11, 12))
    assert [(file.day, file.version_label) for file in files] == [
        (date(2026, 11, 7), "3-0-4"),
        (date(2026, 11, 6), "3-0-4"),
    ]


async def test_days_come_newest_first_across_months() -> None:
    client, _ = archive(key(date(2026, 9, 30)), key(date(2026, 10, 1)), key(date(2026, 9, 29)))
    async with client._client:
        files = await client.list_recent(5, today=date(2026, 10, 2))
    assert [file.day for file in files] == [date(2026, 10, 1), date(2026, 9, 30), date(2026, 9, 29)]
    assert files[0].url == s3_archive.object_url(key(date(2026, 10, 1)))
    assert files[0].modified_at == STAMPED


async def test_files_outside_the_window_are_left_out() -> None:
    client, _ = archive(key(date(2026, 9, 20)), key(date(2026, 9, 30)), key(date(2026, 10, 3)))
    async with client._client:
        files = await client.list_recent(3, today=date(2026, 10, 2))
    assert [file.day for file in files] == [date(2026, 9, 30)]


async def test_other_spacecraft_and_stray_keys_are_ignored() -> None:
    day = date(2026, 10, 1)
    client, _ = archive(
        key(day),
        key(day, spacecraft=18).replace("GOES-18", "GOES-19"),
        f"{OCTOBER}notes.txt",
        f"{OCTOBER}{name(day)}.md5",
    )
    async with client._client:
        files = await client.list_recent(3, today=date(2026, 10, 2))
    assert [(file.spacecraft, file.day) for file in files] == [(19, day)]


async def test_an_empty_listing_gives_no_files() -> None:
    client, _ = archive()
    async with client._client:
        assert await client.list_recent(2, today=date(2026, 10, 2)) == []


async def test_a_failing_listing_raises() -> None:
    client, _ = serving(lambda _: httpx.Response(500))
    async with client._client:
        with pytest.raises(httpx.HTTPStatusError):
            await client.list_recent(2, today=date(2026, 10, 2))


async def test_list_day_returns_only_that_day() -> None:
    client, prefixes = archive(key(date(2026, 10, 13)), key(date(2026, 10, 14)))
    async with client._client:
        files = await client.list_day(date(2026, 10, 13))
    assert [file.day for file in files] == [date(2026, 10, 13)]
    assert prefixes == [OCTOBER]


async def test_the_lookback_must_cover_at_least_one_day() -> None:
    client, _ = archive()
    async with client._client:
        with pytest.raises(ValueError, match="lookback"):
            await client.list_recent(0)


def test_an_unknown_spacecraft_is_rejected() -> None:
    with pytest.raises(ValueError, match="Invalid GOES spacecraft"):
        SeissDownloader(httpx.AsyncClient(), EHIS, spacecraft=15)


async def test_fetch_returns_the_bytes_of_the_file() -> None:
    client, requested = serving(lambda _: httpx.Response(200, content=b"netcdf"))
    file = parse_file_name(EHIS, FILE, s3_archive.object_url(f"{OCTOBER}{FILE}"))
    assert file is not None
    async with client._client:
        download = await client.fetch(file)
    assert download.file is file
    assert download.content == b"netcdf"
    assert requested == [f"GET {file.url}"]


async def test_fetch_gives_up_on_an_oversized_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seiss, "MAX_FILE_BYTES", 4)
    client, _ = serving(lambda _: httpx.Response(200, content=b"far too large"))
    file = parse_file_name(EHIS, FILE, s3_archive.object_url(f"{OCTOBER}{FILE}"))
    assert file is not None
    async with client._client:
        with pytest.raises(ValueError, match="size limit"):
            await client.fetch(file)


async def test_no_request_is_ever_a_head() -> None:
    day = date(2026, 10, 1)
    client, requested = serving(
        lambda request: (
            httpx.Response(200, text=listing(key(day)))
            if "prefix" in request.url.params
            else httpx.Response(200, content=b"x")
        )
    )
    async with client._client:
        files = await client.list_recent(3, today=date(2026, 10, 2))
        await client.fetch(files[0])
    assert requested
    assert not [entry for entry in requested if entry.startswith("HEAD")]
