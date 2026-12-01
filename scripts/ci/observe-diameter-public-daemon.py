"""Packet-only observer beside the original installed swclid dispatcher."""
import json
import os
from pathlib import Path
import sys

from swcli.daemon import server
from swcli.document_diameter_precision import READ_PROFILE
from swcli.hosts.native_trace import _STATE
from swcli.hosts.windows import _com_value
from swcli.hosts.windows_diameter_precision import _context
from swcli.hosts.windows_dimension_discovery import _displays, _profile
from swcli.hosts.windows_dimension_format import _verify
from swcli.hosts.windows_dimensions import _circle_geometry, _descriptor
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_sketch_inspection import _list_features

EVENT = "swcli.diameter-packet-witness"
CASES = {f"{kind}-{transport}-3.SLDPRT" for transport in ("cli","sdk","mcp") for kind in ("working","saved")}


def require(check, message):
    if not check:
        raise RuntimeError(message)


def witness(app, document, names):
    context = _context(app, document)
    features = tuple(_list_features(app, document))
    result = {}
    for role, name in names.items():
        selected = [feature for feature in features if _com_value(feature, "Name") == name]
        require(len(selected) == 1, role + " exact sketch witness differs")
        feature, sketch = _profile(app, document, selected[0])
        displays = _displays(app, feature)
        require(len(displays) == 1 and _com_value(displays[0], "Type2") == 6, role + " is not a single native Diameter")
        dimension = displays[0].GetDimension2(0)
        require(dimension is not None and _same(app, _com_value(dimension, "GetFeatureOwner"), feature),
                role + " is not owned by the exact sketch")
        description = _descriptor(document, dimension)
        name_parts = description["native_name"].rsplit("@", 1)
        require(len(name_parts) == 2 and name_parts[0].endswith("@" + name), role + " native name differs")
        description["native_name"] = name_parts[0]
        precision = [_com_value(displays[0], getter) for getter in (
            "GetPrimaryPrecision2", "GetAlternatePrecision2", "GetPrimaryTolPrecision2", "GetAlternateTolPrecision2",
        )]
        require(all(type(value) is int for value in precision), role + " raw override is unreadable")
        result[role] = {"dimension": description, "geometry": list(_circle_geometry(sketch)[1:]), "precision": precision}
    _verify(app, document, *context)
    return result


def wrap_dispatch(execute, names):
    def dispatched(app, operation, parameters, **kwargs):
        result = execute(app, operation, parameters, **kwargs)
        state = _STATE.get()
        if operation != READ_PROFILE or state is None or not isinstance(result, dict) or result.get("ok") is not True:
            return result
        descriptor = result.get("document")
        if not isinstance(descriptor, dict) or not isinstance(descriptor.get("path"), str):
            return result
        path = Path(descriptor["path"])
        if path.name not in CASES:
            return result
        receipt = {"event": EVENT, "request_id": state.request_id, "worker_pid": os.getpid(),
                   "document_id": descriptor.get("document_id"), "path": str(path)}
        try:
            document = app.GetOpenDocumentByName(str(path))
            require(document is not None and Path(_com_value(document, "GetPathName")) == path,
                    "observer did not identify the exact opened document")
            receipt.update(ok=True, host_pid=_com_value(app, "GetProcessID"), witness=witness(app, document, names))
        except Exception as error:
            receipt.update(ok=False, error={"type":type(error).__name__, "message":str(error)})
        try:
            sys.stderr.write(json.dumps(receipt, ensure_ascii=True, allow_nan=False) + "\n")
            sys.stderr.flush()
        except (ValueError, OSError):
            pass
        return result
    return dispatched


def install():
    manifest = json.loads(Path(__file__).with_name("packet.json").read_bytes())
    source, = [row for row in manifest["fixtures"] if row["precision"] == 3]
    require(manifest["gate"] == "verify-diameter-precision-write-public.py"
            and os.environ.get("SWCLI_TRACE_NATIVE_CALLS") == "1", "observer requires the sealed acceptance driver")
    server.execute_operation = wrap_dispatch(server.execute_operation, source["sketch_names"])


if __name__ in ("__main__", "__mp_main__"):
    install()
if __name__ == "__main__":
    from swcli.daemon.main import main
    raise SystemExit(main())
