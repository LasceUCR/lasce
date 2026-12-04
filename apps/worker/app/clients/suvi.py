"""SUVI L1b frames from NOAA's S3 archive.

The archive publishes one ``.tar.gz`` bundle per channel per hour, about 73
minutes after the hour ends. A bundle holds 45 frames: 15 long exposures and 30
short ones. Only the long exposures are kept; they are the ones the portal
shows. Layout, relative to :data:`app.clients.s3_archive.BASE_URL`::

    GOES-R/GOES-19/SUVI/OR_SUVI-L1b-Fe131/2026/12/02/
        OR_SUVI-L1b-Fe131_G19_s2026336T1700000_e2026336T1800000_v0-0-0.tar.gz

The directory is the UTC day the bundle *starts* in, and the channel is spelled
the same way in the directory and in the file names (the old archive's
``fe094`` / ``he304`` quirk is gone). Inside, the members keep the names the
old archive used for single frames, which is why :func:`parse_file_name` is
unchanged.

Exposure length is derivable from the member name: the start and end stamps are
one second apart for a long exposure and equal for a short one. There is no
need to open the FITS file to tell them apart.

Bundles are untrusted input. They are streamed to a temporary file under a size
cap, and members are read in memory with ``extractfile`` only; nothing is ever
extracted to disk, so a hostile member name cannot write outside anywhere.
"""

import gzip
import re
import tarfile
import zlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import IO, Literal

import httpx

from app.clients import s3_archive
from app.clients.ngdc import DEFAULT_SPACECRAFT, check_spacecraft

DEFAULT_LOOKBACK = timedelta(hours=6)
# A bundle is ~96 MB (45 frames of 1-2 MB, already compressed); the ceiling only guards
# against a surprise.
MAX_BUNDLE_BYTES = 256 * 1024 * 1024
# A compressed L1b frame is 1-2 MB; the ceiling only guards against a surprise.
MAX_FILE_BYTES = 16 * 1024 * 1024

Exposure = Literal["long", "short"]

FILE_PATTERN = re.compile(
    r"^OR_SUVI-L1b-([A-Za-z]{2}\d{3})_G(\d{2})_s(\d{14})_e(\d{14})_c(\d{14})\.fits\.gz$"
)
BUNDLE_PATTERN = re.compile(
    r"^OR_SUVI-L1b-([A-Za-z]{2}\d{3})_G(\d{2})_s(\d{7}T\d{7})_e(\d{7}T\d{7})"
    r"_v(\d+)-(\d+)-(\d+)\.tar\.gz$"
)


class SuviChannel(StrEnum):
    """A SUVI passband, named as the file names spell it."""

    FE093 = "Fe093"
    FE131 = "Fe131"
    FE171 = "Fe171"
    FE195 = "Fe195"
    FE284 = "Fe284"
    HE303 = "He303"


@dataclass(frozen=True)
class SuviFile:
    """One archived frame, described by its name alone."""

    name: str
    url: str
    channel: SuviChannel
    spacecraft: int
    start: datetime
    end: datetime
    exposure: Exposure


@dataclass(frozen=True)
class SuviDownload:
    """A frame together with its bytes."""

    file: SuviFile
    content: bytes


def _instant(stamp: str) -> datetime:
    """Decode ``YYYYJJJHHMMSSt``, where the last digit is tenths of a second."""
    return datetime.strptime(stamp[:-1], "%Y%j%H%M%S").replace(tzinfo=UTC) + timedelta(
        milliseconds=int(stamp[-1]) * 100
    )


def parse_file_name(name: str, url: str = "") -> SuviFile | None:
    """Describe an archive file name, or return ``None`` if it is not one.

    Anything unrecognised is skipped rather than raised on: a directory listing
    also carries sort links, parent links and occasional stray files.
    """
    match = FILE_PATTERN.fullmatch(name)
    if match is None:
        return None
    try:
        channel = SuviChannel(match[1])
    except ValueError:
        return None
    try:
        start, end = _instant(match[3]), _instant(match[4])
    except ValueError:
        return None
    seconds = round((end - start).total_seconds())
    if seconds not in (0, 1):
        return None
    return SuviFile(
        name=name,
        url=url or name,
        channel=channel,
        spacecraft=int(match[2]),
        start=start,
        end=end,
        exposure="long" if seconds == 1 else "short",
    )


@dataclass(frozen=True)
class SuviBundle:
    """One hourly archive object, described by its key alone."""

    key: str
    name: str
    url: str
    channel: SuviChannel
    spacecraft: int
    start: datetime
    end: datetime
    version: tuple[int, int, int]


def _bundle_instant(stamp: str) -> datetime:
    """Decode ``YYYYJJJTHHMMSSt``, where the last digit is tenths of a second."""
    return datetime.strptime(stamp[:-1], "%Y%jT%H%M%S").replace(tzinfo=UTC) + timedelta(
        milliseconds=int(stamp[-1]) * 100
    )


def parse_bundle_key(key: str) -> SuviBundle | None:
    """Describe an archive object key, or return ``None`` if it is not a bundle."""
    name = key.rsplit("/", 1)[-1]
    match = BUNDLE_PATTERN.fullmatch(name)
    if match is None:
        return None
    try:
        channel = SuviChannel(match[1])
        start, end = _bundle_instant(match[3]), _bundle_instant(match[4])
    except ValueError:
        return None
    if end <= start:
        return None
    return SuviBundle(
        key=key,
        name=name,
        url=s3_archive.object_url(key),
        channel=channel,
        spacecraft=int(match[2]),
        start=start,
        end=end,
        version=(int(match[5]), int(match[6]), int(match[7])),
    )


def day_prefix(channel: SuviChannel, spacecraft: int, day: date) -> str:
    """The key prefix holding the bundles that start on ``day`` (UTC)."""
    return f"GOES-R/GOES-{spacecraft}/SUVI/OR_SUVI-L1b-{channel.value}/{day:%Y/%m/%d}/"


def day_prefixes(
    channel: SuviChannel, spacecraft: int, start: datetime, end: datetime
) -> list[str]:
    """One prefix per UTC day the window touches, oldest first.

    A window that crosses midnight spans two directories, and both have to be
    listed or the older half of the window is silently invisible.
    """
    if start > end:
        raise ValueError("The start of the window must not follow its end")
    prefixes = []
    day = start.astimezone(UTC).date()
    last = end.astimezone(UTC).date()
    while day <= last:
        prefixes.append(day_prefix(channel, spacecraft, day))
        day += timedelta(days=1)
    return prefixes


def extract_long_frames(archive: IO[bytes], bundle: SuviBundle) -> list[SuviDownload]:
    """The long-exposure frames of ``bundle``, oldest first.

    Members are read in memory through ``extractfile``; ``extract`` and
    ``extractall`` are never used. Anything that is not a regular file, does not
    parse as a frame of the bundle's channel and spacecraft, is a short
    exposure, or is larger than :data:`MAX_FILE_BYTES` is skipped. A corrupt
    archive raises ``ValueError``. This is blocking; call it from a thread.
    """
    frames: list[SuviDownload] = []
    try:
        with tarfile.open(fileobj=archive, mode="r:gz") as tar:
            for member in tar:
                if not member.isfile() or member.size > MAX_FILE_BYTES:
                    continue
                file = parse_file_name(member.name, f"{bundle.url}#{member.name}")
                if (
                    file is None
                    or file.exposure != "long"
                    or file.channel is not bundle.channel
                    or file.spacecraft != bundle.spacecraft
                ):
                    continue
                reader = tar.extractfile(member)
                if reader is None:
                    continue
                frames.append(SuviDownload(file=file, content=reader.read()))
    except (tarfile.TarError, gzip.BadGzipFile, zlib.error, EOFError, OSError) as error:
        raise ValueError(f"Corrupt SUVI bundle: {bundle.name}: {error}") from error
    return sorted(frames, key=lambda frame: (frame.file.start, frame.file.name))


class SuviDownloader:
    """Reads NOAA's S3 archive for one GOES spacecraft.

    The caller owns the HTTP client, so a processor can share one client across
    several channels and keep its timeouts in one place.
    """

    def __init__(self, client: httpx.AsyncClient, spacecraft: int = DEFAULT_SPACECRAFT) -> None:
        check_spacecraft(spacecraft)
        self._client = client
        self.spacecraft = spacecraft

    async def list_bundles(
        self,
        channel: SuviChannel,
        lookback: timedelta = DEFAULT_LOOKBACK,
        now: datetime | None = None,
    ) -> list[SuviBundle]:
        """Bundles overlapping the ``lookback`` window ending at ``now``, newest first.

        When the archive holds several versions of one hour, only the highest
        is returned. Nothing is downloaded here.
        """
        if lookback <= timedelta(0):
            raise ValueError("The lookback must be a positive duration")
        end = (now or datetime.now(UTC)).astimezone(UTC)
        start = end - lookback
        best: dict[datetime, SuviBundle] = {}
        for prefix in day_prefixes(channel, self.spacecraft, start, end):
            for obj in await s3_archive.list_objects(self._client, prefix):
                bundle = parse_bundle_key(obj.key)
                if (
                    bundle is None
                    or bundle.channel is not channel
                    or bundle.spacecraft != self.spacecraft
                    or bundle.end <= start
                    or bundle.start > end
                ):
                    continue
                current = best.get(bundle.start)
                if current is None or bundle.version > current.version:
                    best[bundle.start] = bundle
        return sorted(best.values(), key=lambda bundle: bundle.start, reverse=True)

    async def download_bundle(self, bundle: SuviBundle, file: IO[bytes]) -> int:
        """Stream ``bundle`` into ``file`` (rewound afterwards); return its size in bytes."""
        return await s3_archive.download_to_file(self._client, bundle.url, file, MAX_BUNDLE_BYTES)
