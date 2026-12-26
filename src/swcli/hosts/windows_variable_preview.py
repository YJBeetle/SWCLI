"""Compare an isolated, unsaved variable edit with its read-only source."""
from copy import deepcopy
from dataclasses import dataclass, replace
import secrets
import math
from pathlib import Path
import tempfile

from ..parametric_edits import VARIABLES
from .windows import _com_value as read
from .windows_documents import open_windows_document_with_handle
from .windows_experiment_directory import TrialDirectory
from .windows_experiment_ownership import require_owner
from .windows_feature_inspection import _integer, _same, _state
from .windows_measurements import measure_part_windows
from .windows_multibody_references import scoped_path
from .windows_parametric import equations
from .windows_parametric_edits import edit, require
from .windows_variable_preview_files import (
    Snapshot, capture, capture_after_copy_transition, differences, discard_copy, version,
)
from .windows_volume_diff import compare


def _standalone(app, doc, path):
    ext = read(doc, "Extension")
    manager = read(doc, "GetEquationMgr")
    config = read(read(doc, "ConfigurationManager"), "ActiveConfiguration")
    require(read(config, "IsDerived") is False and read(ext, "HasDesignTable") is False
            and read(manager, "LinkToFile") is False, "derived configuration or external controls")
    for obj, key in ((ext, "ListExternalFileReferencesCount"),
                     (doc, "ListAuxiliaryExternalFileReferencesCount"), (ext, "NeedsRebuild2")):
        require(_integer(read(obj, key), key) == 0, key + " must be zero")
    if path is not None:  # An untitled live model has no file dependency graph.
        require(app.GetDocumentDependencies2(str(path), False, False, False) in (None, (), []),
                "external file dependencies")
    return equations(manager)


def _owned(app, source, copy, path, title):
    require(read(app, "Visible") is False and read(app, "GetDocumentCount") == 2
            and not _same(app, source, copy) and _same(app, read(app, "ActiveDoc"), copy)
            and Path(read(copy, "GetPathName")) == path and read(copy, "GetTitle") == title
            and title.casefold() in (path.name.casefold(), path.stem.casefold())
            and read(source, "GetTitle").casefold() != title.casefold(), "preview ownership changed")


def _host(context):
    docs = context.documents
    require(not docs.experiment_restore_failed, "preview worker recovery required")
    if docs.experiment_owner is not None:
        require_owner(context)
        return docs.experiment_owner[1], True
    # Existing hidden sessions never grant authority to set a CAD directory.
    pid = _integer(read(context.app, "GetProcessID"), "process ID")
    require(pid > 0, "invalid preview host")
    return pid, False


def _inventory(context, host, source, copy=None):
    """Bind the complete document set, independently of document order."""
    app = context.app
    require(_host(context) == host, "preview host changed")
    expected = (source,) if copy is None else (source, copy)
    handles = read(app, "GetDocuments")
    require(isinstance(handles, (tuple, list)) and len(handles) == len(expected),
            "preview document inventory incomplete")

    def same(a, b):
        forward = _same(app, a, b)
        require(a is not None and b is not None and forward == _same(app, b, a),
                "asymmetric preview identity")
        return forward

    rows = [tuple(same(handle, item) for item in expected) for handle in handles]
    require(set(rows) == ({(True,)} if copy is None else {(True, False), (False, True)})
            and same(context.entry.document, source) and same(read(app, "ActiveDoc"), expected[-1]),
            "preview document binding changed")


def preview(context, data):
    app, docs, source = context.app, context.documents, context.entry.document
    result = dict(ok=False, action=context.operation, copy_attempted=False, discarded=False,
                  source_unchanged=False, cleanup_errors=[])
    data = dict(data)
    prepare = data.pop("prepare_apply", False)
    errors = result["cleanup_errors"]
    directory = root = copy = entry = original_file = copy_file = title = None
    writer_transition = "writer close unconfirmed"
    opening = False
    can_discard = True

    def guard(count):
        _inventory(context, host, source, copy if count == 2 else None)
        require(read(app, "Visible") is False and _integer(read(app, "GetDocumentCount"), "count") == count,
                "requires an isolated hidden instance")
        require(docs.resolve(context.document_id, session_id=context.session_id) is context.entry
                and docs.require_lease(context.entry, session_id=context.session_id,
                                       lease_id=context.lease_id) is not None, "source lease lost")
        state, _, active = _state(app, source)
        require(state == initial and Path(read(source, "GetPathName")) == path
                and read(source, "IsOpenedReadOnly") is True and read(source, "IsOpenedViewOnly") is False
                and read(source, "SelectionManager").GetSelectedObjectCount2(-1) == 0
                and (count == 2 or _same(app, active, source)), "source changed or not read-only")

    def diff():
        metrics = compare(context, dict(other_document_id=entry.document_id,
                                        other_update_stamp=read(copy, "GetUpdateStamp"),
                                        translation_mm=[0., 0., 0.]))
        require(metrics["ok"], str(metrics.get("error")))
        return {key: metrics[key] for key in ("added_mm3", "removed_mm3", "net_mm3", "intersection_mm3")}

    try:
        host = _host(context)
        initial = _state(app, source)[0]
        scoped_path(source, initial)
        path = Path(read(source, "GetPathName"))
        require(not initial["modified"] and initial["configuration"] == data["configuration"]
                and initial["update_stamp"] == context.expected_update_stamp, "clean current part required")
        guard(1)
        original = _standalone(app, source, path)
        directory = TrialDirectory(app)
        root = Path(tempfile.mkdtemp(prefix="swcli-preview-"))
        directory.bind_root(root)
        target = root / (root.name + ".SLDPRT")
        with target.open("x+b") as out:
            original_file = capture(path, output=out, stage="source while copying")
            out.flush()
            created = version(out)
        # Windows updates write times on close. Match the created handle
        # before accepting a stable post-close version for later deletion.
        candidate = capture(target, stage="copy after writer close")
        writer_transition = "writer flush->close " + differences(created, candidate.version)
        require(candidate.version.identity == created.identity and candidate.version.attributes == created.attributes
                and candidate.version.links == created.links == 1 and candidate.digest == original_file.digest,
                f"copy mismatch ({writer_transition})")
        copy_file = candidate
        capture(path, expected=original_file, stage="source after copy")
        guard(1)
        capture(target, expected=copy_file, stage="copy before open")
        directory.observe("beforeOpen")
        opening = True
        opened, copy = open_windows_document_with_handle(str(target), app=app, mode="resolved", read_only=False)
        directory.observe("afterOpen", transition=True)
        require(copy is not None, "preview open failed")
        title = read(copy, "GetTitle")
        _owned(app, source, copy, target, title)
        mode = opened["open_mode"]
        require(opened["ok"] and mode["actual"] == "resolved" and mode["actual_read_only"] is False
                and mode["view_only"] is False and read(copy, "GetSaveFlag") is False, "invalid copy mode")
        copy_file = capture_after_copy_transition(target, expected=copy_file,
                                                  stage=f"copy after open, {writer_transition}")
        scoped_path(copy, _state(app, copy)[0])
        require(_standalone(app, copy, target) == original, "equations differ on disk")
        entry = docs.register(copy)
        require(entry.document_id != context.document_id, "copy registration collision")
        stamp = read(copy, "GetUpdateStamp")
        baseline = diff()
        require(max(baseline["added_mm3"], baseline["removed_mm3"]) <= 1e-6, "baseline differs")
        lease = docs.acquire_lease(entry, session_id=context.session_id, ttl_seconds=180)
        guard(2)
        _owned(app, source, copy, target, title)
        capture(path, expected=original_file, stage="source before edit")
        capture(target, expected=copy_file, stage=f"copy before edit, {writer_transition}")
        trial = replace(context, operation=VARIABLES, entry=entry, document_id=entry.document_id,
                        expected_update_stamp=stamp, lease_id=lease["lease_id"])

        def variable_guard():
            directory.observe("variable")
            guard(2)
            _owned(app, source, copy, target, title)

        result["copy_attempted"] = True
        edited = edit(trial, data, before_variable_mutation=variable_guard)
        result["copy_attempted"] = edited["attempted"]
        errors.extend(edited["cleanup_errors"])
        if not edited["ok"]:
            result["error"] = edited["error"]
        else:
            metrics = diff()
            require(abs(metrics["added_mm3"] - metrics["removed_mm3"] - metrics["net_mm3"]) <= 1e-6,
                    "inconsistent volume difference")
            completed = edited["completed"]
            if prepare:
                expected_rows = equations(read(copy, "GetEquationMgr"))
    except Exception as exc:
        result["error"] = dict(type=type(exc).__name__, message=str(exc))
    finally:
        if opening:
            can_discard = False
            try:
                require(copy is not None, "cannot confirm open outcome")
                guard(2)
                directory.observe("beforeClose")
                _owned(app, source, copy, target, title)
                # A disk conflict prevents deletion even if closing SOLIDWORKS
                # later restores the old metadata. Close only our own document.
                before_close = None
                try:
                    before_close = capture(target, expected=copy_file, stage="copy before close")
                except Exception as exc:
                    errors.append(str(exc))
                guard(2)
                _owned(app, source, copy, target, title)
                directory.observe("dispatchClose")
                app.CloseDoc(title)
                directory.observe("afterClose", transition=True)
                guard(1)
                if entry is not None and entry.document_id != context.document_id:
                    docs.forget(entry.document_id)
                opening = False
                if before_close is not None:
                    copy_file = capture_after_copy_transition(target, expected=before_close,
                                                              stage=f"copy after close, {writer_transition}")
                    can_discard = True
            except Exception as exc:
                errors.append(str(exc))
        if opening:
            # Open/Close can change CAD cwd even when the COM call raises.
            # Do not redirect CAD or delete anything with a live or unknown copy.
            errors.append("preview release unconfirmed; worker retirement required")
        elif root is not None:
            try:
                require(host[1] or not directory.in_snapshot, "cannot restore a shared CAD working directory")
                directory.restore(lambda: guard(1))
                if can_discard:
                    guard(1)
                    directory.observe("beforeDiscard")
                    discard_copy(target, copy_file, stage=f"copy cleanup, {writer_transition}")
                    directory.remove_empty()
                    result["discarded"] = True
            except Exception as exc:
                errors.append(str(exc))
        if original_file is not None:
            try:
                guard(1)
                require(_standalone(app, source, path) == original, "source no longer matches")
                capture(path, expected=original_file, stage="source after cleanup")
                guard(1)
                result["source_unchanged"] = True
            except Exception as exc:
                errors.append(str(exc))
    if errors:
        docs.experiment_restore_failed = True
        result.setdefault("error", dict(type="PreviewCleanupFailed", message=errors[0]))
    if "error" not in result:
        if prepare:
            token = "pv-" + secrets.token_hex(16)
            docs.variable_preview = _Preview(
                token, context.session_id, context.document_id, host, docs._clock() + 300,
                path, original_file, deepcopy(data), original, expected_rows,
                metrics["intersection_mm3"] + metrics["removed_mm3"],
                metrics["intersection_mm3"] + metrics["added_mm3"])
            result["preview_id"] = token
        result.update(ok=True, source_sha256=original_file.digest, completed=completed, **metrics)
    return result


@dataclass(frozen=True)
class _Preview:
    token: str
    session: str
    source_id: str
    host: tuple
    expires: float
    path: Path
    source: Snapshot
    plan: dict
    original: list
    expected_rows: list
    before_mm3: float
    after_mm3: float


def _check_volume(doc, expected):
    measurement = measure_part_windows(document=doc)
    require(measurement["ok"] and math.isclose(measurement["metrics"]["volume_mm3"], expected,
                                               rel_tol=1e-9, abs_tol=1e-5), "volume differs from preview")
    return measurement["metrics"]["volume_mm3"]


def apply_preview(context, data):
    """Consume one worker-local preview. Never silently fall back to an ordinary edit."""
    docs, app, doc = context.documents, context.app, context.entry.document
    result = dict(ok=False, action=context.operation, attempted=False, may_have_changed=False,
                  completed=[], cleanup_errors=[])
    try:
        ticket = docs.variable_preview
        plan = dict(data)
        token = plan.pop("preview_id")
        require(ticket is not None and ticket.token == token and ticket.session == context.session_id,
                "unknown preview or wrong session")
        # The worker serializes operations. Retire the ticket even on a failed recheck.
        docs.variable_preview = None
        require(context.document_id != ticket.source_id and ticket.plan == plan,
                "reopen the source and use the exact preview plan")

        def target_state(after):
            _inventory(context, ticket.host, doc)
            require(read(app, "Visible") is False and read(app, "GetDocumentCount") == 1
                    and docs.resolve(context.document_id, session_id=context.session_id) is context.entry
                    and docs.require_lease(context.entry, session_id=context.session_id,
                                           lease_id=context.lease_id) is not None,
                    "isolated document or lease lost")
            state, _, active = _state(app, doc)
            require(_same(app, active, doc) and state["configuration"] == plan["configuration"]
                    and (after is None or state["modified"] is after) and read(doc, "IsOpenedReadOnly") is False
                    and read(doc, "IsOpenedViewOnly") is False
                    and read(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0
                    and (after is not False or state["update_stamp"] == context.expected_update_stamp),
                    "unexpected active part state")
            scoped_path(doc, state)
            require(Path(read(doc, "GetPathName")) == ticket.path, "source path changed")
            return state

        def check_target(after=False, *, stage="apply before first write"):
            state = target_state(after)
            rows = _standalone(app, doc, ticket.path)
            require(rows == (ticket.expected_rows if after else ticket.original), "equations differ from preview")
            capture(ticket.path, expected=ticket.source, stage=stage)
            require(target_state(after) == state, "part changed during preview recheck")
            require(after or docs._clock() < ticket.expires, "preview expired")
            return state

        check_target(stage="apply reopen")
        _check_volume(doc, ticket.before_mm3)
        result = edit(replace(context, operation=VARIABLES), deepcopy(ticket.plan),
                      before_first_write=check_target, before_variable_mutation=lambda: target_state(None))
        result["action"] = context.operation
        if result["ok"]:
            _check_volume(doc, ticket.after_mm3)
            final = check_target(after=True, stage="apply after edit")
            require(final["update_stamp"] == result["parametric"]["update_stamp"], "unexpected final stamp")
    except Exception as exc:
        result.update(ok=False, error=dict(type=type(exc).__name__, message=str(exc)))
    return result
