"""MAG L2 geomagnetic field files from NOAA's S3 archive of GOES space weather data.

The ``mag-pipeline`` ingests ``magn-l2-avg1m``: the magnetometer's field
averaged over one minute, in every coordinate frame NOAA computes. Like EXIS
(:mod:`app.clients.exis`), it is published as **one NetCDF per UTC day**, in
one key prefix per month (:mod:`app.clients.s3_archive` lists and downloads)::

    GOES-R/GOES-19/MAG/magn-l2-avg1m/2026/11/dn_magn-l2-avg1m_g19_d20261114_v2-0-4.nc

Each day is uploaded at D+1 around 02:16 UTC and uploaded **again under the
same name** at D+7 around 03:35 UTC. So three things shape this client: the
newest file is usually yesterday's, a window can cross a month boundary, and
a day can be republished (a newer ``LastModified``) or carry a higher
``_vX-Y-Z``. The month walk and version selection are shared with SEISS in
:mod:`app.clients.ngdc`. The listing supplies each object's ``LastModified``,
so change detection needs no request per file.

The 1-minute product was chosen over the 10 Hz L1b ``mag-l1b-flat`` (about
150 MB a day) because ``/datos`` never charts more than 360 points: 1 440
readings a day already exceed what a chart shows, at 1 % of the download.
"""

import asyncio
import io
import re
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta

import httpx

from app.clients import s3_archive
from app.clients.ngdc import (
    DEFAULT_SPACECRAFT,
    check_spacecraft,
    month_directories,
    newest_versions,
)

DEFAULT_LOOKBACK_DAYS = 10
# A day is about 1.2 MB; the ceiling only guards against a surprise.
MAX_FILE_BYTES = 8 * 1024 * 1024
PRODUCT_SEGMENT = "magn-l2-avg1m"

FILE_PATTERN = re.compile(r"^dn_magn-l2-avg1m_g(\d{2})_d(\d{8})_v(\d+)-(\d+)-(\d+)\.nc$")


@dataclass(frozen=True)
class MagFile:
    """One archived day: its name says which, the listing says when it was stored."""

    name: str
    url: str
    spacecraft: int
    day: date
    version: tuple[int, int, int]
    modified_at: datetime | None = None
    size: int | None = None

    @property
    def version_label(self) -> str:
        return "-".join(str(part) for part in self.version)


@dataclass(frozen=True)
class MagDownload:
    """A daily file together with its bytes."""

    file: MagFile
    content: bytes


def parse_file_name(name: str, url: str = "") -> MagFile | None:
    """Describe an archive file name, or return ``None`` if it is not one.

    Anything unrecognised is skipped rather than raised on: a prefix can also
    hold checksum files and occasional strays.
    """
    match = FILE_PATTERN.fullmatch(name)
    if match is None:
        return None
    try:
        day = datetime.strptime(match[2], "%Y%m%d").date()
    except ValueError:
        return None
    return MagFile(
        name=name,
        url=url or name,
        spacecraft=int(match[1]),
        day=day,
        version=(int(match[3]), int(match[4]), int(match[5])),
    )


def parse_object(obj: s3_archive.S3Object) -> MagFile | None:
    """Describe a listed object, or return ``None`` if it is not a daily 1-minute file."""
    file = parse_file_name(obj.key.rsplit("/", 1)[-1])
    if file is None:
        return None
    return replace(
        file,
        url=s3_archive.object_url(obj.key),
        modified_at=obj.last_modified,
        size=obj.size,
    )


def month_prefixes(spacecraft: int, start: date, end: date) -> list[str]:
    """One key prefix per month the window touches, oldest first."""
    return month_directories(f"GOES-R/GOES-{spacecraft}/MAG/{PRODUCT_SEGMENT}", start, end)


class MagDownloader:
    """Reads the NOAA MAG 1-minute archive for one GOES spacecraft.

    The caller owns the HTTP client, so a processor can keep its timeouts in
    one place.
    """

    def __init__(self, client: httpx.AsyncClient, spacecraft: int = DEFAULT_SPACECRAFT) -> None:
        check_spacecraft(spacecraft)
        self._client = client
        self.spacecraft = spacecraft

    async def list_recent(
        self, lookback_days: int = DEFAULT_LOOKBACK_DAYS, today: date | None = None
    ) -> list[MagFile]:
        """The files of the last ``lookback_days`` days before ``today``, most
        recent day first and one (the highest version) per day.

        Nothing is downloaded here.
        """
        if lookback_days < 1:
            raise ValueError("The lookback must be at least one day")
        end = today or datetime.now(UTC).date()
        start = end - timedelta(days=lookback_days)
        return await self._list(start, end)

    async def list_day(self, day: date) -> list[MagFile]:
        """The file for one specific ``day``, as a list of zero or one."""
        return await self._list(day, day)

    async def fetch(self, file: MagFile) -> MagDownload:
        """Download one file already found by :meth:`list_recent` or :meth:`list_day`."""
        buffer = io.BytesIO()
        await s3_archive.download_to_file(self._client, file.url, buffer, MAX_FILE_BYTES)
        return MagDownload(file=file, content=buffer.getvalue())

    async def _list(self, start: date, end: date) -> list[MagFile]:
        listings = await asyncio.gather(
            *(
                s3_archive.list_objects(self._client, prefix)
                for prefix in month_prefixes(self.spacecraft, start, end)
            )
        )
        files = (parse_object(obj) for listing in listings for obj in listing)
        return newest_versions(
            [
                file
                for file in files
                if file is not None
                and file.spacecraft == self.spacecraft
                and start <= file.day <= end
            ]
        )
