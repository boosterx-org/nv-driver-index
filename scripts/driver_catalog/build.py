"""Coordinate official discovery, merge verified history and emit catalogs."""

import concurrent.futures
import datetime as dt

from .http import require
from .nvidia import CATALOG_RESULT_LIMIT, discover, iso_date, lookup, normalize_details_url, supported_products
from .packages import parse_url, probe, reduced
from .storage import MANIFEST_FILENAME, digest, encode, write_catalogs
from .validate import validate_directory, validate_products

CATALOG_WORKERS = 4
PACKAGE_WORKERS = 6
CATALOG_TITLE = "NVIDIA Driver Catalog"
REPORT_FILENAME = "report.json"
SUMMARY_FILENAME = "summary.md"
RELEASE_METADATA_FIELDS = (
    "release_date", "release_date_raw", "metadata_source", "nvidia_download_id", "details_url",
)


def collect_entry(info, source, support_sets):
    row = parse_url(info.get("DownloadURL", ""), info.get("Version"))
    if row is None:
        return None
    support = supported_products(info.get("series"))
    require(support, f"Missing official supported products: {row['key']}")
    support_id = digest(encode(support))
    support_sets[support_id] = support
    date = iso_date(info.get("ReleaseDateTime"))
    download_id = info.get("ID", "")
    require(str(download_id).isdecimal(), f"Missing release ID: {row['key']}")
    details_url = normalize_details_url(info.get("DetailsURL"), download_id)
    require(details_url is not None, f"Details ID mismatch: {row['key']}")
    return {**row, "release_date": date, "release_date_raw": info.get("ReleaseDateTime", ""),
            "nvidia_download_id": str(download_id), "details_url": details_url,
            "metadata_source": source, "support_set": support_id}


def build(output, previous=None):
    report = {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "validated": False,
              "catalog_failures": [], "unconfirmed_packages": [], "queries_at_limit": []}
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        _build(output, previous, report)
        report["validated"] = True
    finally:
        (output.parent / REPORT_FILENAME).write_bytes(encode(report))
        lines = [f"# {CATALOG_TITLE}", "", f"Validation: {'passed' if report['validated'] else 'failed'}",
                 f"Packages: {report.get('package_records', 0)}", f"Reduced (-g): {report.get('reduced_packages', 0)}",
                 f"Failed catalog queries: {len(report['catalog_failures'])}",
                 f"Unconfirmed packages: {len(report['unconfirmed_packages'])}", "",
                 "Scope: GeForce, Windows 10/11 x64, DCH. No PCI/SUBSYS support is inferred.",
                 f"Queries use one representative per NVIDIA product series/OS, at most {CATALOG_RESULT_LIMIT} releases each.",
                 "This is not a guarantee of complete NVIDIA historical coverage."]
        (output.parent / SUMMARY_FILENAME).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _build(output, previous, report):
    rows, support_sets = {}, {}
    if previous and (previous / MANIFEST_FILENAME).exists():
        old = validate_directory(previous)
        rows = {row["key"]: row for row in old["packages"]}
        support_sets.update(old["support_sets"])
    discovery_url, products, jobs = discover()
    validate_products(products)
    report["catalog_queries"] = len(jobs)
    candidates = {}
    successful = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=CATALOG_WORKERS) as pool:
        for number, result in enumerate(pool.map(lookup, jobs), 1):
            print(f"NVIDIA catalogs: {number}/{len(jobs)}", flush=True)
            if result["error"]:
                report["catalog_failures"].append({"url": result["url"], "error": result["error"]})
                continue
            successful += 1
            if result["at_limit"]:
                report["queries_at_limit"].append(result["url"])
            for info in result["entries"]:
                row = collect_entry(info, result["url"], support_sets)
                if row is None:
                    continue
                existing = rows.get(row["key"]) or candidates.get(row["key"])
                if existing:
                    require(not existing["release_date"] or not row["release_date"]
                            or existing["release_date"] == row["release_date"], f"Conflicting release date: {row['key']}")
                    require(existing["support_set"] == row["support_set"], f"Conflicting support list: {row['key']}")
                    if not existing["release_date"] and row["release_date"]:
                        for field in RELEASE_METADATA_FIELDS:
                            existing[field] = row[field]
                else:
                    candidates[row["key"]] = row
    require(successful and (rows or candidates), "No usable official metadata; refusing empty publication")
    # Initial bootstrap requires all discovery queries; partial results must not look complete.
    # Later failures retain verified history and are prominently reported.
    require(rows or not report["catalog_failures"], "Incomplete bootstrap: retry failed catalog queries before publishing")
    with concurrent.futures.ThreadPoolExecutor(max_workers=PACKAGE_WORKERS) as pool:
        for row, error in pool.map(probe, candidates.values()):
            if row:
                rows[row["key"]] = row
            else:
                report["unconfirmed_packages"].append(error)
        variants = [reduced(row) for row in rows.values() if row["bundle"] == "full" and row["key"] + "-g" not in rows]
        for row, error in pool.map(probe, variants):
            if row:
                rows[row["key"]] = row
            else:
                report["unconfirmed_packages"].append(error)
    require(rows, "No verified packages")
    for row in rows.values():
        if row["bundle"] == "reduced":
            parent = rows[row["compatibility_source_key"]]
            for field in RELEASE_METADATA_FIELDS:
                row[field] = parent[field]
    manifest = write_catalogs(output, list(rows.values()), support_sets, products, discovery_url)
    validate_directory(output, previous)
    report.update(package_records=len(rows), reduced_packages=sum(row["bundle"] == "reduced" for row in rows.values()),
                  packages_with_date=sum(bool(row["release_date"]) for row in rows.values()),
                  file_bytes={name: record["bytes"] for name, record in manifest["files"].items()})
