"""Account for selection effects of an existing loft definition commit."""
from .native_trace import native_call
from .windows import _com_value as read
from .windows_drawing_view import _deselect_first
from .windows_loft_scope import require, same
from .windows_open_modes import _OWNED_HOST


def _count(manager):
    n = native_call("loft-edit", "GetSelectedObjectCount2", lambda: manager.GetSelectedObjectCount2(-1))
    require(type(n) is int and n >= 0, "unreadable loft selection count")
    return n


def _private(app, doc):
    if _OWNED_HOST.get() is not True or read(app, "Visible") is not False:
        return False
    count = read(app, "GetDocumentCount")
    return type(count) is int and count == 1 and same(app, doc, read(app, "ActiveDoc"))


def sample(doc, proof, phase):
    manager = read(doc, "SelectionManager")
    active = read(read(doc, "SketchManager"), "ActiveSketch") is not None
    row = dict(phase=phase, active_sketch=active, count=_count(manager))
    proof.setdefault("selection_history", []).append(row)
    if phase in ("after-access", "after-setter"):
        require(not active, "active sketch during loft " + phase)
    return manager, row


def before_access(app, doc, proof):
    isolated = _private(app, doc)
    _, initial = sample(doc, proof, "before-access")
    require(not initial["active_sketch"] and not initial["count"], "loft input no longer idle")
    return isolated


def _selected_cut(app, manager, cut, row):
    kind, mark = manager.GetSelectedObjectType3(1, -1), manager.GetSelectedObjectMark(1)
    require(type(kind) is int and type(mark) is int, "unreadable selection type or mark")
    row.update(kind=kind, mark=mark)
    unmarked = manager.GetSelectedObjectCount2(0)
    require(kind == 22 and mark == 0 and type(unmarked) is int and unmarked == 1,
            "expected only the unmarked, just-committed cut")
    for scope in (-1, 0):
        selected = manager.GetSelectedObject6(1, scope)
        require(selected is not None and same(app, selected, cut), "foreign post-commit selection")
    row["matches_cut"] = True


def finish_commit(app, doc, cut, name, guard, stamp, proof, isolated):
    """Only a sole unmarked swSelBODYFEATURES matching this commit can be ours."""
    def check():
        guard(stamp, idle=False)
        require(isolated and _private(app, doc) and read(doc, "GetSaveFlag") is True
                and read(read(doc, "SketchManager"), "ActiveSketch") is None
                and same(app, cut, doc.FeatureByName(name)),
                "lost isolated loft commit or feature identity")

    guard(stamp, idle=False)
    manager, row = sample(doc, proof, "after-commit")
    require(not row["active_sketch"], "active sketch after loft commit")
    if not row["count"]:
        return
    require(row["count"] == 1, "multiple selections after loft commit")
    check()
    _selected_cut(app, manager, cut, row)
    # Re-read the live list after the lease/path/host and feature identity checks.
    check()
    manager = read(doc, "SelectionManager")
    require(_count(manager) == 1, "post-commit selection changed")
    _selected_cut(app, manager, cut, {})
    returned = native_call("loft-edit", "DeSelect2", lambda: _deselect_first(manager))
    if type(returned) is int:
        row["deselected"] = returned
    _, restored = sample(doc, proof, "after-deselect")
    require(type(returned) is int and returned in (-1, 1)
            and not restored["active_sketch"] and not restored["count"], "loft selection not restored")
