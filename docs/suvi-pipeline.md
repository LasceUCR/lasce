# The SUVI pipeline job

`apps/worker/app/processors/suvi_pipeline.py` is the orchestrator for the `suvi-pipeline` job: it
does not know how to talk to the NOAA archive, decode a FITS file, write a catalogue row, or render
a pixel matrix. It decides which hourly bundle is worth processing, calls the modules that do each
of those things in order, and reports progress back to BullMQ. This document is the conceptual map
of that orchestration: how a request for "the newest unfinished hour of one channel" becomes a set
of catalogued, illustrated images. For the archive and decoding details themselves, see
[`docs/suvi-downloader.md`](suvi-downloader.md).

## Why it is a thin orchestrator

Every piece of domain knowledge the pipeline touches already has a single owner:

| Concern                                   | Owner                                                           |
| ----------------------------------------- | --------------------------------------------------------------- |
| Listing and downloading the S3 archive    | `app/clients/s3_archive.py`                                     |
| SUVI naming, bundles, long-frame reading  | `app/clients/suvi.py` (`SuviDownloader`, `extract_long_frames`) |
| Decoding the FITS file                    | `_decode_fits`, private to this processor                       |
| Cataloguing the frame (Postgres + Influx) | `app/services/process_headers.py`                               |
| Rendering the illustrative WebP (MinIO)   | `app/services/suvi_preview.py`                                  |

`suvi_pipeline.run` exists so those pieces get called **in the right order, with the right data
handed between them**, and so a caller (BullMQ, or a test) has one entry point. The module
docstring at the top of the file is the one-paragraph version of this document.

## The request: `SuviPipelinePayload`

Defined once in `packages/contracts/src/jobs.ts` and mirrored in `apps/worker/app/models/jobs.py`:

| Field           | Type                                         | Default | Meaning                                       |
| --------------- | -------------------------------------------- | ------- | --------------------------------------------- |
| `channel`       | one of `Fe093 Fe131 Fe171 Fe195 Fe284 He303` | -       | Which passband to ingest                      |
| `spacecraft`    | `int`                                        | `19`    | GOES satellite number                         |
| `lookbackHours` | `int`, 1-48                                  | `6`     | How far back to look for an unfinished bundle |

`lookbackHours` replaced `lookbackMinutes` when the pipeline moved to the S3 archive. A job queued
with the old field fails validation, so deploy the worker and run `pnpm jobs:register` straight
after.

The job never asks for a specific bundle. It looks at every hourly bundle that overlaps the window
and takes the **newest one that is not complete yet**.

## Schedule and publication lag

NOAA publishes a bundle about 73 minutes after its hour ends, so nothing exists before minute 13 of
the following hour. `packages/jobs/src/schedules.ts` runs each channel twice an hour, after :13,
two minutes apart from the next channel and clear of the minutes the other pipelines use
(20, 25, 35, 40, 45):

| Channel | Cron            | Channel | Cron            |
| ------- | --------------- | ------- | --------------- |
| Fe093   | `16,46 * * * *` | Fe284   | `27,57 * * * *` |
| Fe131   | `18,48 * * * *` | He303   | `29,59 * * * *` |
| Fe171   | `21,51 * * * *` | Fe195   | `23,53 * * * *` |

All use `lookbackHours: 6`. The second run of the hour is the retry for a bundle that was still
incomplete, and catch-up after an outage comes from the same twice-an-hour cadence: one bundle per
run, newest incomplete first. `schedules.test.ts` fails if a channel the contract accepts has no
schedule, or if a cron drifts.

The consequence for users is that the **last one to two hours of a day have no SUVI frames yet**.

## The stages of `run()`

```
list_bundles() -> latest_published() -> download_bundle() -> extract_long_frames()
   (keys)         (is it complete?)      (temp file)          (<= 15 frames)
       -> per frame, oldest first: _decode_fits -> ProcessHeaders -> publish_preview
```

1. **List (10%).** `downloader.list_bundles(channel, lookback)` lists one S3 prefix per UTC day
   the window touches and keeps the highest version of each hour, newest first. Nothing is
   downloaded.

2. **Check completeness (25%).** A bundle is complete when
   `ProcessHeaders.latest_published(...)` (the newest `observed_at` of a `suvi_frames` row with
   `satellite = "G{N}"`, the channel, a time inside the bundle's hour and a `preview_file`) is at
   least `COMPLETE_TAIL` (6 minutes) before the end of the hour. The long exposures are four
   minutes apart, so a finished hour ends with a frame 2 to 4 minutes before the hour does. No
   extra table records this: the catalogue is the record. If every bundle is complete, the run
   reports it and finishes at 100% without downloading anything.

3. **Download (50%).** The newest incomplete bundle (~96 MB) is streamed to a temporary file, never
   held in memory, and `extract_long_frames` reads its long-exposure frames into memory from a
   worker thread. Short exposures are dropped; nothing is extracted to disk. A corrupt archive
   raises `ValueError("Corrupt SUVI bundle: ...")` and fails the job.

4. **Ingest every frame, oldest first (50% to 100%).** For each frame the pipeline decodes the
   FITS file off the event loop (`_decode_fits`), catalogues it (`ProcessHeaders.parse` +
   `persist`, which also writes the Influx point), then renders and stores the WebP
   (`publish_preview`). Progress after frame `i` of `n` is `50 + 50 * (i + 1) // n`.

Frames go oldest first on purpose: a crash leaves the **tail** of the hour missing, so the next run
sees the bundle as incomplete and redoes it. The upserts and the preview keys are idempotent, so
redoing frames that were already stored is harmless.

## Errors

- A frame that fails (bad FITS, database or storage error) is logged, recorded in `failed`, and the
  remaining frames continue.
- If **every** frame fails, the job raises `RuntimeError` so BullMQ marks it failed.
- A listing, download or extraction error fails the job outright.
- A bundle that is still short at the end of its hour (NOAA published fewer frames, or some
  failed) is logged as a warning and downloaded again by every run until it leaves the lookback
  window.

## What a run returns

```jsonc
{
  "channel": "Fe131",
  "spacecraft": 19,
  "bundle": { "name": "...", "url": "...", "start": "...", "end": "..." }, // null when nothing is pending
  "available": 6, // bundles in the window
  "pending": 2, // of those, bundles not complete (the newest of them was processed)
  "frames": [
    {
      "name": "...",
      "observedAt": "...",
      "bytes": 1234567,
      "frameId": "...",
      "preview": "suvi/g19/fe131/20261202T170231.webp",
    },
  ],
  "failed": [{ "name": "...", "error": "..." }],
  "pipelineDate": "2026-12-02T18:18:00Z",
}
```

`preview` is `null` for a frame whose FITS file carried no data HDU. Such a frame is catalogued but
never counts towards completeness, because completeness requires a preview.

## What is deliberately out of scope here

- **Archive layout, naming and limits**: see [`suvi-downloader.md`](suvi-downloader.md).
- **FITS header sanitisation**: handled by `ProcessHeaders`, documented in
  [`suvi-downloader.md`](suvi-downloader.md#persisting-a-frame).
- **How the WebP is rendered and stored**: owned by `app/services/suvi_preview.py`, documented in
  [`suvi-downloader.md`](suvi-downloader.md#pixel-blocks).
- **How the WebP reaches the browser**: documented in
  [`suvi-downloader.md`](suvi-downloader.md#how-the-webp-reaches-the-browser).

Update this file when the **order of stages**, the **payload shape**, the **schedule** or **what a
run returns** changes.
