"""Observe an already active assembly without activation, selection or model edits."""
from ..scan_preflight import MAX_COMPONENTS, MAX_FACES, OP
from .native_trace import native_call
from .windows_assembly_target_observation import (
    integer, require, require_active_assembly, sequence, text, value,
)
from .windows_entity_observation import _sequence
from .windows_feature_inspection import _same


def _state(document):
    config = value(value(document, "ConfigurationManager"), "ActiveConfiguration")
    flags = dict(modified=value(document, "GetSaveFlag"), readonly=value(document, "IsOpenedReadOnly"),
                 view_only=value(document, "IsOpenedViewOnly"))
    require(all(type(v) is bool for v in flags.values()), "invalid document flags")
    return dict(configuration=text(value(config, "Name"), "configuration"),
                update_stamp=integer(value(document, "GetUpdateStamp"), "stamp"), **flags)


def _instance_counts(component, name, inventory):
    """Read the instance separately, even when several instances share one source."""
    import pythoncom
    from win32com.client import VARIANT

    info = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)
    raw = native_call(OP, "Component2.GetBodies3", lambda: component.GetBodies3(0, info))
    solids = _sequence(raw, "component solids")
    flags = _sequence(info.value, "component body info")
    require(len(solids) == len(flags) and all(type(flag) is int for flag in flags),
            "incomplete component body info")
    inventory[name] = flags
    if len(flags) != 1:
        return dict(component_solid_count=len(solids), component_status="unsupported_bodies")
    if flags[0] not in (0, 1):
        return dict(component_solid_count=1, component_body_info=flags[0], component_status="unsupported_bodies")
    count = integer(value(solids[0], "GetFaceCount"), "component face count")
    require(count > 0, "empty component face census")
    return dict(component_solid_count=1, component_body_info=flags[0], component_face_count=count,
                component_status="over_limit" if count > MAX_FACES else "within_limit")


def _component(component, sources, inventory):
    suppression = integer(value(component, "GetSuppression2"), "suppression")
    row = dict(name=text(value(component, "Name2"), "component name"), suppression=suppression)
    if suppression not in (2, 3):
        return dict(row, status="unresolved")
    source = value(component, "GetModelDoc2")
    if source is None:
        return dict(row, status="unloaded")
    sources[row["name"]] = source
    if integer(value(source, "GetType"), "source type") != 1:
        return dict(row, status="not_part")
    row.update(source=_state(source), referenced_configuration=text(
        value(component, "ReferencedConfiguration"), "referenced configuration"))
    row.update(_instance_counts(component, row["name"], inventory))
    if row["source"]["configuration"] != row["referenced_configuration"]:
        return dict(row, status="configuration_mismatch")

    def bodies(kind):
        return _sequence(native_call(OP, "GetBodies2", lambda: source.GetBodies2(kind, False)), "bodies")

    solids, sheets = bodies(0), bodies(1)
    row.update(solid_count=len(solids), sheet_count=len(sheets))
    if len(solids) != 1 or sheets:
        return dict(row, status="unsupported_bodies")
    count = integer(value(solids[0], "GetFaceCount"), "source face count")
    require(count > 0, "empty solid face census")
    return dict(row, source_face_count=count, status="over_limit" if count > MAX_FACES else "within_limit")


def _snapshot(app, document, *, stage=OP):
    require_active_assembly(app, document, stage=stage)
    selection = value(document, "SelectionManager")
    selected = native_call(stage, "GetSelectedObjectCount2", lambda: selection.GetSelectedObjectCount2(-1))
    return dict(assembly=_state(document), selection_count=integer(selected, "selection count"),
                needs_rebuild=integer(value(value(document, "Extension"), "NeedsRebuild2"), "needs rebuild"))


def _inventory(document):
    count = integer(native_call(OP, "GetComponentCount", lambda: document.GetComponentCount(True)), "component count")
    require(count <= MAX_COMPONENTS, f"top-level component count exceeds limit (actual={count}, limit={MAX_COMPONENTS})")
    raw = native_call(OP, "GetComponents", lambda: document.GetComponents(True))
    components = sequence(raw, "top-level components", MAX_COMPONENTS)
    require(len(components) == count, "incomplete component array")
    sources, inventory = {}, {}
    rows = sorted((_component(item, sources, inventory) for item in components), key=lambda row: row["name"].casefold())
    require(len({row["name"].casefold() for row in rows}) == count, "ambiguous component names")
    return rows, sources, inventory


def observe(app, document, stamp):
    before = _snapshot(app, document)
    require(before["assembly"]["update_stamp"] == stamp, "assembly changed before preflight")
    rows, sources, flags = _inventory(document)
    after, current, late_flags = _inventory(document)
    require(rows == after and flags == late_flags and sources.keys() == current.keys(), "component counts or source state changed during preflight")
    for name, source in sources.items():
        require(_same(app, source, current[name]) and _same(app, current[name], source),
                "component source identity changed during preflight")
    require(before == _snapshot(app, document), "assembly state changed during preflight")
    return dict(ok=True, action=OP, components=rows, component_count=len(rows), face_limit=MAX_FACES, **before)
