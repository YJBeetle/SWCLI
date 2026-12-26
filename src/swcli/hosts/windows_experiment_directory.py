"""Track only directory transitions caused by an owned disposable trial."""
import os
from pathlib import Path
import stat

from .native_trace import native_call
from .windows_parametric_edits import require


def _trace(label, call):
    return native_call("experiment-ownership", "cwd." + label, call)


def _dispatch(app, original=None):
    import pythoncom

    iid = pythoncom.MakeIID("{83A33D22-27C5-11CE-BFD4-00400513BB57}")
    obj = app._oleobj_.QueryInterface(iid, pythoncom.IID_IDispatch)
    if original is None:
        return obj.InvokeTypes(86, 0, pythoncom.DISPATCH_METHOD, (8, 0), ())
    return obj.InvokeTypes(87, 0, pythoncom.DISPATCH_METHOD, (11, 0), ((8, 1),), original)


def _cad(app, phase):
    try:
        raw = _trace(phase + ".GetCurrentWorkingDirectory", lambda: _dispatch(app))
    except Exception as exc:
        raise ValueError("CAD working directory unavailable") from exc
    require(type(raw) is str and raw and Path(raw).is_absolute(), "invalid CAD working directory")
    return raw


def _identity(directory):
    require(directory.is_absolute() and ".." not in directory.parts, "unsafe working directory")
    if os.name == "nt":
        require(len(directory.drive) == 2 and directory.drive[1] == ":", "local directory required")
        for parent in reversed(directory.parents):
            require(not parent.lstat().st_file_attributes & 0x400, "directory ancestor is a reparse point")
    info = directory.lstat()
    require(stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400
            and info.st_ino > 0, "directory identity unavailable")
    return info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)


def safe_error(exc):
    # Filesystem exceptions can include the original or temporary full path.
    if isinstance(exc, OSError):
        code = getattr(exc, "winerror", None)
        suffix = f"WinError {code}" if code is not None else f"errno {exc.errno}"
        return f"experiment filesystem operation failed ({suffix})"
    return str(exc)


class TrialDirectory:
    def __init__(self, app):
        self.app = app
        self.worker = Path.cwd()
        self.worker_key = _identity(self.worker)
        self.original = _cad(app, "initial")
        self.cad_key = _identity(Path(self.original))
        self.in_snapshot = False
        self.uncertain = False

    def bind_root(self, root):
        self.uncertain = True
        self.root = root
        self.key = _identity(root)
        require(self.key not in (self.worker_key, self.cad_key), "snapshot directory was already in use")
        self.uncertain = False

    def check_root(self):
        require(_identity(self.root) == self.key, "snapshot directory replaced")

    def observe(self, phase, *, transition=False):
        """Only a bracketed native call may change CAD cwd to the private root."""
        require(not self.uncertain, "working directory ownership lost")
        self.uncertain = True
        self.check_root()
        worker_ok = Path.cwd() == self.worker and _identity(self.worker) == self.worker_key
        require(_trace(phase + ".workerUnchanged", lambda: worker_ok), "worker working directory changed")
        current = Path(_cad(self.app, phase))
        original = _trace(phase + ".cadOriginal", lambda: current == Path(self.original))
        temporary = _trace(phase + ".cadSnapshot", lambda: current == self.root)
        require(original != temporary and _identity(Path(self.original)) == self.cad_key,
                "unrelated or replaced CAD working directory")
        require(transition or temporary == self.in_snapshot, "unattributed CAD working directory change")
        self.in_snapshot = temporary
        self.uncertain = False

    def restore(self, confirm):
        self.observe("beforeRestore")
        if not self.in_snapshot:
            return
        confirm()
        self.observe("bound")
        try:
            try:
                status = _trace("SetCurrentWorkingDirectory", lambda: _dispatch(self.app, self.original))
            except Exception as exc:
                raise ValueError("CAD working directory restore failed") from exc
            finally:
                self.observe("readback", transition=True)
            require(status is True and not self.in_snapshot, "CAD working directory restoration unverified")
            confirm()
            self.observe("confirmed")
        except Exception:
            self.uncertain = True
            raise

    def remove_empty(self):
        self.check_root()
        _trace("removeEmpty", self.root.rmdir)
        try:
            self.root.lstat()
        except FileNotFoundError:
            return
        raise ValueError("snapshot directory removal unconfirmed")
