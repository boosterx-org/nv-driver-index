# NVIDIA Driver Catalog

## [RFC 9110 — HTTP Semantics](https://www.rfc-editor.org/rfc/rfc9110.html)

> The Hypertext Transfer Protocol (HTTP) is a stateless application-level protocol for distributed, collaborative, hypertext information systems.

[`request()`](scripts/driver_catalog/http.py#L77-L106) uses HTTPS `GET` for metadata, `HEAD` for package headers, a product/version `User-Agent`, timeouts and disabled redirects. [`probe()`](scripts/driver_catalog/packages.py#L43-L52) checks status, media type and declared size without downloading driver executables. [`retry_delay()`](scripts/driver_catalog/http.py#L41-L56) accepts both `Retry-After` forms: delay-seconds and HTTP-date, including obsolete HTTP-date formats.

## [RFC 9112 — HTTP/1.1](https://www.rfc-editor.org/rfc/rfc9112.html)

> This document specifies the HTTP/1.1 message syntax, message parsing, connection management, and related security concerns.

[`request()`](scripts/driver_catalog/http.py#L77-L89) delegates HTTP/1.1 framing, response parsing and connection management to Python `urllib.request` and `http.client`. The catalog does not implement its own HTTP parser or persistent connection pool.

## [RFC 9111 — HTTP Caching](https://www.rfc-editor.org/rfc/rfc9111.html)

> This document defines HTTP caches and the associated header fields that control cache behavior or indicate cacheable response messages.

[`request()`](scripts/driver_catalog/http.py#L77-L106) maintains no HTTP response cache and issues fresh requests. The inspected NVIDIA endpoint returned `Cache-Control: max-age=0, no-cache, no-store`; response bodies are not reused through conditional requests. Published catalogs are derived application data, not an HTTP response cache.

## [RFC 6585 — Additional HTTP Status Codes](https://www.rfc-editor.org/rfc/rfc6585.html)

> This document specifies additional HyperText Transfer Protocol (HTTP) status codes for a variety of common situations.

[`request()`](scripts/driver_catalog/http.py#L90-L106) handles `429 Too Many Requests` with bounded retries. A `Retry-After` cooldown exceeding 60 seconds stops the request instead of retrying early, whether specified as seconds or an HTTP-date. This is not a global rate limiter across concurrent requests.

## [RFC 1952 — GZIP file format specification version 4.3](https://www.rfc-editor.org/rfc/rfc1952.html)

> This specification defines a lossless compressed data format that is compatible with the widely used GZIP utility.

[`request()`](scripts/driver_catalog/http.py#L83-L89) advertises `Accept-Encoding: gzip` for metadata `GET` requests. [`read_body()`](scripts/driver_catalog/http.py#L59-L74) uses Python `gzip.GzipFile`, limits both compressed and decompressed data to 32 MiB, rejects malformed or unsupported encodings, and reads no body for `HEAD`.

## [RFC 3986 — Uniform Resource Identifier (URI): Generic Syntax](https://www.rfc-editor.org/rfc/rfc3986.html)

> A Uniform Resource Identifier (URI) is a compact sequence of characters that identifies an abstract or physical resource.

[`discover()`](scripts/driver_catalog/nvidia.py#L69-L90) uses `urllib.parse` for percent encoding and query construction. [`parse_url()`](scripts/driver_catalog/packages.py#L20-L33) requires an allowlisted HTTPS origin and exact package path. [`normalize_details_url()`](scripts/driver_catalog/nvidia.py#L29-L41) requires the matching NVIDIA release ID and upgrades recognized legacy URLs to HTTPS.

## [RFC 8259 — The JavaScript Object Notation (JSON) Data Interchange Format](https://www.rfc-editor.org/rfc/rfc8259.html)

> JavaScript Object Notation (JSON) is a lightweight, text-based, language-independent data interchange format.

[`encode()`](scripts/driver_catalog/json_codec.py#L7-L9) emits compact UTF-8 JSON with sorted object keys and a final newline; `NaN` and infinities are rejected. [`decode()`](scripts/driver_catalog/json_codec.py#L12-L36) rejects non-finite values and, as a stricter project policy, duplicate object names. [`validate_products()`](scripts/driver_catalog/validate.py#L27-L38) checks product field types; [`validate_directory()`](scripts/driver_catalog/validate.py#L79-L119) checks package records, support sets and shard consistency. Sorted serialization is project-specific, not JSON Canonicalization Scheme (RFC 8785).

## [RFC 3339 — Date and Time on the Internet: Timestamps](https://www.rfc-editor.org/rfc/rfc3339.html)

> This document defines a date and time format for use in Internet protocols that is a profile of the ISO 8601 standard for representation of dates and times using the Gregorian calendar.

[`iso_date()`](scripts/driver_catalog/nvidia.py#L44-L55) converts NVIDIA's `ReleaseDateTime` to `release_date` using the full-date production (`YYYY-MM-DD`), not a timestamp; the original value remains in `release_date_raw`. Unavailable dates remain `null`. [Reduced-package metadata](scripts/driver_catalog/build.py#L110-L114) inherits the original full package's release date. [`build()`](scripts/driver_catalog/build.py#L40-L56) records a separate UTC `generated_at` timestamp in the run report, not in published catalogs.

## [RFC 6234 — US Secure Hash Algorithms (SHA and SHA-based HMAC and HKDF)](https://www.rfc-editor.org/rfc/rfc6234.html)

> This document makes open source code performing these SHA hash functions conveniently available to the Internet community.

[`digest()`](scripts/driver_catalog/storage.py#L21-L22) uses `hashlib.sha256` for catalog-file checksums and support-set identifiers. [`validate_catalog()`](scripts/driver_catalog/validate.py#L41-L76) and [`validate_directory()`](scripts/driver_catalog/validate.py#L79-L119) recompute hashes and check byte lengths before publication. These checks detect inconsistency; they are not digital signatures and do not authenticate a compromised manifest. HMAC and HKDF are not used.
