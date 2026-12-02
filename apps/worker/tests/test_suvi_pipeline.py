"""The ``suvi-pipeline`` processor, with the S3 archive served from memory.

The processor takes its window from the clock, so the bundles the fake archive
serves are named after the current hour rather than hard-coded. Every bundle is
a real ``.tar.gz`` of real gzipped FITS files, built with the same header cards
``test_process_headers.py`` uses, so a change to one that breaks the other is
caught here too. The catalogue (``latest_published``, ``persist``) and the
preview upload are mocked; they have their own tests.
"""

import gzip
import io
import tarfile
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import httpx
import numpy as np
import pytest
from astropy.io import fits

from app.models.jobs import SuviPipelinePayload
from app.processors import suvi_pipeline
from app.services.process_headers import ProcessHeaders

FRAME_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
PREVIEW_KEY = "suvi/g19/fe131/20261202T181407.webp"

HEADER_CARDS: dict[str, Any] = {
    "DATE-OBS": "2026-09-18T04:14:07.332",
    "WAVELNTH": 131.0,
    "TELESCOP": "G19",
    "EXPTIME": 0.999728,
    "CRPIX1": 666.8828548,
    "CRPIX2": 657.5104303,
    "RSUN": 381.9732042,
    "CONT_FLG": 0,
    "ECLIPSE": 0,
    "IMG_MEAN": 0.038145,
    "IMG_MAX": 19.6935215,
    "IMG_MIN": -9.6789522,
    "IMG_SDEV": 0.1334417,
    "DER_SNR": 0.274973,
    "SAT_PIX": 0,
    "FIX_PIX": 0,
    "CCD_TMP1": -55.1504,
    "CCD_BIAS": 46.0801,
}


def frame_name(observed: datetime, long: bool = True) -> str:
    """A GOES-19 Fe131 member name for an exposure starting at ``observed``."""
    start = f"{observed:%Y%j%H%M%S}0"
    end = f"{observed + timedelta(seconds=1 if long else 0):%Y%j%H%M%S}0"
    return f"OR_SUVI-L1b-Fe131_G19_s{start}_e{end}_c{end}.fits.gz"


def bundle_key(start: datetime, version: str = "0-0-0") -> str:
    end = start + timedelta(hours=1)
    return (
        f"GOES-R/GOES-19/SUVI/OR_SUVI-L1b-Fe131/{start:%Y/%m/%d}/"
        f"OR_SUVI-L1b-Fe131_G19_s{start:%Y%j}T{start:%H%M%S}0"
        f"_e{end:%Y%j}T{end:%H%M%S}0_v{version}.tar.gz"
    )


def hour_ago(hours: int) -> datetime:
    return datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - timedelta(hours=hours)


def gzipped_fits_bytes(observed: datetime | None = None) -> bytes:
    """A minimal, real, gzipped FITS frame carrying the header cards above.

    ``_decode_fits`` runs ``gzip.decompress`` then ``fits.open`` for real now,
    so the fake archive has to serve something that survives both, not the
    placeholder ``b"fits-bytes"`` it used to.
    """
    # A real (if tiny) data array: `_decode_fits` picks `hdul[1]` when the
    # primary HDU has none, and this file only has a primary HDU.
    hdu = fits.PrimaryHDU(data=np.zeros((4, 4), dtype=np.float32))
    for keyword, value in HEADER_CARDS.items():
        hdu.header[keyword] = value
    if observed is not None:
        hdu.header["DATE-OBS"] = observed.replace(tzinfo=None).isoformat()
    buffer = io.BytesIO()
    hdu.writeto(buffer)
    return gzip.compress(buffer.getvalue())


def payload(**changes: Any) -> SuviPipelinePayload:
    return SuviPipelinePayload.model_validate(
        {"channel": "Fe131", "spacecraft": 19, "lookbackHours": 6, **changes}
    )


def serve(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[str]:
    """Point the processor's HTTP client at ``handler``, recording every URL."""
    requested: list[str] = []
    original = httpx.AsyncClient

    def recording(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return handler(request)

    transport = httpx.MockTransport(recording)
    monkeypatch.setattr(
        suvi_pipeline.httpx,
        "AsyncClient",
        lambda *args, **kwargs: original(*args, **{**kwargs, "transport": transport}),
    )
    return requested


def mock_process_headers(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """The persistence step is covered on its own in test_process_headers.py;
    here only the pipeline's shape (progress, the returned dict) is under test.
    """
    persist = AsyncMock(return_value=FRAME_ID)
    monkeypatch.setattr(ProcessHeaders, "persist", persist)
    return persist


def mock_publish_preview(
    monkeypatch: pytest.MonkeyPatch, preview: str | None = PREVIEW_KEY
) -> AsyncMock:
    """Rendering and uploading the preview PNG is covered on its own in
    test_suvi_preview.py; here only the pipeline's shape (the ``preview`` key) is under test.
    """
    publish = AsyncMock(return_value=preview)
    monkeypatch.setattr(suvi_pipeline, "publish_preview", publish)
    return publish


def make_bundle(start: datetime, minutes: tuple[int, ...] = (2, 6, 10)) -> bytes:
    """A bundle of ``start``'s hour: one long and one short frame per minute given."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for minute in minutes:
            observed = start + timedelta(minutes=minute, seconds=31)
            for long in (True, False):
                name = frame_name(observed if long else observed + timedelta(seconds=60), long)
                content = gzipped_fits_bytes(observed)
                info = tarfile.TarInfo(name)
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def archive(bundles: dict[datetime, bytes]) -> Any:
    """A handler serving listings and downloads for ``bundles`` (hour start -> tar.gz)."""
    by_key = {bundle_key(start): content for start, content in bundles.items()}

    def handler(request: httpx.Request) -> httpx.Response:
        if "prefix" in request.url.params:
            prefix = request.url.params["prefix"]
            contents = "".join(
                f"<Contents><Key>{key}</Key><LastModified>2026-12-02T01:00:00.000Z</LastModified>"
                f"<ETag>&quot;e&quot;</ETag><Size>{len(content)}</Size></Contents>"
                for key, content in by_key.items()
                if key.startswith(prefix)
            )
            return httpx.Response(200, text=f"<ListBucketResult>{contents}</ListBucketResult>")
        key = request.url.path.removeprefix("/satellite-spaceweather/")
        return httpx.Response(200, content=by_key[key])

    return handler


def downloads(requested: list[str]) -> list[str]:
    return [url for url in requested if url.endswith(".tar.gz")]


def published(monkeypatch: pytest.MonkeyPatch, *answers: datetime | None) -> AsyncMock:
    """Stub ``latest_published``; with several answers they are returned in turn."""
    latest = (
        AsyncMock(side_effect=list(answers))
        if len(answers) > 1
        else AsyncMock(return_value=answers[0] if answers else None)
    )
    monkeypatch.setattr(ProcessHeaders, "latest_published", latest)
    return latest


async def test_ingests_every_long_frame_oldest_first(monkeypatch: pytest.MonkeyPatch) -> None:
    start = hour_ago(2)
    serve_requests = serve(monkeypatch, archive({start: make_bundle(start, (30, 2, 18))}))
    published(monkeypatch, None)
    persist = mock_process_headers(monkeypatch)
    publish = mock_publish_preview(monkeypatch)
    job = AsyncMock()

    result = await suvi_pipeline.run(payload(), job)

    assert result["channel"] == "Fe131"
    assert result["spacecraft"] == 19
    assert result["bundle"]["name"] == bundle_key(start).rsplit("/", 1)[-1]
    assert result["available"] == 1
    assert result["pending"] == 1
    assert result["failed"] == []
    observed = [frame["observedAt"] for frame in result["frames"]]
    assert observed == sorted(observed)
    assert len(observed) == 3
    assert result["frames"][0]["frameId"] == str(FRAME_ID)
    assert result["frames"][0]["preview"] == PREVIEW_KEY
    assert persist.await_count == 3
    assert publish.await_count == 3
    assert len(downloads(serve_requests)) == 1
    progress = [call.args[0] for call in job.updateProgress.await_args_list]
    assert progress == [10, 25, 50, 66, 83, 100, 100]


async def test_a_complete_bundle_is_not_downloaded(monkeypatch: pytest.MonkeyPatch) -> None:
    start = hour_ago(2)
    requested = serve(monkeypatch, archive({start: make_bundle(start)}))
    published(monkeypatch, start + timedelta(minutes=57))
    persist = mock_process_headers(monkeypatch)
    publish = mock_publish_preview(monkeypatch)
    job = AsyncMock()

    result = await suvi_pipeline.run(payload(), job)

    assert result["bundle"] is None
    assert result["available"] == 1
    assert result["pending"] == 0
    assert result["frames"] == []
    assert not downloads(requested)
    persist.assert_not_awaited()
    publish.assert_not_awaited()
    job.updateProgress.assert_awaited_with(100)


async def test_a_partially_ingested_bundle_is_redone(monkeypatch: pytest.MonkeyPatch) -> None:
    start = hour_ago(2)
    requested = serve(monkeypatch, archive({start: make_bundle(start)}))
    published(monkeypatch, start + timedelta(minutes=30))
    persist = mock_process_headers(monkeypatch)
    mock_publish_preview(monkeypatch)

    result = await suvi_pipeline.run(payload(), AsyncMock())

    assert len(downloads(requested)) == 1
    assert len(result["frames"]) == 3
    assert persist.await_count == 3


async def test_an_older_bundle_is_processed_when_the_newer_one_is_complete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    older, newer = hour_ago(3), hour_ago(2)
    requested = serve(monkeypatch, archive({older: make_bundle(older), newer: make_bundle(newer)}))
    # Bundles are checked newest first.
    published(monkeypatch, newer + timedelta(minutes=57), None)
    mock_process_headers(monkeypatch)
    mock_publish_preview(monkeypatch)

    result = await suvi_pipeline.run(payload(), AsyncMock())

    assert result["bundle"]["name"] == bundle_key(older).rsplit("/", 1)[-1]
    assert result["available"] == 2
    assert result["pending"] == 1
    assert [url.rsplit("/", 1)[-1] for url in downloads(requested)] == [
        bundle_key(older).rsplit("/", 1)[-1]
    ]


async def test_reports_nothing_to_do_for_an_empty_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    requested = serve(monkeypatch, archive({}))
    latest = published(monkeypatch)
    persist = mock_process_headers(monkeypatch)

    result = await suvi_pipeline.run(payload(), AsyncMock())

    assert result["bundle"] is None
    assert result["available"] == 0
    assert result["pending"] == 0
    assert not downloads(requested)
    latest.assert_not_awaited()
    persist.assert_not_awaited()


async def test_one_failing_frame_does_not_stop_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    start = hour_ago(2)
    serve(monkeypatch, archive({start: make_bundle(start)}))
    published(monkeypatch, None)
    persist = AsyncMock(side_effect=[FRAME_ID, RuntimeError("database is down"), FRAME_ID])
    monkeypatch.setattr(ProcessHeaders, "persist", persist)
    mock_publish_preview(monkeypatch)
    job = AsyncMock()

    result = await suvi_pipeline.run(payload(), job)

    assert len(result["frames"]) == 2
    assert [failure["error"] for failure in result["failed"]] == ["database is down"]
    assert result["failed"][0]["name"].endswith(".fits.gz")
    job.updateProgress.assert_awaited_with(100)


async def test_the_job_fails_when_every_frame_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    start = hour_ago(2)
    serve(monkeypatch, archive({start: make_bundle(start)}))
    published(monkeypatch, None)
    monkeypatch.setattr(ProcessHeaders, "persist", AsyncMock(side_effect=RuntimeError("down")))
    mock_publish_preview(monkeypatch)

    with pytest.raises(RuntimeError, match="Every frame"):
        await suvi_pipeline.run(payload(), AsyncMock())


async def test_a_frame_without_pixels_is_catalogued_without_a_preview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = hour_ago(2)
    serve(monkeypatch, archive({start: make_bundle(start, (2,))}))
    published(monkeypatch, None)
    persist = mock_process_headers(monkeypatch)
    publish = mock_publish_preview(monkeypatch)
    header = fits.Header()
    for keyword, value in HEADER_CARDS.items():
        header[keyword] = value
    monkeypatch.setattr(suvi_pipeline, "_decode_fits", lambda _: (header, None))

    result = await suvi_pipeline.run(payload(), AsyncMock())

    assert result["frames"][0]["preview"] is None
    persist.assert_awaited_once()
    publish.assert_not_awaited()


async def test_a_corrupt_bundle_fails_the_job(monkeypatch: pytest.MonkeyPatch) -> None:
    start = hour_ago(2)
    serve(monkeypatch, archive({start: b"this is not a gzip file"}))
    published(monkeypatch, None)
    persist = mock_process_headers(monkeypatch)

    with pytest.raises(ValueError, match="Corrupt SUVI bundle"):
        await suvi_pipeline.run(payload(), AsyncMock())

    persist.assert_not_awaited()
