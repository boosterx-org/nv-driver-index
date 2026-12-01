"""NVIDIA website discovery and release metadata, without third-party snapshots."""

import datetime as dt
import json
import re
import urllib.parse

from .http import fetch_json, require

PRODUCT_METADATA_ENDPOINT = "https://gfwsl.geforce.com/nvidia_web_services/controller.php?"
CATALOG = (
    "https://gfwsl.geforce.com/services_toolkit/services/com/nvidia/services/"
    "AjaxDriverService.php"
)
PRODUCT_METADATA_METHOD = "com.nvidia.services.Drivers.getMenuArrayProductOperatingSystemMetaData/"
PRODUCT_METADATA_SETTINGS = {
    "pt": "0", "pst": "0", "d2": "0", "d4": "0", "d5": "0", "driverType": "all", "sa": "1",
}
GEFORCE_PRODUCT_TYPE_ID = 1
WINDOWS_OS_IDS = {57, 135}
CATALOG_RESULT_LIMIT = 200
CATALOG_TIMEOUT_SECONDS = 60
MONTH_NUMBERS = dict(zip(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    range(1, 13),
))


def normalize_details_url(value, download_id):
    if not isinstance(value, str) or not str(download_id).isascii() or not str(download_id).isdecimal():
        return None
    parsed = urllib.parse.urlsplit(value)
    if parsed.netloc != "www.nvidia.com" or parsed.query or parsed.fragment:
        return None
    modern_path = f"/en-us/drivers/details/{download_id}/"
    legacy_path = f"/Download/driverResults.aspx/{download_id}/en-us"
    if parsed.scheme == "https" and parsed.path == modern_path:
        return value
    if parsed.scheme in {"http", "https"} and parsed.path in {legacy_path, legacy_path + "/"}:
        return urllib.parse.urlunsplit(parsed._replace(scheme="https"))
    return None


def iso_date(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"[A-Za-z]{3} ([A-Za-z]{3}) (\d{1,2}), (\d{4})", value)
    if not match:
        return None
    try:
        month, day, year = match.groups()
        date = dt.date(int(year), MONTH_NUMBERS[month], int(day))
        return date.isoformat() if 2000 <= date.year <= 2100 else None
    except (ValueError, KeyError):
        return None


def supported_products(series):
    result = []
    for group in series or []:
        names = sorted({urllib.parse.unquote(product.get("productName", ""))
                        for product in group.get("products", [])} - {""})
        name = urllib.parse.unquote(group.get("seriesname", ""))
        if name and names:
            result.append({"series": name, "products": names})
    return sorted(result, key=lambda group: group["series"])


def discover():
    url = PRODUCT_METADATA_ENDPOINT + urllib.parse.quote(
        PRODUCT_METADATA_METHOD + json.dumps(PRODUCT_METADATA_SETTINGS, separators=(",", ":")), safe="/:",
    )
    data = fetch_json(url).get("ProductNames", {})
    require(isinstance(data, dict), "NVIDIA product menu schema changed")
    products, representatives = {}, {}
    for entry in data.values():
        if not isinstance(entry, dict) or entry.get("ProductTypeID") != GEFORCE_PRODUCT_TYPE_ID:
            continue
        if entry.get("OperatingSystemID") not in WINDOWS_OS_IDS:
            continue
        series, product, os_id = (int(entry[field]) for field in
                                 ("ProductSeriesID", "ProductFamilyID", "OperatingSystemID"))
        label = entry["ProductNameMeta"]
        products[f"{product}-{os_id}"] = {"product_id": product, "series_id": series, "os_id": os_id, "label": label}
        key = (series, os_id)
        if key not in representatives or product < representatives[key]:
            representatives[key] = product
    require(products and representatives, "NVIDIA returned no GeForce Windows products")
    jobs = [(series, product, os_id) for (series, os_id), product in sorted(representatives.items())]
    return url, products, jobs


def lookup(job):
    series, product, os_id = job
    query = urllib.parse.urlencode({
        "func": "DriverManualLookup", "psid": series, "pfid": product, "osID": os_id,
        "languageCode": "1033", "beta": "0", "isWHQL": "0", "upCRD": "null",
        "dltype": "-1", "dch": "1", "sort1": "0", "numberOfResults": str(CATALOG_RESULT_LIMIT),
    })
    url = f"{CATALOG}?{query}"
    try:
        # History queries are substantially slower than menu and CDN requests.
        data = fetch_json(url, timeout=CATALOG_TIMEOUT_SECONDS)
        require(isinstance(data.get("IDS"), list), "NVIDIA release schema changed")
        entries = [item["downloadInfo"] for item in data["IDS"]
                   if isinstance(item.get("downloadInfo"), dict) and item["downloadInfo"].get("Success") == "1"]
        require(entries or str(data.get("Success")) == "0", "Invalid catalog success value")
        return {"url": url, "entries": entries, "error": None, "at_limit": len(entries) >= CATALOG_RESULT_LIMIT}
    except (ValueError, RuntimeError) as error:
        return {"url": url, "entries": [], "error": str(error), "at_limit": False}
