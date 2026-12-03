# Downloading SUVI images

`apps/worker/app/clients/suvi.py` reads SUVI L1b frames from NOAA's public S3 archive, on top of the
generic listing and download client in `apps/worker/app/clients/s3_archive.py`. The archive
knowledge lives in those two modules, the parsing is pure functions you can test without a network,
and a processor is left deciding only which channel it wants and how far back to look.

The old NGDC archive (`data.ngdc.noaa.gov`) has had no SUVI data since 2026-11-28, so SUVI no longer
uses `app/clients/ngdc.py`; EXIS, MAG and SEISS still do.

## The S3 archive

The bucket sits behind CloudFront at `https://archive.data.noaa.gov/satellite-spaceweather`, with no
authentication. `GET <base>?list-type=2&prefix=...` returns an S3 `ListObjectsV2` XML page and
`GET <base>/<key>` downloads an object. SUVI L1b lives at:

```
GOES-R/GOES-19/SUVI/OR_SUVI-L1b-Fe131/2026/12/02/
    OR_SUVI-L1b-Fe131_G19_s2026336T1700000_e2026336T1800000_v0-0-0.tar.gz
```

- One `.tar.gz` per channel per hour, about 96 MB, with 45 members: 15 long and 30 short exposures.
- The directory is the UTC day in which the bundle **starts**.
- The channel is spelled the same way in the directory and in the names, so the old
  `fe094` / `he304` channel trap is gone: build the prefix from `SuviChannel.value`.
- The members keep the old frame names (`OR_SUVI-L1b-Fe131_G19_s<stamp>_e<stamp>_c<stamp>.fits.gz`),
  so `parse_file_name` is unchanged. A member's exposure comes from the stamps: one second apart is
  long, equal is short. Only the **long** exposures are kept.

## Using it

```python
from datetime import timedelta
import tempfile

import httpx

from app.clients.suvi import SuviChannel, SuviDownloader, extract_long_frames

async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
    downloader = SuviDownloader(client, spacecraft=19)
    bundles = await downloader.list_bundles(SuviChannel.FE131, timedelta(hours=6))  # newest first
    with tempfile.TemporaryFile() as archive:
        await downloader.download_bundle(bundles[0], archive)
        frames = extract_long_frames(archive, bundles[0])  # blocking: use asyncio.to_thread

for frame in frames:  # oldest first
    print(frame.file.name, len(frame.content))
```

The caller owns the HTTP client, so one client can serve several channels and its timeouts stay in
one place.

| Parameter    | Default         | Meaning                                                     |
| ------------ | --------------- | ----------------------------------------------------------- |
| `channel`    | required        | The passband, as a `SuviChannel`                            |
| `spacecraft` | `19`            | GOES 16, 17, 18 or 19. Anything else raises `ValueError`    |
| `lookback`   | `timedelta(6h)` | How far back from now to look (`list_bundles`)              |
| `now`        | the clock       | Injectable end of the window; the tests use it to pin a day |

`list_bundles` lists, parses and filters keys; it returns the highest version of each hour. It does
not download. `SuviBundle` is built from the key alone (name, URL, channel, spacecraft, start, end,
version). A key that is not a bundle is skipped, not raised on.

## Reading a bundle safely

A bundle is untrusted input.

- `download_bundle` streams into the file you pass and rewinds it. `Content-Length` is checked up
  front and the running total while streaming, against `MAX_BUNDLE_BYTES` (256 MiB).
- `extract_long_frames` opens the file with `tarfile` in `r:gz` mode and reads members **only**
  through `extractfile`; it never calls `extract` or `extractall`, so nothing is written to disk and
  a hostile member name cannot escape a directory.
- A member is kept only if it is a regular file, at most `MAX_FILE_BYTES` (16 MiB), a long
  exposure, and its name parses for the bundle's own channel and spacecraft. Anything else is
  skipped.
- A truncated or garbage archive (any tar, gzip, zlib, EOF or OS error) becomes
  `ValueError("Corrupt SUVI bundle: ...")`.
- Each frame's `url` is `<bundle url>#<member name>`, which is what ends up in
  `suvi_frames.source_url`: the bundle it came from plus the member inside it.
- The listing XML is parsed with the standard library's `xml.etree` (not `defusedxml`): the host is
  NOAA's own and pages are capped at 4 MiB and 20 pages.

## The archive lags about 73 minutes

A bundle appears about 73 minutes after its hour ends (measured 2026-12-02), so the most recent one
or two hours of a day have no frames yet. That is publication delay, not a failure. The pipeline
therefore runs after :13 each hour (see [`suvi-pipeline.md`](suvi-pipeline.md#schedule-and-publication-lag)),
and a user picking today in `/datos` sees the last hour or two empty.

## Windows that cross midnight

One directory per UTC day means a window spanning midnight covers two of them. `day_prefixes()`
enumerates every day the window touches and `list_bundles()` lists each. Bundles are filed by the
day they start, so the 23:00-00:00 bundle is in the earlier day. A listing error of any kind
propagates and fails the job.

## Testing against it

`apps/worker/tests/test_s3_archive.py` and `test_suvi.py` never touch the network. Listings are
served with `httpx.MockTransport` (`respx` is not used) and bundles are built in memory with
`tarfile`; pass `now=` rather than freezing the clock, and name members with real archive file
names, since the spelling is the thing under test. `test_suvi_pipeline.py` serves whole bundles of
real gzipped FITS files and mocks only the catalogue and the preview upload.

## Persisting a frame

`apps/worker/app/processors/suvi_pipeline.py` does not stop at the download. Once a bundle's long
frames are read, each is gunzipped and opened with astropy (off the event loop — see below), and its header
is handed to `apps/worker/app/services/process_headers.py`'s `ProcessHeaders`, which splits it into
its two natural homes:

- **PostgreSQL** (`solar.suvi_frames`) gets one catalogued row per frame: what was observed, when,
  by which spacecraft, the solar-disc geometry (`sun_center_x/y`, `sun_radius_px`) needed to rebuild
  a background mask, and the whole FITS header as `jsonb` so nothing promoted to a column is lost.
  The write is an upsert keyed on `(satellite, channel, observed_at)`, so re-listing a window that
  turns up the same frame again updates the row instead of duplicating it.
- **InfluxDB** (measurement `suvi_frames`) gets only the numbers that are worth charting or
  alerting on over time: the image statistics (`IMG_MEAN`, `IMG_SDEV`, ...) and the CCD/sensor
  diagnostics (`CCD_TMP1`, `CCD_BIAS`, ...), tagged by `satellite` and `channel`.

Three FITS quirks are handled in `process_headers.py` rather than left for a caller to discover:

- `DATE-OBS` has no UTC offset in it (`'2026-09-18T04:14:07.332'`); it is parsed and stamped `UTC`
  explicitly, since a naive value in a `timestamptz` column is interpreted in the server's zone.
- The whole header is sanitised before it reaches `raw_header`: numpy scalars become Python ones,
  astropy's `Undefined` sentinel becomes `None`, and `NaN`/`±Infinity` become `None` too, since
  Postgres's `jsonb` rejects them outright. `COMMENT`/`HISTORY`/blank cards — which legitimately
  repeat — are collapsed into lists instead of a plain `dict(header)` silently keeping only the
  last one.
- A missing optional card (say, a frame with no `SAT_PIX`) yields `None`, never `0` — a genuine
  zero reading and an absent one are different facts, and only the former should ever reach Influx.

`gzip.decompress` and `fits.open` run inside `asyncio.to_thread`, because a ~2 MB frame decoded
synchronously on the event loop would stall every other job the worker is handling concurrently.
Everything the caller needs — the header dict and a materialised copy of the data array — is
extracted while still on the thread, so nothing tied to the closed `HDUList` escapes it.

## Pixel blocks

The decoded matrix does not stop at `ProcessHeaders`. Once the header is persisted,
`suvi_pipeline.py` hands the matrix straight to `apps/worker/app/services/suvi_preview.py`'s
`publish_preview`. Stakeholders confirmed these images are illustrative only, not a scientific
product, so there is no compression, quantisation or delta-encoding step — `render_webp` stretches
the matrix with `log1p` normalised to its own maximum, maps it through the channel's colour table
into an 8-bit RGB image (a port of SunPy's SUVI/AIA colormaps, grayscale for an unknown channel) and
saves it as **lossy WebP** (`WEBP_QUALITY = 80`) rather than PNG, purely for size: a lossless
format buys nothing for an illustration that already discards precision in the log stretch.

Before colouring, `orient` turns the frame north-up. An L1b matrix is stored in the detector's own
frame, so rendering it as-is gives an image that is both **upside down** and **rolled**:

- FITS stores the bottom row first and Pillow draws the first row at the top, so the matrix is
  flipped vertically.
- The spacecraft is rolled from solar north by the header's `CROTA` (about 336° on GOES-19), which
  `ProcessHeaders.parse` reads into `SuviHeaderFields.roll_deg`. The flipped image is rotated by
  that angle about the disc centre (`CRPIX1/2`), the disc is moved to the middle of the image, and
  the exposed corners are filled with black. The result is solar north up, east left, matching
  NOAA's own viewer. `CROTA` is not a catalogue column; it stays in `raw_header`.

A frame without `CROTA` is only flipped. Previews written before this correction are still in
the detector orientation until their frame is processed again.

`publish_preview` uploads two copies of that WebP image to MinIO:

- A **per-frame archival copy**, keyed
  `suvi/{satellite}/{channel}/{observed_at:%Y%m%dT%H%M%S}.webp` (satellite and channel lowercased,
  anything outside `[a-z0-9-]` replaced with `-`) — a prefix next to the `readings/*` one
  `apps/worker/app/processors/ingest_readings.py` already writes. Its key is written back onto the
  same `solar.suvi_frames` row (`preview_file`), so a specific frame's image stays browsable later.
- The **always-latest copy**, at a fixed key per satellite/channel
  (`suvi/preview/{satellite}/{channel}.webp`). Each run overwrites the previous image at that key
  rather than versioning it. Nothing in `apps/web` reads it.

This step is skipped only if the FITS file carried no data HDU at all (`data_matrix is None`),
which the pipeline treats as a valid — if unusual — frame.

### How the WebP reaches the browser

The bucket stays private. `/datos` asks `GET /api/scientific-data` for a SUVI band and date;
`apps/web/app/services/scientific-data/suviFrameDataSource.ts` (`querySuviFrames`) selects the
matching `solar.suvi_frames` rows (channel = product code, `preview_file` set, `quality_flag = 0`),
keeps the most recent satellite and returns up to eight frames spread evenly across the window,
each with `imageUrl: /api/suvi/frames/<id>`.

`apps/web/app/api/suvi/frames/[id]/route.ts` validates the uuid, looks up the row's
`preview_file`, reads that object from MinIO through `apps/web/app/lib/suvi-storage.ts` — which
builds its own `Minio.Client` per request instead of using `apps/web/app/services/storage`, which
is unfinished (see `docs/manage-assets.md#known-gaps`) — and serves it as `image/webp` with
`Cache-Control: public, max-age=31536000, immutable` (an archival key never changes). An unknown
id, a row without a preview, or a missing object is a 404. Only keys recorded on a row are
reachable.

## Current wiring

The client, `apps/worker/app/processors/suvi_pipeline.py` and `suvi_preview.py` are all wired
up: `suvi-pipeline` is registered in `packages/contracts/src/jobs.ts`,
`apps/worker/app/models/jobs.py` has `SuviPipelinePayload`, and `app/registry.py` routes the job to
`suvi_pipeline.run`. The payload is `channel`, `spacecraft` and `lookbackHours`; see
[`suvi-pipeline.md`](suvi-pipeline.md) for the schedule and the run.
