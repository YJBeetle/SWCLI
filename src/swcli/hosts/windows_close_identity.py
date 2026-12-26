"""Read live native identity before title-based CloseDoc and verify departure."""
from .windows import _com_value


def _title(doc):
    value = _com_value(doc, "GetTitle")
    if type(value) is not str or not value.strip() or "\0" in value:
        raise ValueError("unreadable document title")
    return value.casefold()


def _same(app, first, second):
    if first is second:
        return True
    forward, reverse = app.IsSame(first, second), app.IsSame(second, first)
    if (type(forward) is not int or type(reverse) is not int
            or forward != reverse or forward not in (0, 1)):
        raise ValueError("unverified native document identity")
    return forward == 1


def _inventory(app):
    count = _com_value(app, "GetDocumentCount")
    docs = _com_value(app, "GetDocuments")
    if docs is None and count == 0:
        docs = ()
    if (type(count) is not int or not isinstance(docs, (tuple, list)) or len(docs) != count
            or any(doc is None for doc in docs)):
        raise ValueError("incomplete document inventory")
    rows = [(_title(doc), doc) for doc in docs]
    active = _com_value(app, "ActiveDoc")
    if active is not None:
        key = _title(active)
        if sum(_same(app, active, doc) for name, doc in rows if name == key) != 1:
            raise ValueError("active document disagrees with inventory")
    return rows


def before_close(app, target, title):
    key = _title(target)
    rows = _inventory(app)
    candidates = [doc for name, doc in rows if name == key]
    if title.casefold() != key or len(candidates) != 1 or not _same(app, candidates[0], target):
        raise ValueError("close requires one unique title bound to the requested document")
    return [(name, doc) for name, doc in rows if name != key]


def after_close(app, title, survivors):
    # A successfully closed proxy can no longer be passed to IsSame. Prove
    # remaining handles belonged to *other* documents before CloseDoc. Closing
    # a drawing can release its referenced part as well.
    rows = _inventory(app)
    if any(key == title.casefold() for key, _ in rows):
        return False
    for key, current in rows:
        matches = [i for i, (name, doc) in enumerate(survivors)
                   if name == key and _same(app, doc, current)]
        if len(matches) != 1:
            raise ValueError("unexpected document after close")
        survivors.pop(matches[0])
    return True
