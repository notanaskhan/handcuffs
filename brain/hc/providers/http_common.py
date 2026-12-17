"""Checks shared by the HTTP provider adapters (F084; reused by F085/F086): base URL, API key, client
settings, response limits and error mapping. The streaming loop itself lives in `http_stream`.

Every error message here is a fixed string or names only an env variable or a status number: never a key,
a URL, a response body or `str()` of a library exception. Messages are raised by the adapter's boundary
as fresh `ProviderError`s, so nothing chains back to frames that held a key.

httpx 0.29.0 (pinned): https://www.python-httpx.org/api/ (AsyncClient, Timeout, follow_redirects,
trust_env), https://www.python-httpx.org/exceptions/ (exception classes), release notes:
https://github.com/encode/httpx/releases/tag/0.29.0

Connection limits and the pool timeout (F090, ADR 0010; checked 2026-12-17 against httpx 0.29.0):
`httpx.Limits(max_connections, max_keepalive_connections, keepalive_expiry)`
(https://www.python-httpx.org/advanced/resource-limits/) and `httpx.Timeout(..., pool=)`, the longest wait
for a free connection, raising `httpx.PoolTimeout` (https://www.python-httpx.org/advanced/timeouts/).
HTTP/1.1 only (`http2=False`): `h2` isn't a pinned dependency.
"""

import base64
import json
import os
import re
from collections.abc import Callable

import httpx

from hc.providers.base import MAX_IMAGE_BYTES, MAX_IMAGES, ProviderError, check_timeout

__all__ = [
    "CLIENT_CLOSED",
    "LIMITS",
    "MAX_ERROR_BODY",
    "MAX_EVENTS_PER_FEED",
    "MAX_IMAGES",
    "MAX_IMAGE_BYTES",
    "POOL_TIMEOUT_S",
    "READ_SLICE",
    "auth_headers",
    "check_base_url",
    "check_connection",
    "check_encoding",
    "check_key_env",
    "code_suffix",
    "content_type_ok",
    "endpoint",
    "new_client",
    "png_base64",
    "png_data_url",
    "read_key",
    "request_timeout",
    "status_message",
    "transport_message",
]

READ_SLICE = 65_536  # bytes fed to the SSE parser at a time
MAX_EVENTS_PER_FEED = 1_000
MAX_ERROR_BODY = 4_096
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_KEY_ENV = re.compile(r"HC_[A-Z0-9_]{1,60}")
_KEY_CHARS = re.compile(r"[\x21-\x7e]+")  # printable ASCII without spaces: safe in a header

BAD_URL = "base URL must be https://, or http:// to localhost, 127.0.0.1 or [::1]"
URL_PARTS = "base URL must not carry credentials, a query or a fragment"
BAD_KEY = "API key in {env} has invalid characters"
MISSING_KEY = "API key missing (set {env})"  # no "key:" shape, so stream_turn's scrubber keeps it
CONTENT_TYPE = "unexpected content type"
CONTENT_ENCODING = "unexpected content encoding"
_PLAIN_ENCODINGS = frozenset({"", "identity"})
CLIENT_CLOSED = "provider connection closed"

# Four connections at most; two kept alive for 30 s, which covers a push-to-talk utterance between the warm
# (on PTT down) and the turn (on the final transcript). A fifth concurrent request waits POOL_TIMEOUT_S,
# then fails like any timeout ("timed out").
LIMITS = httpx.Limits(max_connections=4, max_keepalive_connections=2, keepalive_expiry=30.0)
POOL_TIMEOUT_S = 2.0


def check_base_url(base_url: str) -> tuple[httpx.URL, bool]:
    """The parsed URL and whether it is local. Hosts are matched exactly: `localhost.evil.com` is remote."""
    if not isinstance(base_url, str):
        raise TypeError("base_url must be a string")
    bad = False
    try:
        url = httpx.URL(base_url)
    except httpx.InvalidURL, ValueError, TypeError:
        bad = True
    if bad:
        raise ProviderError(BAD_URL)
    if url.userinfo or url.query or url.fragment or "@" in base_url:
        raise ProviderError(URL_PARTS)
    local = url.host in LOCAL_HOSTS
    if not url.host or url.scheme not in ("https", "http") or (url.scheme == "http" and not local):
        raise ProviderError(BAD_URL)
    return url, local


def check_connection(base_url: str, key_env: str, connect_s: float, read_s: float, total_s: float,
                     send_key_locally: bool) -> None:  # fmt: skip
    """The config fields every HTTP adapter shares, checked at construction."""
    check_key_env(key_env)
    check_base_url(base_url)
    for value, name in ((connect_s, "connect_s"), (read_s, "read_s"), (total_s, "total_s")):
        check_timeout(value, name)
    if type(send_key_locally) is not bool:
        raise TypeError("send_key_locally must be a bool")


def endpoint(url: httpx.URL, path: str) -> httpx.URL:
    """`{base}/{path}` whether or not the base ends in a slash. Built from the base's encoded path, so an
    encoded `%3F` or `%23` in a base URL stays in the path (F089 security review: decoding it made httpx
    refuse the URL)."""
    raw = url.raw_path.decode("ascii").rstrip("/") + "/" + path
    return url.copy_with(raw_path=raw.encode("ascii"))


def check_key_env(name: str) -> str:
    if not isinstance(name, str):
        raise TypeError("key_env must be a string")
    if not _KEY_ENV.fullmatch(name):
        raise ValueError("key_env must look like HC_SOMETHING (A-Z, 0-9, _; at most 63 characters)")
    return name


def read_key(env: str, *, required: bool) -> tuple[str | None, str | None]:
    """(key, None) or (None, error message). Returning the error instead of raising keeps the key out of
    any traceback. An empty or blank value is missing; surrounding spaces and tabs are trimmed, but CR, LF
    or any other control or non-ASCII character makes the key invalid (it would go into a header)."""
    value = os.environ.get(env, "").strip(" \t")
    if not value:
        return None, MISSING_KEY.format(env=env) if required else None
    if not _KEY_CHARS.fullmatch(value):
        return None, BAD_KEY.format(env=env)
    return value, None


def auth_headers(env: str, *, local: bool, send_key_locally: bool, header: str,
                 prefix: str = "") -> tuple[dict[str, str], str | None]:  # fmt: skip
    """`{header: prefix + key}`, or no header for a local URL (unless opted in), or an error message.
    The key is required only for a remote URL."""
    if local and not send_key_locally:
        return {}, None
    key, problem = read_key(env, required=not local)
    return ({header: prefix + key} if key is not None else {}), problem


def request_timeout(connect_s: float, read_s: float) -> httpx.Timeout:
    """One request's timeouts: the route's connect and read (write too), and the fixed pool wait."""
    return httpx.Timeout(read_s, connect=connect_s, pool=POOL_TIMEOUT_S)


def new_client(connect_s: float, read_s: float, *,
               transport: httpx.AsyncHTTPTransport | None = None) -> httpx.AsyncClient:  # fmt: skip
    """No redirects; no proxy variables or .netrc from the environment (trust_env=False); HTTP/1.1 with
    explicit LIMITS. `transport` is only ever a pool-built uds transport with the same limits (F090)."""
    return httpx.AsyncClient(timeout=request_timeout(connect_s, read_s), follow_redirects=False,
                             trust_env=False, http2=False, limits=LIMITS, transport=transport)  # fmt: skip


def check_encoding(response: httpx.Response) -> None:
    """Refuse any body that isn't sent as identity, before a byte of it is read. `Accept-Encoding:
    identity` is only a request: a server may still send gzip, and httpx would inflate it inside
    `aiter_bytes()`, ahead of every size limit (a ~200 KB body can inflate to hundreds of MiB)."""
    for header in response.headers.get_list("content-encoding"):
        if any(token.strip().lower() not in _PLAIN_ENCODINGS for token in header.split(",")):
            raise ProviderError(CONTENT_ENCODING)


def content_type_ok(response: httpx.Response) -> bool:
    kind = str(response.headers.get("content-type", ""))
    return kind.split(";", 1)[0].strip().lower() == "text/event-stream"


def code_suffix(body: bytes) -> str | None:
    """`code N` when the error body's `error.code` is a plain int (OpenAI-compatible servers)."""
    code = error_code(body)
    return f"code {code}" if code is not None else None


async def status_message(response: httpx.Response,
                         describe: Callable[[bytes], str | None] = code_suffix) -> str:  # fmt: skip
    """`HTTP <status>`, plus `(<detail>)` when `describe` finds a safe, fixed-vocabulary detail in the body
    (never body text). Reads at most 4 KiB, and only from an uncompressed body (`check_encoding`)."""
    check_encoding(response)
    body = bytearray()
    async for piece in response.aiter_bytes():
        body += piece[: MAX_ERROR_BODY - len(body)]
        if len(body) >= MAX_ERROR_BODY:
            break
    detail = describe(bytes(body))
    suffix = f" ({detail})" if detail is not None else ""
    return f"HTTP {response.status_code}{suffix}"


def error_code(body: bytes | object) -> int | None:
    """`error.code` from a JSON body or an already-decoded object, only when it is a plain int."""
    obj = body
    if isinstance(body, bytes):
        try:
            obj = json.loads(body)
        except ValueError, RecursionError:
            return None
    error = obj.get("error") if isinstance(obj, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return code if type(code) is int else None


_TRANSPORT: tuple[tuple[type[Exception], str], ...] = (
    (httpx.TimeoutException, "timed out"),
    (httpx.ConnectError, "connect failed"),
    (httpx.ProxyError, "proxy error"),
    (httpx.ProtocolError, "protocol error"),
    (httpx.NetworkError, "network error"),
    (httpx.DecodingError, "decoding error"),
)


def transport_message(err: Exception) -> str:
    """A fixed message chosen by the exception's class; `str(err)` is never used."""
    for kind, message in _TRANSPORT:
        if isinstance(err, kind):
            return message
    return (
        "request failed"
        if isinstance(err, httpx.HTTPError | httpx.StreamError)
        else "provider request failed"
    )


def png_base64(image: bytes) -> str:
    """The one place images are encoded: standard base64 of the PNG bytes, as ASCII text."""
    return base64.b64encode(image).decode("ascii")


def png_data_url(image: bytes) -> str:
    """A base64 PNG data URL (OpenAI `image_url` content part)."""
    return "data:image/png;base64," + png_base64(image)
