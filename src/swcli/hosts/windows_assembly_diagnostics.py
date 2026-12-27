"""Read reference state without activation, resolving components or clearing selections."""

from ..assembly_diagnostics import MAX_OCCURRENCES, check_pair, sibling, status, summary
from .native_trace import native_call
from .windows import _com_value
from .windows_assembly_target_observation import integer, require, sequence, text
from .windows_feature_inspection import _same
from .windows_reference_files import observe_file
from .windows_scan_preflight import _snapshot

_OP = "document.diagnose"


def _optional(obj, key, kind):
    # Keep unsupported or unreadable metadata distinct from false, zero and an
    # actual null document returned by GetModelDoc2.
    try:
        raw = _com_value(obj, key)
    except Exception:
        return None
    if type(raw) is not kind or (kind is str and not raw.strip()):
        return None
    return raw


def _component(component, sources):
    name = text(_com_value(component, "Name2"), "component instance name")
    row = dict(name=name, suppression=_optional(component, "GetSuppression2", int),
               virtual=_optional(component, "IsVirtual", bool),
               referenced_configuration=_optional(component, "ReferencedConfiguration", str),
               reported_path=_optional(component, "GetPathName", str),
               model_observation="not_requested", loaded_path=None, loaded_configuration=None,
               source_stamp=None, source_modified=None, file_observation="not_checked", sibling_candidate=None)
    if row["suppression"] in (2, 3):
        try:
            model = _com_value(component, "GetModelDoc2")
        except Exception:
            row["model_observation"] = "unavailable"
        else:
            if model is None:
                row["model_observation"] = "null"
            else:
                sources[name] = model
                try:
                    manager = _com_value(model, "ConfigurationManager")
                    config = _com_value(manager, "ActiveConfiguration")
                except Exception:
                    config = None
                stamp = _optional(model, "GetUpdateStamp", int)
                row.update(model_observation="loaded", loaded_path=_optional(model, "GetPathName", str),
                           loaded_configuration=_optional(config, "Name", str),
                           source_stamp=stamp if stamp is not None and stamp >= 0 else None,
                           source_modified=_optional(model, "GetSaveFlag", bool))
    row["status"] = status(row)
    return row


def _inventory(document, assembly_path, files):
    count = integer(native_call(_OP, "GetComponentCount", lambda: document.GetComponentCount(False)),
                    "assembly component count")
    require(count <= MAX_OCCURRENCES,
            f"assembly component count exceeds limit (actual={count}, limit={MAX_OCCURRENCES})")
    raw = native_call(_OP, "GetComponents", lambda: document.GetComponents(False))
    items = sequence(raw, "assembly components", MAX_OCCURRENCES)
    require(len(items) == count, "incomplete assembly component array")
    components, sources, versions, rows = {}, {}, {}, []
    for component in items:
        row = _component(component, sources)
        rows.append(row)
        components[row["name"]] = component
        if files:
            path = row["reported_path"]
            if row["virtual"] is not False or not path:
                row["file_observation"] = "out_of_scope"
            else:
                if path not in versions:
                    versions[path] = observe_file(assembly_path, path)
                row["file_observation"] = versions[path][0]
                local = sibling(assembly_path, row)
                if local:
                    if local not in versions:
                        versions[local] = observe_file(assembly_path, local)
                    row["sibling_candidate"] = dict(path=local, observation=versions[local][0])
    require(len({key.casefold() for key in components}) == count, "ambiguous component instance names")
    rows.sort(key=lambda row: row["name"].casefold())
    unloaded = _optional(document, "HasUnloadedComponents", bool)
    return (rows, unloaded, versions), components, sources


def _frame(app, document):
    frame = _snapshot(app, document, stage=_OP)
    state = frame.pop("assembly")
    require(not state["view_only"], "assembly reference diagnostics require a non-view-only assembly")
    return dict(frame, configuration=state["configuration"], update_stamp=state["update_stamp"],
                read_only=state["readonly"], modified=state["modified"])


def begin(app, document, descriptor, rebuild, pair, files):
    check_pair(pair)
    before = _frame(app, document)
    require(before["needs_rebuild"] == rebuild
            and all(before[k] == descriptor[k] for k in ("update_stamp", "modified")),
            "assembly changed before reference diagnostics")
    path = descriptor["path"]
    first, components, sources = _inventory(document, path, files)

    def finish():
        second, current, loaded = _inventory(document, path, files)
        require(first == second, "component or file observations changed during diagnostics")
        for original, again in ((components, current), (sources, loaded)):
            require(original.keys() == again.keys(), "assembly reference inventory changed")
            for key, old in original.items():
                require(_same(app, old, again[key]) and _same(app, again[key], old),
                        "assembly reference identity changed during diagnostics")
        require(path == _com_value(document, "GetPathName") and before == _frame(app, document),
                "assembly state changed during reference diagnostics")
        rows, unloaded, _ = first
        return dict(**before, scope="active_configuration_occurrences", files_requested=files,
                    interference_checked=False, has_unloaded_components=unloaded,
                    components=rows, **summary(rows, unloaded, pair))

    return finish
