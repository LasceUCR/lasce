# Public scientific data query

`LASCE-PUB-002` provides a public, read-only query at `/datos`. Visitors select a source, a
scientific instrument, one of its products, a channel or parameter, one calendar day, and an
increasing UTC time range. Consultation does not require login. Downloading a chart or its data
does, and is described in [downloads.md](downloads.md).

## Daily solar consultation

Opening `/datos` shows **El Sol de hoy**, a separate section above the consultation form. It
automatically requests GOES/SUVI at 195 Å for the current UTC day. A single row shows up to five
chronological images, evenly selected from the existing response and including its first and
last observations. Desktop displays all five, tablet shows three at a time, and mobile uses a
keyboard-focusable horizontal strip. No image is duplicated to fill missing observations.

The six band controls come from the existing instrument catalog, labeled in Å, each with a short
line saying what the band shows (`scientificData.instruments.suvi.bands` in the catalogues, also
shown under the SUVI products of the form below). An independent
range selector offers the whole day or the latest 6, 3 or 1 hours, always clamped to today's UTC
midnight. Band and range changes update automatically without navigation or changing the form
below. Refreshing images updates the current time and supports retries. At UTC midnight, before
a valid interval exists, an empty state appears instead of substituting yesterday. The images come from the `suvi_frames` archive that the worker's `suvi-pipeline` fills (served
through `/api/suvi/frames/[id]`); no additional upstream endpoint is called from the browser.

The lower form defaults to EXIS/ray X and retains manual SUVI consultation for any UTC date up
to today, read from the archive the worker fills. Selecting a product there does not request data
until **Consultar datos** is pressed.

A badge beside the form's heading says whether the source is measured (**Datos medidos por
satélite**) or simulated, with a line under the heading explaining it. A result lists six metadata
tiles (instrument, channel or wavelength, date, UTC and local interval, source), three by two and
two by three on a phone; the GOES satellite that took the data is a badge in the result's header.
Minimum, maximum and latest value share one row at every width.

## Instrument visibility (PUB-002)

ROSAC's [instrument cards](rosac-instruments.md) can preselect an existing simulation with
`/datos?source=ROSAC&instrument=ROSAC-I1#scientific-query-title` (or `ROSAC-I2`). The general
`source=ROSAC` link selects its first instrument. Unknown or repeated parameters retain the
default GOES query. Preselection does not submit a query or add a third ROSAC instrument.

The form uses one expandable selector: **Instrumento y producto**. Opening it shows only the
instrument names; activating an instrument expands its products below and collapses the previous
group. Opening or closing a group preserves the selection and makes no network request.
EXIS exposes SFEU/EUV and SFXR/ray X, MAG exposes GEOF, SEISS exposes its particle products, and
SUVI exposes its image bands. Selecting a product closes the menu, chooses a valid default
parameter, clears obsolete results, and makes no network request until submission. Pending
products remain visible but disabled. Source/product/parameter identifiers and the API contract
are unchanged; all options are derived from the existing source catalog.

`InstrumentProductSelect` is a dedicated component with a tree popup; the shared `Select` keeps
its original listbox behavior. Both use the same base select styles. Instrument codes and full
names wrap in blue group headers without extra borders or gaps before the products. Groups
expand and collapse with a short height/opacity transition, respecting reduced-motion settings.
Collapsed products are hidden from assistive technology and interaction. The selected control displays the
instrument and product together. Up/Down navigate visible rows, Right expands a group or enters
its products, Left returns to the parent or collapses it, and Enter/Space expands a group or
selects a product. Home/End, type-ahead, Escape and outside dismissal remain available. Other
selects retain their compact listbox presentation. Popup placement stays inside the viewport;
instrument names do not require horizontal scrolling on mobile.

Changing criteria or cancelling aborts the previous browser request. Late responses cannot
replace the new selection, and automatic updates do not move keyboard focus. Loading, empty
bands, source errors and individual image failures have visible messages. A failed image is
removed while its UTC capture time remains visible; switching bands can recover normally.

The consultation and permission banners stay hidden until the first query is submitted. Once
shown, they follow the currently selected source and instrument, even when a change clears the
results. They appear above the loading indicator, followed by the query inputs and the results.
The loading bar is 0.375rem thick, with a contrasting blue fill on a pale track. Its compact header
places the loading status beside a text-style cancel control and only shows a percentage when
progress is available. The fill transitions smoothly between updates and stays indeterminate until
progress is available (or throughout an image query). It respects reduced-motion preferences.

The banners communicate only the selected instrument's policy:

- historical GOES information can be consulted without an account;
- downloading anything requires an account and signing in;
- chart images can be downloaded for charted instruments in either source;
- ROSAC data (CSV) is open to every account;
- GOES normally offers only the chart; EXIS also offers CSV to accounts with the GOES data
  download permission (`download_goes_resources`), which the banner reflects;
- SUVI solar images cannot be downloaded;
- every download link expires after 30 minutes.

Under each charted result, a **Descargas** block offers the formats the product allows. The
banner is informational; the Server Action enforces the same rules
([downloads.md](downloads.md)).

## Sources and provenance

The response always includes an `origin` object. The interface displays its source and whether
the values are `observed` or `simulated`; these states must never be inferred from styling alone.
To integrate a new instrument, data provider, or ingestion pipeline, follow the step-by-step
guide in [add-a-data-source.md](add-a-data-source.md).

### GOES

GOES products are served by three backends, chosen by instrument (the SEISS products are routed one by one, by product):

| Instrument | Backend                                                                                                 |
| ---------- | ------------------------------------------------------------------------------------------------------- |
| SUVI       | `solar.suvi_frames` (Postgres) for the catalogue, MinIO for the WebP, served by `/api/suvi/frames/[id]` |
| EXIS       | InfluxDB measurement `exis_irradiance`, read through its SQL HTTP API (`INFLUXDB_*` variables)          |
| MAG        | InfluxDB measurement `mag_field`, read the same way                                                     |
| SEISS      | The [CITIC-UCR public archive](https://nube.citic.ucr.ac.cr/index.php/s/QT3SfLRSDyaDkEo) via the worker |
| SEISS EHIS | InfluxDB measurement `ehis_flux`, read the same way as EXIS (a product-level override)                  |
| SEISS SGPS | InfluxDB measurement `sgps_flux`, read the same way as EXIS (a product-level override)                  |
| SEISS MPSH | InfluxDB measurement `mpsh_flux`, read the same way as EXIS (a product-level override)                  |

SUVI, EXIS and MAG are filled by the worker's `suvi-pipeline`, `exis-pipeline` and `mag-pipeline`
jobs (see [`suvi-pipeline.md`](suvi-pipeline.md), [`exis-pipeline.md`](exis-pipeline.md) and
[`mag-pipeline.md`](mag-pipeline.md)); only days those
jobs ingested have data, and any other day is an empty result. No adapter substitutes simulated observations on failure. Public source labels, chart captions and source disclaimers identify the source only as **GOES**; archive and transport details remain documented here. Quality filtering and sampling notices are preserved. A result names its provenance with codes (`origin.dataset`, `origin.resolution`, `origin.sampledPoints`), and the page and the downloaded files turn them into text from `scientificData.origins` in the visitor's language (see [internationalization.md](internationalization.md)). SUVI and EXIS now read the worker's own stores (`suvi_frames` + MinIO, and InfluxDB `exis_irradiance`) rather than the CITIC archive; MAG reads NOAA's L2 1-minute averages from InfluxDB `mag_field`. EXIS and MAG queries keep only `valid = true` readings, so points withdrawn by a re-ingest never appear.

The verified WebDAV root is `https://nube.citic.ucr.ac.cr/public.php/dav/files/QT3SfLRSDyaDkEo/GOES/`. Paths are fixed server-side. Days use `YYYYMMDD/` directories of short NetCDF-4 L1b granules; older days may instead be `YYYYMMDD.tar.gz`. The archive uses `SEIS` in paths and filenames, while the instrument is named SEISS in the UI.

| Product    | Archive path                | Selection                                                                                            |
| ---------- | --------------------------- | ---------------------------------------------------------------------------------------------------- |
| SFXR       | InfluxDB `exis_irradiance`  | XRS-A or XRS-B, using each report's primary detector flag                                            |
| SFEU       | InfluxDB `exis_irradiance`  | Average irradiance for seven EUV lines, or NOAA historical Mg II ratio                               |
| GEOF       | InfluxDB `mag_field`        | L2 1-minute EPN x/y/z or total magnitude (`mag-pipeline`)                                            |
| MPSH       | InfluxDB `mpsh_flux`        | L2 1-minute electron bands 1–10 or proton bands 1–11, with explicit telescope 1–5 (`seiss-pipeline`) |
| SGPS       | InfluxDB `sgps_flux`        | L2 1-minute SGPS−X or SGPS+X differential channels or integral P11 (>500 MeV) (`seiss-pipeline`)     |
| SUVI bands | `solar.suvi_frames` + MinIO | Up to eight clean frames per query, spread evenly, most recent satellite only                        |
| EHIS       | InfluxDB `ehis_flux`        | L1b 5-minute H, He, CNO, Ne-S or Cl-Ni flux in energy bands 1–5 (`seiss-pipeline`)                   |
| MPSL       | Present under SEIS          | Pending: NOAA publishes no L2 one-minute product for it (see `seiss-pipeline.md`)                    |

Operational SWPC channels are not interchangeable with L1b selectors. The former MPSH nominal energies are replaced with archive band/telescope identifiers. SGPS L1b does not supply the previous integral thresholds below 500 MeV. EPN components retain their native axis names; no undocumented coordinate transform or directional averaging is applied. Flux units are checked against NetCDF metadata.

The web enqueues `query-goes-archive`; only the Python worker downloads and decodes NetCDF. The endpoint responds with `202` and `{ state: 'pending', jobId, progress }` during processing. The browser polls the same criteria with `jobId` every two seconds. Completed work returns the existing time-series response with GOES as the public source. Identical requests share a deterministic job identifier; current-day requests refresh in ten-minute buckets. BullMQ retains completed results for up to 24 hours, subject to its count cap. A new submission can retry failed work; polling never retries or re-enqueues expired jobs.

The worker's scheduled `exis-pipeline` job stores every SFEU and SFXR channel in InfluxDB, one NOAA daily file at a time (see [`exis-pipeline.md`](exis-pipeline.md)); `/datos` reads that store synchronously for EXIS, sampling at most 360 points per satellite inside the InfluxDB query, the scheduled `mag-pipeline` does the same for MAG (see [`mag-pipeline.md`](mag-pipeline.md)), the scheduled `seiss-pipeline` does the same for SEISS EHIS, SGPS and MPSH (see [`seiss-pipeline.md`](seiss-pipeline.md)), so no `/datos` product goes through `query-goes-archive` any more. The worker still accepts `MPSH` and `SGPS` there, but `/datos` no longer routes them; retiring the job is a follow-up. The same holds for `GEOF`: `/datos` no longer routes MAG to it.

Run `pnpm worker:install` after pulling this change: the worker requires `netCDF4`, `numpy`, and `httpx`. The historical flow now needs Redis and a running worker, in addition to the web server. The web reads InfluxDB through `INFLUXDB_HOST`, `INFLUXDB_TOKEN` and `INFLUXDB_DATABASE`, so deployment needs `INFLUXDB_*` on the web service as well (see [`deployment.md`](deployment.md#10-known-gaps)). SUVI, EXIS, MAG and provisional ROSAC are synchronous.

The InfluxDB SQL (`GREATEST`, `CAST`, the string `$start`/`$end` bound against `time`, and the "table not found" handling in `influxSql.ts`) is covered only by unit tests with a mocked client and has not yet run against a real InfluxDB 3 instance; check `/datos` EXIS against an ingested day before relying on it.

Processing uses CF time units and calendars, preserves subsecond timestamps, and includes the entire selected end minute. Fill values, non-finite values, negative irradiance/particle flux, and degraded or invalid data-quality flags are excluded. MAG's valid correction flag is accepted according to its good-quality bit mask. No values are interpolated. At most 360 observations are sampled uniformly by position after filtering and sorting; the notice identifies sampling. Conflicting timestamps and mixed-satellite intervals fail explicitly.

The worker lists only the requested day, selects overlapping granules by filename, and downloads at most four files concurrently. NetCDF/HDF5 decoding runs off the asyncio loop with a process-wide lock because its C library is not thread safe. Compressed days are spooled to a temporary file and read without extracting paths. Limits are 6,000 granules, 8 MiB per granule, 1 GiB compressed and 4 GiB expanded per day, and 30 minutes per processing attempt. Browser cancellation stops polling; shared background work may finish for other visitors.

There is no rolling seven-day restriction on historical date selection. Availability varies by product and day. Confirmed missing directories and compressed files produce an empty result; timeouts, invalid formats, and transport errors fail the query.

There is no SUVI-specific time window: any GOES date up to today (UTC) can be requested, and the API rejects only dates after today.

The start and end time fields sit side by side while their group is at least 336 px wide (two
columns of at least 10 rem each, plus the gap) and stack when it is narrower, so localized native
controls with AM/PM segments are not clipped. The rule depends on the group's own width, not on a
viewport breakpoint. The date and time inputs use a 16 px font, which keeps iOS Safari from zooming
in on focus, and size themselves by stretching instead of a percentage width. The field before the
time range (Fecha) shares its grid row and does not use a subgrid, so when the time fields stack
its label and input stay aligned with Hora de inicio instead of stretching with the row.

On 2026-09-13 the reader was checked against real G18 L1b samples dated 2025-01-05 for all five enabled historical products. Synthetic NetCDF fixtures exercise detector selection, fill values, quality flags, sensor dimensions, time bounds, and compressed archives without depending on the remote service.

### Sampling and summary

A GOES time series read from InfluxDB (EXIS, MAG, SEISS, through `goesReadingsDataSource.ts`)
draws at most 360 points. A window with more readings is cut into 179 stretches by row number,
and each stretch keeps its lowest and its highest reading, plus the first and the last reading
of the window (`keepExtremes` in `extremeSampling.ts`; the query applies the same rule so only the
kept rows cross the wire). Nothing is averaged or interpolated, and a flare's peak can no longer
fall between two kept rows. The result's `summary` (minimum, maximum and latest value) is
computed in the same query from **every** valid reading of the satellite, so the cards beside
the chart never depend on the reduction; a source without a `summary` falls back to its points
(`summarizeTimeSeries`). `origin.sampledPoints` is the number of points actually drawn, and the
`scientificData.origins.sampled` notice says what is drawn and what is computed from all data.
The CSV export is never reduced. `extremeSampling.test.ts` and `exisReadingsDataSource.test.ts`
cover a synthetic flare between evenly spaced rows.

### ROSAC

ROSAC is a forward-compatible source entry, not a claim about the final instrument configuration.
Until the team supplies the instrument catalog, schema, units, cadence, and endpoint, it exposes:

- `Instrumento 1 (por definir)`: simulated time series.
- `Instrumento 2 (por definir)`: simulated dynamic spectrum between provisional 100–1000 MHz bins.

Every ROSAC result is marked `simulated` in text and metadata. The mock adapter rejects GOES
queries, which prevents simulated values from being presented as satellite observations.

## Dynamic-spectrum scope (Has to be reviwed by the client)

The current spectrum is an accessible time-frequency heat map with a text description, explicit
axes and an expandable data table. It establishes the response shape needed for real ROSAC data.
The frequency range is provisional and follows the existing ROSAC project description in this
repository; it is not measured instrument resolution.

The [Spectrum GUI reference](https://secchirh.obspm.fr/spip.php?article44=) also supports profile
plots at a chosen time or frequency, background subtraction, color tables and zoom. Those controls
are intentionally not implemented yet: doing so responsibly depends on the real ROSAC dimensions,
calibration and background-removal rules.

## API boundary

Example:

```text
GET /api/scientific-data?source=GOES&product=SFXR&parameter=0.1-0.8nm&date=2026-09-10&startTime=08%3A00&endTime=09%3A00
```

The endpoint validates source/product/parameter compatibility and the calendar/time range with the
same Zod schema used by the browser. Results use a discriminated union:

- `time-series` with `points`;
- `image-sequence` with image URLs (a same-origin `/api/suvi/frames/<id>` path or an absolute URL) and capture timestamps;
- `dynamic-spectrum` with `timestamps`, `frequencies`, and `cells`.

Source or worker failures return `502`; invalid criteria return `400`. A valid query with no
provider registered in `services/scientific-data/index.ts` is a wiring defect and returns `500`
with a Spanish JSON error. Responses use
`Cache-Control: no-store` so a stale observation is not presented as a new query result.

### Source routing

The route validates the query and hands it to `scientificDataSources`, a
`ScientificDataSourceManager` (`apps/web/app/services/scientific-data/`). The route does not know
which backend serves the query:

```text
route.ts → ScientificDataSourceManager ─ by query.source ─→ GOES  ─ by instrument ─→ SUVI → suvi_frames + MinIO
                                                                                      EXIS, MAG → InfluxDB
                                                                                      SEISS EHIS, SGPS, MPSH → InfluxDB (by product)
                                                                                      SEISS → CITIC worker
                                                          → ROSAC ─ by instrument ─→ ROSAC-I1, ROSAC-I2 → simulation
```

`services/scientific-data/index.ts` is the only place that pairs products with backends. To replace
a backend (for example, reading GOES time series from the database instead of the worker),
implement `ScientificDataProvider` and change its entry there. A synchronous provider returns the
result directly. Only asynchronous ones return `{ state: 'pending', jobId, progress }`, which the
route sends as `202`. GOES time-series providers should build their result with
`buildGoesTimeSeriesResult` so provenance is described consistently: give it the dataset code,
never copy, and add the dataset's provider and notice to `scientificData.origins` in both
catalogues. To add a source, extend
`SCIENTIFIC_SOURCE_CODES` and the catalog in `app/lib/scientific-data.ts`, then register one
more source in `index.ts`.

## Reusable presentation

The query's source and parameter selectors use `Select`; the combined instrument/product field
uses `InstrumentProductSelect`. Both are labeled comboboxes with keyboard navigation,
type-ahead, disabled options, and Escape/outside dismissal. Its popup fits the viewport, uses a
bounded vertical scrollbar, and wraps long option labels within the menu. Pointer hover uses a
subtle background; keyboard focus remains visible. Reduced-motion preferences disable animation.
Popups prefer the form's bounds. If neither side of the trigger has 160 px of usable height,
they use the viewport's vertical space while keeping the form's horizontal bounds, without
scrolling the page.

The data page has a compact introduction with **Portal público LASCE**, a prominent **Datos**
heading, a short description and an anchor linking directly to the query. The solar section keeps
its image row with tighter spacing. Query fields follow their heading immediately; source and
permission notices remain visible below the form. Date and time inputs align through shared grid
rows, while the source selector retains its normal height beside the two-line instrument selector.
These styles use scoped classes in `globals.css`; shared selects and other page headers are unchanged.

- `Notice` exposes information, warning and error tones with an explicit accessible role.
- `DataTable` provides a collapsible, keyboard-scrollable table with a visible caption.
- `ScientificDataChart` accepts values, labels and units through props. EXIS flux channels label
  the Y-axis as `Flujo (<unit>)` / `Flux (<unit>)` using the result's unit; the Mg II index is not
  labeled as flux. A wrapping caption below every time-series chart gives the first and last
  plotted dates and times in UTC, localized to the site language. These are the plotted bounds
  (after log-scale filtering), which can be narrower than the requested interval. The time axis uses actual
  timestamps rather than evenly spacing irregular observations.
- `ScientificDataReadingGuide` sits outside the chart figure, aligned with the result metadata
  and summary cards. Its compact, localized note explains the unit and UTC time for every
  available query: EXIS irradiance and the unitless Mg II ratio, MAG nanoteslas, SEISS
  differential flux (including EHIS energy per nucleon) and SGPS integral flux in pfu. ROSAC
  explicitly retains simulated relative intensity without a defined physical unit; its spectrum
  explains MHz on the vertical axis and intensity through colour. SUVI explains wavelength in
  angstroms and image capture times, without assigning chart axes to images. Empty results have
  no guide. Unrecognized units retain the source's label without an inferred physical meaning.
  Scale and flare-class notes remain in the chart caption, only where applicable.
  Scientific references: [NOAA EXIS](https://www.ncei.noaa.gov/products/goes-r-extreme-ultraviolet-xray-irradiance),
  [NOAA SEISS](https://www.ncei.noaa.gov/products/goes-r-space-environment-in-situ),
  [NOAA proton flux units](https://www.spaceweather.gov/products/goes-proton-flux),
  and [UTC as an international time reference (BIPM)](https://www.bipm.org/en/time-metrology).
- `DynamicSpectrumChart` receives its title, caption and frequency unit from the caller, without
  assuming a source or whether the observations are simulated.

Charts have a bounded desktop width and a focusable horizontal viewport on small screens so axis
labels are not shrunk into illegible text. The document itself stays within the viewport.

## Verification

Unit tests cover catalog validation, source isolation, historical job contracts, NetCDF decoding and filtering, archive transport, SUVI filename timestamps, sampling without interpolation, ROSAC series
and spectrum generation, request errors, accessible chart descriptions, source switching and the
absence of downloads. Playwright covers the public GOES flow with an API-boundary fixture, ROSAC's
dynamic spectrum, invalid ranges, empty results and mobile overflow. `/datos` remains part of the
repository-wide WCAG A/AA axe sweep.

Daily consultation tests additionally cover automatic loading, five-frame sampling, range and
band selection, independence from the lower form, obsolete responses, UTC midnight, image
loading/errors, the permission text and GOES-only source labels. Playwright verifies the solar
row above the form at 320, 768 and 1440 px, readable instrument names, keyboard focus, expandable
product choices without requests, manual SUVI consultation, empty bands, source failures and
axe accessibility checks. Browser images and API responses are fixtures so these checks do not
depend on expiring upstream observations.
