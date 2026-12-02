"""Offline validation of generated artifacts and publication regression guards."""

from .http import require
from .nvidia import CATALOG, PRODUCT_METADATA_ENDPOINT, WINDOWS_OS_IDS, iso_date, normalize_details_url
from .packages import MIN_PACKAGE_BYTES, parse_url
from .storage import (
    ALL_CATALOG_FILENAME, CATALOG_FILES, MANIFEST_FILENAME, PRODUCTS_FILENAME,
    SCHEMA_VERSION, SHARD_FILENAMES, digest, encode, read,
)

MAX_CATALOG_RECORDS = 10_000
MAX_PRODUCT_RECORDS = 100_000
MAX_PRODUCT_LABEL_CHARS = 4096
REDUCED_SHARED_FIELDS = (
    "support_set", "release_date", "release_date_raw", "version", "channel", "platform",
    "metadata_source", "nvidia_download_id", "details_url",
)


def validate_schema(document):
    require(isinstance(document, dict)
            and type(document.get("schema_version")) is int
            and document["schema_version"] == SCHEMA_VERSION,
            "Unsupported schema_version")


def validate_products(products):
    require(isinstance(products, dict) and 0 < len(products) <= MAX_PRODUCT_RECORDS,
            "Invalid product catalog")
    for key, product in products.items():
        require(isinstance(product, dict), "Invalid product record")
        require(all(type(product.get(field)) is int and product[field] > 0
                    for field in ("product_id", "series_id", "os_id")), "Invalid product identifier")
        require(product["os_id"] in WINDOWS_OS_IDS, "Unsupported product operating system")
        require(key == f"{product['product_id']}-{product['os_id']}", "Product key mismatch")
        label = product.get("label")
        require(isinstance(label, str) and label.strip() and len(label) <= MAX_PRODUCT_LABEL_CHARS,
                "Invalid product label")


def validate_catalog(catalog):
    validate_schema(catalog)
    rows, support_sets = catalog.get("packages"), catalog.get("support_sets")
    require(isinstance(rows, list) and isinstance(support_sets, dict), "Invalid catalog structure")
    require(len(rows) <= MAX_CATALOG_RECORDS and len(support_sets) <= MAX_CATALOG_RECORDS, "Catalog record limit exceeded")
    keys = set()
    for key, groups in support_sets.items():
        require(key == digest(encode(groups)), "Support-set checksum mismatch")
        require(isinstance(groups, list) and groups, "Missing supported products")
        for group in groups:
            require(isinstance(group.get("series"), str) and group["series"], "Invalid support series")
            require(isinstance(group.get("products"), list) and group["products"], "Missing support models")
            require(all(isinstance(name, str) and name for name in group["products"]), "Invalid support model")
    for row in rows:
        key = row.get("key")
        require(isinstance(key, str) and key not in keys, f"Invalid/duplicate package: {key}")
        keys.add(key)
        parsed = parse_url(row.get("download_url", ""), row.get("version"))
        require(parsed is not None, f"Invalid download URL: {key}")
        require(all(row.get(field) == value for field, value in parsed.items()), f"Package metadata mismatch: {key}")
        require(row.get("support_set") in support_sets, f"Unknown support set: {key}")
        require(row.get("release_date") == iso_date(row.get("release_date_raw")), f"Invalid release date: {key}")
        source = row.get("metadata_source", "")
        require(source.startswith(CATALOG + "?func=DriverManualLookup&"), f"Untrusted metadata source: {key}")
        require(str(row.get("nvidia_download_id", "")).isdecimal(), f"Missing NVIDIA download ID: {key}")
        details_url = normalize_details_url(row.get("details_url"), row["nvidia_download_id"])
        require(details_url is not None and row.get("details_url") == details_url, f"Details ID mismatch: {key}")
        require(row.get("availability") == {"method": "HEAD", "status": 200}, f"Missing HEAD verification: {key}")
        require(type(row.get("download_bytes")) is int and row["download_bytes"] > MIN_PACKAGE_BYTES, f"Invalid download size: {key}")
    by_key = {row["key"]: row for row in rows}
    for row in rows:
        if row["bundle"] == "reduced":
            parent = by_key.get(row.get("compatibility_source_key"))
            require(parent is not None and parent["key"] + "-g" == row["key"], f"Invalid reduced source: {row['key']}")
            require(all(parent.get(field) == row.get(field) for field in REDUCED_SHARED_FIELDS), f"Reduced metadata mismatch: {row['key']}")
    return by_key


def validate_directory(directory, previous=None):
    manifest = read(directory / MANIFEST_FILENAME)
    validate_schema(manifest)
    require(manifest.get("source_kind") == "nvidia-official", "Invalid manifest source")
    require(set(manifest.get("files", {})) == CATALOG_FILES | {PRODUCTS_FILENAME}, "Unexpected manifest files")
    catalogs = {}
    for name, record in manifest["files"].items():
        path = directory / name
        value = read(path)
        body = path.read_bytes()
        require(record == {"bytes": len(body), "sha256": digest(body)}, f"File checksum/size mismatch: {name}")
        if name in CATALOG_FILES:
            validate_catalog(value)
            catalogs[name] = value
        else:
            validate_schema(value)
            require(value.get("source_url", "").startswith(PRODUCT_METADATA_ENDPOINT), "Untrusted products source")
            validate_products(value.get("products"))
    combined = catalogs[ALL_CATALOG_FILENAME]
    rows = {row["key"]: row for row in combined["packages"]}
    require(rows and manifest.get("package_records") == len(rows), "Empty catalog or incorrect package count")
    require(combined.get("products") == read(directory / PRODUCTS_FILENAME)["products"], "Combined products differ")
    shard_keys = set()
    for name, shard in catalogs.items():
        if name == ALL_CATALOG_FILENAME:
            continue
        for row in shard["packages"]:
            require(row == rows.get(row["key"]), f"Shard differs from all: {name}")
            require(name == SHARD_FILENAMES[(row['platform'], row['channel'])], f"Incorrect shard: {name}")
            require(shard["support_sets"][row["support_set"]] == combined["support_sets"][row["support_set"]], "Shard support mismatch")
            require(row["key"] not in shard_keys, "Package appears in multiple shards")
            shard_keys.add(row["key"])
    require(shard_keys == set(rows), "Shards do not cover the combined catalog")
    if previous and (previous / MANIFEST_FILENAME).exists():
        old = validate_directory(previous)
        for row in old["packages"]:
            require(row["key"] in rows, f"Published package disappeared: {row['key']}")
            if row["release_date"]:
                require(rows[row["key"]]["release_date"] == row["release_date"], f"Published date changed: {row['key']}")
    print(f"Validated {len(rows)} packages and {len(combined['support_sets'])} support sets", flush=True)
    return combined
