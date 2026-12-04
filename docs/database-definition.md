# Database definition

Every table currently defined in `packages/db/prisma/schema.prisma` — the single source of truth
for PostgreSQL (see [`architecture.md`](architecture.md#who-owns-what)). Prisma is the only
migration source; the worker mirrors these tables in SQLAlchemy
(`apps/worker/app/db/models.py`) to read and write them, but never migrates them.

## Schemas

| Postgres schema | Used for                                                  | Populated today |
| --------------- | --------------------------------------------------------- | --------------- |
| `public`        | Default, for anything not domain-specific; home page CMS  | Yes             |
| `research`      | Public research/publications shown on `/publicaciones`    | Yes             |
| `news`          | Public news/media coverage shown on `/noticias`           | Yes             |
| `auth`          | Portal accounts created through `/acceso`                 | Yes             |
| `gallery`       | Public photo/video gallery shown on `/galeria`            | No — see below  |
| `solar`         | SUVI frames and EXIS daily files catalogued by the worker | Yes             |

Multi-schema support is enabled via Prisma's `schemas` datasource setting (GA as of the Prisma
version this repo pins — no `previewFeatures` flag needed). Every model in `research` is tagged
`@@schema("research")`, every model in `news` is tagged `@@schema("news")`, every model in `auth`
is tagged `@@schema("auth")`, and every model in `solar` is tagged `@@schema("solar")`; a future
domain unrelated to these should get its own schema the same way rather than being added to one
of them.

## `research` schema

### `publishers`

A journal, conference, or institutional outlet a research record was published through — the
"venue" shown on the public research page.

| Column       | Prisma type | Postgres type    | Constraints                            |
| ------------ | ----------- | ---------------- | -------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `name`       | `String`    | `text`           | `UNIQUE`, not null                     |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

Relationships: has many `research_records`.

### `research_records`

A public research record shown on `/publicaciones`: a paper, article, or institutional note,
linked to its original source rather than a hosted copy. The Prisma model is `Research`
(`prisma.research.*`); the table itself is named `research_records`, not `research`, to avoid the
`research.research` stutter under the `research` Postgres schema.

| Column             | Prisma type | Postgres type    | Constraints                                          |
| ------------------ | ----------- | ---------------- | ---------------------------------------------------- |
| `id`               | `String`    | `uuid`           | PK, `gen_random_uuid()`                              |
| `title`            | `String`    | `text`           | not null                                             |
| `publication_date` | `DateTime`  | `date`           | not null; indexed for the public page's sort         |
| `publisher_id`     | `String`    | `uuid`           | FK → `publishers.id`, `ON DELETE RESTRICT`, not null |
| `abstract`         | `String`    | `text`           | not null                                             |
| `external_url`     | `String`    | `text`           | `UNIQUE`, nullable — not every record has one        |
| `doi`              | `String?`   | `text`           | `UNIQUE`, nullable — not every record has one        |
| `created_at`       | `DateTime`  | `timestamptz(3)` | not null, default `now()`                            |
| `updated_at`       | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed               |

Relationships: belongs to one `publishers` row; has many `research_cross_authors` (its authors,
through the join table below); has many `research_record_translations` (its text in other
languages).

`title` and `abstract` hold the source-language (Spanish) text. A record created before
translations existed may hold text in another language here, often English; see
`research_record_translations` below.

### `research_authors`

A person credited as an author on one or more research records.

| Column       | Prisma type | Postgres type    | Constraints                            |
| ------------ | ----------- | ---------------- | -------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `name`       | `String`    | `text`           | `UNIQUE`, not null — see note below    |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

> `name` is unique so the same person is reused across records instead of duplicated. Two
> distinct people who happen to share a citation form (e.g. two "J. García"s) would collide under
> this — acceptable at today's scale, worth revisiting (an external id, ORCID, ...) if it becomes
> a real problem.

Relationships: has many `research_cross_authors` (the records they're credited on).

### `research_cross_authors`

The many-to-many join between `research_records` and `research_authors`. Keeps `position` so a
record's citation author order (first author, second author, ...) can be reproduced on the public
page instead of coming back in whatever order the join returns rows.

| Column               | Prisma type | Postgres type | Constraints                                               |
| -------------------- | ----------- | ------------- | --------------------------------------------------------- |
| `id`                 | `String`    | `uuid`        | PK, `gen_random_uuid()`                                   |
| `research_id`        | `String`    | `uuid`        | FK → `research_records.id`, `ON DELETE CASCADE`, not null |
| `research_author_id` | `String`    | `uuid`        | FK → `research_authors.id`, `ON DELETE CASCADE`, not null |
| `position`           | `Int`       | `integer`     | not null — 0-based order within the record's author list  |

Constraints: `UNIQUE (research_id, research_author_id)` (an author can't be credited twice on the
same record); indexed on `(research_id, position)` for ordered author lookups.

### `research_record_translations`

The `title` and `abstract` of a `research_records` row in a language other than Spanish, one row
per record and locale. The Prisma model is `ResearchTranslation`. Spanish stays on the base row,
so a record with no row here still renders, in its base text. Only these two columns are
translated: publishers and authors are proper nouns.

| Column        | Prisma type | Postgres type    | Constraints                                                |
| ------------- | ----------- | ---------------- | ---------------------------------------------------------- |
| `id`          | `String`    | `uuid`           | PK, `gen_random_uuid()`                                    |
| `research_id` | `String`    | `uuid`           | FK → `research_records.id`, `ON DELETE CASCADE`, not null  |
| `locale`      | `String`    | `varchar(5)`     | not null — a code from `locales` in `apps/web`, never `es` |
| `title`       | `String`    | `text`           | not null                                                   |
| `abstract`    | `String`    | `text`           | not null                                                   |
| `created_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                  |
| `updated_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                     |

Constraints: `UNIQUE (research_id, locale)`.

> `locale` is a plain string rather than an enum, validated by the application, so adding a
> language needs no migration. The database does not require every record to have a row for every
> language: records created before this table existed have none. The application requires both
> languages on every create and on every update that changes a title or abstract; an update of
> shared fields only (authors, venue, date, group, DOI, link) leaves this table untouched. A record
> without a translation row is treated as legacy, whose base text's language is unknown.

Relationships: belongs to one `research_records` row.

## `news` schema

### `news_sources`

An outlet where a news item was published (a newspaper, university newsroom, company blog, ...) —
the source shown on the public news page.

| Column       | Prisma type | Postgres type    | Constraints                            |
| ------------ | ----------- | ---------------- | -------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `name`       | `String`    | `text`           | `UNIQUE`, not null                     |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

Relationships: has many `news_records`.

### `news_records`

A public news item shown on `/noticias`: a media article, institutional note, or external
coverage item, linked to its original source rather than a hosted copy. The Prisma model is
`News` (`prisma.news.*`); the table itself is named `news_records`, not `news`, to avoid the
`news.news` stutter under the `news` Postgres schema — the same convention `research_records`
follows under `research`.

| Column         | Prisma type | Postgres type    | Constraints                                            |
| -------------- | ----------- | ---------------- | ------------------------------------------------------ |
| `id`           | `String`    | `uuid`           | PK, `gen_random_uuid()`                                |
| `title`        | `String`    | `text`           | not null                                               |
| `published_at` | `DateTime?` | `date`           | nullable — not every item has a known date; indexed    |
| `source_id`    | `String`    | `uuid`           | FK → `news_sources.id`, `ON DELETE RESTRICT`, not null |
| `abstract`     | `String`    | `text`           | not null                                               |
| `external_url` | `String`    | `text`           | `UNIQUE`, not null — link to the original source       |
| `created_at`   | `DateTime`  | `timestamptz(3)` | not null, default `now()`                              |
| `updated_at`   | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                 |

> News items have no image. The cards on `/noticias` are text only (LASCE-PUB-002-272), and the
> `20261010120000_drop_news_images` migration dropped the former `image_url` and `image_alt`
> columns.

> `published_at` is nullable rather than defaulted to a sentinel date: some coverage (e.g.
> corporate blog posts) doesn't carry a publish date at all. The card renders these as
> "Sin fecha" ("Undated" in English) and `getNewsPage()` sorts them after every dated record
> (`nulls: 'last'`) instead of showing a fabricated date.

Relationships: belongs to one `news_sources` row; has many `news_cross_authors` (its authors,
through the join table below); has many `news_record_translations` (its text in other languages).

### `news_record_translations`

The `title` and `abstract` of a `news_records` row in a language other than Spanish, one row per
item and locale. The Prisma model is `NewsTranslation`. Spanish stays on the base row, so an item
with no row here still renders, in its base text. Only these two columns are translated: sources
and authors are proper nouns, and the date and link are the same in every language.

| Column       | Prisma type | Postgres type    | Constraints                                                |
| ------------ | ----------- | ---------------- | ---------------------------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                                    |
| `news_id`    | `String`    | `uuid`           | FK → `news_records.id`, `ON DELETE CASCADE`, not null      |
| `locale`     | `String`    | `varchar(5)`     | not null — a code from `locales` in `apps/web`, never `es` |
| `title`      | `String`    | `text`           | not null                                                   |
| `abstract`   | `String`    | `text`           | not null                                                   |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                  |
| `updated_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                     |

Constraints: `UNIQUE (news_id, locale)`.

> Same rules as `research_record_translations`: `locale` is validated by the application, both
> languages are required on create and on any update that changes a title or abstract, an update
> of shared fields only (source, authors, date, link) leaves this table untouched, and an item
> without a translation row is treated as legacy. The `20261017120000_add_news_translations`
> migration only creates the table; existing items were not backfilled.

Relationships: belongs to one `news_records` row.

### `news_authors`

A person credited as an author on one or more news items.

| Column       | Prisma type | Postgres type    | Constraints                            |
| ------------ | ----------- | ---------------- | -------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `name`       | `String`    | `text`           | `UNIQUE`, not null — see note below    |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

> Same tradeoff as `research_authors.name`: unique by name so the same person is reused across
> records rather than duplicated, with the same caveat about accidental collisions between two
> distinct people sharing a citation form.

Relationships: has many `news_cross_authors` (the items they're credited on).

### `news_cross_authors`

The many-to-many join between `news_records` and `news_authors`. Keeps `position` so an item's
citation author order (first author, second author, ...) can be reproduced on the public page
instead of coming back in whatever order the join returns rows.

| Column           | Prisma type | Postgres type | Constraints                                            |
| ---------------- | ----------- | ------------- | ------------------------------------------------------ |
| `id`             | `String`    | `uuid`        | PK, `gen_random_uuid()`                                |
| `news_id`        | `String`    | `uuid`        | FK → `news_records.id`, `ON DELETE CASCADE`, not null  |
| `news_author_id` | `String`    | `uuid`        | FK → `news_authors.id`, `ON DELETE CASCADE`, not null  |
| `position`       | `Int`       | `integer`     | not null — 0-based order within the item's author list |

Constraints: `UNIQUE (news_id, news_author_id)` (an author can't be credited twice on the same
item); indexed on `(news_id, position)` for ordered author lookups.

## `auth` schema

### `user_role` (enum)

Access level of a portal account. Stored as a Postgres enum type so the default can live in the
database and the worker could insert a row without knowing the application's constants.

| Value       | Meaning                                                                        |
| ----------- | ------------------------------------------------------------------------------ |
| `visitor`   | Default for every self-registered account (`/acceso`)                          |
| `assistant` | Granted by an administrator; default permissions are edit and download         |
| `admin`     | Granted by an administrator; default permissions include the full resource set |

The Prisma enum is `UserRole` with members `VISITOR`, `ASSISTANT`, `ADMIN` mapped to the
lower-case database values above.

### `users`

A portal account created through the public registration form (LASCE-SEC-008-071). Browser
sessions live in `sessions` below, never in columns here.

| Column          | Prisma type | Postgres type    | Constraints                                                |
| --------------- | ----------- | ---------------- | ---------------------------------------------------------- |
| `id`            | `String`    | `uuid`           | PK, `gen_random_uuid()`                                    |
| `full_name`     | `String`    | `text`           | not null                                                   |
| `email`         | `String`    | `text`           | `UNIQUE`, not null; stored trimmed and lower-cased         |
| `institution`   | `String`    | `text`           | not null                                                   |
| `country_code`  | `String`    | `char(2)`        | not null; ISO 3166-1 alpha-2, e.g. `CR`                    |
| `password_hash` | `String`    | `text`           | not null; `scrypt$<N>$<r>$<p>$<salt>$<hash>`, never logged |
| `role`          | `UserRole`  | `auth.user_role` | not null, default `visitor`                                |
| `created_at`    | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                  |
| `updated_at`    | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                     |

> The unique index on `email` is on the raw column. Case-insensitivity comes from the application
> lower-casing the address before every write and lookup (see `docs/registration.md`), which is
> cheaper than a `citext` extension and keeps the worker's mirror plain. Anything that reads users
> by email must lower-case its input first.

> `role` is never taken from the registration request. The database default is the only way a
> self-registered account gets its role; changing it is LASCE-ADM #80.

Relationships: has many `sessions` and `password_reset_tokens` (both deleted with the account).

### `sessions`

A browser session for a portal account (LASCE-SEC-008-072). The `lasce_session` cookie carries a
random 32-byte token; only its SHA-256 is stored, so reading this table yields nothing a browser
could present. Deleting the row revokes the session immediately; expiry is absolute, 30 days from
login, with no sliding renewal. The worker never writes here. See `docs/sessions.md`.

| Column       | Prisma type | Postgres type    | Constraints                                               |
| ------------ | ----------- | ---------------- | --------------------------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                                   |
| `user_id`    | `String`    | `uuid`           | FK → `users.id`, `ON DELETE CASCADE`, not null; indexed   |
| `token_hash` | `String`    | `text`           | `UNIQUE`, not null; base64url SHA-256 of the cookie token |
| `expires_at` | `DateTime`  | `timestamptz(3)` | not null                                                  |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                 |

Relationships: belongs to one `users` row.

### `password_reset_tokens`

A single-use link to choose a new password (LASCE-CON-0012-448). The email carries a random 32-byte
token; only its SHA-256 is stored. A token works for 30 minutes and only while `used_at` is null;
asking for a new link, or completing a reset, deletes the account's other rows. Written only by the web app; the worker
mirrors it by convention. See `docs/password-reset.md`.

| Column       | Prisma type | Postgres type    | Constraints                                                |
| ------------ | ----------- | ---------------- | ---------------------------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                                    |
| `user_id`    | `String`    | `uuid`           | FK → `users.id`, `ON DELETE CASCADE`, not null; indexed    |
| `token_hash` | `String`    | `text`           | `UNIQUE`, not null; base64url SHA-256 of the emailed token |
| `expires_at` | `DateTime`  | `timestamptz(3)` | not null                                                   |
| `used_at`    | `DateTime?` | `timestamptz(3)` | nullable; set when the token changed the password          |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                  |

Relationships: belongs to one `users` row.

## `gallery` schema

Gallery albums and sub-albums are written through the POST endpoints documented in
[`gallery.md`](gallery.md), and `/galeria` reads the database-backed album hierarchy. Initial
gallery content is declared in `apps/web/app/lib/gallery.ts` and populated by `pnpm db:seed`.

### `gallery_albums`

A top-level gallery album (e.g. "ROSAC") or, when `parent_album_id` is set, a sub-album nested one
level under one (e.g. "Cimentación" under "ROSAC"). The Prisma model is `GalleryAlbum`; both
levels share this one table via a self-relation rather than two separate tables, since the mock's
`GalleryAlbum`/`GallerySubAlbum` TypeScript interfaces carry the same fields. The hierarchy is
exactly 2 levels by application convention — nothing here stops a sub-album from having its own
`parent_album_id` set to another sub-album.

| Column             | Prisma type | Postgres type    | Constraints                                                                                |
| ------------------ | ----------- | ---------------- | ------------------------------------------------------------------------------------------ |
| `id`               | `String`    | `uuid`           | PK, `gen_random_uuid()`                                                                    |
| `slug`             | `String`    | `text`           | `UNIQUE`, not null                                                                         |
| `title`            | `String`    | `text`           | not null                                                                                   |
| `description`      | `String`    | `text`           | not null                                                                                   |
| `years_label`      | `String?`   | `text`           | nullable — display string, e.g. "2025–2026"                                                |
| `parent_album_id`  | `String?`   | `uuid`           | FK → `gallery_albums.id`, `ON DELETE CASCADE`, nullable — set only for sub-albums; indexed |
| `cover_object_key` | `String?`   | `text`           | nullable — MinIO object key of the cover image, rendered decoratively (`alt=""`)           |
| `created_at`       | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                                                  |
| `updated_at`       | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                                                     |

Relationships: optionally belongs to one parent `gallery_albums` row; has many `gallery_albums`
(its sub-albums, deleted with it), `gallery_media`, and `gallery_album_translations` (deleted with
it).

The base `title`, `description` and `years_label` hold the source-language text. For older albums,
the language of that text may be unknown.

### `gallery_album_translations`

The translated text of a `gallery_albums` row. The Prisma model is `GalleryAlbumTranslation`; it
stores the title, description and optional years label for a non-source locale. The slug, cover
image, album hierarchy and media are shared.

| Column        | Prisma type | Postgres type    | Constraints                                               |
| ------------- | ----------- | ---------------- | --------------------------------------------------------- |
| `id`          | `String`    | `uuid`           | PK, `gen_random_uuid()`                                   |
| `album_id`    | `String`    | `uuid`           | FK → `gallery_albums.id`, `ON DELETE CASCADE`, not null   |
| `locale`      | `String`    | `varchar(5)`     | not null — validated against `locales` by the application |
| `title`       | `String`    | `text`           | not null                                                  |
| `description` | `String`    | `text`           | not null                                                  |
| `years_label` | `String?`   | `text`           | nullable                                                  |
| `created_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                 |
| `updated_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                    |

Constraint: `UNIQUE (album_id, locale)`. The database does not enforce that every album has a
translation row or that `years_label` is populated consistently across locales. The application
has not yet wired this table into localized gallery reads and writes.

### `gallery_media`

One photo or video shown in an album's masonry grid and lightbox.

| Column          | Prisma type | Postgres type    | Constraints                                                                                                           |
| --------------- | ----------- | ---------------- | --------------------------------------------------------------------------------------------------------------------- |
| `id`            | `String`    | `uuid`           | PK, `gen_random_uuid()`                                                                                               |
| `album_id`      | `String`    | `uuid`           | FK → `gallery_albums.id`, `ON DELETE CASCADE`, not null; indexed                                                      |
| `title`         | `String`    | `text`           | not null                                                                                                              |
| `description`   | `String`    | `text`           | not null                                                                                                              |
| `alt_text`      | `String`    | `text`           | not null — required accessibility text for the image/video still, from creation                                       |
| `object_key`    | `String`    | `text`           | `UNIQUE`, not null — key returned by `IAssetStorage.createUpload()`, since that service tracks no metadata of its own |
| `format`        | `String`    | `text`           | not null — display label, e.g. "JPG", "MP4", "FITS"; free text, not an enum                                           |
| `is_video`      | `Boolean`   | `boolean`        | not null, default `false`                                                                                             |
| `col_span`      | `Int`       | `integer`        | not null, default `1` — masonry tile footprint, 1 or 2; not DB-constrained to that range                              |
| `row_span`      | `Int`       | `integer`        | not null, default `1` — same as `col_span`                                                                            |
| `captured_at`   | `DateTime`  | `date`           | not null                                                                                                              |
| `uploader_name` | `String`    | `text`           | not null — display name only, not a `users` FK                                                                        |
| `position`      | `Int`       | `integer`        | not null — display/lightbox order within the album                                                                    |
| `created_at`    | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                                                                             |
| `updated_at`    | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                                                                                |

Constraints: `UNIQUE (album_id, position)` (no two media rows in the same album share a display
order).

Relationships: belongs to one `gallery_albums` row.

### `role_permissions`

Permission granted to a `UserRole` (LASCE-SEC-008-073). The permission strings are the TypeScript
catalogue in `apps/web/app/lib/auth/permissions.ts`; this table only stores the mapping so
administrators can change it without a deploy of unrelated features. See
[role-permissions.md](role-permissions.md).

| Column       | Prisma type | Postgres type    | Constraints               |
| ------------ | ----------- | ---------------- | ------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`   |
| `role`       | `UserRole`  | `auth.user_role` | not null                  |
| `permission` | `String`    | `text`           | not null                  |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()` |

Constraints: `UNIQUE (role, permission)`. The migrations seed the default matrix: visitors
download resources; assistants edit components and download; administrators create, edit and
delete components, download resources, download GOES resources (`download_goes_resources`, added
by `20260929120000_add_download_goes_resources_permission`), manage users and manage permissions.

The worker never writes here.

## `solar` schema

### `suvi_frames`

One SUVI L1b frame, catalogued from its FITS header by the Python worker
(`apps/worker/app/services/process_headers.py`) after `suvi-pipeline` downloads and decodes it —
see [`suvi-downloader.md`](suvi-downloader.md#persisting-a-frame). The web app never writes here.
Photometric and CCD-health numbers (`IMG_MEAN`, `CCD_TMP1`, ...) are deliberately not columns:
they are written to InfluxDB instead, tagged by `satellite` and `channel`, under the `suvi_frames`
measurement.

| Column          | Prisma type | Postgres type      | Constraints                                                                                                                                                             |
| --------------- | ----------- | ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`            | `String`    | `uuid`             | PK, `gen_random_uuid()`                                                                                                                                                 |
| `observed_at`   | `DateTime`  | `timestamptz(3)`   | not null; FITS `DATE-OBS`, stamped UTC; indexed                                                                                                                         |
| `wavelength`    | `Float`     | `double precision` | not null; FITS `WAVELNTH`, angstroms                                                                                                                                    |
| `satellite`     | `String`    | `text`             | not null; FITS `TELESCOP`, e.g. `"G19"`                                                                                                                                 |
| `channel`       | `String`    | `text`             | not null; archive channel token, e.g. `"Fe093"` — from the file name, not the header                                                                                    |
| `file_name`     | `String`    | `text`             | `UNIQUE`, not null                                                                                                                                                      |
| `source_url`    | `String`    | `text`             | not null; `<bundle URL>#<member name>`, the hourly S3 bundle plus the frame inside it                                                                                   |
| `exposure_time` | `Float?`    | `double precision` | nullable; FITS `EXPTIME`, seconds                                                                                                                                       |
| `sun_center_x`  | `Float?`    | `double precision` | nullable; FITS `CRPIX1`                                                                                                                                                 |
| `sun_center_y`  | `Float?`    | `double precision` | nullable; FITS `CRPIX2`                                                                                                                                                 |
| `sun_radius_px` | `Float?`    | `double precision` | nullable; FITS `RSUN` — needed to recompute the background mask                                                                                                         |
| `quality_flag`  | `Int`       | `integer`          | not null, default `0`; bit 0 = `CONT_FLG`, bit 1 = `ECLIPSE`                                                                                                            |
| `raw_header`    | `Json`      | `jsonb`            | not null; the whole sanitised FITS header                                                                                                                               |
| `preview_file`  | `String?`   | `text`             | nullable; MinIO object key of this frame's rendered WebP image, written by `suvi_preview.publish_preview` — see [`suvi-downloader.md`](suvi-downloader.md#pixel-blocks) |
| `created_at`    | `DateTime`  | `timestamptz(3)`   | not null, default `now()`                                                                                                                                               |
| `updated_at`    | `DateTime`  | `timestamptz(3)`   | not null, default `now()`, app-managed                                                                                                                                  |

Constraints: `UNIQUE (satellite, channel, observed_at)` — this is what makes re-running the
pipeline idempotent, since it legitimately re-lists a window and can see the same frame twice;
the write is an upsert on this key, and `updated_at` (never `created_at`) advances on a repeat.
Indexed on `observed_at` for the time-ordered queries the public gallery will eventually run.

## `areas` schema

### `researchArea`

An editable research area shown on the public "investigacion" page. Each area has a stable UUID
identifier, a title, a description, and an optional image source.

| Column        | Prisma type | Postgres type    | Constraints                            |
| ------------- | ----------- | ---------------- | -------------------------------------- |
| `id`          | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `title`       | `String`    | `text`           | not null                               |
| `description` | `String`    | `text`           | not null                               |
| `src`         | `String?`   | `text`           | not null                               |
| `created_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

The Spanish `title` and `description` live here; every other language in
`research_area_translations`. Relationships: has many `research_area_translations`.

### `research_area_translations`

The `title` and `description` of a `research_areas` row in a language other than Spanish, one row
per area and locale. The Prisma model is `ResearchAreaTranslation`. The photograph (`src`) is
shared by every language, so it is not here.

| Column             | Prisma type | Postgres type    | Constraints                                                |
| ------------------ | ----------- | ---------------- | ---------------------------------------------------------- |
| `id`               | `String`    | `uuid`           | PK, `gen_random_uuid()`                                    |
| `research_area_id` | `String`    | `uuid`           | FK → `research_areas.id`, `ON DELETE CASCADE`, not null    |
| `locale`           | `String`    | `varchar(5)`     | not null — a code from `locales` in `apps/web`, never `es` |
| `title`            | `String`    | `text`           | not null                                                   |
| `description`      | `String`    | `text`           | not null                                                   |
| `created_at`       | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                  |
| `updated_at`       | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                     |

Constraints: `UNIQUE (research_area_id, locale)`.

> An area created before this table existed has no row here: it is shown in its base text in every
> language, marked as being in an unknown language, until an editor adds its English. The
> migration `20261015130000_add_research_area_translations` only creates the table;
> `packages/db/prisma/seed.ts` writes the seeded areas in both languages.

### `exis_files`

One daily EXIS L1b file (one product, one UTC day) ingested by the worker's `exis-pipeline` job
(`apps/worker/app/services/exis_readings.py`) — see [`exis-pipeline.md`](exis-pipeline.md). The
readings themselves are **not** here: they are written to InfluxDB under the `exis_irradiance`
measurement, tagged by `satellite`, `product` and `channel`, with a `valid` field readers must
filter on. This row records that the day was
ingested, from which archive version, and how many points each channel produced. The web app
never writes here.

| Column               | Prisma type | Postgres type    | Constraints                                                                    |
| -------------------- | ----------- | ---------------- | ------------------------------------------------------------------------------ |
| `id`                 | `String`    | `uuid`           | PK, `gen_random_uuid()`                                                        |
| `satellite`          | `String`    | `text`           | not null; NetCDF `platform_ID`, e.g. `"G19"`                                   |
| `product`            | `String`    | `text`           | not null; `"SFEU"` or `"SFXR"`                                                 |
| `day`                | `DateTime`  | `date`           | not null; the UTC day the file covers, from its name                           |
| `file_name`          | `String`    | `text`           | `UNIQUE`, not null                                                             |
| `version`            | `String`    | `text`           | not null; the `_vX-Y-Z` part of the name, e.g. `"0-0-0"`                       |
| `source_url`         | `String`    | `text`           | not null                                                                       |
| `source_modified_at` | `DateTime?` | `timestamptz(3)` | nullable; the archive's `Last-Modified` when ingested — a newer one re-ingests |
| `first_observed_at`  | `DateTime?` | `timestamptz(3)` | nullable; earliest reading kept, across channels                               |
| `last_observed_at`   | `DateTime?` | `timestamptz(3)` | nullable; latest reading kept, across channels                                 |
| `point_count`        | `Json`      | `jsonb`          | not null; points written per channel code, e.g. `{"0.1-0.8nm": 81208}`         |
| `attributes`         | `Json`      | `jsonb`          | not null; the NetCDF global attributes (provenance, algorithm versions)        |
| `created_at`         | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                                      |
| `updated_at`         | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                                         |

Constraints: `UNIQUE (satellite, product, day)` — the upsert key, so a higher `_vX-Y-Z` of the
same day replaces the older row instead of adding a second one.

### `mag_files`

One daily MAG L2 1-minute geomagnetic field file (`magn-l2-avg1m`, one UTC day) ingested by the
worker's `mag-pipeline` job (`apps/worker/app/services/mag_readings.py`) — see
[`mag-pipeline.md`](mag-pipeline.md). Same columns, constraints and upsert key as `exis_files`;
the readings are in the InfluxDB measurement `mag_field` (tags `satellite`, `product`, `channel`;
fields `value`, `valid`), not here. Differences:

- `satellite` comes from the NetCDF `platform` attribute, upper-cased (`"g19"` → `"G19"`); the L2
  files have no `platform_ID`.
- `product` is always `"GEOF"`.
- `source_url` is the S3 object URL and `source_modified_at` the S3 `LastModified` from the
  listing. A different value re-ingests, which catches the archive's re-upload of each day a week
  later.
- `version` looks like `"2-0-4"`, and `point_count` like
  `{"EPN-x": 1440, "EPN-y": 1440, "EPN-z": 1440, "total": 1440}`.

### `seiss_files`

One daily SEISS file (one product, one UTC day) ingested by the worker's `seiss-pipeline` job
(`apps/worker/app/services/seiss/readings.py`) — see [`seiss-pipeline.md`](seiss-pipeline.md).
Same columns, constraints and upsert key as `exis_files`; the readings are in the product's
InfluxDB measurement (`ehis_flux`, `sgps_flux`, `mpsh_flux`; tags `satellite`, `product`, `channel`; fields
`value`, `valid`), not here. It was `ehis_files` until SGPS joined it. Differences:

- `satellite` is `"G19"`, from the NetCDF `platform_ID` attribute (EHIS) or the upper-cased
  `platform` attribute (SGPS, MPSH).
- `product` is `"EHIS"`, `"SGPS"` or `"MPSH"`.
- `source_url` is the S3 object URL and `source_modified_at` the S3 `LastModified` from the
  listing; a different value re-ingests.
- `version` looks like `"0-0-2"` (EHIS) or `"3-0-3"` (SGPS), and `point_count` has one entry per
  channel: 25 for EHIS, like `{"H:E1": 288, …, "ClNi:E5": 0}`, and 28 for SGPS, like
  `{"minus:P1": 1438, …, "plus:P11": 1438}`.

## `public` schema (downloads)

### `resource_downloads`

One file a signed-in user downloaded from `/datos`: a chart image or a data export (see
[downloads.md](downloads.md)). Written by `apps/web/app/services/downloads/downloadService.ts`
only after the file reached the private `MINIO_DOWNLOADS_BUCKET`, so every row names an object that
existed. That object is deleted after a day by the bucket's lifecycle rule; this row is the
permanent record. The worker never writes here.

| Column       | Prisma type | Postgres type    | Constraints                                                           |
| ------------ | ----------- | ---------------- | --------------------------------------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                                               |
| `user_id`    | `String?`   | `uuid`           | FK → `auth.users.id`, `ON DELETE SET NULL`, so the record outlives it |
| `source`     | `String`    | `text`           | not null; e.g. `"GOES"`, `"ROSAC"`                                    |
| `instrument` | `String`    | `text`           | not null; e.g. `"EXIS"`                                               |
| `product`    | `String`    | `text`           | not null; e.g. `"SFXR"`                                               |
| `format`     | `String`    | `text`           | not null; a `DOWNLOAD_FORMATS` code, e.g. `"csv"`                     |
| `params`     | `Json`      | `jsonb`          | not null; `{ parameter, date, startTime, endTime }` of the query      |
| `object_key` | `String`    | `text`           | not null; key inside `MINIO_DOWNLOADS_BUCKET`                         |
| `byte_size`  | `Int`       | `integer`        | not null                                                              |
| `row_count`  | `Int?`      | `integer`        | nullable; data rows exported, null for images                         |
| `expires_at` | `DateTime`  | `timestamptz(3)` | not null; when the presigned link handed to the user stops working    |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                             |

Indexes: `(user_id, created_at)` for a user's history, `(source, instrument, created_at)` for
usage per instrument. Codes are plain strings, as in `role_permissions`, so a new instrument or
format needs no migration.

### `audit_events`

The audit trail: one append-only row per thing that happened in the portal, shown newest first in
the "Actividad reciente" panel of `/administracion` (LASCE-CON-012-151). Written only through
`recordAuditEvent()` in `apps/web/app/lib/audit-log.ts`; see [audit-log.md](audit-log.md). The
worker does not mirror this table in `apps/worker/app/db/models.py`.

| Column        | Prisma type | Postgres type    | Constraints                                                          |
| ------------- | ----------- | ---------------- | -------------------------------------------------------------------- |
| `id`          | `String`    | `uuid`           | PK, `gen_random_uuid()`                                              |
| `action`      | `String`    | `text`           | not null; `<entity>.<verb>`, e.g. `"publication.create"`             |
| `summary`     | `String`    | `text`           | not null; the line the panel shows, kept after the entity is gone    |
| `actor_type`  | `String`    | `text`           | not null; `CHECK` in `('user', 'system', 'worker')`                  |
| `actor_id`    | `String?`   | `uuid`           | FK → `auth.users.id`, `ON DELETE SET NULL`, so the trail outlives it |
| `entity_type` | `String?`   | `text`           | nullable; what was acted on, e.g. `"publication"`                    |
| `entity_id`   | `String?`   | `text`           | nullable; its id, as text so any key type fits                       |
| `metadata`    | `Json?`     | `jsonb`          | nullable; anything else worth keeping                                |
| `created_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                            |

Indexes: `(created_at)` for the recent list, `(actor_id, created_at)` for one account's history,
`(entity_type, entity_id, created_at)` for one record's history. `action` is a plain string, as in
`role_permissions`, so a new kind of event needs no migration. Rows are never updated.

### `smtp_settings`

The SMTP server the portal sends email through, managed on `/administracion/correo`
(`docs/password-reset.md`). One row at most. Only the web app reads it; the worker does not mirror
it. The password is stored encrypted (AES-256-GCM, key derived from `CRON_SECRET`), never in clear.

| Column                | Prisma type | Postgres type    | Constraints                                                    |
| --------------------- | ----------- | ---------------- | -------------------------------------------------------------- |
| `id`                  | `String`    | `uuid`           | PK, `gen_random_uuid()`                                        |
| `singleton`           | `Boolean`   | `boolean`        | `UNIQUE`, default `true`, `CHECK (singleton)`: one row at most |
| `host`                | `String`    | `text`           | not null                                                       |
| `port`                | `Int`       | `integer`        | not null; `CHECK` 1 to 65535                                   |
| `security`            | `String`    | `text`           | not null; `CHECK` in `('tls', 'starttls', 'none')`             |
| `username`            | `String?`   | `text`           | nullable; null means no authentication                         |
| `password_ciphertext` | `String?`   | `text`           | nullable; `v1.<iv>.<tag>.<ciphertext>`                         |
| `from_address`        | `String`    | `text`           | not null                                                       |
| `from_name`           | `String`    | `text`           | not null                                                       |
| `created_at`          | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                      |
| `updated_at`          | `DateTime`  | `timestamptz(3)` | not null, default `now()`, `@updatedAt`                        |

### `solar_physics_sections`

An editable text section of the solar physics page (`/fisica-solar`). Today there is one row, with
`key = 'lasce'`: "El trabajo de LASCE en Física Solar". The migration
(`20261014120000_add_solar_physics_sections`) creates it with the text the page showed before it
became editable. `title` and `body` are the Spanish source text; the other languages live in
`solar_physics_section_translations`. `body` is plain text and a blank line separates paragraphs.
The Prisma model is `SolarPhysicsSection`.

| Column       | Prisma type | Postgres type    | Constraints                                                        |
| ------------ | ----------- | ---------------- | ------------------------------------------------------------------ |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                                            |
| `key`        | `String`    | `text`           | `UNIQUE`, not null; the section's name, `'lasce'` today            |
| `title`      | `String`    | `text`           | not null, Spanish                                                  |
| `body`       | `String`    | `text`           | not null, Spanish; paragraphs separated by a blank line            |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                          |
| `updated_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed; the editor's version token |

Relationships: has many `solar_physics_section_translations`.

### `solar_physics_section_translations`

The `title` and `body` of a `solar_physics_sections` row in a language other than Spanish, one
row per section and locale. The Prisma model is `SolarPhysicsSectionTranslation`. The migration
seeds the `en` row from the English text the page used to read from the message catalogue.

| Column       | Prisma type | Postgres type    | Constraints                                                     |
| ------------ | ----------- | ---------------- | --------------------------------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                                         |
| `section_id` | `String`    | `uuid`           | FK → `solar_physics_sections.id`, `ON DELETE CASCADE`, not null |
| `locale`     | `String`    | `varchar(5)`     | not null — a code from `locales` in `apps/web`, never `es`      |
| `title`      | `String`    | `text`           | not null                                                        |
| `body`       | `String`    | `text`           | not null                                                        |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                       |
| `updated_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                          |

Constraints: `UNIQUE (section_id, locale)`. The application requires both languages on every
save, so the section is only ever written complete.

Relationships: belongs to one `solar_physics_sections` row.

## `public` schema (home page)

The editable content of the home page (`/`), see [`home-page.md`](home-page.md). Seeded by the
migration `20261014101056_add_home_content`; nothing is created or deleted from the CMS.

### `home_hero`

The hero banner's Spanish title and subtitle. One row. The Prisma model is `HomeHero`.

| Column       | Prisma type | Postgres type    | Constraints                            |
| ------------ | ----------- | ---------------- | -------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `title`      | `String`    | `text`           | not null                               |
| `lead`       | `String`    | `text`           | not null — the subtitle                |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

Relationships: has many `home_hero_translations`.

### `home_hero_translations`

The banner's `title` and `lead` in a language other than Spanish. The Prisma model is
`HomeHeroTranslation`.

| Column         | Prisma type | Postgres type    | Constraints                                                |
| -------------- | ----------- | ---------------- | ---------------------------------------------------------- |
| `id`           | `String`    | `uuid`           | PK, `gen_random_uuid()`                                    |
| `home_hero_id` | `String`    | `uuid`           | FK → `home_hero.id`, `ON DELETE CASCADE`, not null         |
| `locale`       | `String`    | `varchar(5)`     | not null — a code from `locales` in `apps/web`, never `es` |
| `title`        | `String`    | `text`           | not null                                                   |
| `lead`         | `String`    | `text`           | not null                                                   |
| `created_at`   | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                  |
| `updated_at`   | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                     |

Constraints: `UNIQUE (home_hero_id, locale)`.

### `geomagnetic_index_source` (enum)

Who wrote an index's current value: `manual` (an editor) or `automatic` (a future loading job).

### `geomagnetic_indices`

One geomagnetic index card on the home page. The Prisma model is `GeomagneticIndex`.

| Column        | Prisma type              | Postgres type              | Constraints                                                                                                            |
| ------------- | ------------------------ | -------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| `id`          | `String`                 | `uuid`                     | PK, `gen_random_uuid()`                                                                                                |
| `code`        | `String`                 | `varchar(8)`               | `UNIQUE`, not null — `kp`, `dst`, `ae`, `ap`; names the label                                                          |
| `value`       | `String`                 | `varchar(15)`              | not null — shared by every language, e.g. `-12 nT`                                                                     |
| `description` | `String`                 | `varchar(15)`              | not null — Spanish                                                                                                     |
| `position`    | `Int`                    | `integer`                  | `UNIQUE`, not null, default `nextval('geomagnetic_indices_position_seq')` — display order, written only by the reorder |
| `source`      | `GeomagneticIndexSource` | `geomagnetic_index_source` | not null, default `manual`                                                                                             |
| `observed_at` | `DateTime?`              | `timestamptz(3)`           | nullable — null while values are entered by hand                                                                       |
| `created_at`  | `DateTime`               | `timestamptz(3)`           | not null, default `now()`                                                                                              |
| `updated_at`  | `DateTime`               | `timestamptz(3)`           | not null, default `now()`, app-managed                                                                                 |

Relationships: has many `geomagnetic_index_translations`.

> `position` is unique, so a reorder writes in two passes inside one transaction: every row moves
> to a temporary negative position first, then to its new one. A row inserted without a position
> takes the next number of `geomagnetic_indices_position_seq` (Prisma's
> `@default(autoincrement())`), which the migration `20261015120000_make_geomagnetic_position_unique`
> started after the seeded positions, so a new index lands last.

### `geomagnetic_index_translations`

An index's `description` in a language other than Spanish. The Prisma model is
`GeomagneticIndexTranslation`.

| Column                 | Prisma type | Postgres type    | Constraints                                                  |
| ---------------------- | ----------- | ---------------- | ------------------------------------------------------------ |
| `id`                   | `String`    | `uuid`           | PK, `gen_random_uuid()`                                      |
| `geomagnetic_index_id` | `String`    | `uuid`           | FK → `geomagnetic_indices.id`, `ON DELETE CASCADE`, not null |
| `locale`               | `String`    | `varchar(5)`     | not null — never `es`                                        |
| `description`          | `String`    | `varchar(15)`    | not null                                                     |
| `created_at`           | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                    |
| `updated_at`           | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                       |

Constraints: `UNIQUE (geomagnetic_index_id, locale)`.

## `public` schema (contact)

### `contact_channels` and `contact_channel_translations`

One card in "Información de contacto" on `/contacto`. Spanish `title` and `description` live on
the base row; every other language is a translation row. `icon`, `href` and `position` are
shared. `href` is set only for Instagram and Facebook. Phone and email links are derived from
the description when the page renders. See [`contact.md`](contact.md).

| Column        | Prisma type          | Postgres type          | Constraints                                                     |
| ------------- | -------------------- | ---------------------- | --------------------------------------------------------------- |
| `id`          | `String`             | `uuid`                 | PK, `gen_random_uuid()`                                         |
| `icon`        | `ContactChannelIcon` | `contact_channel_icon` | not null; `phone`, `instagram`, `location`, `email`, `facebook` |
| `href`        | `String?`            | `text`                 | nullable                                                        |
| `position`    | `Int`                | `integer`              | not null; display order                                         |
| `title`       | `String`             | `text`                 | not null; Spanish                                               |
| `description` | `String`             | `text`                 | not null; Spanish                                               |
| `created_at`  | `DateTime`           | `timestamptz(3)`       | not null, default `now()`                                       |
| `updated_at`  | `DateTime`           | `timestamptz(3)`       | not null, default `now()`, app-managed                          |

`contact_channel_translations`: `id`, `contact_channel_id` (FK, `ON DELETE CASCADE`), `locale`
(`varchar(5)`), `title`, `description`, timestamps. Unique on `(contact_channel_id, locale)`.

## `public` schema (Nosotros)

### `nosotros_activity_translations`

The `title` and `paragraph` of a `nosotros_activities` row (a "¿Qué hacemos?" card on `/nosotros`)
in a language other than Spanish, one row per card and locale. The Prisma model is
`NosotrosActivityTranslation`. Spanish stays on the base row, so a card with no row here still
renders, in its base text. `icon` is shared and stays on the base row. The base row's
`modified_at` is the version an editor saves against.

| Column        | Prisma type | Postgres type    | Constraints                                                  |
| ------------- | ----------- | ---------------- | ------------------------------------------------------------ |
| `id`          | `String`    | `uuid`           | PK, `gen_random_uuid()`                                      |
| `activity_id` | `String`    | `uuid`           | FK → `nosotros_activities.id`, `ON DELETE CASCADE`, not null |
| `locale`      | `String`    | `varchar(5)`     | not null: a code from `locales` in `apps/web`, never `es`    |
| `title`       | `String`    | `text`           | not null                                                     |
| `paragraph`   | `String`    | `text`           | not null                                                     |
| `created_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                    |
| `updated_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                       |

Constraints: `UNIQUE (activity_id, locale)`. Cards created before this table existed have no row
and are shown as they are, with an unknown content language. See
[translate-database-content.md](translate-database-content.md).

### `nosotros_researcher_translations`

The `role` and `description` of a `nosotros_researchers` row (a researcher profile on `/nosotros`)
in a language other than Spanish, one row per researcher and locale. The Prisma model is
`NosotrosResearcherTranslation`. Spanish stays on the base row, so a researcher with no row here
still renders, in its base text. The photo, `name`, `institution` and `email` are shared and stay
on the base row. The base row's `modified_at` is the version an editor saves against.
`description` is optional on the base row and all-or-none across languages: null in every
language, or filled in every language.

| Column          | Prisma type | Postgres type    | Constraints                                                   |
| --------------- | ----------- | ---------------- | ------------------------------------------------------------- |
| `id`            | `String`    | `uuid`           | PK, `gen_random_uuid()`                                       |
| `researcher_id` | `String`    | `uuid`           | FK → `nosotros_researchers.id`, `ON DELETE CASCADE`, not null |
| `locale`        | `String`    | `varchar(5)`     | not null: a code from `locales` in `apps/web`, never `es`     |
| `role`          | `String`    | `text`           | not null                                                      |
| `description`   | `String?`   | `text`           | nullable                                                      |
| `created_at`    | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                     |
| `updated_at`    | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                        |

Constraints: `UNIQUE (researcher_id, locale)`. Researchers created before this table existed have
no row and are shown as they are, with an unknown content language. See
[translate-database-content.md](translate-database-content.md).

### `researcher_translations`

The `role` and `description` of a `researchers` row (a ROSAC profile on `/radioastronomia`) in a
language other than Spanish, one row per researcher and locale. The Prisma model is
`ResearcherTranslation`. Spanish stays on `researchers`, so a profile with no row here still
renders, in its base text. The photo, `name`, `institution` and `email` are shared and stay on
the base row. The base row's `modified_at` is the version an editor saves against. `description`
is optional and all-or-none across languages.

| Column          | Prisma type | Postgres type    | Constraints                                               |
| --------------- | ----------- | ---------------- | --------------------------------------------------------- |
| `id`            | `String`    | `uuid`           | PK, `gen_random_uuid()`                                   |
| `researcher_id` | `String`    | `uuid`           | FK → `researchers.id`, `ON DELETE CASCADE`, not null      |
| `locale`        | `String`    | `varchar(5)`     | not null: a code from `locales` in `apps/web`, never `es` |
| `role`          | `String`    | `text`           | not null                                                  |
| `description`   | `String?`   | `text`           | nullable                                                  |
| `created_at`    | `DateTime`  | `timestamptz(3)` | not null, default `now()`                                 |
| `updated_at`    | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed                    |

Constraints: `UNIQUE (researcher_id, locale)`. The original roster's English was copied from
`rosac.team.people` into this table. A profile that still has no row here is shown in its base
text, and the English page can still fall back to that catalogue. See
[translate-database-content.md](translate-database-content.md).

## `public` schema (space weather)

### `space_weather_sections` and `space_weather_section_translations`

An editable text section of `/clima-espacial`, looked up by its unique `key`. Today there is one
row, `costa-rica`: the "¿Por qué estudiarlo desde Costa Rica?" card. Spanish `title` and `body`
live on the base row; every other language is a translation row. `body` is plain text and a blank
line separates paragraphs. Seeded by the migration `20261016120000_add_space_weather_sections`;
nothing is created or deleted from the CMS. See [`space-weather.md`](space-weather.md).

| Column       | Prisma type | Postgres type    | Constraints                            |
| ------------ | ----------- | ---------------- | -------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `key`        | `String`    | `text`           | not null, unique                       |
| `title`      | `String`    | `text`           | not null; Spanish                      |
| `body`       | `String`    | `text`           | not null; Spanish                      |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

`space_weather_section_translations`: `id`, `section_id` (FK → `space_weather_sections.id`,
`ON DELETE CASCADE`), `locale` (`varchar(5)`), `title`, `body`, timestamps. Unique on
`(section_id, locale)`.

## `public` schema (scientific tools)

### `scientific_tools` and `scientific_tool_translations`

The external tools on `/herramientas-cientificas` (SWAAT, SWAPRO, ...), managed in Modo edición.
`name` is a product name shared by every language; the Spanish `description` lives on the base row
and every other language is a translation row. `access_url` is an `https` address opened in a new
tab. `image_url` is the application path of an uploaded image (`/api/scientific-tools/images/…`)
or null. New rows take the next `position`, so they are shown last. The migration
`20261113180000_add_scientific_tools` creates the tables empty: there is no seed, and the page
shows its empty state until an editor adds a tool. See [`scientific-tools.md`](scientific-tools.md).

| Column        | Prisma type | Postgres type    | Constraints                            |
| ------------- | ----------- | ---------------- | -------------------------------------- |
| `id`          | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `name`        | `String`    | `varchar(100)`   | not null; shared                       |
| `description` | `String`    | `text`           | not null; Spanish                      |
| `access_url`  | `String`    | `text`           | not null; `https` only (app-validated) |
| `image_url`   | `String?`   | `text`           | nullable                               |
| `position`    | `Int`       | `serial`         | not null, unique                       |
| `created_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

`scientific_tool_translations`: `id`, `scientific_tool_id` (FK → `scientific_tools.id`,
`ON DELETE CASCADE`), `locale` (`varchar(5)`), `description`, timestamps. Unique on
`(scientific_tool_id, locale)`. The worker does not read these tables and has no model for them.

## `public` schema (ROSAC)

### `rosac_characteristics` and `rosac_characteristic_translations`

The 4 characteristic cards shown in Section 1 of `/radioastronomia`, looked up by `key` or `id`.
Spanish `title` and `description` live on the base row; other languages live in `rosac_characteristic_translations`.

| Column        | Prisma type | Postgres type    | Constraints                            |
| ------------- | ----------- | ---------------- | -------------------------------------- |
| `id`          | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `key`         | `String`    | `text`           | not null, unique                       |
| `icon`        | `String`    | `text`           | not null                               |
| `title`       | `String`    | `text`           | not null; Spanish                      |
| `description` | `String`    | `text`           | not null; Spanish                      |
| `position`    | `Int`       | `integer`        | not null, default 0                    |
| `created_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

`rosac_characteristic_translations`: `id`, `characteristic_id` (FK → `rosac_characteristics.id`,
`ON DELETE CASCADE`), `locale` (`varchar(5)`), `title`, `description`, timestamps. Unique on
`(characteristic_id, locale)`.

### `rosac_activities` and `rosac_activity_translations`

The 6 scientific activity cards shown in Section 3 of `/radioastronomia`.
Spanish `title` and `description` live on the base row; other languages live in `rosac_activity_translations`.

| Column        | Prisma type | Postgres type    | Constraints                            |
| ------------- | ----------- | ---------------- | -------------------------------------- |
| `id`          | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `key`         | `String`    | `text`           | not null, unique                       |
| `icon`        | `String`    | `text`           | not null                               |
| `title`       | `String`    | `text`           | not null; Spanish                      |
| `description` | `String`    | `text`           | not null; Spanish                      |
| `position`    | `Int`       | `integer`        | not null, default 0                    |
| `created_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

`rosac_activity_translations`: `id`, `activity_id` (FK → `rosac_activities.id`,
`ON DELETE CASCADE`), `locale` (`varchar(5)`), `title`, `description`, timestamps. Unique on
`(activity_id, locale)`.

### `rosac_stages` and `rosac_stage_translations`

The 5 construction stages shown in the carousel of Section 4 of `/radioastronomia`.
Spanish `title` and `description` live on the base row; other languages live in `rosac_stage_translations`. `images` stores array of image objects.

| Column        | Prisma type | Postgres type    | Constraints                            |
| ------------- | ----------- | ---------------- | -------------------------------------- |
| `id`          | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `key`         | `String`    | `text`           | not null, unique                       |
| `title`       | `String`    | `text`           | not null; Spanish                      |
| `description` | `String`    | `text`           | not null; Spanish                      |
| `images`      | `Json`      | `jsonb`          | not null, default `[]`                 |
| `position`    | `Int`       | `integer`        | not null, default 0                    |
| `created_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at`  | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

`rosac_stage_translations`: `id`, `stage_id` (FK → `rosac_stages.id`,
`ON DELETE CASCADE`), `locale` (`varchar(5)`), `title`, `description`, timestamps. Unique on
`(stage_id, locale)`.

### `rosac_instruments` and `rosac_instrument_translations`

The scientific instrument cards shown in Section 6 of `/radioastronomia`.
Spanish fields live on the base row; English translations live in `rosac_instrument_translations`.

| Column                | Prisma type | Postgres type    | Constraints                            |
| --------------------- | ----------- | ---------------- | -------------------------------------- |
| `id`                  | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `name`                | `String`    | `text`           | not null                               |
| `pending_message`     | `String?`   | `text`           | nullable                               |
| `image_src`           | `String?`   | `text`           | nullable                               |
| `image_alt`           | `String?`   | `text`           | nullable                               |
| `consultation_href`   | `String?`   | `text`           | nullable                               |
| `consultation_label`  | `String`    | `text`           | not null                               |
| `consultation_notice` | `String?`   | `text`           | nullable                               |
| `position`            | `Int`       | `integer`        | not null, default 0                    |
| `created_at`          | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at`          | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

`rosac_instrument_translations`: `id`, `instrument_id` (FK → `rosac_instruments.id`,
`ON DELETE CASCADE`), `locale` (`varchar(5)`), `name`, `pending_message`, `consultation_label`,
`consultation_notice`, `image_alt`, timestamps. Unique on `(instrument_id, locale)`.

### `rosac_acknowledgments`

The institution acknowledgment cards shown in Section 9 of `/radioastronomia`.

| Column       | Prisma type | Postgres type    | Constraints                            |
| ------------ | ----------- | ---------------- | -------------------------------------- |
| `id`         | `String`    | `uuid`           | PK, `gen_random_uuid()`                |
| `name`       | `String`    | `text`           | not null                               |
| `href`       | `String?`   | `text`           | nullable                               |
| `logo_src`   | `String`    | `text`           | not null                               |
| `logo_alt`   | `String`    | `text`           | not null                               |
| `position`   | `Int`       | `integer`        | not null, default 0                    |
| `created_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`              |
| `updated_at` | `DateTime`  | `timestamptz(3)` | not null, default `now()`, app-managed |

## Where this is read and written

`apps/web/app/lib/publications.ts`'s `getPublicationsPage()` loads one page of `research_records`
with its non-Spanish `research_record_translations`: searched (the text shown in the visitor's
language, plus the author names), optionally limited to one `research_group`, ordered (newest
`publication_date` first, then newest `created_at`, then `id`, so pages never overlap) and cut to
the page in PostgreSQL, with authors ordered by `position` (see [`pagination.md`](pagination.md)).
It maps each row to the `Publication` shape `/publicaciones` renders. `getPublications()` loads
every record in the same order, which `GET /api/publicaciones` still returns in full.
`createPublication()` and `updatePublication()` write the base row, its translations, its
publisher and its author links in one transaction. `updatePublication()` writes only the fields
it is given: with `content` it rewrites the base row's Spanish text and upserts the translations;
without it, it changes shared columns only and leaves `research_record_translations` untouched.
Either way it only writes while `updated_at` still equals the version the editor loaded, and moves
it forward, so concurrent edits are rejected instead of overwritten. `deletePublication()` deletes
the base row; its translations and author links cascade. The full contract is in
[`internationalization.md`](internationalization.md#database-content-built-for-publications-proof-of-concept).

`apps/web/app/lib/home.ts` owns the home page tables: `getHomeContent()` reads `home_hero` and
`geomagnetic_indices` with their translations, in the requested language; `updateHero()` and
`updateIndicator()` write a base row and its translations in one transaction against the version
the editor loaded; `reorderIndicators()` rewrites `geomagnetic_indices.position`. Nothing in the
worker writes them yet: a future job would upsert the indices by `code`, set `source` and
`observed_at`, and leave `position` alone; see
[`home-page.md`](home-page.md#future-automatic-loading).

`apps/web/app/lib/news.ts`'s `getNewsPage()` loads one page of `news_records` with its
non-Spanish `news_record_translations`: searched, ordered (newest `published_at` first, nulls
last, then newest `created_at`, then `id`, so pages never overlap) and cut to the page in
PostgreSQL, with authors ordered by `position` (see [`pagination.md`](pagination.md)). It maps
each row to the `NewsArticle` shape `/noticias` renders, in the visitor's language when the item
has it and in its base text otherwise. `getNews()` loads every item in the same order. `createNews()`, `updateNews()` and
`deleteNews()` write the base row and its translations in one transaction; an update writes only
while `updated_at` still equals the version the editor loaded.

`apps/web/app/lib/auth/users.ts` writes `auth.users` through `createUser()` (the `/acceso`
registration Server Action, mapping a unique violation on `email` to a `DuplicateEmailError`) and reads it
through `findUserByEmail()` (the `/acceso` login Server Action). `apps/web/app/lib/auth/session.ts`
owns `auth.sessions`: `createSession()` inserts a row at login, `getSessionUser()` reads the row
behind the cookie together with its user, and `deleteCurrentSession()` deletes it at logout.
`apps/web/app/lib/role-permissions.ts` owns `auth.role_permissions`;
`apps/web/app/lib/auth/authorization.ts` reads it on each permission check.
`apps/web/app/services/downloads/downloadService.ts`'s `createResourceDownload()` is the only
writer of `public.resource_downloads`. Nothing reads it yet.
`apps/web/app/lib/audit-log.ts` owns `public.audit_events`: `recordAuditEvent()` is its only
writer (nothing calls it yet) and `getRecentActivity()` its only reader, for the summary at
`/administracion`.

`apps/web/app/lib/contact-channels.ts` reads and writes `public.contact_channels` and
`public.contact_channel_translations` for `/contacto`. Spanish text is the base row; English is
upserted on save. An update writes only while `updated_at` still equals the version the editor
loaded.

`apps/web/app/lib/scientific-tool-records.ts` reads `public.scientific_tools` with its
translations for `/herramientas-cientificas`, and `scientific-tool-writes.ts` creates, updates
(only while `updated_at` still equals the loaded version) and deletes them in one transaction with
their audit event.

`apps/web/app/lib/space-weather-section.ts` reads and writes `public.space_weather_sections` and
`public.space_weather_section_translations` for `/clima-espacial`: `getSpaceWeatherSection()` reads
the `costa-rica` row in the requested language, and `updateSpaceWeatherSection()` writes the base
row and its translations in one transaction, only while `updated_at` still equals the version the
editor loaded.

`packages/db/prisma/seed.ts` clears and repopulates the relevant research and news tables from
fixed, real LASCE research and news records so local/dev environments aren't empty. Both seed
publications and seed news carry an English translation, so they read as complete rather than
legacy.

`apps/worker/app/services/process_headers.py`'s `ProcessHeaders.persist()` is the only writer of
`solar.suvi_frames`, called from the `suvi-pipeline` processor, once per long-exposure frame of an hourly bundle,
after it is decoded. Nothing in `apps/web` reads it yet.
`apps/worker/app/services/exis_readings.py`'s `ExisReadings.persist()` is the only writer of
`solar.exis_files`, and `ExisReadings.ingested_modified_at()` its only reader; both are called
from the `exis-pipeline` processor. Nothing in `apps/web` reads it yet.
`apps/worker/app/services/mag_readings.py`'s `MagReadings.persist()` is the only writer of
`solar.mag_files`, and `MagReadings.ingested()` its only reader; both are called from the
`mag-pipeline` processor. Nothing in `apps/web` reads it.
`apps/web/app/lib/research-areas.ts`'s `getResearchAreas()` and `getResearchAreaById()` read
`areas.research_areas` with its `research_area_translations` and map each row to the
`ResearchArea` shape the public investigation pages render, in the requested language, falling
back per record to the base text, with every language and the version for an editor.
`createResearchArea()` writes the base row and its translations in one transaction;
`updateResearchArea()` writes the photo and, when the text changed, the Spanish base row and the
upserted translations, only while `updated_at` still equals the version the editor loaded, and
moves it forward. `deleteResearchArea()` deletes the base row; its translations cascade.

`apps/web/app/lib/solar-physics-section.ts`'s `getSolarPhysicsSection()` reads the `lasce` row of
`public.solar_physics_sections` with its translations and returns the title and paragraphs in the
requested language for `/fisica-solar`. `updateSolarPhysicsSection()` (called by
`PATCH /api/solar-physics/lasce-section`) is the only writer: in one transaction it rewrites the
Spanish text, upserts the translations and moves `updated_at` forward, and only while `updated_at`
still equals the version the editor loaded. Nothing in `apps/worker` reads these tables.

`apps/web/app/lib/solar-physics-section.ts`'s `getSolarPhysicsSection()` reads the `lasce` row of
`public.solar_physics_sections` with its translations and returns the title and paragraphs in the
requested language for `/fisica-solar`. `updateSolarPhysicsSection()` (called by
`PATCH /api/solar-physics/lasce-section`) is the only writer: in one transaction it rewrites the
Spanish text, upserts the translations and moves `updated_at` forward, and only while `updated_at`
still equals the version the editor loaded. Nothing in `apps/worker` reads these tables.

`apps/web/app/lib/gallery.ts` reads the database-backed `gallery_albums` hierarchy and its
`gallery_media`, each with its translations, and the gallery API writes these records.
`getGalleryAlbums()` returns an album's title and description in the requested language and falls
back to the base text when that language has no translation. Creating an album inserts its
translations with it, and an update upserts them only when the editor sends text. Editing also
returns every stored language so the form can show them. Media translations in
`gallery_media_translations` work the same way.

## Keeping this current

Whenever `packages/db/prisma/schema.prisma` changes:

1. Update this file in the same PR.
2. Mirror the change in `apps/worker/app/db/models.py` (see `AGENTS.md`).
3. Run `pnpm db:migrate --name <change>` and commit the generated migration.
