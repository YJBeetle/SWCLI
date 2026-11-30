"""Native resolved instance identity and complete same-source correspondence."""

from dataclasses import dataclass

from ..assembly_reference_contracts import KINDS, MAX_MEMBERS, assembly_path
from ..topology_references import _b64, _unb64, document_path
from .native_trace import native_call
from .windows_assembly_target_observation import (
    OfficialInterfaces, _component_inputs, _resolve, integer, require,
    require_active_assembly, require_clean_readonly, sequence, transform, value,
)
from .windows_entity_observation import _identical
from .windows_entity_references import _reference_bytes
from .windows_feature_inspection import _same
from .windows_multibody_references import _members, _unique_index


class AssemblyReferenceScopeMismatch(RuntimeError):
    """The stored and current assembly or shared source scopes differ."""


class AssemblyReferenceOwnerMismatch(RuntimeError):
    """An assembly-context reference does not belong to the stored instance."""


@dataclass(frozen=True)
class AssemblyCensus:
    state: dict
    edit_component: object
    inputs: tuple
    scope: dict
    members: tuple


def _assembly_state(app, document):
    require_active_assembly(app, document, stage="assembly-references")
    require(value(app, "RevisionNumber") == "33.5.0", "unreviewed native revision")
    state = require_clean_readonly(document)
    require(_identical(app, value(document, "GetEditTarget"), document), "finish in-context editing first")
    edit_component = value(document, "GetEditTargetComponent")
    require(edit_component is None or value(edit_component, "IsRoot") is True, "finish component editing first")
    return state, edit_component


def _components(document):
    components = sequence(native_call("assembly-references", "IAssemblyDoc.GetComponents(top-level)",
                                      lambda: document.GetComponents(True)), "top-level components", 2)
    count = native_call("assembly-references", "IAssemblyDoc.GetComponentCount(top-level)",
                        lambda: document.GetComponentCount(True))
    require(len(components) == integer(count, "top-level component count") == 2,
            "exactly two top-level components required")
    return components


def _mapped_members(app, item, source):
    mapped = {}
    for kind in KINDS:
        target = _members(app, item["body"], kind[:-1].capitalize(), MAX_MEMBERS)
        require(len(source[kind]) == len(target), "source and instance topology counts differ")
        mapping, observed = [], []
        for entity in source[kind]:
            native = native_call("assembly-references", "IComponent2.GetCorresponding(" + kind[:-1] + ")",
                                 lambda: item["native"].GetCorresponding(entity))
            require(native is not None, "source mapping returned no assembly entity")
            mapping.append(_unique_index(app, native, target, "mapped assembly " + kind[:-1]))
            observed.append(native)
        require(len(set(mapping)) == len(target), "source mapping is not a complete instance bijection")
        mapped[kind] = tuple(observed)
    return mapped


def observe_census(app, document, expected_scope=None):
    state, edit_component = _assembly_state(app, document)
    scope = {"assembly_path": assembly_path(state["path"]), "assembly_configuration": state["configuration"]}
    if expected_scope is not None and any(expected_scope[key] != item for key, item in scope.items()):
        raise AssemblyReferenceScopeMismatch("saved assembly path or configuration differs from snapshot")
    components = _components(document)
    require(not _identical(app, *components), "top-level component instances alias")
    names = tuple(value(component, "Name2") for component in components)
    require(all(isinstance(name, str) and name.strip() for name in names) and names[0] != names[1],
            "component instance names are absent or ambiguous")
    require(all(value(component, "IsSpeedPak") is False for component in components),
            "SpeedPak instances are outside the assembly reference scope")
    inputs = tuple(_component_inputs(app, component, name, MAX_MEMBERS)
                   for component, name in zip(components, names))
    first, second = inputs
    require(_identical(app, first["source"], second["source"]) and first["state"] == second["state"]
            and _identical(app, first["source_body"], second["source_body"]),
            "exactly two instances of one loaded saved part and configuration required")
    scope.update(source_path=document_path(first["state"]["path"]),
                 source_configuration=first["state"]["configuration"])
    if expected_scope is not None and scope != expected_scope:
        raise AssemblyReferenceScopeMismatch("saved source part path or configuration differs from snapshot")
    source = {kind: _members(app, first["source_body"], kind[:-1].capitalize(), MAX_MEMBERS) for kind in KINDS}
    members = tuple(_mapped_members(app, item, source) for item in inputs)
    return AssemblyCensus(state, edit_component, inputs, scope, members)


def _member_index(app, document, interfaces, obj, item, members, kind):
    entity = interfaces.bind(obj, "IEntity")
    require_active_assembly(app, document, stage="assembly-references")
    owner = value(entity, "GetComponent")
    if owner is None or not _identical(app, owner, item["native"]):
        raise AssemblyReferenceOwnerMismatch("resolved " + kind[:-1] + " has a different native instance owner")
    typed = interfaces.bind(obj, {"faces": "IFace2", "edges": "IEdge"}[kind])
    if not _identical(app, value(typed, "GetBody"), item["body"]):
        raise AssemblyReferenceOwnerMismatch("resolved " + kind[:-1] + " has a different native body")
    return _unique_index(app, obj, members[kind], "resolved assembly " + kind[:-1])


def _capture(extension, obj):
    return _reference_bytes(native_call("assembly-references", "IModelDocExtension.GetPersistReference3",
                                        lambda: extension.GetPersistReference3(obj)))


def capture(app, document, census):
    interfaces = OfficialInterfaces(app)
    extension = interfaces.bind(value(document, "Extension"), "IModelDocExtension")
    interfaces.check_resolver()
    rows = []
    for item, members in zip(census.inputs, census.members):
        require_active_assembly(app, document, stage="assembly-references")
        raw = _capture(extension, item["native"])
        instance = _resolve(extension, raw, stage="assembly-references")
        require(_identical(app, instance, item["native"]), "component reference round trip changed native identity")
        row = {"component": _b64(raw)}
        for kind in KINDS:
            row[kind] = []
            for member_index, obj in enumerate(members[kind]):
                raw = _capture(extension, obj)
                resolved = _resolve(extension, raw, stage="assembly-references")
                require(_member_index(app, document, interfaces, resolved, item, members, kind) == member_index,
                        "assembly member reference round trip changed native identity")
                row[kind].append(_b64(raw))
        rows.append(row)
    return rows


def compare(app, document, census, stored):
    interfaces = OfficialInterfaces(app)
    extension = interfaces.bind(value(document, "Extension"), "IModelDocExtension")
    interfaces.check_resolver()
    components = tuple(item["native"] for item in census.inputs)
    mapping = []
    for row in stored:
        require_active_assembly(app, document, stage="assembly-references")
        instance = _resolve(extension, _unb64(row["component"]), stage="assembly-references")
        index = _unique_index(app, instance, components, "resolved component instance")
        item, members = census.inputs[index], census.members[index]
        resolved = {"instance": index}
        for kind in KINDS:
            require(len(row[kind]) == len(members[kind]), "complete instance topology count changed")
            resolved[kind] = [
                _member_index(app, document, interfaces, _resolve(extension, _unb64(reference), stage="assembly-references"),
                              item, members, kind) for reference in row[kind]
            ]
            require(len(set(resolved[kind])) == len(members[kind]), "ambiguous instance member correspondence")
        mapping.append(resolved)
    first, second = mapping
    require({first["instance"], second["instance"]} == {0, 1}
            and all(first[kind] == second[kind] for kind in KINDS),
            "stored instances or shared source member correspondence are ambiguous")
    return mapping


def confirm_census(app, document, census):
    state, edit_component = _assembly_state(app, document)
    require(state == census.state and _same(app, edit_component, census.edit_component),
            "assembly state changed during reference observation")
    components = _components(document)
    for item in census.inputs:
        _unique_index(app, item["native"], components, "observed component instance")
        component = item["native"]
        source = value(component, "GetModelDoc2")
        require(_identical(app, source, item["source"]) and require_clean_readonly(source) == item["state"]
                and document_path(value(component, "GetPathName")) == census.scope["source_path"]
                and value(component, "ReferencedConfiguration") == census.scope["source_configuration"]
                and value(component, "GetSuppression2") == item["suppression"]
                and value(component, "IsVirtual") is False and value(component, "IsSpeedPak") is False
                and value(component, "Name2") == item["name"]
                and transform(component) == item["transform"], "instance or source scope changed during observation")
    require_active_assembly(app, document, stage="assembly-references")
