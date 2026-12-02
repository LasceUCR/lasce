"""``suvi-pipeline``: ingest one hourly SUVI bundle for one channel.

NOAA publishes a ``.tar.gz`` per channel per hour (about 73 minutes after the
hour ends) holding 15 long-exposure and 30 short-exposure frames. Each run:

1. lists the bundles in the payload's ``lookbackHours`` window (10%),
2. asks the catalogue which of them are already complete (25%),
3. downloads the newest incomplete one to a temporary file and reads its
   long-exposure frames in memory (50%),
4. for every frame, oldest first, decodes the FITS file, catalogues it
   (Postgres + InfluxDB through
   :class:`app.services.process_headers.ProcessHeaders`) and renders its
   preview image (:func:`app.services.suvi_preview.publish_preview`), moving
   the bar from 50% to 100%.

A bundle counts as complete when the newest frame published for its hour is
within :data:`COMPLETE_TAIL` of the hour's end. Frames are processed oldest
first, so a run that dies midway leaves the tail missing and the next run
redoes the bundle; the upserts and preview keys are idempotent. Catch-up comes
from the schedule running twice an hour.

A frame that fails is logged and reported in ``failed`` while the rest go on;
if every frame fails the job fails. A listing, download or corrupt-bundle error
fails the job outright. All archive knowledge lives in :mod:`app.clients.suvi`.
See ``docs/suvi-pipeline.md``.
"""

import asyncio
import gzip
import io
import tempfile
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from astropy.io import fits

from app.clients.storage import get_object_storage
from app.clients.suvi import (
    SuviBundle,
    SuviChannel,
    SuviDownload,
    SuviDownloader,
    extract_long_frames,
)
from app.logging import get_logger
from app.models.jobs import SuviPipelinePayload
from app.services.process_headers import ProcessHeaders
from app.services.suvi_preview import publish_preview

log = get_logger(__name__)

REQUEST_TIMEOUT = 120
# A bundle is complete once a frame within this much of the end of its hour is published.
# The long exposures are four minutes apart, so the last one lands 2-4 minutes before the end.
COMPLETE_TAIL = timedelta(minutes=6)


def _decode_fits(compressed_bytes: bytes) -> tuple[Any, Any]:
    """Gunzip and open the frame, and pull out its header and data matrix.

    This runs on a worker thread (see :func:`_ingest_frame`), so everything the caller
    needs has to be extracted here, before returning. ``fits.open`` hands back
    a lazy ``HDUList`` backed by the open in-memory buffer; the header and
    data array must be fully read out — and the file closed via the ``with``
    block — while still on the thread, or the lazy object would escape it and
    get touched from the event loop after all.
    """
    decompressed = gzip.decompress(compressed_bytes)
    with fits.open(io.BytesIO(decompressed)) as hdul:
        primary_hdu = hdul[0] if hdul[0].data is not None else hdul[1]
        # `.copy()`, not `dict(...)`: a plain dict collapses the repeated
        # COMMENT/HISTORY keywords into one opaque `_HeaderCommentaryCards`
        # value, which loses all but the fact that they existed and is not
        # JSON serialisable. A copied Header keeps its `.cards` list, which
        # is what `ProcessHeaders` sanitises. The copy detaches it from the
        # buffer the `with` block is about to close.
        header = primary_hdu.header.copy()
        data_matrix = primary_hdu.data.copy() if primary_hdu.data is not None else None
    return header, data_matrix


async def _is_complete(satellite: str, channel: SuviChannel, bundle: SuviBundle) -> bool:
    latest = await ProcessHeaders.latest_published(
        satellite, channel.value, bundle.start, bundle.end
    )
    return latest is not None and latest >= bundle.end - COMPLETE_TAIL


async def _ingest_frame(download: SuviDownload) -> dict[str, Any]:
    """Decode, catalogue and render one frame; return its entry for the result."""
    header, data_matrix = await asyncio.to_thread(_decode_fits, download.content)
    fields = ProcessHeaders.parse(header, download.file)
    frame_id = await ProcessHeaders().persist(fields)
    preview: str | None = None
    if data_matrix is not None:
        preview = await publish_preview(get_object_storage(), data_matrix, fields, frame_id)
    return {
        "name": download.file.name,
        "observedAt": fields.observed_at.isoformat(),
        "bytes": len(download.content),
        "frameId": str(frame_id),
        "preview": preview,
    }


def _bundle_info(bundle: SuviBundle) -> dict[str, Any]:
    return {
        "name": bundle.name,
        "url": bundle.url,
        "start": bundle.start.isoformat(),
        "end": bundle.end.isoformat(),
    }


def _result(
    payload: SuviPipelinePayload,
    bundle: SuviBundle | None,
    available: int,
    pending: int,
    frames: list[dict[str, Any]],
    failed: list[dict[str, str]],
) -> dict[str, Any]:
    return {
        "channel": payload.channel,
        "spacecraft": payload.spacecraft,
        "bundle": None if bundle is None else _bundle_info(bundle),
        "available": available,
        "pending": pending,
        "frames": frames,
        "failed": failed,
        "pipelineDate": datetime.now(UTC).isoformat(),
    }


async def run(payload: SuviPipelinePayload, job: Any) -> dict[str, Any]:
    channel = SuviChannel(payload.channel)
    satellite = f"G{payload.spacecraft}"
    lookback = timedelta(hours=payload.lookback_hours)

    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, follow_redirects=True) as client:
        downloader = SuviDownloader(client, spacecraft=payload.spacecraft)
        bundles = await downloader.list_bundles(channel, lookback)
        await job.updateProgress(10)

        # Newest first, so the first incomplete one is the newest incomplete one.
        incomplete = [b for b in bundles if not await _is_complete(satellite, channel, b)]
        await job.updateProgress(25)

        if not incomplete:
            log.info(
                "no incomplete suvi bundle in window",
                channel=channel.value,
                spacecraft=payload.spacecraft,
                lookback_hours=payload.lookback_hours,
                available=len(bundles),
            )
            await job.updateProgress(100)
            return _result(payload, None, len(bundles), 0, [], [])

        bundle = incomplete[0]
        with tempfile.TemporaryFile() as archive:
            size = await downloader.download_bundle(bundle, archive)
            downloads = await asyncio.to_thread(extract_long_frames, archive, bundle)
    await job.updateProgress(50)
    log.info(
        "downloaded suvi bundle",
        channel=channel.value,
        spacecraft=payload.spacecraft,
        name=bundle.name,
        bytes=size,
        frames=len(downloads),
    )

    frames: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    for index, download in enumerate(downloads):
        try:
            frames.append(await _ingest_frame(download))
        except Exception as error:
            log.exception("suvi frame failed", name=download.file.name, bundle=bundle.name)
            failed.append({"name": download.file.name, "error": str(error)})
        await job.updateProgress(50 + 50 * (index + 1) // len(downloads))

    if downloads and not frames:
        raise RuntimeError(f"Every frame of {bundle.name} failed ({len(failed)})")

    newest = max((download.file.start for download in downloads), default=None)
    if newest is None or newest < bundle.end - COMPLETE_TAIL or failed:
        log.warning(
            "suvi bundle still incomplete after ingest",
            name=bundle.name,
            frames=len(frames),
            failed=len(failed),
        )
    await job.updateProgress(100)
    return _result(payload, bundle, len(bundles), len(incomplete), frames, failed)
