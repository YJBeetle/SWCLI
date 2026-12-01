"""Private root-context proof for one subassembly and two same-source leaves."""

from dataclasses import dataclass

from swcli.assembly_reference_contracts import KINDS, MAX_MEMBERS, assembly_path
from swcli.hosts.native_trace import native_call
from swcli.hosts.windows_assembly_references import (
    AssemblyCensus, AssemblyReferenceOwnerMismatch, AssemblyReferenceScopeMismatch,
    _assembly_state, _capture, _mapped_members, capture, compare,
)
from swcli.hosts.windows_assembly_target_observation import (
    OfficialInterfaces, _component_inputs, _resolve, integer, require,
    require_clean_readonly, sequence, transform, value,
)
from swcli.hosts.windows_entity_observation import _identical
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_multibody_references import _members, _unique_index
from swcli.topology_references import _b64, document_path

STAGE = "nested-assembly-references"
SUPPRESSION_STATES = {
    "swComponentSuppressed": 0,
    "swComponentLightweight": 1,
    "swComponentFullyResolved": 2,
    "swComponentResolved": 3,
    "swComponentFullyLightweight": 4,
    "swComponentInternalIdMismatch": 5,
}


class NonResolvedOccurrence(RuntimeError):
    def __init__(self, role, status):
        self.role, self.status = role, status
        super().__init__(f"{role} occurrence has native non-resolved state {status}")


@dataclass(frozen=True)
class Hierarchy:
    scope: dict
    state: dict
    edit_component: object
    parent: object
    parent_pose: list
    subassembly: object
    subassembly_state: dict
    source: object
    source_state: dict
    leaves: tuple


@dataclass(frozen=True)
class Snapshot:
    scope: dict
    parent_reference: bytes
    instances: tuple


def _check_scope(expected, observed):
    if expected is not None and any(key in expected and expected[key] != item for key, item in observed.items()):
        raise AssemblyReferenceScopeMismatch("nested document path or configuration differs from the planned scope")


def _resolved(component, role):
    state = integer(value(component, "GetSuppression2"), role + " suppression status")
    if state in (0, 1, 4):
        raise NonResolvedOccurrence(role, state)
    require(state in (2, 3), f"{role} occurrence has invalid or unsupported suppression status {state}")
    require(value(component, "IsVirtual") is False and value(component, "IsSpeedPak") is False,
            role + " must be a normal external occurrence")


def _document(component, role, doc_type, canonical_path, expected):
    path = canonical_path(value(component, "GetPathName"))
    cfg = value(component, "ReferencedConfiguration")
    scope = {role + "_path": path, role + "_configuration": cfg}
    _check_scope(expected, scope)
    doc = value(component, "GetModelDoc2")
    require(doc is not None and integer(value(doc, "GetType"), role + " type") == doc_type,
            role + " must be a loaded document of the planned type")
    state = require_clean_readonly(doc)
    require(canonical_path(state["path"]) == path and state["configuration"] == cfg,
            role + " occurrence and source document scopes differ")
    return scope, doc, state


def observe_hierarchy(app, root, expected=None):
    state, edit_component = _assembly_state(app, root)
    scope = {"root_path": assembly_path(state["path"]), "root_configuration": state["configuration"]}
    _check_scope(expected, scope)
    parents = sequence(native_call(STAGE, "IAssemblyDoc.GetComponents(top-level)",
                                   lambda: root.GetComponents(True)), "root top-level components", 1)
    count = native_call(STAGE, "IAssemblyDoc.GetComponentCount(top-level)", lambda: root.GetComponentCount(True))
    require(len(parents) == integer(count, "root top-level component count") == 1,
            "exactly one top-level subassembly required")
    parent, = parents
    _resolved(parent, "subassembly")
    parent_scope, subassembly, subassembly_state = _document(parent, "subassembly", 2, assembly_path, expected)
    require(parent_scope["subassembly_path"] != scope["root_path"], "subassembly and root paths alias")
    scope.update(parent_scope)
    leaves = sequence(value(parent, "GetChildren"), "root-context immediate leaves", 2)
    require(len(leaves) == 2 and not _identical(app, *leaves),
            "expected exactly two distinct immediate root-context leaves")
    source_docs = []
    for leaf in leaves:
        _resolved(leaf, "leaf")
        owner = value(leaf, "GetParent")
        if owner is None or not _identical(app, owner, parent):
            raise AssemblyReferenceOwnerMismatch("nested leaf has a different native subassembly parent")
        source_docs.append(_document(leaf, "source", 1, document_path, expected))
    first, second = source_docs
    require(first[0] == second[0] and _identical(app, first[1], second[1]) and first[2] == second[2],
            "both leaves must use the same loaded source part and configuration")
    scope.update(first[0])
    return Hierarchy(scope, state, edit_component, parent, transform(parent), subassembly,
                     subassembly_state, first[1], first[2], leaves)


def _census(app, hierarchy):
    inputs = tuple(_component_inputs(app, leaf, value(leaf, "Name2"), MAX_MEMBERS)
                   for leaf in hierarchy.leaves)
    first, second = inputs
    require(first["name"] != second["name"]
            and all(_identical(app, item["source"], hierarchy.source)
                    and item["state"] == hierarchy.source_state for item in inputs)
            and _identical(app, first["source_body"], second["source_body"]),
            "leaf source identity changed before observing bodies")
    source = {kind: _members(app, first["source_body"], kind[:-1].capitalize(), MAX_MEMBERS) for kind in KINDS}
    members = tuple(_mapped_members(app, item, source) for item in inputs)
    return AssemblyCensus(hierarchy.state, hierarchy.edit_component, inputs, hierarchy.scope, members)


def _confirm(app, root, before, census):
    after = observe_hierarchy(app, root, before.scope)
    require(_same(app, before.edit_component, after.edit_component)
            and before.state == after.state and before.subassembly_state == after.subassembly_state
            and before.source_state == after.source_state and before.parent_pose == after.parent_pose
            and _identical(app, before.parent, after.parent)
            and _identical(app, before.subassembly, after.subassembly)
            and _identical(app, before.source, after.source), "nested assembly context changed during the read")
    for item in census.inputs:
        index = _unique_index(app, item["native"], after.leaves, "observed nested leaf")
        leaf = after.leaves[index]
        require(value(leaf, "Name2") == item["name"] and value(leaf, "GetSuppression2") == item["suppression"]
                and transform(leaf) == item["transform"], "nested leaf changed during the read")


def _root_extension(app, root):
    interfaces = OfficialInterfaces(app)
    extension = interfaces.bind(value(root, "Extension"), "IModelDocExtension")
    interfaces.check_resolver()
    return extension


def _verify_parent(app, extension, reference, expected):
    restored = _resolve(extension, reference, stage=STAGE)
    if not _identical(app, restored, expected):
        raise AssemblyReferenceOwnerMismatch("root reference resolved to a different subassembly occurrence")


def capture_nested(app, root, expected):
    hierarchy = observe_hierarchy(app, root, expected)
    census = _census(app, hierarchy)
    extension = _root_extension(app, root)
    parent = _capture(extension, hierarchy.parent)
    _verify_parent(app, extension, parent, hierarchy.parent)
    instances = capture(app, root, census)
    all_references = [_b64(parent), *(entry for row in instances
                                  for entry in (row["component"], *row["faces"], *row["edges"]))]
    require(len(set(all_references)) == len(all_references), "nested instance or member references alias")
    _confirm(app, root, hierarchy, census)
    return Snapshot(hierarchy.scope, parent, tuple(instances))


def compare_nested(app, root, snapshot):
    hierarchy = observe_hierarchy(app, root, snapshot.scope)
    extension = _root_extension(app, root)
    _verify_parent(app, extension, snapshot.parent_reference, hierarchy.parent)
    census = _census(app, hierarchy)
    mapping = compare(app, root, census, snapshot.instances)
    _confirm(app, root, hierarchy, census)
    return mapping
