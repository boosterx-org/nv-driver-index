"""Deterministic catalogs, deduplicated support sets and manifest checksums."""

import hashlib

from .http import MAX_BYTES, require
from .json_codec import decode, encode

SCHEMA_VERSION = 1
PLATFORMS = ("desktop", "notebook")
CHANNELS = ("game-ready", "studio")
MANIFEST_FILENAME = "manifest.json"
ALL_CATALOG_FILENAME = "catalog/all.json"
PRODUCTS_FILENAME = "products.json"
SHARD_FILENAMES = {
    (platform, channel): f"catalog/{platform}/{channel}.json"
    for platform in PLATFORMS for channel in CHANNELS
}
CATALOG_FILES = {ALL_CATALOG_FILENAME, *SHARD_FILENAMES.values()}


def digest(body):
    return hashlib.sha256(body).hexdigest()


def read(path):
    require(not path.is_symlink() and path.stat().st_size <= MAX_BYTES, f"Invalid JSON file: {path}")
    return decode(path.read_bytes())


def catalog(rows, support_sets):
    used = {row["support_set"] for row in rows}
    return {"schema_version": SCHEMA_VERSION, "packages": rows,
            "support_sets": {key: support_sets[key] for key in sorted(used)}}


def write_catalogs(directory, rows, support_sets, products, discovery_url):
    directory.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda row: row["key"])
    combined = {**catalog(rows, support_sets), "products": products, "product_source": discovery_url}
    files = {ALL_CATALOG_FILENAME: combined,
             PRODUCTS_FILENAME: {"schema_version": SCHEMA_VERSION, "products": products, "source_url": discovery_url}}
    for (platform, channel), name in SHARD_FILENAMES.items():
        subset = [row for row in rows if row["platform"] == platform and row["channel"] == channel]
        files[name] = catalog(subset, support_sets)
    manifest = {"schema_version": SCHEMA_VERSION, "source_kind": "nvidia-official",
                "scope": "GeForce Windows 10/11 x64 DCH; full and verified reduced packages",
                "package_records": len(rows), "files": {}}
    for name, value in sorted(files.items()):
        body = encode(value)
        require(len(body) <= MAX_BYTES, f"Catalog exceeds 32 MiB: {name}")
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        manifest["files"][name] = {"sha256": digest(body), "bytes": len(body)}
    (directory / MANIFEST_FILENAME).write_bytes(encode(manifest))
    return manifest
