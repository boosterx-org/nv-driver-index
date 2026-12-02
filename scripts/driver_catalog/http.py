"""Bounded HTTP transport shared by official metadata and CDN checks."""

import datetime as dt
import gzip
import io
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from email.utils import parsedate_to_datetime

from .json_codec import decode

# RFC 9110 §10.1.5: product/version identifies the client.
# https://www.rfc-editor.org/rfc/rfc9110.html#section-10.1.5
USER_AGENT = "NVIDIA-Driver-Catalog/1.0"
MAX_BYTES = 32 * 1024 * 1024
CONTENT_ENCODING = "gzip"
DEFAULT_TIMEOUT_SECONDS = 20
REQUEST_ATTEMPTS = 2
MIN_RETRY_DELAY_SECONDS = 2
MAX_RETRY_DELAY_SECONDS = 60
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
HOSTS = {
    "gfwsl.geforce.com", "us.download.nvidia.com",
    "international.download.nvidia.com", "international-gfe.download.nvidia.com",
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def require(condition, message):
    if not condition:
        raise ValueError(message)


def retry_delay(value, now=None):
    """RFC 9110 §10.2.3: delay-seconds or HTTP-date, including obsolete forms."""
    if value.isascii() and value.isdecimal():
        digits = value.lstrip("0") or "0"
        # A long decimal value exceeds the retry budget; avoid unbounded int parsing.
        if len(digits) > len(str(MAX_RETRY_DELAY_SECONDS)):
            return MAX_RETRY_DELAY_SECONDS + 1
        return int(digits)
    try:
        deadline = parsedate_to_datetime(value)
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=dt.timezone.utc)
        now = now or dt.datetime.now(dt.timezone.utc)
        return max(0, (deadline - now).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


def read_body(response, method):
    if method == "HEAD":
        return b""
    body = response.read(MAX_BYTES + 1)
    require(len(body) <= MAX_BYTES, "HTTP response exceeds 32 MiB")
    encoding = response.headers.get("Content-Encoding", "identity").strip().lower() or "identity"
    if encoding == CONTENT_ENCODING:
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as compressed:
                body = compressed.read(MAX_BYTES + 1)
        except (OSError, EOFError, zlib.error) as error:
            raise ValueError("Invalid gzip response") from error
        require(len(body) <= MAX_BYTES, "Decompressed HTTP response exceeds 32 MiB")
    else:
        require(encoding == "identity", "Unsupported HTTP content encoding")
    return body


def request(url, method="GET", timeout=DEFAULT_TIMEOUT_SECONDS):
    parsed = urllib.parse.urlsplit(url)
    require(parsed.scheme == "https" and parsed.netloc in HOSTS, "Untrusted HTTP origin")
    failure: OSError | None = None
    for attempt in range(REQUEST_ATTEMPTS):
        try:
            headers = {"User-Agent": USER_AGENT}
            if method == "GET":
                headers["Accept-Encoding"] = CONTENT_ENCODING
            req = urllib.request.Request(url, method=method, headers=headers)
            with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as response:
                body = read_body(response, method)
                return response.status, response.headers, body
        except urllib.error.HTTPError as error:
            try:
                if error.code not in RETRYABLE_STATUS_CODES:
                    return error.code, error.headers, b""
                failure = error
                # Do not keep hitting a service that asked for a long cooldown.
                delay = retry_delay(error.headers.get("Retry-After", ""))
                if delay is not None and delay > MAX_RETRY_DELAY_SECONDS:
                    raise RuntimeError(f"Server requested cooldown: {url}") from error
            finally:
                error.close()
        except OSError as error:
            failure = error
            delay = None
        if attempt < REQUEST_ATTEMPTS - 1:
            time.sleep(max(MIN_RETRY_DELAY_SECONDS, delay or 0))
    raise RuntimeError(f"Request failed: {url}: {failure}") from failure


def fetch_json(url, timeout=DEFAULT_TIMEOUT_SECONDS):
    status, _, body = request(url, timeout=timeout)
    require(status == 200, f"HTTP {status}: {url}")
    return decode(body)
