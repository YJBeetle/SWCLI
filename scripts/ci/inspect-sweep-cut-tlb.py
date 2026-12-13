"""Read S14 installation type libraries on Windows WITHOUT starting SOLIDWORKS.

Exports enum owners and method/property signatures for independent review. This
is inventory evidence only, never an unlock token or proof of native behavior.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import platform
import sys

ENUMS = {"swFeatureNameID_e": {"swFmSweepCut"},
         "swCutSweepOption_e": {"swProfileSweep", "swSolidSweep"}}
MEMBERS = {
    "IFeatureManager": {"CreateDefinition", "CreateFeature"},
    "IFeature": {"GetTypeName2", "GetDefinition"},
    "ISweepFeatureData": {"AccessSelections", "ReleaseSelectionAccess", "IsBossFeature", "GetCutSweepOption",
        "Profile", "Path", "CircularProfile", "ThinFeature", "GetGuideCurvesCount", "Direction",
        "TwistControlType", "PathAlignmentType", "FeatureScope", "AutoSelect"},
}


def inventory(path, pythoncom):
    library = pythoncom.LoadTypeLib(str(path))
    result = dict(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), enums=[], members=[])
    for index in range(library.GetTypeInfoCount()):
        info = library.GetTypeInfo(index)
        owner = info.GetDocumentation(-1)[0]
        attributes = info.GetTypeAttr()
        if owner in ENUMS and attributes.typekind == pythoncom.TKIND_ENUM:
            for offset in range(attributes.cVars):
                descriptor = info.GetVarDesc(offset)
                name = info.GetDocumentation(descriptor[0])[0]
                if name in ENUMS[owner]:
                    if type(descriptor.value) is not int:
                        raise TypeError("enum constant is not an integer")
                    result["enums"].append(dict(owner=owner, member=name, value=descriptor.value))
        if owner in MEMBERS:
            for offset in range(attributes.cFuncs):
                descriptor = info.GetFuncDesc(offset)
                name = info.GetDocumentation(descriptor[0])[0]
                if name in MEMBERS[owner]:
                    result["members"].append(dict(owner=owner, member=name, memid=descriptor[0],
                        names=list(info.GetNames(descriptor[0])), descriptor=repr(descriptor)))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--swconst", required=True, type=Path)
    parser.add_argument("--sldworks", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("refusing to overwrite prior evidence")
    record = dict(status="BLOCKED", native_acceptance_established=False, cad_started=False,
                  python=sys.version, architecture=platform.machine(), cleanup_errors=[])
    code = 2
    initialized = False
    try:
        if sys.platform != "win32":
            raise RuntimeError("requires Windows; this script never accesses another machine")
        for path, expected in ((args.swconst, "swconst.tlb"), (args.sldworks, "sldworks.tlb")):
            if not path.is_absolute() or not path.is_file() or path.name.lower() != expected:
                raise ValueError("explicit installed " + expected + " file required")
        import pythoncom
        pythoncom.CoInitialize()
        initialized = True
        record["libraries"] = [inventory(path, pythoncom) for path in (args.swconst, args.sldworks)]
        found_enums = {(item["owner"], item["member"]) for lib in record["libraries"] for item in lib["enums"]}
        found_members = {(item["owner"], item["member"]) for lib in record["libraries"] for item in lib["members"]}
        record["missing_enums"] = sorted([owner, member] for owner, members in ENUMS.items() for member in members
                                         if (owner, member) not in found_enums)
        record["missing_members"] = sorted([owner, member] for owner, members in MEMBERS.items() for member in members
                                           if (owner, member) not in found_members)
        record["reason"] = "TLB inventory is not behavior calibration. Native gate remains closed; review originals and run scheduled native probes."
    except Exception as exc:
        code = 1
        record.update(status="FAIL", first_error=dict(type=type(exc).__name__, message=str(exc)))
    finally:
        if initialized:
            try:
                pythoncom.CoUninitialize()
            except Exception as exc:
                record["cleanup_errors"].append(str(exc))
                record["status"] = "FAIL"
                code = 1
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(record, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps(dict(status=record["status"], native_acceptance_established=False), ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
