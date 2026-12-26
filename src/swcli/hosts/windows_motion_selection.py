"""Request-local selection witnesses for detached assembly snapshots."""
from . import windows_assembly_mates as mates
from .windows_assembly_target_observation import integer, require


class SelectionGuard:
    """Keep native objects on the worker STA. Never clear or reconstruct a selection."""

    def __init__(self, app):
        self.app = app
        self.original = None

    def __call__(self, manager, count):
        require(type(count) is int and 0 <= count <= 32,
                "pose snapshot supports at most 32 selected objects")
        if self.original is not None:
            require(count == len(self.original), "selection count changed during snapshot")
        rows = []
        for i in range(1, count + 1):
            kind = integer(mates.read(manager, "GetSelectedObjectType3", i, -1), "selection type")
            mark = integer(mates.read(manager, "GetSelectedObjectMark", i), "selection mark")
            require(kind in (2, 20) and mark == 0,
                    f"snapshot requires unmarked component or face selections (index={i}, type={kind}, mark={mark})")
            item = mates.read(manager, "GetSelectedObject6", i, -1)
            owner = mates.read(manager, "GetSelectedObjectsComponent4", i, -1)
            require(item is not None and owner is not None, "selected object or component unavailable")
            if kind == 20:
                require(mates.same(self.app, item, owner), "selected component differs from owner")
            rows.append((kind, item, owner))
        for mark in (-1, 0):
            require(integer(mates.read(manager, "GetSelectedObjectCount2", mark), "selection count") == count,
                    "selection changed or contains marked objects")
        if self.original is None:
            self.original = rows
            # A second independent read rejects inconsistent initial dispatches.
            if rows:
                self(manager, count)
            return
        for i, ((kind, item, owner), (prior, old, component)) in enumerate(zip(rows, self.original), 1):
            require(kind == prior and mates.same(self.app, item, old)
                    and mates.same(self.app, owner, component),
                    f"selected object or component changed at index {i}")
