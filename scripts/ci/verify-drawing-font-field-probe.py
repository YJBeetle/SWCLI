"""Run one native Windows drawing font-field probe on a SHA-pinned fixture."""

import argparse
import csv
import importlib.util
import json
from pathlib import Path, PureWindowsPath
import subprocess
import sys

# The source archive is executable with the candidate wheel and Python -I.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gate_support import drawing_font_field_probe as probe
from swcli.daemon.server import acquire_resident_app
from swcli.document_font_scopes import GENERAL_TABLE_RELATED_PREFERENCES, LINEAR_FONT_SCOPE
from swcli.hosts import windows_document_font_scopes as fonts
from swcli.hosts import windows_general_table_font as general
from swcli.hosts import windows_linear_dimension_font as linear
from swcli.hosts.windows import _com_value as get, wait_windows_host_ready
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_save_as import save_as3
from swcli.hosts.windows_step_export import resolve_step_swconst


TYPE_LIBRARY_SHA = "95e36f79890b9dcfb6048218af1f46e2244df60e689a7fba62091e37d47005d6"
require = probe.require


def load_process_helpers():
    path = Path(__file__).with_name("verify-through-all-calibration.py")
    spec = importlib.util.spec_from_file_location("font_probe_process_helpers", path)
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    return helpers


def inspect_installation(capsule, source, wheel, manifest_sha, source_head):
    manifest_path = capsule / "manifest.json"
    require(probe.digest(manifest_path) == manifest_sha, "Probe source manifest digest differs")
    manifest = json.loads(manifest_path.read_bytes())
    require(manifest["head"] == source_head, "Probe source head differs")
    require(probe.digest(wheel) == manifest["wheel_sha256"], "Probe wheel bytes differ")
    for name, checksum in manifest["source"].items():
        require(probe.digest(source / name) == checksum, "Probe source differs: " + name)
    import swcli

    installed = Path(swcli.__file__).resolve().parent
    require(installed == Path(sys.prefix).resolve() / "Lib/site-packages/swcli",
            "SWCLI was not imported from the selected Windows venv")
    found = {path.relative_to(installed).as_posix() for path in installed.rglob("*")
             if path.is_file() and "__pycache__" not in path.parts}
    require(found == manifest["product"].keys(), "Installed product-file set differs from the wheel")
    for name, checksum in manifest["product"].items():
        require(probe.digest(installed / name) == checksum, "Installed SWCLI file differs: " + name)
    for name, checksum in manifest["inputs"].items():
        require(probe.digest(capsule / name) == checksum, "Probe input differs: " + name)
    return dict(head=source_head, manifest_sha256=manifest_sha, wheel_sha256=manifest["wheel_sha256"],
                source_files=len(manifest["source"]), installed_files=len(found), interpreter=sys.executable)


def list_cad():
    listing = subprocess.run(["tasklist.exe", "/FO", "CSV", "/NH", "/FI", "IMAGENAME eq SLDWORKS.exe"],
                             capture_output=True, text=True, errors="replace", check=True, timeout=15)
    return [row for row in csv.reader(listing.stdout.splitlines()) if row and row[0].casefold() == "sldworks.exe"]


class Host:
    def __init__(self, scope, journal, phase, allowed, swconst):
        self.scope, self.journal, self.phase = scope, journal, phase
        self.allowed, self.swconst = {path.resolve() for path in allowed}, swconst
        self.handle = self.app = self.doc = self.scratch = self.pythoncom = None
        self.helpers = load_process_helpers()

    def start(self):
        import pythoncom
        import win32com.client

        require(not list_cad() and fonts._native_windows_runtime(), "Expected an empty native Windows CAD baseline")
        pythoncom.CoInitialize()
        self.pythoncom = pythoncom
        self.constants = fonts.read_font_constants(pythoncom, self.swconst, linear_write=True, general_table_write=True)
        symbols = {"swDetailingDimensionTextFormat": 1, "swDetailingDimension": 200,
                   "swDetailingLinearDimension": 206, "swDisplayDimension": 4, "swHorLinearDimension": 11,
                   "swDetailingGeneralTableTextFormat": 7, "swDetailingNoOptionSpecified": 0,
                   "swTableAnnotation_General": 0}
        require(all(type(self.constants[key]) is int and self.constants[key] == value for key, value in symbols.items()),
                "Unexpected official drawing font binding")
        self.journal.data["constants"] = self.constants
        app, owned = acquire_resident_app(win32com.client, visible=False)
        require(owned is True, "Refusing a shared SOLIDWORKS instance")
        self.app = app
        pid = get(app, "GetProcessID")
        self.info = self.journal.data["hosts"][self.phase] = dict(pid=pid, owned=True, exit_confirmed=False)
        self.journal.flush()
        self.handle = self.helpers.capture_process(pid)
        wait_windows_host_ready(app, timeout_seconds=120)
        self.info.update(revision=get(app, "RevisionNumber"), visible=get(app, "Visible"))
        require(self.info["revision"] == "33.5.0" and self.info["visible"] is False
                and get(app, "GetDocumentCount") == 0 and resolve_step_swconst(app) == self.swconst,
                "Expected an empty owned SOLIDWORKS 33.5.0 with the pinned type library")
        result, self.scratch = create_part_windows_with_handle(app=app)
        self.journal.data.setdefault("scratch", {})[self.phase] = result
        self.journal.flush()
        require(result["ok"] is True and self.scratch is not None and get(self.scratch, "GetType") == 1
                and not get(self.scratch, "GetPathName") and get(app, "GetDocumentCount") == 1,
                "Expected one unmodified scratch part")
        self.scratch_state = fonts._state(self.scratch)
        require(self.scratch_state[2] is False, "Scratch part already modified")

    def open(self, path, *, read_only):
        require(path in self.allowed and self.doc is None, "Cannot open an unowned or already open drawing")
        receipt, self.doc = open_windows_document_with_handle(str(path), app=self.app, read_only=read_only)
        self.journal.data["open"][self.phase] = receipt
        self.journal.flush()
        require(self.doc is not None and receipt["ok"] is True and receipt["read_only"] is read_only
                and type(receipt["api_errors"]) is int and receipt["api_errors"] == 0
                and type(receipt["api_warnings"]) is int
                and receipt["api_warnings"] in ((0, 2) if read_only else (0,)),
                "OpenDoc6 did not return the expected native drawing and warning")
        state = self.state(read_only=read_only)
        require(Path(state["path"]).resolve() == path and state["modified"] is False,
                "Opened a different or modified drawing")
        self.journal.data.setdefault("open_state", {})[self.phase] = state
        self.journal.flush()

    def state(self, *, read_only):
        read_access, view_only, detailing = fonts._general_table_read_access(self.doc)
        if read_access is True and read_only is False:
            raise probe.ReadOnly("Drawing actually opened read-only")
        require(read_access is read_only and view_only is False and detailing is False, "Drawing access changed")
        kind, stamp, modified, _ = fonts._state(self.doc)
        edit = fonts._edit_context(self.doc)
        path, title = get(self.doc, "GetPathName"), get(self.doc, "GetTitle")
        rebuild = get(get(self.doc, "Extension"), "NeedsRebuild2")
        ordinary = edit["edit_sheet"] is True and edit["active_view"] is None and edit["sheet_view_model"] == ""
        require(kind == 3 and Path(path).resolve() in self.allowed and ordinary
                and (read_only or fonts._writable_context(self.app, edit))
                and fonts._same(self.app, self.doc, get(self.app, "ActiveDoc"))
                and get(self.app, "GetDocumentCount") == 2 and fonts._state(self.scratch) == self.scratch_state,
                "Drawing identity, active sheet or scratch document changed")
        return dict(path=path, title=title, kind=kind, stamp=stamp, modified=modified, rebuild=rebuild,
                    read_only=read_access, view_only=view_only, detailing=detailing, sheet=edit["sheet_name"], active=True)

    def check(self, reference, *, read_only):
        current = self.state(read_only=read_only)
        rebuild = current["rebuild"]
        require(type(rebuild) is int and rebuild == 0, "Drawing has a pending rebuild")
        require(probe.exact(reference, current), "Drawing changed during the observation")

    def observe(self):
        extension = get(self.doc, "Extension")
        if self.scope == "linear":
            path = get(self.doc, "GetPathName")
            buffer, native = linear._observe(self.app, self.doc, self.constants, path)
            self.baseline_qualification = native
            logical = []
            suffix = "@" + PureWindowsPath(path).stem + ".Drawing"
            for role in ("inherited", "local"):
                record = native[role].copy()
                require(record["full_name"].casefold().endswith(suffix.casefold()), "Unverified drawing suffix")
                record["owner_name"] = record.pop("full_name")[:-len(suffix)]
                logical.append(record)
            inherited, local = logical
            witness = dict(
                identity={"inherited": {key: inherited[key] for key in ("owner_name", "sketch", "text")},
                          "inherited_uses_document_font": True, "local_uses_document_font": False},
                local=local, inherited=[inherited["raw"]],
                display={"face": inherited["face"], "height_m": inherited["height"]})
            neighbors = {"general_table": native["raw_general"]}
            neighbors.update({
                name: fonts._read_font(extension, self.constants, (name, "swDetailingNoOptionSpecified"), name)[2]
                for name in GENERAL_TABLE_RELATED_PREFERENCES
            })
            chosen = native["raw_linear"]
        else:
            buffer, native = general._observe(self.doc, self.constants)
            self.baseline_qualification = native
            table = native["witness"]
            witness = dict(identity={"name": table["name"], "text": list(table["text"]), "shape": [1, 2],
                                     "table_uses_document_font": True, "left_uses_document_font": True,
                                     "right_uses_document_font": False},
                           local=table["local"], inherited=[table["table"], table["inherited"]])
            neighbors = dict(native["related"], linear=fonts._read_font(
                extension, self.constants, LINEAR_FONT_SCOPE, "linear")[2])
            chosen = native["raw_general"]
        return buffer, dict(raw=chosen, legacy=native["defaults"], protected=dict(
            legacy=native["raw_defaults"], neighbors=neighbors), witness=witness)

    def qualify(self, snapshot):
        (linear if self.scope == "linear" else general)._qualified(self.baseline_qualification)
        require(snapshot["raw"]["TypeFaceName"] == "Century Gothic", "Expected the pinned before-write face")

    def assign(self, buffer, member, value):
        setattr(buffer, member, value)

    def raw_font(self, buffer):
        return linear._raw_font(buffer)

    def set_format(self, pair, buffer):
        return get(self.doc, "Extension").SetUserPreferenceTextFormat(*pair, buffer)

    def mark_dirty(self):
        self.doc.SetSaveFlag()

    def save_as(self, path, receipt):
        require(path in self.allowed and not path.exists(), "Refusing to overwrite a drawing")
        save_as3(self.doc, str(path), receipt=receipt, stage="drawing-font-field-probe")
        require(receipt.get("api_saved") is True
                and all(type(receipt.get(key)) is int and receipt[key] == 0 for key in ("save_errors", "save_warnings"))
                and Path(get(self.doc, "GetPathName")).resolve() == path, "SaveAs3 did not save the requested copy")

    def cleanup(self):
        def close_drawing():
            require(Path(get(self.doc, "GetPathName")).resolve() in self.allowed, "Refusing to close an unowned drawing")
            self.app.CloseDoc(get(self.doc, "GetTitle"))
            require(get(self.app, "GetDocumentCount") == 1, "Owned drawing did not close")
            self.doc = None

        def close_scratch():
            require(not get(self.scratch, "GetPathName") and fonts._state(self.scratch) == self.scratch_state,
                    "Scratch identity changed")
            self.app.CloseDoc(get(self.scratch, "GetTitle"))
            self.scratch = None
            require(get(self.app, "GetDocumentCount") == 0, "Owned host still has documents")

        def wait():
            self.helpers.wait_process(self.handle)
            self.info["exit_confirmed"] = True

        clean = self.journal.clean
        if self.doc is not None:
            clean(self.phase + "-close-drawing", close_drawing)
        if self.scratch is not None:
            clean(self.phase + "-close-scratch", close_scratch)
        if self.app is not None:
            clean(self.phase + "-exit", lambda: get(self.app, "ExitApp"))
            self.app = None
        if self.handle is not None:
            clean(self.phase + "-wait", wait)
            clean(self.phase + "-release-handle", self.handle.Close)
            self.handle = None
        if self.pythoncom is not None:
            clean(self.phase + "-uninitialize-com", self.pythoncom.CoUninitialize)
            self.pythoncom = None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("verify", "run"))
    parser.add_argument("--capsule", type=Path, required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--manifest-sha", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--swconst", type=Path, required=True)
    parser.add_argument("--scope", choices=probe.PAIRS)
    parser.add_argument("--field", choices=probe.FIELDS)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    require(sys.platform == "win32" and sys.flags.isolated and sys.version_info[:2] == (3, 14),
            "Use native Windows isolated Python 3.14")
    capsule = args.capsule.resolve(strict=True)
    swconst = args.swconst.resolve(strict=True)
    require(probe.digest(swconst) == TYPE_LIBRARY_SHA, "Installed swconst.tlb digest differs")
    source = Path(__file__).resolve().parents[2]
    provenance = inspect_installation(capsule, source, args.wheel.resolve(strict=True), args.manifest_sha, args.head)
    provenance["swconst_sha256"] = TYPE_LIBRARY_SHA
    if args.mode == "verify":
        print(json.dumps(provenance, indent=2))
        return 0
    require(args.scope and args.field and args.output, "One scope, one field and a fresh output directory are required")
    seed = capsule / "inputs" / (args.scope + ".SLDDRW")
    sealed = json.loads((capsule / "inputs" / (args.scope + ".json")).read_bytes())
    require(sealed["scope"] == args.scope and sealed["seed_sha256"] == probe.SEED_SHA256[args.scope]
            and sealed["original_sha256"] == probe.ORIGINAL_SHA256[args.scope],
            "Invalid independently captured baseline fixture binding")
    create = lambda scope, journal, phase, paths: Host(scope, journal, phase, paths, swconst)
    report = probe.run_case(args.output.resolve(), args.scope, args.field, seed, sealed, create, provenance)
    print(json.dumps({"ok": report["success"], "failure": report["failure"], "cleanup_errors": report["cleanup_errors"]}))
    return int(not report["success"])


if __name__ == "__main__":
    raise SystemExit(main())
