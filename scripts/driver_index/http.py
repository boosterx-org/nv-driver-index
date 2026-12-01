"""Bounded HTTP transport shared by official metadata and CDN checks."""

import json
import time
import urllib.error
import urllib.parse
import urllib.request

# RFC 9110 §10.1.5: product/version identifies the client.
# https://www.rfc-editor.org/rfc/rfc9110.html#section-10.1.5
USER_AGENT = "NVIDIA-Driver-Index/1.0"
MAX_BYTES = 32 * 1024 * 1024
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


def request(url, method="GET", timeout=DEFAULT_TIMEOUT_SECONDS):
    parsed = urllib.parse.urlsplit(url)
    require(parsed.scheme == "https" and parsed.netloc in HOSTS, "Untrusted HTTP origin")
    failure: OSError | None = None
    for attempt in range(REQUEST_ATTEMPTS):
        try:
            req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT})
            with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as response:
                body = b"" if method == "HEAD" else response.read(MAX_BYTES + 1)
                require(len(body) <= MAX_BYTES, "HTTP response exceeds 32 MiB")
                return response.status, response.headers, body
        except urllib.error.HTTPError as error:
            if error.code not in RETRYABLE_STATUS_CODES:
                return error.code, error.headers, b""
            failure = error
            # Do not keep hitting a service that asked for a long cooldown.
            retry_after = error.headers.get("Retry-After", "")
            if retry_after.isdecimal() and int(retry_after) > MAX_RETRY_DELAY_SECONDS:
                raise RuntimeError(f"Server requested cooldown: {url}") from error
        except OSError as error:
            failure = error
            retry_after = ""
        if attempt < REQUEST_ATTEMPTS - 1:
            time.sleep(max(MIN_RETRY_DELAY_SECONDS, int(retry_after))
                       if retry_after.isdecimal() else MIN_RETRY_DELAY_SECONDS)
    raise RuntimeError(f"Request failed: {url}: {failure}") from failure


def fetch_json(url, timeout=DEFAULT_TIMEOUT_SECONDS):
    status, _, body = request(url, timeout=timeout)
    require(status == 200, f"HTTP {status}: {url}")
    return json.loads(body)
