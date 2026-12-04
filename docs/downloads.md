# Downloads from `/datos`

A signed-in user can download what `/datos` shows: the chart as a **PNG**, and for some
instruments the data as a **CSV**. Each attempt is validated, then the file is generated on request,
stored in a private MinIO bucket, handed back as a **30-minute presigned link**, and recorded in
`public.resource_downloads`.

## Who may download what

| Source / instrument | Chart (PNG)          | Data (CSV)                                       |
| ------------------- | -------------------- | ------------------------------------------------ |
| GOES / EXIS         | `download_resources` | `download_resources` + `download_goes_resources` |
| GOES / MAG          | `download_resources` | `download_resources` + `download_goes_resources` |
| GOES / SEISS        | `download_resources` | `download_resources` + `download_goes_resources` |
| GOES / SUVI         | not offered          | not offered                                      |
| ROSAC / any         | `download_resources` | `download_resources`                             |

- The buttons are primary buttons under each charted result. A signed-in user sees only the
  formats they may download; anything else is hidden, not disabled.
- Anonymous visitors see each **graphic** format (`kind: 'graphic'` in `formats.ts`) as a
  **Inicie sesión para descargar la gráfica** button with a sign-in icon. It sends them to
  `/acceso?next=…&reason=auth`, where `next` is the shown query written by `scientificDataHref`
  (`/datos?source=…&product=…&parameter=…&date=…&startTime=…&endTime=…`). After sign-in,
  `/datos` reads a complete, valid query back with `getRequestedScientificQuery` and runs it on
  load (`consultOnLoad`), so the graph is shown again ready to download. An incomplete or invalid
  query falls back to the default one. **Data** formats are not shown to them at all. Nothing is
  downloaded unless they sign in and choose the download again, so every row in the audit table
  names a user.
- `download_resources` is held by every role by default, so in practice "signed in" is enough for
  charts and ROSAC data. An administrator can revoke it per role at `/administracion/permisos`.
- `download_goes_resources` is held by administrators only by default
  ([role-permissions.md](role-permissions.md)).
- SUVI is excluded by design. It has no entry in the policy, and the policy denies by default.

The table above is `DOWNLOAD_POLICIES` in `apps/web/app/lib/downloads/policy.ts`. The page reads it
to draw the buttons, and the server reads it to enforce them, so the two cannot disagree. Hiding a
button is only a hint.

## How an attempt is validated

```
ScientificDataExplorer ── requestResourceDownload (Server Action, app/(public)/datos/actions.ts)
                              1. getSessionUser()       → none: `unauthenticated`
                              2. getPermissionsForRole  → the role's grants, read on this request
                              3. validateResourceDownload (app/services/downloads/downloadAccess.ts)
                                   invalid      the query or format does not parse
                                   futureDate   a GOES date after today
                                   unsupported  the product offers no such format (SUVI, …)
                                   forbidden    a required grant is missing, named in `permission`
```

- An expired session is the same as no session: `getSessionUser()` returns `null`, so the user
  is asked to sign in again.
- Grants are read from `auth.role_permissions` on every attempt, never cached in the session, so
  a permission revoked a moment ago is already refused.
- "Not signed in" and "not permitted" are told apart: the first sends the user to `/acceso`, the
  second shows the permission's denial message, `access.permissions.<permission>.denied`, for
  example _No tienes autorización para descargar recursos GOES._
- The service returns only a reason (`invalid`, `futureDate`, `unsupported`, `forbidden`, and
  `pending` or `empty` from the download itself). The Server Action words it in the visitor's
  language from `scientificData.errors`, because it is the one place with the request's locale.
- The button labels are `scientificData.downloads.formats.<format>`.

## How a download is produced

Once access is granted, `createResourceDownload` (`app/services/downloads/downloadService.ts`)
produces the file:

```
validateResourceDownload → granted
  1. DOWNLOAD_LOADERS → the data (may answer `pending`, or be `empty`)
  2. EXPORTERS[format] → bytes
  3. storeDownload → private bucket + presigned link
  4. prisma.resourceDownload.create
  ▼
{ ok: true, url, filename, expiresAt }
```

The link is returned only after the row is written. If the upload or the insert fails, the user
gets an error and no link, so every link that was ever handed out is in the table. Validation runs
again on every attempt, so retrying a failed download never skips a permission check.

### Where the data comes from (`loaders.ts`)

- **PNG** uses the same result the page shows (`scientificDataSources.query`). For EXIS and MAG
  that result is reduced to at most 360 points that keep each stretch's lowest and highest
  reading ([`public-scientific-data.md`](public-scientific-data.md#sampling-and-summary)), and so
  is SEISS, whose products (EHIS, SGPS, MPSH) all
  read InfluxDB synchronously ([`seiss-pipeline.md`](seiss-pipeline.md)). The action still
  forwards the `jobId` that answered the page's query and answers `pending` if a backend is still
  working; no `/datos` product is served by an asynchronous job any more.
- **EXIS CSV** reads InfluxDB **without sampling** (`queryExisReadingsFull`), keeping only the
  latest satellite in the window, as the chart does. A full SFXR day is about 86 000 rows, around
  3 MB.
- **MAG CSV** does the same over `mag_field` (`queryMagReadingsFull`): at most 1 440 one-minute
  readings a day.
- **SEISS CSV** reads the product's own measurement (`ehis_flux`, `sgps_flux`, `mpsh_flux`)
  without sampling (`query{Ehis,Sgps,Mpsh}ReadingsFull`), dispatched on the product: at most
  1 440 one-minute readings a day (288 for EHIS).
- **ROSAC CSV** uses the simulated result, which is already complete.

### Exporters (`exporters/`)

Every exporter writes in the language the download was asked in. `requestResourceDownload` builds
an `ExportCopy` (`exporters/copy.ts`) from the request's locale and catalogue and passes it through
`createResourceDownload` to `Exporter.export(result, copy)`. It carries the catalogue (for the
instrument, product and channel names), `scientificData.origins` (provider and notice),
`scientificData.files` (the labels around the data) and the axis number format. Anything that
calls the service without one gets Spanish.

- **`csv.ts`** follows RFC 4180: CRLF line endings, a UTF-8 BOM, and `#` metadata lines first
  (source, instrument, product, channel, unit, satellite, UTC range, provider, notice, generation
  time). Columns are `timestamp_utc,value`, or `timestamp_utc,frequency_mhz,value` for a spectrum:
  the metadata is translated, the column names are not, so a script reading the file works in
  either language.
- **`png.ts`** builds a standalone SVG from the layouts in `app/lib/charts/`, then rasterizes it at
  2× with `@resvg/resvg-js`. The on-screen `ScientificDataChart` and `DynamicSpectrumChart` use the
  same layouts, so the image matches the screen. Its header and footer carry the source,
  instrument, channel, date, UTC range and provider.
  - The page's SVG is styled through CSS variables that a standalone file does not have, so
    `png.ts` carries those colours resolved.
  - The font is the bundled `app/services/downloads/fonts/Geist-Regular.ttf`, because the
    container image has no system fonts. `next.config.ts` traces it into the standalone output.

## Dates and times in the query

The `/datos` query form (`ScientificDataExplorer.tsx`) works in UTC.

- **Default and limit of the date.** A GOES query opens on the latest day that already has data
  for its instrument, and later days cannot be picked. NOAA publishes EXIS, MAG, EHIS, SGPS and
  MPS-HI about a day late, so their latest day is yesterday; SUVI images reach today, but NOAA publishes each hour about 73
  minutes after it ends, so the last one to two hours of today are still empty.
  The lag is `PUBLICATION_LAG_DAYS` in `app/lib/scientific-data-availability.ts`. SEISS is the
  exception: NOAA copies it to the S3 archive in batches that can lag by weeks, so the latest day
  the form offers can still be empty.
- **Ranges across midnight.** An end time before the start time ends on the next day, so 23:00–01:00
  is two hours. Equal times are rejected, and a range never reaches 24 hours. The window is built
  in one place, `getQueryWindow()` in `app/lib/scientific-data-time.ts`, which the data sources use.
- **Costa Rica time.** The form says that Costa Rica is UTC−6, and the results show the interval
  in Costa Rica time beside the UTC one.
- **Errors and results.** A problem with the times is shown next to the time fields and announced;
  after a query the page scrolls to the results (not animated for `prefers-reduced-motion`) and
  focuses their heading.

## Storage

- The bucket is `MINIO_DOWNLOADS_BUCKET` (default `lasce-downloads`). It is a separate bucket on
  purpose: `MinioAssetStorage.ensureBucket()` (in `app/services/storage`, used by the CMS uploads)
  grants anonymous read on its whole bucket, which would make the 30-minute expiry meaningless.
- `downloadStorage.ts` never sets a bucket policy. On first use in each process it creates the
  bucket and a lifecycle rule that deletes objects after **1 day**.
- Object keys are `<source>/<instrument>/<yyyy-mm-dd>/<uuid>.<ext>`, so a link cannot be guessed,
  and it stops working after 30 minutes.
- The link sets `response-content-disposition`, so the browser saves the file under a readable
  name, for example `GOES_EXIS_SFXR_0.1-0.8nm_2026-09-30_0000-2359.csv`.

**Known gap.** The link is signed against `MINIO_ENDPOINT`, so that host must be reachable from
the browser. It is in local development (`localhost:9000`), but not inside Docker Compose
(`minio:9000`). This is gap 7 in [manage-assets.md](manage-assets.md#known-gaps); a
`MINIO_PUBLIC_ENDPOINT` would close it for both features.

## The audit table

`public.resource_downloads` ([database-definition.md](database-definition.md)) stores, per
download:

- `user_id`, set to null if the account is deleted, so the row survives;
- `source`, `instrument`, `product`, `format`;
- the query `params` (`parameter`, `date`, `startTime`, `endTime`);
- `object_key`, `byte_size`, `row_count` (null for images) and the link's `expires_at`.

The object expires after a day. The row stays.

### The history page

`/administracion/descargas` (grant `view_download_history`, held by administrators by default;
**not** `download_resources`, which every role holds) lists these rows, newest first. It is
read-only: no re-download, no delete, no CSV export.

- `getDownloadHistoryPage` (`app/lib/download-history.ts`) checks the grant itself, counts the
  matching rows, and reads **10** (`DOWNLOAD_HISTORY_PAGE_SIZE`) with `skip`/`take`, ordered by
  `createdAt desc, id desc` so pages never overlap. `object_key` and `expires_at` are never
  selected, so no key or link reaches the client.
- The page is `?page=N`, brought to the nearest real page by `paginate`; a non-number means page 1.
- Filters are query parameters of a plain GET form, so applying them restarts at page 1 and the
  URL can be shared: `from`, `to` (inclusive UTC days), `source`, `instrument`, `format`, `user`.
  A value outside the catalogue (an unknown source, a malformed date or id) is ignored, never an
  error. `source`/`instrument` are checked against `scientific-data.ts`, `format` against
  `DOWNLOAD_FORMATS`.
- Times are shown in UTC, like `/datos`. A row whose account was deleted reads "Cuenta eliminada".
- The two indexes on the table, `(user_id, created_at)` and `(source, instrument, created_at)`,
  serve the user and the source/instrument filters.

## Adding an instrument or a format

**An instrument** (say SUVI data):

1. Add a reader that returns a `ScientificDataResult` at full resolution. MAG and SEISS did this
   with a pipeline into InfluxDB ([`mag-pipeline.md`](mag-pipeline.md),
   [`seiss-pipeline.md`](seiss-pipeline.md)).
2. Add its formats to `DOWNLOAD_POLICIES` (`app/lib/downloads/policy.ts`).
3. Add the loader to `DOWNLOAD_LOADERS` (`app/services/downloads/loaders.ts`).
   `loaders.test.ts` fails while a policy entry has no loader.
4. Add a row to `policy.test.ts`, and update the table at the top of this file and the banner in
   `ScientificDataExplorer.tsx`.

**A format** (say `json`):

1. Add it to `DOWNLOAD_FORMATS` and `DOWNLOAD_FORMAT_DEFINITIONS` (`app/lib/downloads/formats.ts`).
   Its `kind` decides whether anonymous visitors are offered it as a sign-in prompt (`graphic`) or
   never see it (`data`).
2. Write `exporters/json.ts`, implementing `Exporter`, and register it in `exporters/index.ts`.
   `EXPORTERS` is a full `Record`, so the typecheck fails until you do.
3. Allow it per instrument in `DOWNLOAD_POLICIES` and give it loaders.

Neither change needs a migration: `format`, `source` and `instrument` are plain strings in the
table, like `RolePermission.permission`.

## Tests

| What                 | Where                                                                    |
| -------------------- | ------------------------------------------------------------------------ |
| Policy table         | `apps/web/app/lib/downloads/policy.test.ts`                              |
| Access validation    | `apps/web/tests/unit/services/downloads/downloadAccess.test.ts`          |
| Chart layouts        | `apps/web/app/lib/charts/charts.test.ts`                                 |
| Exporters, storage   | `apps/web/tests/unit/services/downloads/`                                |
| Server Action        | `apps/web/app/(public)/datos/actions.test.ts`                            |
| Buttons and explorer | `ResourceDownloadActions.test.tsx`, `ScientificDataExplorer.test.tsx`    |
| End to end (gating)  | `apps/web/tests/e2e/scientific-data.spec.ts`, `describe('downloads')`    |
| History query        | `apps/web/app/lib/download-history.test.ts`                              |
| History page         | `DownloadHistoryPage.test.tsx`; e2e `tests/e2e/download-history.spec.ts` |

CI's e2e job has no MinIO, so the Playwright suite checks who gets which button and the sign-in
redirect, not the file itself. The unit tests cover generation; check a real download locally
against `pnpm services:up`.
