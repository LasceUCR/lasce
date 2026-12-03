"""SEISS daily files from NOAA's S3 archive of GOES space weather data.

The ``seiss-pipeline`` ingests one SEISS product per run. Each is stored, like
EXIS (:mod:`app.clients.exis`) and MAG (:mod:`app.clients.mag`), as one NetCDF
per UTC day, in one key prefix per month (:mod:`app.clients.s3_archive` lists
and downloads)::

    GOES-R/GOES-19/SEISS/seis-l1b-ehis/2026/11/ops_seis-l1b-ehis_g19_d20261114_v0-0-2.nc
    GOES-R/GOES-19/SEISS/sgps-l2-avg1m/2026/11/sci_sgps-l2-avg1m_g19_d20261114_v3-0-4.nc
    GOES-R/GOES-19/SEISS/mpsh-l2-avg1m_science/2026/11/sci_mpsh-l2-avg1m_g19_d20261114_v2-0-3.nc

Unlike MAG, SEISS is **not** uploaded daily. It is copied in batches: every
day of November 2026, for every product, appeared at once on 2026-12-02
around 20:19 UTC, while July to October arrived on 2026-11-12 and 2026-11-14.
The newest day can therefore be weeks old, which is why the default lookback
is 45 days. The listing supplies each object's ``LastModified``, so detecting
a changed file needs no request per file. The month walk and version
selection are shared in :mod:`app.clients.ngdc`.

The products differ only in where they live and how they are named:

- **EHIS** (``seis-l1b-ehis``) has no L2 product, so its L1b daily
  aggregation (5-minute fluxes, about 300 KB a day) is read.
- **SGPS** (``sgps-l2-avg1m``) is read from NOAA's L2 one-minute averages
  (0.4 to 2.5 MB a day). A day can exist as ``v3-0-3`` and ``v3-0-4`` side by
  side (2026-11-06 to 10); the highest version wins.
- **MPSH** (``mpsh-l2-avg1m_science``) is read from NOAA's L2 one-minute
  averages too (about 1 MB a day): the folder without the ``_science`` suffix
  stops at January 2026.

MPS-LO is absent on purpose: NOAA publishes no L2 one-minute product for it,
only a 220 to 245 MB L1b day. See `docs/seiss-pipeline.md`.
"""

import asyncio
import io
import re
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

import httpx

from app.clients import s3_archive
from app.clients.ngdc import (
    DEFAULT_SPACECRAFT,
    check_spacecraft,
    month_directories,
    newest_versions,
)

# SEISS arrives in batches that can be weeks late (see the module docstring).
DEFAULT_LOOKBACK_DAYS = 45
# The largest day seen is 2.5 MB (SGPS, late 2024); the ceiling only guards against a surprise.
MAX_FILE_BYTES = 16 * 1024 * 1024


class SeissProduct(StrEnum):
    """A SEISS product, named as the rest of the system names it."""

    EHIS = "EHIS"
    SGPS = "SGPS"
    MPSH = "MPSH"

    @property
    def directory(self) -> str:
        """The archive folder below ``GOES-R/GOES-{NN}/SEISS/``."""
        return _DIRECTORIES[self]

    @property
    def file_pattern(self) -> re.Pattern[str]:
        """The daily file name: spacecraft, ``YYYYMMDD`` and the three version parts."""
        return _FILE_PATTERNS[self]


_DIRECTORIES = {
    SeissProduct.EHIS: "seis-l1b-ehis",
    SeissProduct.SGPS: "sgps-l2-avg1m",
    SeissProduct.MPSH: "mpsh-l2-avg1m_science",
}

_FILE_PATTERNS = {
    SeissProduct.EHIS: re.compile(r"^ops_seis-l1b-ehis_g(\d{2})_d(\d{8})_v(\d+)-(\d+)-(\d+)\.nc$"),
    SeissProduct.SGPS: re.compile(r"^sci_sgps-l2-avg1m_g(\d{2})_d(\d{8})_v(\d+)-(\d+)-(\d+)\.nc$"),
    SeissProduct.MPSH: re.compile(r"^sci_mpsh-l2-avg1m_g(\d{2})_d(\d{8})_v(\d+)-(\d+)-(\d+)\.nc$"),
}


@dataclass(frozen=True)
class SeissFile:
    """One archived day of one product: its name says which, the listing says when it was stored."""

    name: str
    url: str
    product: SeissProduct
    spacecraft: int
    day: date
    version: tuple[int, int, int]
    modified_at: datetime | None = None
    size: int | None = None

    @property
    def version_label(self) -> str:
        return "-".join(str(part) for part in self.version)


@dataclass(frozen=True)
class SeissDownload:
    """A daily file together with its bytes."""

    file: SeissFile
    content: bytes


def parse_file_name(product: SeissProduct, name: str, url: str = "") -> SeissFile | None:
    """Describe an archive file name of ``product``, or return ``None`` if it is not one.

    Anything unrecognised is skipped rather than raised on: a prefix can also
    hold checksum files and occasional strays.
    """
    match = product.file_pattern.fullmatch(name)
    if match is None:
        return None
    try:
        day = datetime.strptime(match[2], "%Y%m%d").date()
    except ValueError:
        return None
    return SeissFile(
        name=name,
        url=url or name,
        product=product,
        spacecraft=int(match[1]),
        day=day,
        version=(int(match[3]), int(match[4]), int(match[5])),
    )


def parse_object(product: SeissProduct, obj: s3_archive.S3Object) -> SeissFile | None:
    """Describe a listed object of ``product``, or return ``None`` if it is not a daily file."""
    file = parse_file_name(product, obj.key.rsplit("/", 1)[-1])
    if file is None:
        return None
    return replace(
        file,
        url=s3_archive.object_url(obj.key),
        modified_at=obj.last_modified,
        size=obj.size,
    )


def month_prefixes(product: SeissProduct, spacecraft: int, start: date, end: date) -> list[str]:
    """One key prefix per month the window touches, oldest first."""
    return month_directories(f"GOES-R/GOES-{spacecraft}/SEISS/{product.directory}", start, end)


class SeissDownloader:
    """Reads the NOAA daily archive of one SEISS product for one GOES spacecraft.

    The caller owns the HTTP client, so a processor can keep its timeouts in
    one place.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        product: SeissProduct,
        spacecraft: int = DEFAULT_SPACECRAFT,
    ) -> None:
        check_spacecraft(spacecraft)
        self._client = client
        self.product = product
        self.spacecraft = spacecraft

    async def list_recent(
        self, lookback_days: int = DEFAULT_LOOKBACK_DAYS, today: date | None = None
    ) -> list[SeissFile]:
        """The files of the last ``lookback_days`` days before ``today``, most
        recent day first and one (the highest version) per day.

        Nothing is downloaded here.
        """
        if lookback_days < 1:
            raise ValueError("The lookback must be at least one day")
        end = today or datetime.now(UTC).date()
        start = end - timedelta(days=lookback_days)
        return await self._list(start, end)

    async def list_day(self, day: date) -> list[SeissFile]:
        """The file for one specific ``day``, as a list of zero or one."""
        return await self._list(day, day)

    async def fetch(self, file: SeissFile) -> SeissDownload:
        """Download one file already found by :meth:`list_recent` or :meth:`list_day`."""
        buffer = io.BytesIO()
        await s3_archive.download_to_file(self._client, file.url, buffer, MAX_FILE_BYTES)
        return SeissDownload(file=file, content=buffer.getvalue())

    async def _list(self, start: date, end: date) -> list[SeissFile]:
        listings = await asyncio.gather(
            *(
                s3_archive.list_objects(self._client, prefix)
                for prefix in month_prefixes(self.product, self.spacecraft, start, end)
            )
        )
        files = (parse_object(self.product, obj) for listing in listings for obj in listing)
        return newest_versions(
            [
                file
                for file in files
                if file is not None
                and file.spacecraft == self.spacecraft
                and start <= file.day <= end
            ]
        )
