"""Check a single mixed contour from stdin JSON without connecting to CAD."""

import json
import sys
from dataclasses import asdict

from swcli.contour_geometry import validate_contour


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate JSON fields")
    return fields


def main():
    try:
        request = json.load(sys.stdin, object_pairs_hook=_unique_fields)
        if not isinstance(request, dict) or set(request) != {"start_mm", "segments"}:
            raise ValueError("expected start_mm and segments")
        geometry = validate_contour(**request)
    except (ValueError, RecursionError) as exc:
        print(json.dumps(dict(ok=False, error=dict(type="InvalidArgument", message=str(exc)))))
        return 1
    print(json.dumps(dict(ok=True, native_verified=False, geometry=asdict(geometry)), allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
