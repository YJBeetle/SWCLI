"""Record installed SOLIDWORKS circular-pattern COM signatures without starting CAD."""

import argparse
import hashlib
import json
from pathlib import Path

INTERFACES = {
    "ICircularPatternFeatureData": None,
    "IFeatureManager": {"CreateDefinition", "CreateFeature"},
    "IRefAxis": {"GetRefAxisParams"},
}


def read_interfaces(library):
    results = {}
    for index in range(library.GetTypeInfoCount()):
        info = library.GetTypeInfo(index)
        name = info.GetDocumentation(-1)[0]
        if name not in INTERFACES:
            continue
        wanted = INTERFACES[name]
        members = []
        for offset in range(info.GetTypeAttr().cFuncs):
            desc = info.GetFuncDesc(offset)
            names = info.GetNames(desc[0])
            if names and (wanted is None or names[0] in wanted):
                members.append(dict(names=names, descriptor=tuple(desc)))
        if not members or (wanted is not None and {member["names"][0] for member in members} != wanted):
            raise RuntimeError("Missing COM signatures for " + name)
        results[name] = members
    if results.keys() != INTERFACES.keys():
        raise RuntimeError("Missing interfaces: " + repr(INTERFACES.keys() - results.keys()))
    return results


def read_constants(library):
    for index in range(library.GetTypeInfoCount()):
        info = library.GetTypeInfo(index)
        if info.GetDocumentation(-1)[0] != "swFeatureNameID_e":
            continue
        constants = {}
        for offset in range(info.GetTypeAttr().cVars):
            desc = info.GetVarDesc(offset)
            name = info.GetDocumentation(desc[0])[0]
            if "circularpattern" in name.lower() or "cirpattern" in name.lower():
                constants[name] = desc.value
        if constants:
            return constants
    raise RuntimeError("Missing circular-pattern feature IDs")


def main():
    import pythoncom

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sldworks", required=True, type=Path)
    parser.add_argument("--swconst", required=True, type=Path)
    args = parser.parse_args()
    report = dict(
        libraries={str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in (args.sldworks, args.swconst)},
        interfaces=read_interfaces(pythoncom.LoadTypeLib(str(args.sldworks))),
        constants=read_constants(pythoncom.LoadTypeLib(str(args.swconst))),
    )
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
