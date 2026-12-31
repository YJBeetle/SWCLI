"""Observe equations or replace one independent global formula on the active document."""
import math
import re

from ..document_unit_profile import FIELDS
from ..equation_expression import evaluate, parse_name
from .native_trace import native_call
from .windows import _com_value as read
from .windows_documents import diagnose_active_windows_document
from .windows_entity_observation import _identical
from .windows_feature_depth import _running_command
from .windows_parametric import equations, state
from .windows_parametric_edits import _enabled, require


def _check(context, doc, stamp, config, path, *, writing=False):
    registry = context.documents
    require(registry.resolve(context.document_id, session_id=context.session_id) is context.entry
            and registry.is_active(context.entry)
            and _identical(context.app, context.entry.document, doc)
            and _identical(context.app, doc, context.entry.document), "active document changed")
    require(registry.require_lease(context.entry, session_id=context.session_id,
                                   lease_id=context.lease_id) is not None, "lease expired")
    kind = read(doc, "GetType")
    require(type(kind) is int and kind in (1, 2) and read(doc, "IsOpenedViewOnly") is False,
            "expected an editable-mode part or assembly")
    if kind == 2:
        component = read(doc, "GetEditTargetComponent")
        require((component is None or read(component, "IsRoot") is True)
                and _identical(context.app, read(doc, "GetEditTarget"), doc), "in-context editing")
    if writing:
        require(path and read(doc, "IsOpenedReadOnly") is False
                and list(read(doc, "GetConfigurationNames")) == [config], "expected saved single-configuration model")
        require(read(read(doc, "SketchManager"), "ActiveSketch") is None
                and read(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0
                and _running_command(context.app)["ui_active"] is False, "busy document")
        ext = read(doc, "Extension")
        for key in ("linear.unit", "angular.unit"):
            code = ext.GetUserPreferenceInteger(FIELDS[key]["id"], 0)
            require(type(code) is int and code == 0, "expected mm and degrees")
    require(read(doc, "GetPathName") == path and type(stamp) is int
            and state(doc)[:2] == (config, stamp), "stale document, configuration or stamp")


def _dimension(doc, name):
    dim = native_call("read", "Parameter", lambda: doc.Parameter(name))
    require(dim is not None, "unresolved dimension " + name)
    full = read(dim, "FullName")
    require(full == name or (full.startswith(name + "@") and full.count("@") == 2),
            "dimension reference mismatch " + name)
    owner = doc.FeatureByName(name.split("@")[1])
    require(owner is not None and read(owner, "GetTypeName2") == "ProfileFeature"
            and read(owner, "IsRolledBack") is False, "expected a local planar sketch")
    kind = read(dim, "GetType")
    value = read(dim, "SystemValue")
    require(type(kind) is int and kind in (0, 1) and type(value) in (float, int) and math.isfinite(value),
            "unsupported dimension " + name)
    return (value * 1000, "length") if not kind else (math.degrees(value), "angle")


def _healthy(context, doc):
    reply = diagnose_active_windows_document(app=context.app, document=doc)
    require(reply["ok"] and reply["diagnostics"]["healthy"] and not reply["diagnostics"]["truncated"]
            and reply["needs_rebuild"] == 0, "expected healthy rebuilt model")


def _matches(a, b):
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-8)


def _plan(doc, data, rows):
    name = data["name"]
    keys = [parse_name(row["expression"]).casefold() if row["global_variable"] else None for row in rows]
    require(keys.count(name.casefold()) == 1, "missing or ambiguous equation")
    index = keys.index(name.casefold())
    old = rows[index]
    require(old["global_variable"] and old["configuration_option"] == 2
            and old["expression"] == data["expected"] and data["expected"] != data["expression"],
            "expected a changed, all-configurations global with exact original text")
    for row in rows:
        refs = re.findall(r'"([^"]+)"', row["expression"].partition("=")[2])
        require(all(ref.casefold() != name.casefold() for ref in refs), "dependent or cyclic equation")
    require(parse_name(old["expression"]) == name, "expected exact global variable name")

    def resolve(key):
        return _dimension(doc, key)

    value = evaluate(name, data["expression"], resolve)
    require(_matches(value, data["expected_value"]), "unexpected formula value")
    return index, value


def execute(context, values):
    op = context.operation
    writing = op == "document.set-equation"
    result = dict(ok=False, action=op)
    if writing:
        result.update(attempted=False, may_have_changed=False)
    try:
        doc = context.entry.document
        path = read(doc, "GetPathName")
        config, stamp, dirty = state(doc)
        require(op in ("document.equations", "document.set-equation"), "unsupported equation operation")
        require(stamp == context.expected_update_stamp, "stale update stamp")
        _check(context, doc, stamp, config, path, writing=writing)
        manager = read(doc, "GetEquationMgr")
        rows = equations(manager)
        if not writing:
            _check(context, doc, stamp, config, path)
            require(state(doc)[2] == dirty, "document modification state changed")
            return dict(result, ok=True, configuration=config, equations=rows)
        require(config == values["configuration"] and not dirty, "expected clean model and requested configuration")
        _enabled(manager)
        _healthy(context, doc)
        index, value = _plan(doc, values, rows)
        _check(context, doc, stamp, config, path, writing=True)
        _enabled(manager)
        require(equations(manager) == rows and state(doc) == (config, stamp, False), "equations changed before write")
        result.update(attempted=True, may_have_changed=True)
        native_call("write", "Equation", lambda: manager._oleobj_.InvokeTypes(
            8, 0, 4, (24, 0), ((3, 1), (8, 1)), index, values["expression"]))
        _check(context, doc, state(doc)[1], config, path, writing=True)
        code = read(manager, "EvaluateAll")
        require(type(code) is int and code == -1, "equation evaluation failed")
        _check(context, doc, state(doc)[1], config, path, writing=True)
        require(read(doc, "EditRebuild3") is True, "rebuild failed")
        new_stamp = state(doc)[1]
        _check(context, doc, new_stamp, config, path, writing=True)
        _healthy(context, doc)
        manager = read(doc, "GetEquationMgr")
        _enabled(manager)
        after = equations(manager)
        require(len(after) == len(rows), "equation count changed")
        expected = list(rows)
        expected[index] = dict(rows[index], expression=values["expression"], value=after[index]["value"])
        require(after == expected and _matches(after[index]["value"], value)
                and _matches(evaluate(values["name"], values["expression"], lambda key: _dimension(doc, key)), value),
                "formula or equation values differ after rebuild")
        _check(context, doc, new_stamp, config, path, writing=True)
        require(state(doc)[2], "expected modified document")
        return dict(result, ok=True, configuration=config, equations=after,
                    before_equations=rows, rebuilt=True, needs_rebuild=0)
    except Exception as exc:
        return dict(result, error=dict(type=type(exc).__name__, message=str(exc)))
