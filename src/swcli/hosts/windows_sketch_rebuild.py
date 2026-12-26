"""One bounded full rebuild for an already verified, same-stamp local edit."""

from .native_trace import native_call
from .windows import _com_value as read
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _integer
from .windows_link_selection import _both, empty


def _require(test, message):
    if not test:
        raise ValueError(message)


def force_verified_edit(app, doc, *, stamp, check, operation, result):
    """Caller verifies the operation-specific delta before and again after this call.

    check() must re-resolve the document, feature, lease and configuration.
    This helper never re-enters sketch edit or replays the segment or relation change.
    """
    _require(type(stamp) is int and stamp >= 0 and result.get("rebuilt") is True and result.get("may_have_changed") is True
             and not result.get("cleanup_errors") and "force_rebuild_attempted" not in result,
             "not eligible for a single forced rebuild")
    check()
    path = read(doc, "GetPathName")
    _require(isinstance(path, str), "unreadable path before forced rebuild")

    def isolated():
        check()
        _require(_integer(read(app, "GetDocumentCount"), "open documents") == 1
                 and _both(app, read(app, "ActiveDoc"), doc)
                 and _integer(read(doc, "GetType"), "document type") == 1
                 and read(doc, "GetPathName") == path
                 and read(read(doc, "SketchManager"), "ActiveSketch") is None
                 and not _running_command(app)["ui_active"],
                 "forced rebuild requires a single idle active part")
        empty(read(doc, "SelectionManager"))
        _require(read(doc, "GetSaveFlag") is True, "forced rebuild requires an unsaved change")

    isolated()
    ext = read(doc, "Extension")
    _require(read(ext, "HasDesignTable") is False and read(read(doc, "GetEquationMgr"), "LinkToFile") is False
             and _integer(read(ext, "ListExternalFileReferencesCount"), "external references") == 0
             and _integer(read(doc, "ListAuxiliaryExternalFileReferencesCount"), "auxiliary references") == 0
             and (not path or app.GetDocumentDependencies2(path, False, False, False) in (None, (), [])),
             "external controls or dependencies prevent forced rebuild")
    isolated()
    _require(_integer(read(doc, "GetUpdateStamp"), "ordinary rebuild stamp") == stamp,
             "document changed before forced rebuild")
    result.update(force_rebuild_attempted=True, force_rebuilt=False, ordinary_update_stamp=stamp)
    status = native_call(operation, "ForceRebuild3", lambda: doc.ForceRebuild3(False))
    result["force_rebuilt"] = status is True
    _require(status is True, "ForceRebuild3 did not report success")
    isolated()
