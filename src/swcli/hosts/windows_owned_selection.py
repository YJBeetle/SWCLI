"""One selection transaction for feature creators with distinct native marks."""

from .windows import _com_value
from .windows_feature_inspection import _integer, _same


def _require(condition):
    if not condition:
        raise RuntimeError("document or selection ownership changed; refusing selection mutation")


class OwnedSelection:
    """Track successful append calls only. Never clear twice or clear a mixed selection."""

    def __init__(self, app, document, manager):
        self.app, self.document, self.manager = app, document, manager
        self.items = {}
        self.finished = False

    def _matches(self, candidate, expected):
        return (expected is not None and _same(self.app, candidate, expected)
                and _same(self.app, expected, candidate))

    def _count(self, mark=-1):
        return _integer(self.manager.GetSelectedObjectCount2(mark), "selection count")

    def _verify(self, *, acquiring=False, created=None):
        count = self._count()
        _require(0 <= count <= len(self.items))
        marks = [_integer(self.manager.GetSelectedObjectMark(i), "selection mark")
                 for i in range(1, count + 1)]
        if acquiring or count > 1:
            _require(marks == list(self.items))
        for mark in marks:
            expected = self.items.get(mark)
            _require(self._count(mark) == 1)
            item = self.manager.GetSelectedObject6(1, mark)
            _require(self._matches(item, expected) or
                     (not acquiring and marks == [0] and self._matches(item, created)))
        _require(self._matches(_com_value(self.app, "ActiveDoc"), self.document))
        _require(self._count() == count)
        return count

    def verify(self):
        _require(not self.finished)
        self._verify(acquiring=True)

    def append(self, mark, obj, select):
        _require(mark not in self.items)
        self.verify()
        if select() is not True:
            return False
        self.items[mark] = obj
        return True

    def clear(self, created=None):
        if self.finished:
            return
        self.finished = True
        if self._verify(created=created):
            self.document.ClearSelection2(True)
            _require(self._count() == 0)
