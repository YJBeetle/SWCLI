"""Compare an isolated, unsaved variable edit with its read-only source."""
from dataclasses import replace
import hashlib
from pathlib import Path
import tempfile

from ..parametric_edits import VARIABLES
from .windows import _com_value as read
from .windows_documents import open_windows_document_with_handle
from .windows_feature_inspection import _integer, _same, _state
from .windows_multibody_references import scoped_path
from .windows_parametric import equations
from .windows_parametric_edits import edit, require
from .windows_volume_diff import compare


def _digest(path, output=None):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
            if output is not None:
                output.write(block)
    return sha.hexdigest()


def _standalone(app, doc, path):
    ext = read(doc, "Extension")
    manager = read(doc, "GetEquationMgr")
    config = read(read(doc, "ConfigurationManager"), "ActiveConfiguration")
    require(read(config, "IsDerived") is False and read(ext, "HasDesignTable") is False
            and read(manager, "LinkToFile") is False, "derived configuration or external controls")
    for obj, key in ((ext, "ListExternalFileReferencesCount"),
                     (doc, "ListAuxiliaryExternalFileReferencesCount"), (ext, "NeedsRebuild2")):
        require(_integer(read(obj, key), key) == 0, key + " must be zero")
    require(app.GetDocumentDependencies2(str(path), False, False, False) in (None, (), []),
            "external file dependencies")
    return equations(manager)


def _owned(app, source, copy, path, title):
    require(read(app, "Visible") is False and read(app, "GetDocumentCount") == 2
            and not _same(app, source, copy) and _same(app, read(app, "ActiveDoc"), copy)
            and Path(read(copy, "GetPathName")) == path and read(copy, "GetTitle") == title
            and title.casefold() in (path.name.casefold(), path.stem.casefold())
            and read(source, "GetTitle").casefold() != title.casefold(), "preview ownership changed")


def preview(context, data):
    app, docs, source = context.app, context.documents, context.entry.document
    result = dict(ok=False, action=context.operation, copy_attempted=False, discarded=False,
                  source_unchanged=False, cleanup_errors=[])
    errors = result["cleanup_errors"]
    root = copy = entry = digest = title = None
    opening = False

    def guard(count):
        require(read(app, "Visible") is False and read(app, "GetDocumentCount") == count,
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
        initial = _state(app, source)[0]
        scoped_path(source, initial)
        path = Path(read(source, "GetPathName"))
        require(not initial["modified"] and initial["configuration"] == data["configuration"]
                and initial["update_stamp"] == context.expected_update_stamp, "clean current part required")
        guard(1)
        original = _standalone(app, source, path)
        root = Path(tempfile.mkdtemp(prefix="swcli-preview-"))
        target = root / (root.name + ".SLDPRT")
        with target.open("xb") as out:
            digest = _digest(path, out)
        require(digest == _digest(target) == _digest(path), "copy mismatch")
        guard(1)
        opening = True
        opened, copy = open_windows_document_with_handle(str(target), app=app, mode="resolved", read_only=False)
        require(copy is not None, "preview open failed")
        title = read(copy, "GetTitle")
        _owned(app, source, copy, target, title)
        mode = opened["open_mode"]
        require(opened["ok"] and mode["actual"] == "resolved" and mode["actual_read_only"] is False
                and mode["view_only"] is False and read(copy, "GetSaveFlag") is False, "invalid copy mode")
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
        require(_digest(path) == digest == _digest(target), "source or copy file changed")
        trial = replace(context, operation=VARIABLES, entry=entry, document_id=entry.document_id,
                        expected_update_stamp=stamp, lease_id=lease["lease_id"])
        result["copy_attempted"] = True
        edited = edit(trial, data)
        result["copy_attempted"] = edited["attempted"]
        errors.extend(edited["cleanup_errors"])
        if not edited["ok"]:
            result["error"] = edited["error"]
        else:
            metrics = diff()
            require(abs(metrics["added_mm3"] - metrics["removed_mm3"] - metrics["net_mm3"]) <= 1e-6,
                    "inconsistent volume difference")
            completed = edited["completed"]
    except Exception as exc:
        result["error"] = dict(type=type(exc).__name__, message=str(exc))
    finally:
        if opening:
            try:
                require(copy is not None, "cannot confirm open outcome")
                _owned(app, source, copy, target, title)
                app.CloseDoc(title)
                require(read(app, "GetDocumentCount") == 1 and _same(app, read(app, "ActiveDoc"), source),
                        "preview close not confirmed")
                if entry is not None and entry.document_id != context.document_id:
                    docs.forget(entry.document_id)
                opening = False
            except Exception as exc:
                errors.append(str(exc))
        if root is not None and not opening:
            try:
                require(not target.is_symlink() and _digest(target) == digest, "preview file changed")
                target.unlink()
                root.rmdir()
                result["discarded"] = True
            except Exception as exc:
                errors.append(str(exc))
        if digest is not None:
            try:
                guard(1)
                require(_digest(path) == digest and _standalone(app, source, path) == original,
                        "source no longer matches")
                guard(1)
                result["source_unchanged"] = True
            except Exception as exc:
                errors.append(str(exc))
    if errors:
        result.setdefault("error", dict(type="PreviewCleanupFailed", message=errors[0]))
    if "error" not in result:
        result.update(ok=True, source_sha256=digest, completed=completed, **metrics)
    return result
