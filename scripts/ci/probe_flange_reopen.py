"""Read a saved chamfer in a new owned STA without entering selection access."""
import math
from pathlib import Path

from probe_flange_chamfer import (
    SHA, _geometry, _guard, _healthy, _supported_chamfer_host, digest, read, require,
)


def _files(source, path, expected_digest):
    for f in (source, path):
        require(f.is_absolute() and f.suffix.lower() == ".sldprt" and f.is_file()
                and not f.is_symlink(), "expected absolute regular part path")
    require(not source.samefile(path) and path.stat().st_nlink == 1, "copy aliases another file")
    hashes = dict(source_sha256=digest(source), copy_sha256=digest(path))
    require(hashes["source_sha256"] == SHA and hashes["copy_sha256"] == expected_digest
            and expected_digest != SHA, "source or saved part digest mismatch")
    return hashes


def _state(app, document, path):
    state = _guard(app, document, path, 0, read_only=True)
    rebuild = read(read(document, "Extension"), "NeedsRebuild2")
    require(state["modified"] is False and type(rebuild) is int and rebuild == 0,
            f"dirty part or pending rebuild: {state}, NeedsRebuild2={rebuild!r}")
    return dict(state, needs_rebuild=rebuild)


def _unique_chamfer(document):
    feature = read(document, "FirstFeature")
    matches = []
    for _ in range(200):
        if feature is None:
            break
        if read(feature, "GetTypeName2") == "Chamfer":
            matches.append(feature)
        feature = read(feature, "GetNextFeature")
    require(feature is None and len(matches) == 1, "expected complete tree with one Chamfer")
    return matches[0]


def _definition(feature, record):
    data = read(feature, "GetDefinition")
    require(data is not None, "missing chamfer definition")
    settings = dict(name=read(feature, "Name"), native_type=read(data, "Type"),
                    equal_distance=read(data, "EqualDistance"),
                    tangent_propagation=read(data, "TangentPropagation"))
    record(probe=dict(event="definition", **settings))
    require(isinstance(settings["name"], str) and settings["name"]
            and type(settings["native_type"]) is int and settings["native_type"] == 2
            and type(settings["equal_distance"]) is bool and settings["tangent_propagation"] is False,
            "wrong chamfer mode or propagation")
    for side, key in enumerate(("distance_mm", "second_distance_mm")):
        value = data.GetEdgeChamferDistance(side)
        record(probe=dict(event="distance", side=side, meters=value))
        require(type(value) in (int, float) and math.isclose(value, .002, rel_tol=0, abs_tol=1e-12),
                f"wrong chamfer distance on side {side}")
        settings[key] = value * 1000
    return settings


def run(app, document, source, path, expected_digest, record):
    """source is the pristine flange0541. path is the opened saved, read-only copy."""
    source, path = Path(source), Path(path)
    result = dict(ok=False, cleanup_errors=[])
    try:
        result.update(_files(source, path, expected_digest))
        require(_supported_chamfer_host(app), "requires native Windows SOLIDWORKS 33.5.0")
        before = result["before"] = _state(app, document, path)
        _healthy(document)
        feature = _unique_chamfer(document)
        _, result["volume_mm3"] = _geometry(app, document, True, record, chamfer=feature)
        record(probe=dict(event="geometry", volume_mm3=result["volume_mm3"], cone_owned=True))
        result["settings"] = _definition(feature, record)
    except Exception as exc:
        result["error"] = repr(exc)
        raise
    finally:
        if "before" in result:
            try:
                result["after"] = _state(app, document, path)
                require(result["after"] == before, "document changed during inspection")
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="state", error=repr(exc)))
            try:
                _files(source, path, expected_digest)
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="files", error=repr(exc)))
        result["ok"] = "settings" in result and not result["cleanup_errors"]
        record(probe=dict(event="final", **result))
    require(result["ok"], f"reader postcheck failed: {result['cleanup_errors']}")
    return result
