"""The S3 archive client, exercised through ``httpx.MockTransport``."""

import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from urllib.parse import parse_qs

import httpx
import pytest

from app.clients import s3_archive
from app.clients.s3_archive import (
    BASE_URL,
    download_to_file,
    list_objects,
    object_url,
    parse_list_page,
)

KEY = "GOES-R/GOES-19/SUVI/OR_SUVI-L1b-Fe131/2026/12/02/a.tar.gz"


def page(*keys: str, token: str | None = None) -> str:
    contents = "".join(
        f"<Contents><Key>{key}</Key><LastModified>2026-12-02T01:12:51.000Z</LastModified>"
        f"<ETag>&quot;abc123&quot;</ETag><Size>42</Size><StorageClass>STANDARD</StorageClass>"
        f"</Contents>"
        for key in keys
    )
    next_token = f"<NextContinuationToken>{token}</NextContinuationToken>" if token else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        f"<Name>bucket</Name>{next_token}{contents}</ListBucketResult>"
    )


def client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=handler)


def test_object_url_appends_the_key_to_the_base_url() -> None:
    assert object_url(KEY) == f"{BASE_URL}/{KEY}"


def test_object_url_escapes_unsafe_characters() -> None:
    assert object_url("a b/c+d") == f"{BASE_URL}/a%20b/c%2Bd"


def test_a_page_gives_unquoted_etags_and_aware_dates() -> None:
    result = parse_list_page(page(KEY, token="next"))
    assert result.next_token == "next"
    [obj] = result.objects
    assert obj.key == KEY
    assert obj.size == 42
    assert obj.etag == "abc123"
    assert obj.last_modified == datetime(2026, 12, 2, 1, 12, 51, tzinfo=UTC)


def test_a_last_page_has_no_token() -> None:
    assert parse_list_page(page(KEY)).next_token is None


def test_an_empty_listing_is_valid() -> None:
    result = parse_list_page(page())
    assert result.objects == []


def test_a_document_that_is_not_a_listing_is_rejected() -> None:
    with pytest.raises(ValueError, match="Not an S3 listing"):
        parse_list_page("<Error><Code>AccessDenied</Code></Error>")


def test_text_that_is_not_xml_is_rejected() -> None:
    with pytest.raises(ValueError, match="Not an S3 listing"):
        parse_list_page("<html>")


def test_an_entry_missing_a_field_is_rejected() -> None:
    xml = "<ListBucketResult><Contents><Key>k</Key></Contents></ListBucketResult>"
    with pytest.raises(ValueError, match="Malformed"):
        parse_list_page(xml)


async def test_listing_follows_continuation_tokens() -> None:
    seen: list[dict[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        query = parse_qs(request.url.query.decode())
        seen.append(query)
        if "continuation-token" not in query:
            return httpx.Response(200, text=page("a", token="t1"))
        return httpx.Response(200, text=page("b"))

    async with client(httpx.MockTransport(handler)) as http:
        objects = await list_objects(http, "GOES-R/")

    assert [obj.key for obj in objects] == ["a", "b"]
    assert seen[0]["list-type"] == ["2"]
    assert seen[0]["prefix"] == ["GOES-R/"]
    assert seen[1]["continuation-token"] == ["t1"]


async def test_listing_stops_when_the_archive_never_ends_the_list() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=page("a", token="again"))

    async with client(httpx.MockTransport(handler)) as http:
        with pytest.raises(ValueError, match="more than"):
            await list_objects(http, "p/")


async def test_listing_raises_on_an_http_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    async with client(httpx.MockTransport(handler)) as http:
        with pytest.raises(httpx.HTTPStatusError):
            await list_objects(http, "p/")


async def test_listing_rejects_an_oversized_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(s3_archive, "MAX_PAGE_BYTES", 10)

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=page("a"))

    async with client(httpx.MockTransport(handler)) as http:
        with pytest.raises(ValueError, match="size limit"):
            await list_objects(http, "p/")


async def test_download_writes_the_bytes_and_rewinds() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"hello world")

    buffer = io.BytesIO()
    async with client(httpx.MockTransport(handler)) as http:
        written = await download_to_file(http, "https://x/y", buffer, 100)

    assert written == 11
    assert buffer.read() == b"hello world"


async def test_download_refuses_a_declared_size_over_the_limit() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 50, headers={"content-length": "50"})

    async with client(httpx.MockTransport(handler)) as http:
        with pytest.raises(ValueError, match="size limit"):
            await download_to_file(http, "https://x/y", io.BytesIO(), 10)


async def test_download_stops_streaming_past_the_limit() -> None:
    async def body() -> AsyncIterator[bytes]:
        yield b"x" * 8
        yield b"x" * 8

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body())

    async with client(httpx.MockTransport(handler)) as http:
        with pytest.raises(ValueError, match="size limit"):
            await download_to_file(http, "https://x/y", io.BytesIO(), 10)


async def test_download_raises_on_an_http_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    async with client(httpx.MockTransport(handler)) as http:
        with pytest.raises(httpx.HTTPStatusError):
            await download_to_file(http, "https://x/y", io.BytesIO(), 10)
