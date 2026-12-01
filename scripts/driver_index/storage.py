"""Deterministic catalogs, deduplicated support sets and manifest checksums."""

import hashlib
import json

from .http import MAX_BYTES, require

SCHEMA_VERSION = 1
PLATFORMS = ("desktop", "notebook")
CHANNELS = ("game-ready", "studio")


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def digest(body):
    return hashlib.sha256(body).hexdigest()


def read(path):
    require(not path.is_symlink() and path.stat().st_size <= MAX_BYTES, f"Invalid JSON file: {path}")
    return json.loads(path.read_bytes())


def catalog(rows, support_sets):
    used = {row["support_set"] for row in rows}
    return {"schema_version": SCHEMA_VERSION, "packages": rows,
            "support_sets": {key: support_sets[key] for key in sorted(used)}}


def write_catalogs(directory, rows, support_sets, products, discovery_url):
    directory.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda row: row["key"])
    combined = {**catalog(rows, support_sets), "products": products, "product_source": discovery_url}
    files = {"index-all.json": combined,
             "products.json": {"schema_version": SCHEMA_VERSION, "products": products, "source_url": discovery_url}}
    for platform in PLATFORMS:
        for channel in CHANNELS:
            subset = [row for row in rows if row["platform"] == platform and row["channel"] == channel]
            files[f"index-{platform}-{channel}.json"] = catalog(subset, support_sets)
    manifest = {"schema_version": SCHEMA_VERSION, "source_kind": "nvidia-official",
                "scope": "GeForce Windows 10/11 x64 DCH; full and verified reduced packages",
                "package_records": len(rows), "files": {}}
    for name, value in sorted(files.items()):
        body = encode(value)
        require(len(body) <= MAX_BYTES, f"Catalog exceeds 32 MiB: {name}")
        (directory / name).write_bytes(body)
        manifest["files"][name] = {"sha256": digest(body), "bytes": len(body)}
    (directory / "manifest.json").write_bytes(encode(manifest))
    return manifest
