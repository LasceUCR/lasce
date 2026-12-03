"""The ``seiss-pipeline`` processor, with the archive served from memory.

The processor takes its window from the clock, so the days the fake archive
serves are named relative to today rather than hard-coded. The file it serves
is a real NetCDF built by ``test_seiss_readings``'s (EHIS) or
``test_seiss_sgps``'s (SGPS) fixture, so the pipeline decodes for real.
Persistence and the "already ingested?" lookup are mocked: both are covered in
``test_seiss_readings.py``, and only the pipeline's shape (which day, whether
it downloads, progress, the returned dict) is under test. Most cases run EHIS;
the flow is the same for every product.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from app.clients import s3_archive
from app.clients.seiss import SeissFile, SeissProduct
from app.models.jobs import SeissPipelinePayload
from app.processors import seiss_pipeline
from app.services.seiss import SeissReadings
from app.services.seiss.readings import IngestedFile
from tests.test_seiss_mpsh import mpsh_netcdf
from tests.test_seiss_readings import ehis_netcdf
from tests.test_seiss_sgps import sgps_netcdf

FILE_ID = uuid.UUID("55555555-5555-5555-5555-555555555555")
MODIFIED = "2026-12-02T20:19:44.000Z"
MODIFIED_AT = datetime(2026, 12, 2, 20, 19, 44, tzinfo=UTC)
TODAY = datetime.now(UTC).date()

FOLDERS = {"EHIS": "seis-l1b-ehis", "SGPS": "sgps-l2-avg1m", "MPSH": "mpsh-l2-avg1m_science"}


def name(day: date, product: str = "EHIS") -> str:
    if product == "SGPS":
        return f"sci_sgps-l2-avg1m_g19_d{day:%Y%m%d}_v3-0-4.nc"
    if product == "MPSH":
        return f"sci_mpsh-l2-avg1m_g19_d{day:%Y%m%d}_v2-0-3.nc"
    return f"ops_seis-l1b-ehis_g19_d{day:%Y%m%d}_v0-0-2.nc"


def key(day: date, product: str = "EHIS") -> str:
    return f"GOES-R/GOES-19/SEISS/{FOLDERS[product]}/{day:%Y/%m}/{name(day, product)}"


def payload(**changes: Any) -> SeissPipelinePayload:
    return SeissPipelinePayload.model_validate({"product": "EHIS", "spacecraft": 19, **changes})


def archive(
    days: list[date],
    content: bytes,
    modified: dict[date, str] | None = None,
    product: str = "EHIS",
) -> Callable[[httpx.Request], httpx.Response]:
    """Month listings holding ``days`` (each with its ``LastModified``) and the bytes."""
    by_key = {key(day, product): day for day in days}

    def handler(request: httpx.Request) -> httpx.Response:
        if "prefix" in request.url.params:
            prefix = request.url.params["prefix"]
            contents = "".join(
                f"<Contents><Key>{k}</Key>"
                f"<LastModified>{(modified or {}).get(day, MODIFIED)}</LastModified>"
                f"<ETag>&quot;e&quot;</ETag><Size>{len(content)}</Size></Contents>"
                for k, day in by_key.items()
                if k.startswith(prefix)
            )
            return httpx.Response(200, text=f"<ListBucketResult>{contents}</ListBucketResult>")
        return httpx.Response(200, content=content)

    return handler


def serve(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[str]:
    """Point the processor's HTTP client at ``handler``, recording every request."""
    requested: list[str] = []
    original = httpx.AsyncClient

    def recording(request: httpx.Request) -> httpx.Response:
        requested.append(f"{request.method} {request.url}")
        response: httpx.Response = handler(request)
        return response

    transport = httpx.MockTransport(recording)
    monkeypatch.setattr(
        seiss_pipeline.httpx,
        "AsyncClient",
        lambda *args, **kwargs: original(*args, **{**kwargs, "transport": transport}),
    )
    return requested


def mock_readings(
    monkeypatch: pytest.MonkeyPatch, ingested: dict[str, datetime | None] | None = None
) -> AsyncMock:
    """``ingested`` maps each file name already in the catalogue to the
    ``LastModified`` recorded for it; a name missing from it was never ingested.
    """

    async def lookup(file: Any) -> IngestedFile | None:
        if file.name not in (ingested or {}):
            return None
        return IngestedFile(source_modified_at=(ingested or {})[file.name])

    monkeypatch.setattr(SeissReadings, "ingested", staticmethod(lookup))
    persist = AsyncMock(return_value=FILE_ID)
    monkeypatch.setattr(SeissReadings, "persist", persist)
    return persist


def downloads(requested: list[str]) -> list[str]:
    return [entry for entry in requested if entry.startswith("GET") and entry.endswith(".nc")]


def listings(requested: list[str]) -> list[str]:
    return [entry for entry in requested if "prefix=" in entry]


async def test_ingests_the_newest_day_in_the_window(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    yesterday, before = TODAY - timedelta(days=1), TODAY - timedelta(days=2)
    content = ehis_netcdf(tmp_path)
    requested = serve(monkeypatch, archive([before, yesterday], content))
    persist = mock_readings(monkeypatch)
    job = AsyncMock()

    result = await seiss_pipeline.run(payload(), job)

    assert result["product"] == "EHIS"
    assert result["spacecraft"] == 19
    assert result["available"] == 2
    assert result["skipped"] is False
    assert result["fileId"] == str(FILE_ID)
    assert result["points"]["H:E4"] == 4
    assert len(result["points"]) == 25
    assert result["file"] == {
        "name": name(yesterday),
        "url": result["file"]["url"],
        "day": yesterday.isoformat(),
        "version": "0-0-2",
        "modifiedAt": MODIFIED_AT.isoformat(),
        "bytes": len(content),
    }
    assert result["file"]["url"] == s3_archive.object_url(key(yesterday))
    assert downloads(requested) == [f"GET {result['file']['url']}"]
    decoded, file, modified_at = persist.await_args.args
    assert file.name == name(yesterday)
    assert modified_at == MODIFIED_AT
    assert decoded.satellite == "G19"
    job.updateProgress.assert_any_await(25)
    job.updateProgress.assert_any_await(50)
    job.updateProgress.assert_any_await(75)
    job.updateProgress.assert_awaited_with(100)


async def test_sgps_is_listed_decoded_and_stored_as_its_own_product(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    yesterday = TODAY - timedelta(days=1)
    requested = serve(monkeypatch, archive([yesterday], sgps_netcdf(tmp_path), product="SGPS"))
    persist = mock_readings(monkeypatch)
    readings: list[SeissReadings] = []
    original = SeissReadings.__init__

    def recording(self: SeissReadings, *args: Any, **kwargs: Any) -> None:
        original(self, *args, **kwargs)
        readings.append(self)

    monkeypatch.setattr(SeissReadings, "__init__", recording)

    result = await seiss_pipeline.run(payload(product="SGPS"), AsyncMock())

    assert result["product"] == "SGPS"
    assert result["file"]["name"] == name(yesterday, "SGPS")
    assert result["file"]["url"] == s3_archive.object_url(key(yesterday, "SGPS"))
    assert len(result["points"]) == 28
    assert downloads(requested) == [f"GET {result['file']['url']}"]
    ((stored,),) = [readings]
    assert (stored.product, stored.measurement) == ("SGPS", "sgps_flux")
    persist.assert_awaited_once()


async def test_mpsh_is_read_from_its_science_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    yesterday = TODAY - timedelta(days=1)
    serve(monkeypatch, archive([yesterday], mpsh_netcdf(tmp_path), product="MPSH"))
    persist = mock_readings(monkeypatch)

    result = await seiss_pipeline.run(payload(product="MPSH"), AsyncMock())

    assert result["product"] == "MPSH"
    assert "/SEISS/mpsh-l2-avg1m_science/" in result["file"]["url"]
    assert len(result["points"]) == 105
    persist.assert_awaited_once()


def test_a_product_the_pipeline_does_not_ingest_is_rejected() -> None:
    with pytest.raises(ValueError, match="product"):
        payload(product="MPSL")


async def test_an_unchanged_day_is_not_downloaded_again(monkeypatch: pytest.MonkeyPatch) -> None:
    yesterday = TODAY - timedelta(days=1)
    requested = serve(monkeypatch, archive([yesterday], b""))
    persist = mock_readings(monkeypatch, {name(yesterday): MODIFIED_AT})
    job = AsyncMock()

    result = await seiss_pipeline.run(payload(), job)

    assert result["skipped"] is True
    assert result["available"] == 1
    assert result["file"] is None
    assert downloads(requested) == []
    persist.assert_not_awaited()
    job.updateProgress.assert_awaited_with(100)


async def test_a_republished_older_day_is_ingested_when_the_newest_is_current(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    yesterday, before = TODAY - timedelta(days=1), TODAY - timedelta(days=2)
    republished = "2026-12-03T01:00:00.000Z"
    serve(
        monkeypatch,
        archive([before, yesterday], ehis_netcdf(tmp_path), {before: republished}),
    )
    persist = mock_readings(monkeypatch, {name(yesterday): MODIFIED_AT, name(before): MODIFIED_AT})

    result = await seiss_pipeline.run(payload(), AsyncMock())

    assert result["file"]["name"] == name(before)
    assert result["file"]["modifiedAt"] == "2026-12-03T01:00:00+00:00"
    persist.assert_awaited_once()


def seiss_file(day: date, modified_at: datetime | None) -> SeissFile:
    return SeissFile(name(day), name(day), SeissProduct.EHIS, 19, day, (0, 0, 2), modified_at)


async def test_a_file_without_a_timestamp_is_ingested_the_first_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_readings(monkeypatch)
    file = seiss_file(TODAY, None)

    assert await seiss_pipeline._first_changed(SeissReadings(SeissProduct.EHIS, "m"), [file]) == (
        file,
        None,
    )


async def test_a_file_without_a_timestamp_is_not_ingested_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_readings(monkeypatch, {name(TODAY): None})
    readings = SeissReadings(SeissProduct.EHIS, "m")

    assert await seiss_pipeline._first_changed(readings, [seiss_file(TODAY, None)]) is None


async def test_a_newest_day_without_a_timestamp_does_not_block_older_days(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = TODAY - timedelta(days=1)
    mock_readings(monkeypatch, {name(TODAY): None, name(before): MODIFIED_AT})
    older = seiss_file(before, MODIFIED_AT + timedelta(days=6))
    readings = SeissReadings(SeissProduct.EHIS, "m")

    changed = await seiss_pipeline._first_changed(readings, [seiss_file(TODAY, None), older])

    assert changed == (older, older.modified_at)


async def test_an_idle_run_only_lists_the_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    yesterday = TODAY - timedelta(days=1)
    requested = serve(monkeypatch, archive([yesterday], b""))
    mock_readings(monkeypatch, {name(yesterday): MODIFIED_AT})

    await seiss_pipeline.run(payload(), AsyncMock())

    assert requested
    assert requested == listings(requested)
    assert not [entry for entry in requested if entry.startswith("HEAD")]


async def test_a_batch_uploaded_weeks_late_is_found_by_the_default_lookback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    late = TODAY - timedelta(days=33)
    serve(monkeypatch, archive([late], ehis_netcdf(tmp_path)))
    persist = mock_readings(monkeypatch)

    result = await seiss_pipeline.run(payload(), AsyncMock())

    assert result["file"]["day"] == late.isoformat()
    persist.assert_awaited_once()


def test_the_default_lookback_is_45_days() -> None:
    assert payload().lookback_days == 45


async def test_reports_no_file_without_downloading_anything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested = serve(monkeypatch, archive([TODAY - timedelta(days=80)], b""))
    persist = mock_readings(monkeypatch)
    job = AsyncMock()

    result = await seiss_pipeline.run(payload(), job)

    assert result["file"] is None
    assert result["available"] == 0
    assert result["skipped"] is False
    assert downloads(requested) == []
    persist.assert_not_awaited()
    job.updateProgress.assert_awaited_with(100)


async def test_a_date_backfills_exactly_that_day(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    day = date(2025, 1, 5)
    requested = serve(monkeypatch, archive([day, date(2025, 1, 6)], ehis_netcdf(tmp_path)))
    mock_readings(monkeypatch)

    result = await seiss_pipeline.run(payload(date="2025-01-05"), AsyncMock())

    assert result["available"] == 1
    assert result["file"]["day"] == "2025-01-05"
    assert [entry.split("prefix=")[1].split("&")[0] for entry in listings(requested)] == [
        "GOES-R%2FGOES-19%2FSEISS%2Fseis-l1b-ehis%2F2025%2F01%2F"
    ]
