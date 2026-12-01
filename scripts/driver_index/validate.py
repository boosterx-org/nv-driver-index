"""Offline validation of generated artifacts and publication regression guards."""

from .http import require
from .nvidia import CATALOG, PRODUCT_METADATA_ENDPOINT, iso_date, normalize_details_url
from .packages import MIN_PACKAGE_BYTES, parse_url
from .storage import CHANNELS, PLATFORMS, SCHEMA_VERSION, digest, encode, read

MAX_CATALOG_RECORDS = 10_000
REDUCED_SHARED_FIELDS = (
    "support_set", "release_date", "release_date_raw", "version", "channel", "platform",
    "metadata_source", "nvidia_download_id", "details_url",
)
CATALOG_FILES = {"index-all.json"} | {
    f"index-{platform}-{channel}.json"
    for platform in PLATFORMS for channel in CHANNELS
}


def validate_catalog(catalog):
    require(catalog.get("schema_version") == SCHEMA_VERSION, "Unknown catalog schema")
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
    manifest = read(directory / "manifest.json")
    require(manifest.get("schema_version") == SCHEMA_VERSION and manifest.get("source_kind") == "nvidia-official", "Invalid manifest schema/source")
    require(set(manifest.get("files", {})) == CATALOG_FILES | {"products.json"}, "Unexpected manifest files")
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
            require(value.get("source_url", "").startswith(PRODUCT_METADATA_ENDPOINT), "Untrusted products source")
            require(isinstance(value.get("products"), dict) and value["products"], "Missing product catalog")
    combined = catalogs["index-all.json"]
    rows = {row["key"]: row for row in combined["packages"]}
    require(rows and manifest.get("package_records") == len(rows), "Empty index or incorrect count")
    require(combined.get("products") == read(directory / "products.json")["products"], "Combined products differ")
    shard_keys = set()
    for name, shard in catalogs.items():
        if name == "index-all.json":
            continue
        for row in shard["packages"]:
            require(row == rows.get(row["key"]), f"Shard differs from all: {name}")
            require(name == f"index-{row['platform']}-{row['channel']}.json", f"Incorrect shard: {name}")
            require(shard["support_sets"][row["support_set"]] == combined["support_sets"][row["support_set"]], "Shard support mismatch")
            require(row["key"] not in shard_keys, "Package appears in multiple shards")
            shard_keys.add(row["key"])
    require(shard_keys == set(rows), "Shards do not cover the combined index")
    if previous and (previous / "manifest.json").exists():
        old = validate_directory(previous)
        for row in old["packages"]:
            require(row["key"] in rows, f"Published package disappeared: {row['key']}")
            if row["release_date"]:
                require(rows[row["key"]]["release_date"] == row["release_date"], f"Published date changed: {row['key']}")
    print(f"Validated {len(rows)} packages and {len(combined['support_sets'])} support sets", flush=True)
    return combined
