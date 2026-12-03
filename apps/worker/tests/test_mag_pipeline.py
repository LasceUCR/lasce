"""The ``mag-pipeline`` processor, with the archive served from memory.

The processor takes its window from the clock, so the days the fake archive
serves are named relative to today rather than hard-coded. The file it serves
is a real NetCDF built by ``test_mag_readings``'s fixture, so the pipeline
decodes for real. Persistence and the "already ingested?" lookup are mocked:
both are covered in ``test_mag_readings.py``, and only the pipeline's shape
(which day, whether it downloads, progress, the returned dict) is under test.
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
from app.clients.mag import MagFile
from app.models.jobs import MagPipelinePayload
from app.processors import mag_pipeline
from app.services.mag_readings import IngestedFile, MagReadings
from tests.test_mag_readings import mag_netcdf

FILE_ID = uuid.UUID("55555555-5555-5555-5555-555555555555")
MODIFIED = "2026-10-15T02:16:07.000Z"
MODIFIED_AT = datetime(2026, 10, 15, 2, 16, 7, tzinfo=UTC)
TODAY = datetime.now(UTC).date()


def name(day: date) -> str:
    return f"dn_magn-l2-avg1m_g19_d{day:%Y%m%d}_v2-0-4.nc"


def key(day: date) -> str:
    return f"GOES-R/GOES-19/MAG/magn-l2-avg1m/{day:%Y/%m}/{name(day)}"


def payload(**changes: Any) -> MagPipelinePayload:
    return MagPipelinePayload.model_validate({"spacecraft": 19, **changes})


def archive(
    days: list[date],
    content: bytes,
    modified: dict[date, str] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    """Month listings holding ``days`` (each with its ``LastModified``) and the bytes."""
    by_key = {key(day): day for day in days}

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
        mag_pipeline.httpx,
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

    monkeypatch.setattr(MagReadings, "ingested", staticmethod(lookup))
    persist = AsyncMock(return_value=FILE_ID)
    monkeypatch.setattr(MagReadings, "persist", persist)
    return persist


def downloads(requested: list[str]) -> list[str]:
    return [entry for entry in requested if entry.startswith("GET") and entry.endswith(".nc")]


def listings(requested: list[str]) -> list[str]:
    return [entry for entry in requested if "prefix=" in entry]


async def test_ingests_the_newest_day_in_the_window(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    yesterday, before = TODAY - timedelta(days=1), TODAY - timedelta(days=2)
    content = mag_netcdf(tmp_path)
    requested = serve(monkeypatch, archive([before, yesterday], content))
    persist = mock_readings(monkeypatch)
    job = AsyncMock()

    result = await mag_pipeline.run(payload(), job)

    assert result["product"] == "GEOF"
    assert result["spacecraft"] == 19
    assert result["available"] == 2
    assert result["skipped"] is False
    assert result["fileId"] == str(FILE_ID)
    assert result["points"] == {"EPN-x": 3, "EPN-y": 3, "EPN-z": 2, "total": 3}
    assert result["file"] == {
        "name": name(yesterday),
        "url": result["file"]["url"],
        "day": yesterday.isoformat(),
        "version": "2-0-4",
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


async def test_an_unchanged_day_is_not_downloaded_again(monkeypatch: pytest.MonkeyPatch) -> None:
    yesterday = TODAY - timedelta(days=1)
    requested = serve(monkeypatch, archive([yesterday], b""))
    persist = mock_readings(monkeypatch, {name(yesterday): MODIFIED_AT})
    job = AsyncMock()

    result = await mag_pipeline.run(payload(), job)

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
    republished = "2026-10-16T03:35:00.000Z"
    serve(
        monkeypatch,
        archive([before, yesterday], mag_netcdf(tmp_path), {before: republished}),
    )
    persist = mock_readings(monkeypatch, {name(yesterday): MODIFIED_AT, name(before): MODIFIED_AT})

    result = await mag_pipeline.run(payload(), AsyncMock())

    assert result["file"]["name"] == name(before)
    assert result["file"]["modifiedAt"] == "2026-10-16T03:35:00+00:00"
    persist.assert_awaited_once()


def mag_file(day: date, modified_at: datetime | None) -> MagFile:
    return MagFile(name(day), name(day), 19, day, (2, 0, 4), modified_at)


async def test_a_file_without_a_timestamp_is_ingested_the_first_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_readings(monkeypatch)
    file = mag_file(TODAY, None)

    assert await mag_pipeline._first_changed(MagReadings(), [file]) == (file, None)


async def test_a_file_without_a_timestamp_is_not_ingested_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_readings(monkeypatch, {name(TODAY): None})

    assert await mag_pipeline._first_changed(MagReadings(), [mag_file(TODAY, None)]) is None


async def test_a_newest_day_without_a_timestamp_does_not_block_older_days(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = TODAY - timedelta(days=1)
    mock_readings(monkeypatch, {name(TODAY): None, name(before): MODIFIED_AT})
    older = mag_file(before, MODIFIED_AT + timedelta(days=6))

    changed = await mag_pipeline._first_changed(MagReadings(), [mag_file(TODAY, None), older])

    assert changed == (older, older.modified_at)


async def test_an_idle_run_only_lists_the_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    yesterday = TODAY - timedelta(days=1)
    requested = serve(monkeypatch, archive([yesterday], b""))
    mock_readings(monkeypatch, {name(yesterday): MODIFIED_AT})

    await mag_pipeline.run(payload(), AsyncMock())

    assert requested
    assert requested == listings(requested)
    assert not [entry for entry in requested if entry.startswith("HEAD")]


async def test_reports_no_file_without_downloading_anything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested = serve(monkeypatch, archive([TODAY - timedelta(days=20)], b""))
    persist = mock_readings(monkeypatch)
    job = AsyncMock()

    result = await mag_pipeline.run(payload(), job)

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
    requested = serve(monkeypatch, archive([day, date(2025, 1, 6)], mag_netcdf(tmp_path)))
    mock_readings(monkeypatch)

    result = await mag_pipeline.run(payload(date="2025-01-05"), AsyncMock())

    assert result["available"] == 1
    assert result["file"]["day"] == "2025-01-05"
    assert [entry.split("prefix=")[1].split("&")[0] for entry in listings(requested)] == [
        "GOES-R%2FGOES-19%2FMAG%2Fmagn-l2-avg1m%2F2025%2F01%2F"
    ]


def test_the_default_lookback_covers_the_week_later_reupload() -> None:
    assert payload().lookback_days == 10
