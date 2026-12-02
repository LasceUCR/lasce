"""NOAA's S3 archive of GOES space weather data, read over plain HTTPS.

The bucket sits behind CloudFront at ``BASE_URL`` and needs no credentials. A
``GET BASE_URL?list-type=2&prefix=...`` answers with an S3 ``ListObjectsV2``
XML page, and ``BASE_URL/<key>`` downloads an object. This module only knows
that protocol; how the objects are named (SUVI bundles, MAG files, ...) belongs
to each instrument's client, which is why this is reusable for them.

The XML is parsed with the standard library's ``xml.etree`` rather than
``defusedxml``. The only host ever contacted is NOAA's own, and the size and
page counts are capped (:data:`MAX_PAGE_BYTES`, :data:`MAX_PAGES`), so the
entity-expansion attacks that call for ``defusedxml`` do not apply here.
"""

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from typing import IO
from urllib.parse import quote

import httpx

BASE_URL = "https://archive.data.noaa.gov/satellite-spaceweather"
# A page of 1000 keys is roughly 400 KB of XML; the ceiling only guards against a surprise.
MAX_PAGE_BYTES = 4 * 1024 * 1024
MAX_PAGES = 20
_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class S3Object:
    """One object found by a listing."""

    key: str
    size: int
    last_modified: datetime
    etag: str


@dataclass(frozen=True)
class ListPage:
    """One page of a listing."""

    objects: list[S3Object]
    next_token: str | None


def object_url(key: str) -> str:
    """The download URL of an object key."""
    return f"{BASE_URL}/{quote(key, safe='/')}"


def _local(tag: str) -> str:
    """An element name without its XML namespace."""
    return tag.rsplit("}", 1)[-1]


def parse_list_page(xml: bytes | str) -> ListPage:
    """Decode one ``ListObjectsV2`` response.

    Raises ``ValueError`` if the document is not a ``ListBucketResult``.
    """
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as error:
        raise ValueError(f"Not an S3 listing: {error}") from error
    if _local(root.tag) != "ListBucketResult":
        raise ValueError(f"Not an S3 listing: unexpected root <{_local(root.tag)}>")
    objects = []
    token: str | None = None
    for element in root:
        name = _local(element.tag)
        if name == "NextContinuationToken":
            token = element.text or None
        elif name == "Contents":
            fields = {_local(child.tag): (child.text or "") for child in element}
            try:
                objects.append(
                    S3Object(
                        key=fields["Key"],
                        size=int(fields["Size"]),
                        last_modified=datetime.fromisoformat(fields["LastModified"]),
                        etag=fields["ETag"].strip('"'),
                    )
                )
            except (KeyError, ValueError) as error:
                raise ValueError(f"Malformed S3 listing entry: {error!r}") from error
    return ListPage(objects=objects, next_token=token)


async def list_objects(client: httpx.AsyncClient, prefix: str) -> list[S3Object]:
    """Every object whose key starts with ``prefix``, in key order.

    Follows continuation tokens, at most :data:`MAX_PAGES` pages.
    """
    objects: list[S3Object] = []
    token: str | None = None
    for _ in range(MAX_PAGES):
        params = {"list-type": "2", "prefix": prefix}
        if token is not None:
            params["continuation-token"] = token
        body = bytearray()
        async with client.stream("GET", BASE_URL, params=params) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_PAGE_BYTES:
                    raise ValueError(f"S3 listing page exceeds the size limit: {prefix}")
        page = parse_list_page(bytes(body))
        objects.extend(page.objects)
        if page.next_token is None:
            return objects
        token = page.next_token
    raise ValueError(f"S3 listing has more than {MAX_PAGES} pages: {prefix}")


async def download_to_file(client: httpx.AsyncClient, url: str, file: IO[bytes], limit: int) -> int:
    """Stream ``url`` into ``file`` and rewind it; return the bytes written.

    The ``Content-Length`` is checked up front and the running total is checked
    while streaming, so an oversized object is abandoned rather than stored.
    """
    written = 0
    async with client.stream("GET", url) as response:
        response.raise_for_status()
        declared = response.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            raise ValueError(f"Archive object exceeds the size limit: {url}")
        async for chunk in response.aiter_bytes(_CHUNK):
            written += len(chunk)
            if written > limit:
                raise ValueError(f"Archive object exceeds the size limit: {url}")
            file.write(chunk)
    file.seek(0)
    return written
