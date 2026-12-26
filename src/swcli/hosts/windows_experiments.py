"""Disposable trials of the live part. Never replace, reopen or save the source."""
from copy import deepcopy
from dataclasses import dataclass, replace
import math
from pathlib import Path
import secrets
import tempfile

from ..experiments import ACTIVATION_REVISION, ACTIVATION_UNWRITTEN, METRICS, check_plan, fingerprint
from ..parametric_edits import LITERAL, VARIABLES
from . import windows_experiment_dimensions as lengths
from .native_trace import native_call
from .windows_experiment_directory import TrialDirectory, safe_error
from .windows_experiment_ownership import (
    activate_snapshot, confirm_hidden, hidden_part_open, pair, require_owner, visibility,
)
from .windows import _com_value as read
from .windows_documents import diagnose_active_windows_document, open_windows_document_with_handle
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _integer, _same, _state
from .windows_parametric_edits import edit, require
from .windows_save_as import save_as3
from .windows_sketch_inspection import _feature_id, _list_features
from .windows_variable_preview import _check_volume, _owned, _standalone
from .windows_variable_preview_files import capture, capture_after_copy_transition, discard_copy
from .windows_volume_diff import compare


@dataclass(frozen=True)
class Ticket:
    token: str
    session: str
    document_id: str
    entry: object
    native_document: object
    lease_id: str
    stamp: int
    expires: float
    plan: dict
    baseline: dict
    reference: bytes
    expected: dict
    before_mm3: float
    after_mm3: float
    dimension: object = None
    original_solid: object = None
    trial_solid: object = None


def _same_object(app, left, right):
    return left is not None and right is not None and _same(app, left, right) and _same(app, right, left)


def _bound(ctx, plan, count, *, active=True, after=False):
    docs, app, doc = ctx.documents, ctx.app, ctx.entry.document
    require_owner(ctx)
    require(docs.resolve(ctx.document_id, session_id=ctx.session_id) is ctx.entry
            and _same_object(app, doc, ctx.entry.document)
            and docs.require_lease(ctx.entry, session_id=ctx.session_id, lease_id=ctx.lease_id) is not None,
            "experiment document or lease changed")
    state, _, foreground = _state(app, doc)
    require(read(app, "Visible") is False and _integer(read(app, "GetDocumentCount"), "document count") == count
            and _integer(read(doc, "GetType"), "document type") == 1
            and read(doc, "IsOpenedViewOnly") is False and read(doc, "IsOpenedReadOnly") is False
            and not state["editing"] and not _running_command(app)["ui_active"]
            and _integer(read(doc, "SelectionManager").GetSelectedObjectCount2(-1), "selection count") == 0
            and state["configuration"] == plan["configuration"]
            and (not active or _same_object(app, foreground, doc)), "requires idle isolated writable active part")
    if after is not None:
        require((state["update_stamp"] != ctx.expected_update_stamp) is after
                and state["modified"] is (True if after else plan["source_modified"]), "stamp or dirty state changed")
    return state


def _configurations(doc, plan):
    names = read(doc, "GetConfigurationNames")
    require(isinstance(names, (tuple, list)) and list(names) == plan["configurations"]
            and len(names) == _integer(read(doc, "GetConfigurationCount"), "configuration count"),
            "configuration inventory differs")
    ids = {}
    for name in names:
        cfg = doc.GetConfigurationByName(name)
        require(cfg is not None and read(cfg, "Name") == name and read(cfg, "GetParent") is None
                and read(cfg, "IsDerived") is False, "independent named configurations required")
        ids[name] = _integer(read(cfg, "GetID"), "configuration ID")
    active = read(read(doc, "ConfigurationManager"), "ActiveConfiguration")
    require(len(set(ids.values())) == len(ids) and min(ids.values()) >= 0
            and ids[plan["configuration"]] == _integer(read(active, "GetID"), "active ID"),
            "configuration identity conflict")
    return ids


def _name_array(name):
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, (name,))


def _suppression(feature, plan):
    result = {}
    feature._FlagAsMethod("IsSuppressed2")
    for name in plan["configurations"]:
        raw = native_call("experiment", "IsSuppressed2", lambda: feature.IsSuppressed2(3, _name_array(name)))
        require(isinstance(raw, (tuple, list)) and len(raw) == 1 and type(raw[0]) is bool,
                "unavailable named suppression")
        result[name] = raw[0]
    return result


def _target(app, doc, specification, reference):
    matches = [f for f in _list_features(app, doc) if read(f, "Name") == specification["name"]]
    require(len(matches) == 1 and read(matches[0], "GetTypeName2") == specification["kind"]
            and read(matches[0], "IsRolledBack") is False, "missing or ambiguous target feature")
    feature = matches[0]
    if reference:
        resolved = resolve_verified_reference(read(doc, "Extension"), reference)
        require(_same_object(app, feature, resolved), "feature reference changed")
    return feature


def _frame(app, doc, plan, path, reference=b"", *, after=False, activation_check=False):
    ids = _configurations(doc, plan)
    rows = _standalone(app, doc, path)
    reply = diagnose_active_windows_document(app=app, document=doc, parametric=True)
    require(reply["ok"] and not reply["diagnostics"]["truncated"] and reply["diagnostics"]["healthy"]
            and reply["needs_rebuild"] == 0, "complete healthy part required")
    frame = reply["parametric"]
    if activation_check:
        diagnostics = reply["diagnostics"]
        require(reply["ok"] is True and type(reply["needs_rebuild"]) is int
                and reply.get("warnings", []) == [] and diagnostics["healthy"] is True
                and diagnostics["truncated"] is False and diagnostics["issues"] == []
                and type(diagnostics["issue_count"]) is int and diagnostics["issue_count"] == 0
                and type(diagnostics["scanned_feature_count"]) is int
                and diagnostics["scanned_feature_count"] == len(frame["features"]) > 0,
                "unwritten activation status requires complete healthy diagnostics")
    require(frame["scope"] == "tree_end" and frame["equations"] == rows
            and frame["configuration"] == plan["configuration"], "unstable or rolled back part")
    proof = dict(configurations=ids, equations=rows, features=frame["features"])
    if "feature" in plan or "dimension" in plan:
        spec = plan.get("feature") or plan["dimension"]
        feature = _target(app, doc, spec, reference)
        statuses = _suppression(feature, plan)
        expected = False if "dimension" in plan else spec["suppress" if after else "expected_suppressed"]
        observed = [row for row in frame["features"] if row["name"] == spec["name"]]
        require(len(observed) == 1 and observed[0]["kind"] == spec["kind"]
                and observed[0]["suppressed"] is expected and statuses[plan["configuration"]] is expected,
                "feature suppression differs")
        proof.update(target_id=_feature_id(feature), suppression=statuses)
        if "dimension" in plan:
            require(not any(statuses.values()), "dimension owner suppressed in another configuration")
            _, proof["values_mm"] = lengths.observe(app, doc, feature, plan, after=after)
    return proof


def _snapshot_changes(plan, live, observed):
    """Bind only a changed literal's assignment spacing on the disposable copy.

    SaveAs3 can serialize '"depth" = 9' as '"depth"= 9'. The caller must
    still supply the exact expression from the live document. Keep all
    non-target equations, numeric tokens and other observations exact.
    """
    source, saved = live["equations"], observed["equations"]
    if (not plan.get("changes") or not plan["source_modified"] or len(source) != len(saved)
            or dict(observed, equations=source) != live):
        return None
    changes = deepcopy(plan["changes"])
    by_name = {c["name"]: c for c in changes}
    for before, after in zip(source, saved):
        if before == after:
            continue
        old, new = before.get("expression"), after.get("expression")
        if (not isinstance(old, str) or not isinstance(new, str)
                or before.get("global_variable") is not True or before.get("configuration_option") != 2
                or dict(after, expression=old) != before or "\t" in old + new):
            return None
        a, b = LITERAL.fullmatch(old), LITERAL.fullmatch(new)
        if not a or not b or a.groups() != b.groups():
            return None
        change = by_name.pop(a[1], None)
        if (change is None or "expected_coefficient" in change or change["expected"] != old
                or type(before.get("value")) not in (float, int) or before["value"] != float(a[2])):
            return None
        change["expected"] = new
    return changes


def _frame_difference(live, snapshot):
    """Describe rejected observations using fixed labels only, never host data."""
    labels = []
    missing = object()

    def rows(prefix, before, after, fields):
        if len(before) != len(after):
            labels.append(prefix + ".count")
        for index, (left, right) in enumerate(zip(before, after)):
            if len(labels) >= 8:
                return
            if left == right:
                continue
            for field in fields:
                a, b = left.get(field, missing), right.get(field, missing)
                if a == b:
                    continue
                label = f"{prefix}[{index}].{field}"
                if field == "equation_curves" and isinstance(a, list) and isinstance(b, list):
                    rows(label, a, b, ("segment_id", "xyz", "parameter_range", "angle_range",
                                      "rotation_and_offsets", "locked", "endpoints_m",
                                      "domain_quartiles_m", "length_m"))
                else:
                    if (field == "expression" and isinstance(a, str) and isinstance(b, str)
                            and a.replace(" ", "") == b.replace(" ", "")):
                        label += ".spaces"
                    labels.append(label)

    if live["configurations"] != snapshot["configurations"]:
        labels.append("configurations.ids")
    rows("equations", live["equations"], snapshot["equations"],
         ("index", "expression", "value", "global_variable", "configuration_option"))
    rows("features", live["features"], snapshot["features"],
         ("index", "name", "kind", "rolled_back", "suppressed", "equation_curves"))
    for key in ("target_id", "suppression", "values_mm"):
        if live.get(key, missing) != snapshot.get(key, missing):
            labels.append(key)
    return ", ".join(labels[:8]) or "other"


def _source(ctx, plan, reference, *, after=False):
    doc = ctx.entry.document
    state = _bound(ctx, plan, 1, after=after)
    raw, title = read(doc, "GetPathName"), read(doc, "GetTitle")
    require(isinstance(raw, str) and title, "source identity unavailable")
    path = Path(raw) if raw else None
    if path:
        require(path.is_absolute() and path.suffix.lower() == ".sldprt" and not path.is_symlink(),
                "unexpected part path")
    disk = capture(path, stage="experiment source") if path else None
    frame = _frame(ctx.app, doc, plan, path, reference, after=after)
    require(_bound(ctx, plan, 1, after=after) == state and read(doc, "GetPathName") == raw
            and read(doc, "GetTitle") == title, "live source changed during inspection")
    control = visibility(ctx.app, doc, "source")
    confirm_hidden(control)
    return dict(path=raw, title=title, disk=disk, state=state, frame=frame, control=control)


def _transition(before, after, plan):
    require(before["configurations"] == after["configurations"], "configuration identity changed")
    if "dimension" in plan:
        lengths.check_scope(plan, before["values_mm"], after["values_mm"])
        require(dict(before, values_mm=after["values_mm"]) == after,
                "length change affected tree, suppression, equations or feature identity")
    if "feature" in plan:
        expected = deepcopy(before)
        spec = plan["feature"]
        expected["suppression"][plan["configuration"]] = spec["suppress"]
        for row in expected["features"]:
            if row["name"] == spec["name"]:
                row["suppressed"] = spec["suppress"]
        require(expected == after, "suppression changed another feature, equation or configuration")


def _change(ctx, plan, reference, guard, result, *, trial, variable_guard, bound=None):
    flag = "copy_attempted" if trial else "attempted"
    if "changes" in plan:
        edited = edit(replace(ctx, operation=VARIABLES),
                      {k: plan[k] for k in ("configuration", "scope", "changes")},
                      before_first_write=guard, before_variable_mutation=variable_guard)
        result[flag] = edited["attempted"]
        if not trial:
            result["may_have_changed"] = edited["may_have_changed"]
        result["completed"] = edited["completed"]
        result["cleanup_errors"].extend(edited["cleanup_errors"])
        if not edited["ok"]:
            result["error"] = edited["error"]
            raise ValueError("variable experiment failed")
        return
    doc = ctx.entry.document
    spec = plan.get("feature") or plan["dimension"]
    feature = _target(ctx.app, doc, spec, reference)
    if "dimension" in plan:
        parameter, result["before_mm"] = lengths.observe(ctx.app, doc, feature, plan, bound=bound)

        def parameter_guard():
            guard()
            if trial:
                current = _target(ctx.app, doc, spec, reference)
                _, values = lengths.observe(ctx.app, doc, current, plan, bound=parameter)
                require(values == result["before_mm"], "trial dimension changed before write")
                _bound(ctx, plan, 2)

        lengths.change(parameter, spec["value_mm"], parameter_guard, result, trial)
    else:
        names = _name_array(plan["configuration"])
        feature._FlagAsMethod("SetSuppression2")
        guard()
        result[flag] = True
        if not trial:
            result["may_have_changed"] = True
        value = native_call("experiment", "SetSuppression2",
                            lambda: feature.SetSuppression2(0 if spec["suppress"] else 1, 3, names))
        require(value is True, "native suppression rejected")
        result["completed"].append("SetSuppression2")
    # Rebuild may be what advances the stamp. Still require ownership and idle state here.
    _bound(ctx, plan, 2 if trial else 1, after=None)
    require(native_call("experiment", "ForceRebuild3", lambda: doc.ForceRebuild3(False)) is True,
            "force rebuild failed")
    result["completed"].append("ForceRebuild3")
    current = _target(ctx.app, doc, spec, reference if "dimension" in plan else b"")
    require(_same_object(ctx.app, feature, current), "target identity changed")
    if "dimension" in plan:
        _, result["after_mm"] = lengths.observe(ctx.app, doc, current, plan, after=True, bound=parameter)
        lengths.check_scope(plan, result["before_mm"], result["after_mm"])


def _diff(ctx, entry):
    result = compare(ctx, dict(other_document_id=entry.document_id,
                               other_update_stamp=read(entry.document, "GetUpdateStamp"),
                               translation_mm=[0., 0., 0.]))
    require(result["ok"] and not result.get("warnings"), str(result.get("error")))
    values = {k: result[k] for k in METRICS}
    require(all(math.isfinite(v) for v in values.values())
            and abs(values["added_mm3"] - values["removed_mm3"] - values["net_mm3"]) <= 1e-6,
            "unverified volume difference")
    return values


def _receipt(ctx, data):
    return dict(ok=False, action=ctx.operation, request_sha256=fingerprint(data), completed=[], cleanup_errors=[])


def _activate_trial(ctx, trial, plan, source, copy, baseline, snapshot, path, title, flags, errors, activation, directory):
    """Only the original may be foreground here. Other paths never dispatch activation."""
    app = ctx.app

    def stamps(phase):
        return {label: native_call("experiment-ownership", phase + "." + label + ".updateStamp",
                                   lambda: read(model, "GetUpdateStamp"))
                for label, model in (("source", source), ("copy", copy))}

    def verify(phase, active):
        current = stamps(phase)
        if active:
            pair(ctx, source, copy, path, title, baseline, "activationResult", flags)
        if baseline["disk"]:
            capture(Path(baseline["path"]), expected=baseline["disk"], stage=phase + " source")
        capture(path, expected=snapshot, stage=phase + " snapshot")
        for label, model, expected in (("source", source, ctx.expected_update_stamp),
                                       ("copy", copy, trial.expected_update_stamp)):
            stamp = current[label]
            require(type(stamp) is int and stamp == expected, f"{phase}: {label} stamp changed")
            pending = native_call("experiment-ownership", phase + "." + label + ".needsRebuild",
                                  lambda: read(read(model, "Extension"), "NeedsRebuild2"))
            require(type(pending) is int and pending == 0, f"{phase}: {label} requires rebuild")
            require(_configurations(model, plan) == baseline["frame"]["configurations"],
                    f"{phase}: {label} configuration changed")
        require(_bound(ctx, plan, 2, active=not active) == baseline["state"], f"{phase}: original changed")
        state = _bound(trial, dict(plan, source_modified=False), 2, active=active)
        require(_same_object(app, trial.entry.document, copy), f"{phase}: rebound snapshot")
        _, is_copy = pair(ctx, source, copy, path, title, baseline, phase, flags, allow_source=not active)
        require(is_copy is active, f"{phase}: foreground changed")
        return state

    revision = read(app, "RevisionNumber")
    before = verify("beforeActivate", False)
    try:
        directory.observe("beforeActivate")
        activate_snapshot(app, path, copy, source, activation)
        directory.observe("afterActivate", transition=True)
        if activation["status"] == ACTIVATION_UNWRITTEN:
            require(revision == ACTIVATION_REVISION == read(app, "RevisionNumber")
                    and flags["GetDocumentVisible"] is False and flags["UserControl"] is True,
                    "unwritten ActivateDoc3 status outside reviewed hidden host")
    except Exception:
        # Preserve the original invocation failure even when activation partially succeeded.
        try:
            pair(ctx, source, copy, path, title, baseline, "activationFailure", flags, allow_source=True)
        except Exception as exc:
            errors.append(f"activation observation: {exc}")
        try:
            stamps("activationFailure")
        except Exception as exc:
            errors.append(f"activation stamps: {exc}")
        raise
    require(verify("afterActivate", True) == before, "activation changed snapshot state")


def preview(ctx, data):
    app, docs, source = ctx.app, ctx.documents, ctx.entry.document
    activation = dict(attempted=False, status=None, status_returned=False, verified_by="unverified")
    result = dict(_receipt(ctx, data), activation=activation, copy_attempted=False, save_attempted=False,
                  source_unchanged=False, discarded=False)
    plan = deepcopy(data)
    prepare = plan.pop("prepare_apply", False)
    reference = b""
    dimension = original_solid = trial_solid = None
    baseline = root = snapshot = entry = copy = title = None
    directory = pair_flags = None
    opening = False
    errors = result["cleanup_errors"]
    try:
        check_plan(plan)
        baseline = _source(ctx, plan, reference)
        require(_same_object(app, source, ctx.entry.document), "source identity changed")
        if "feature" in plan or "dimension" in plan:
            feature = _target(app, source, plan.get("feature") or plan["dimension"], b"")
            reference = capture_verified_reference(app, read(source, "Extension"), feature)
            if "dimension" in plan:
                dimension, _ = lengths.observe(app, source, feature, plan)
                original_solid = lengths.solid(app, source, ctx.expected_update_stamp)
        directory = TrialDirectory(app)
        root = Path(tempfile.mkdtemp(prefix="swcli-live-"))
        directory.bind_root(root)
        path = root / (root.name + ".SLDPRT")
        require(not path.exists() and not path.is_symlink() and not root.is_symlink()
                and baseline["title"].casefold() not in (path.name.casefold(), path.stem.casefold())
                and _source(ctx, plan, reference) == baseline, "unsafe snapshot target or source drift")
        # swSaveAsOptions_Silent | swSaveAsOptions_Copy. No fallback to normal save.
        directory.check_root()
        with path.open("xb"):
            pass
        directory.observe("beforeSaveCopy")
        saved = save_as3(source, str(path), receipt=result, stage="experiment-copy", as_copy=True)
        directory.observe("afterSaveCopy", transition=True)
        require(saved is True and result["save_errors"] == result["save_warnings"] == 0,
                "temporary SaveAs3 copy failed")
        require(_source(ctx, plan, reference) == baseline, "saving a copy disturbed the source")
        require(path.is_file() and not path.is_symlink(), "snapshot path unavailable")
        snapshot = capture(path, stage="live snapshot")
        require(snapshot.version.size > 0 and snapshot.version.links == 1
                and (not baseline["disk"] or baseline["disk"].version.identity != snapshot.version.identity),
                "invalid snapshot identity")
        result["snapshot_sha256"] = snapshot.digest
        control = visibility(app, source, "beforeOpen")
        confirm_hidden(control, baseline["control"])

        def original_only():
            require(_bound(ctx, plan, 1) == baseline["state"] and _same_object(app, source, ctx.entry.document),
                    "original changed before snapshot open")
            handles = read(app, "GetDocuments")
            require(isinstance(handles, (list, tuple)) and len(handles) == 1
                    and _same_object(app, source, handles[0]), "unexpected document before snapshot open")

        original_only()
        with hidden_part_open(ctx, source, control, errors) as masked:
            original_only()
            directory.observe("beforeOpen")
            opening = True
            opened, copy = open_windows_document_with_handle(
                str(path), app=app, mode="resolved", read_only=False, configuration=plan["configuration"])
            directory.observe("afterOpen", transition=True)
            require(copy is not None, "snapshot open failed: " + str(opened.get("error", {}).get("type")))
            title = read(copy, "GetTitle")
            observed, active = pair(ctx, source, copy, path, title, baseline, "afterOpen", masked,
                                    allow_source=True)
            flags = opened["open_mode"]
            require(opened["ok"] and opened["api_errors"] == opened["api_warnings"] == 0
                    and flags["actual"] == "resolved" and flags["actual_read_only"] is False
                    and flags["view_only"] is False and flags["matches_request"] is True,
                    "snapshot not opened resolved and writable")
            snapshot = capture_after_copy_transition(path, expected=snapshot, stage="opened snapshot")
            entry = docs.register(copy)
            require(entry.document_id != ctx.document_id, "snapshot collided with source")
            lease = docs.acquire_lease(entry, session_id=ctx.session_id, ttl_seconds=180)
            opened_stamp = opened["document"]["update_stamp"]
            require(type(opened_stamp) is int and opened["document"]["modified"] is False,
                    "snapshot was dirty or its initial stamp was unreadable")
            trial = replace(ctx, entry=entry, document_id=entry.document_id, lease_id=lease["lease_id"],
                            expected_update_stamp=opened_stamp)
            if not active:
                _activate_trial(ctx, trial, plan, source, copy, baseline, snapshot, path, title, observed, errors,
                                activation, directory)
        if errors:
            raise ValueError(errors[0])
        copy_plan = dict(plan, source_modified=False)
        pair_flags, _ = pair(ctx, source, copy, path, title, baseline, "restored", control)
        _owned(app, source, copy, path, title)

        independent = activation["status"] == ACTIVATION_UNWRITTEN

        if independent:
            require(control["GetDocumentVisible"] is True and opened["ok"] is True
                    and type(opened["api_errors"]) is type(opened["api_warnings"]) is int
                    and opened.get("warnings", []) == [], "unverified activation policy or open warning")

        trial_frame = None

        def guard():
            nonlocal trial_frame
            directory.observe("beforeTrial")
            pair(ctx, source, copy, path, title, baseline, "beforeTrial", pair_flags)
            _owned(app, source, copy, path, title)
            require(_bound(ctx, plan, 2, active=False) == baseline["state"]
                    and read(source, "GetPathName") == baseline["path"]
                    and read(source, "GetTitle") == baseline["title"], "inactive source changed")
            if baseline["disk"]:
                capture(Path(baseline["path"]), expected=baseline["disk"], stage="source before trial")
            capture(path, expected=snapshot, stage="snapshot before trial")
            observed = _frame(app, copy, plan, path, reference, activation_check=independent)
            if trial_frame is None:
                trial_frame = baseline["frame"]
                if observed != trial_frame:
                    changes = _snapshot_changes(plan, trial_frame, observed)
                    if changes is not None:
                        copy_plan["changes"] = changes
                        trial_frame = observed
            if observed != trial_frame:
                detail = _frame_difference(trial_frame, observed)
                raise ValueError(f"snapshot differs from live configuration, equations or tree ({detail})")
            if independent:
                require(read(app, "RevisionNumber") == ACTIVATION_REVISION
                        and _frame(app, source, plan, Path(baseline["path"]) if baseline["disk"] else None,
                                   reference, activation_check=True) == baseline["frame"],
                        "unwritten activation status: original diagnostics changed")
                for label, doc in (("source", source), ("copy", copy)):
                    pending = native_call("experiment-ownership", "verify." + label + ".needsRebuild",
                                          lambda: read(read(doc, "Extension"), "NeedsRebuild2"))
                    require(type(pending) is int and pending == 0, f"activation: {label} requires rebuild")
                require(_bound(ctx, plan, 2, active=False) == baseline["state"]
                        and _same_object(app, trial.entry.document, copy), "activation binding changed")
                pair(ctx, source, copy, path, title, baseline, "verify", pair_flags)
            _bound(trial, copy_plan, 2)

        guard()
        initial = _diff(ctx, entry)
        require(max(initial["added_mm3"], initial["removed_mm3"]) <= 1e-6, "snapshot geometry differs")
        if independent:
            activation.update(verified_by="hidden-pair-postconditions", postconditions=dict(
                revision=ACTIVATION_REVISION, configuration=plan["configuration"],
                source_stamp=ctx.expected_update_stamp, copy_stamp=trial.expected_update_stamp,
                source_modified=baseline["state"]["modified"], copy_modified=False,
                identities_verified=True, files_unchanged=True, configurations_unchanged=True,
                stamps_unchanged=True, both_hidden=True, both_healthy=True, selection_empty=True,
                neither_requires_rebuild=True, policy_restored=True))
        else:
            activation["verified_by"] = "already-active" if active else "native-status"
        def variable_guard():
            # The edited copy may already be dirty. Only the source remains frozen.
            directory.observe("variable")
            require(_bound(ctx, plan, 2, active=False) == baseline["state"], "inactive source changed")
            require(_same_object(app, trial.entry.document, copy)
                    and _configurations(copy, copy_plan) == baseline["frame"]["configurations"],
                    "variable snapshot binding changed")
            _bound(trial, copy_plan, 2, after=None)
            pair(ctx, source, copy, path, title, baseline, "variable", pair_flags)

        _change(trial, copy_plan, reference, guard, result, trial=True, variable_guard=variable_guard)
        state = _bound(trial, copy_plan, 2, after=True)
        expected = _frame(app, copy, plan, path, reference if "dimension" in plan else b"", after=True)
        _transition(baseline["frame"], expected, plan)
        metrics = _diff(ctx, entry)
        before = metrics["intersection_mm3"] + metrics["removed_mm3"]
        after = metrics["intersection_mm3"] + metrics["added_mm3"]
        _check_volume(copy, after)
        if "dimension" in plan:
            require(max(metrics["added_mm3"], metrics["removed_mm3"]) > 1e-6,
                    "dimension did not measurably drive the solid")
            trial_solid = lengths.solid(app, copy, state["update_stamp"])
        require(_bound(trial, copy_plan, 2, after=True) == state, "trial changed during comparison")
    except Exception as exc:
        result.setdefault("error", dict(type=type(exc).__name__, message=safe_error(exc)))
    finally:
        if opening:
            try:
                require(copy is not None and title, "snapshot open outcome unknown")
                require(pair_flags is not None, "snapshot ownership unconfirmed, leaving both documents open")
                pair(ctx, source, copy, path, title, baseline, "beforeClose", pair_flags)
                _owned(app, source, copy, path, title)
                directory.observe("beforeClose")
                prior = capture(path, expected=snapshot, stage="before snapshot close")
                require(_bound(ctx, plan, 2, active=False) == baseline["state"], "source changed before close")
                _bound(trial, copy_plan, 2, after=None)
                require(_same_object(app, trial.entry.document, copy), "rebound snapshot before close")
                pair(ctx, source, copy, path, title, baseline, "close", pair_flags)
                _owned(app, source, copy, path, title)
                directory.observe("dispatchClose")
                app.CloseDoc(title)
                directory.observe("afterClose", transition=True)
                require(_integer(read(app, "GetDocumentCount"), "document count") == 1
                        and _same_object(app, read(app, "ActiveDoc"), source),
                        "snapshot close unconfirmed")
                confirm_hidden(visibility(app, source, "afterClose"), control)
                if entry is not None and entry.document_id != ctx.document_id:
                    docs.forget(entry.document_id)
                snapshot = capture_after_copy_transition(path, expected=prior, stage="closed snapshot")
                opening = False
            except Exception as exc:
                errors.append(safe_error(exc))
        if baseline is not None:
            try:
                require(_source(ctx, plan, reference) == baseline, "source drift after trial")
                if "error" not in result:
                    _check_volume(source, before)
                    if "dimension" in plan:
                        current = _target(app, source, plan["dimension"], reference)
                        lengths.observe(app, source, current, plan, bound=dimension)
                        lengths.confirm_temporary(trial_solid)
                        lengths.compare_solid(app, source, ctx.expected_update_stamp, original_solid)
                        _bound(ctx, plan, 1)
                result["source_unchanged"] = True
            except Exception as exc:
                errors.append(safe_error(exc))
        if root is not None and not opening:
            try:
                require(directory is not None, "snapshot directory ownership unavailable")

                def original_bound():
                    require(result["source_unchanged"] and _source(ctx, plan, reference) == baseline
                            and _same_object(app, ctx.entry.document, source), "original changed before cleanup")
                    handles = read(app, "GetDocuments")
                    require(isinstance(handles, (list, tuple)) and len(handles) == 1
                            and _same_object(app, source, handles[0]), "unexpected document during cleanup")
                    confirm_hidden(visibility(app, source, "cleanup"), baseline["control"])

                directory.restore(original_bound)
                directory.check_root()
                if snapshot is not None and result["source_unchanged"]:
                    discard_copy(path, snapshot)
                    result["discarded"] = True
                directory.remove_empty()
            except Exception as exc:
                errors.append(safe_error(exc))
                if directory is not None and (directory.in_snapshot or directory.uncertain):
                    docs.experiment_restore_failed = True
        elif opening:
            # Open, activate and close can all change CAD cwd before raising.
            # Never trust the last successful pre-call observation, restore cwd
            # or reuse a worker whose document pair was not safely released.
            docs.experiment_restore_failed = True
            try:
                directory.observe("unconfirmedSnapshot")
            except Exception as exc:
                errors.append("snapshot working directory: " + safe_error(exc))
            errors.append("snapshot release unconfirmed; worker retirement required")
    if errors:
        result.setdefault("error", dict(type="ExperimentCleanupFailed", message=errors[0]))
    if "error" not in result:
        if prepare:
            token = "xp-" + secrets.token_hex(16)
            docs.experiment = Ticket(token, ctx.session_id, ctx.document_id, ctx.entry, source, ctx.lease_id,
                                     ctx.expected_update_stamp, docs._clock() + 300, plan, baseline,
                                     reference, expected, before, after, dimension, original_solid, trial_solid)
            result["preview_id"] = token
        result.update(ok=True, **metrics)
    return result


def apply(ctx, data):
    docs, doc = ctx.documents, ctx.entry.document
    result = dict(_receipt(ctx, data), attempted=False, may_have_changed=False, ticket_consumed=False)
    try:
        ticket = docs.experiment
        plan = deepcopy(data)
        token = plan.pop("preview_id")
        require(ticket is not None and token == ticket.token and ticket.session == ctx.session_id,
                "unknown experiment or wrong session")
        docs.experiment = None
        result["ticket_consumed"] = True
        require(ctx.entry is ticket.entry and (ctx.document_id, ctx.lease_id, ctx.expected_update_stamp) ==
                (ticket.document_id, ticket.lease_id, ticket.stamp)
                and fingerprint(plan) == fingerprint(ticket.plan), "experiment context or plan changed")
        plan = deepcopy(ticket.plan)
        check_plan(plan)

        def guard():
            require(docs._clock() < ticket.expires, "experiment expired")
            require(_same_object(ctx.app, ticket.native_document, doc)
                    and _source(ctx, plan, ticket.reference) == ticket.baseline, "source differs from preview")
            _check_volume(doc, ticket.before_mm3)
            if "dimension" in plan:
                lengths.confirm_temporary(ticket.trial_solid)
                lengths.compare_solid(ctx.app, doc, ticket.stamp, ticket.original_solid)
                feature = _target(ctx.app, doc, plan["dimension"], ticket.reference)
                lengths.observe(ctx.app, doc, feature, plan, bound=ticket.dimension)
            _bound(ctx, plan, 1)
            require(docs._clock() < ticket.expires, "experiment expired before write")

        def variable_guard():
            baseline = ticket.baseline
            require(_same_object(ctx.app, ticket.native_document, ctx.entry.document)
                    and read(doc, "GetPathName") == baseline["path"] and read(doc, "GetTitle") == baseline["title"]
                    and _configurations(doc, plan) == baseline["frame"]["configurations"],
                    "variable source binding changed")
            _bound(ctx, plan, 1, after=None)
            confirm_hidden(visibility(ctx.app, doc, "variable"), baseline["control"])

        guard()
        _change(ctx, plan, ticket.reference, guard, result, trial=False,
                bound=ticket.dimension, variable_guard=variable_guard)
        actual = _source(ctx, plan, ticket.reference if "dimension" in plan else b"", after=True)
        require(all(actual[k] == ticket.baseline[k] for k in ("path", "title", "disk", "control"))
                and actual["frame"] == ticket.expected, "result differs from trial or source file changed")
        actual_volume = _check_volume(doc, ticket.after_mm3)
        if "dimension" in plan:
            result["trial_difference_mm3"] = lengths.compare_solid(
                ctx.app, doc, actual["state"]["update_stamp"], ticket.trial_solid)
        require(_bound(ctx, plan, 1, after=True) == actual["state"], "source changed after application")
        result.update(ok=True, volume_mm3=actual_volume)
    except Exception as exc:
        result.setdefault("error", dict(type=type(exc).__name__, message=str(exc)))
    return result
