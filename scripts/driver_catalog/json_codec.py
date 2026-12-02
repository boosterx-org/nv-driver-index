"""RFC 8259 UTF-8 JSON with unambiguous object names and finite numbers."""

import json
import math


def encode(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False,
                       sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def reject_constant(value):
    raise ValueError(f"Invalid JSON numeric constant: {value}")


def finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON number exceeds the supported finite range")
    return number


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object member")
        result[key] = value
    return result


def decode(body):
    # RFC 8259 §8.1 requires UTF-8 for interchange. Reject duplicate names as a
    # stricter project policy instead of relying on parser-specific last-key wins.
    return json.loads(body.decode("utf-8"), parse_constant=reject_constant,
                      parse_float=finite_float, object_pairs_hook=unique_object)
