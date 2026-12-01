"""Package identity, reduced variants and HEAD-only availability checks."""

import re
import urllib.parse

from .http import request, require

REDUCED_DOWNLOAD_HOST = "international-gfe.download.nvidia.com"
DOWNLOAD_HOSTS = {"us.download.nvidia.com", "international.download.nvidia.com", REDUCED_DOWNLOAD_HOST}
MIN_PACKAGE_BYTES = 1_000_000
EXECUTABLE_CONTENT_TYPES = {
    "application/octet-stream", "application/x-msdownload", "application/vnd.microsoft.portable-executable",
}
PATTERN = re.compile(
    r"(?P<version>\d{3}\.\d{2})-(?P<platform>desktop|notebook)-"
    r"(?P<os>win10(?:-win11)?)-64bit-international(?P<studio>-nsd)?-dch-whql(?P<reduced>-g)?"
)


def parse_url(url, version):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in DOWNLOAD_HOSTS or parsed.query or parsed.fragment:
        return None
    key = parsed.path.rsplit("/", 1)[-1].removesuffix(".exe")
    match = PATTERN.fullmatch(key)
    if not match or match["version"] != version or parsed.path != f"/Windows/{version}/{key}.exe":
        return None
    if match["reduced"] and parsed.netloc != REDUCED_DOWNLOAD_HOST:
        return None
    return {"key": key, "version": version, "platform": match["platform"],
            "channel": "studio" if match["studio"] else "game-ready",
            "bundle": "reduced" if match["reduced"] else "full", "architecture": "x64",
            "windows": ["10", "11"] if match["os"] == "win10-win11" else ["10"], "download_url": url}


def reduced(row):
    require(row["bundle"] == "full" and row["key"].endswith("-dch-whql"), "Already reduced or unsupported package")
    key = row["key"] + "-g"
    return {**row, "key": key, "bundle": "reduced", "compatibility_source_key": row["key"],
            "download_url": f"https://{REDUCED_DOWNLOAD_HOST}/Windows/{row['version']}/{key}.exe"}


def probe(row):
    try:
        status, headers, _ = request(row["download_url"], "HEAD")
        size = int(headers.get("Content-Length", "0"))
        media = headers.get("Content-Type", "").lower().split(";", 1)[0].strip()
        if status != 200 or size <= MIN_PACKAGE_BYTES or media not in EXECUTABLE_CONTENT_TYPES:
            return None, {"key": row["key"], "status": status, "bytes": size, "content_type": media}
        return {**row, "download_bytes": size, "availability": {"method": "HEAD", "status": 200}}, None
    except (ValueError, RuntimeError) as error:
        return None, {"key": row["key"], "error": str(error)}
