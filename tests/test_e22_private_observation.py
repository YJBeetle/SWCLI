"""Offline controls for the isolated two-blank-tab observation."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch


def load_probe():
    path = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "observe-sheet-edits.py"
    spec = importlib.util.spec_from_file_location("e22_probe", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProbeTest(unittest.TestCase):
    def setUp(self):
        self.p = p = load_probe()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        p.__file__ = str(self.dir / "probe.py")
        self.src = self.dir / "source.SLDDRW"
        self.src.write_bytes(b"blank")
        p.BLANK = hashlib.sha256(b"blank").hexdigest()
        self.root = self.dir / "writer"
        self.root.mkdir()
        self.events = []
        self.a, self.b = [
            Obj(GetName=name, GetID=sid, GetTemplateSketch=None, GetTemplateName="", TitleBlock=None)
            for name, sid in zip(p.BEFORE, (5, 10))]
        self.tabs = [self.a, self.b]
        pseudo = Obj(_oleobj_=True, Type=1, GetReferencedModelName="", GetAnnotationCount=0,
                     GetTableAnnotationCount=0, GetSketchPictureCount=0)
        self.doc = d = Obj(
            GetType=3, IsOpenedViewOnly=False, IsDetailingMode=False, GetUpdateStamp=104,
            GetSaveFlag=False, GetSheetCount=2, GetCurrentSheet=self.b, GetTitle="copy",
            GetSheetNames=lambda: tuple(tab.GetName for tab in self.tabs), GetEditSheet=True,
            Sheet=lambda name: next(tab for tab in self.tabs if tab.GetName == name),
            GetViews=((pseudo,), (pseudo,)), ActiveDrawingView=None,
            SketchManager=Obj(ActiveSketch=None), SelectionManager=Obj(GetSelectedObjectCount2=lambda _: 0))
        self.app = Obj(GetProcessID=10, GetDocumentCount=0, Visible=False, GetRevisionNumber="33.5.0",
                       RevisionNumber="33.5.0", ActiveDoc=d, IsSame=lambda a, b: int(a is b),
                       CloseDoc=lambda _: setattr(self.app, "GetDocumentCount", 0))

        def opened(path, *, app, read_only, mode):
            self.events.append(("open", read_only))
            app.GetDocumentCount = 1
            d.GetPathName, d.IsOpenedReadOnly = path, read_only
            return dict(ok=True, api_errors=0, api_warnings=0, open_mode=dict(
                actual="unknown", actual_read_only=read_only, view_only=False)), d

        def rename(sheet):
            self.events.append("rename")
            self.assertIs(sheet, self.b)
            sheet.GetName = p.RENAMED[1]
            d.GetSaveFlag = True

        def reorder(doc):
            self.events.append("reorder")
            self.tabs.reverse()
            return True

        def save(doc, path, *, receipt):
            self.events.append("save")
            with Path(path).open("xb") as stream:
                stream.write(b"edited")
            doc.GetPathName, doc.GetSaveFlag = path, False
            receipt.update(save_errors=0, save_warnings=0)
            return True

        p.open_windows_document_with_handle, p.rename, p.reorder, p.save_as3 = opened, rename, reorder, save

    def prepare_reader(self):
        writer = self.p.run(self.app, self.root)
        self.assertFalse(writer["native_acceptance"])
        self.assertEqual(self.events, [("open", False), "rename", "reorder", "save"])
        self.src.write_bytes((self.root / "edited.SLDDRW").read_bytes())
        self.root = self.dir / "reader"
        self.root.mkdir()
        self.events.clear()
        self.app.GetProcessID += 1
        return writer

    def test_separate_reader(self):
        writer = self.prepare_reader()
        result = self.p.run(self.app, self.root, writer=writer)
        self.assertTrue(result["success"] and result["ids_match_writer"])
        self.assertFalse(result["native_acceptance"] or result["cross_process_identity_verified"])
        self.assertEqual(self.events, [("open", True)])

    def test_bad_input(self):
        self.src.write_bytes(b"wrong")
        with self.assertRaisesRegex(RuntimeError, "hash"):
            self.p.run(self.app, self.root)
        self.assertFalse(self.events)

    def test_occupied_host(self):
        self.app.GetDocumentCount = 1
        with self.assertRaisesRegex(RuntimeError, "host"):
            self.p.run(self.app, self.root)
        self.assertFalse(self.events)

    def test_foreign_view(self):
        self.doc.GetViews[0][0].Type = 7
        with self.assertRaisesRegex(RuntimeError, "view"):
            self.p.run(self.app, self.root)
        self.assertEqual(self.events, [("open", False)])

    def test_rename_has_no_effect(self):
        self.p.rename = lambda _: self.events.append("rename")
        with self.assertRaisesRegex(RuntimeError, "renamed"):
            self.p.run(self.app, self.root)
        self.assertEqual(self.events, [("open", False), "rename"])

    def test_wrong_reorder_type(self):
        self.p.reorder = lambda doc: 1
        with self.assertRaisesRegex(RuntimeError, "ReorderSheets"):
            self.p.run(self.app, self.root)
        self.assertNotIn("save", self.events)

    def test_wrong_order(self):
        self.p.reorder = lambda doc: True
        with self.assertRaisesRegex(RuntimeError, "reordered"):
            self.p.run(self.app, self.root)
        self.assertNotIn("save", self.events)

    def test_same_id_replacement(self):
        original = self.p.rename

        def replaced(sheet):
            original(sheet)
            self.tabs[1] = self.doc.GetCurrentSheet = Obj(**vars(sheet))
        self.p.rename = replaced
        with self.assertRaisesRegex(RuntimeError, "replaced"):
            self.p.run(self.app, self.root)
        self.assertNotIn("reorder", self.events)

    def test_save_warning_no_retry(self):
        save = self.p.save_as3

        def warn(doc, path, *, receipt):
            save(doc, path, receipt=receipt)
            receipt["save_warnings"] = 1
            return True
        self.p.save_as3 = warn
        with self.assertRaisesRegex(RuntimeError, "SaveAs3"):
            self.p.run(self.app, self.root)
        self.assertFalse(json.loads((self.root / "observation.json").read_bytes())["success"])
        self.assertEqual(self.events.count("save"), 1)

    def test_same_pid(self):
        writer = self.prepare_reader()
        self.app.GetProcessID = writer["pid"]
        with self.assertRaisesRegex(RuntimeError, "untrusted"):
            self.p.run(self.app, self.root, writer=writer)
        self.assertFalse(self.events)

    def test_reopened_id_drift(self):
        writer = self.prepare_reader()
        self.b.GetID = 99
        with self.assertRaisesRegex(RuntimeError, "GetID"):
            self.p.run(self.app, self.root, writer=writer)
        self.assertEqual(self.events, [("open", True)])

    def test_installed_signatures(self):
        p = load_probe()
        calls = []
        com = Obj(VT_ARRAY=8192, VT_BSTR=8, VT_VARIANT=12, VT_VOID=24, VT_BOOL=11,
                  IID_IDispatch="dispatch", DISPATCH_METHOD=1, MakeIID=str)

        def query(iid, interface):
            self.assertEqual(interface, "dispatch")
            return Obj(InvokeTypes=lambda *args: calls.append((iid, args)))
        obj = Obj(_oleobj_=Obj(QueryInterface=query))
        client = Obj(VARIANT=lambda t, v: (t, v))
        with patch.dict("sys.modules", {"pythoncom": com, "win32com": Obj(client=client),
                                        "win32com.client": client}):
            p.rename(obj)
            p.reorder(obj)
        self.assertEqual(calls, [
            (p.SHEET, (4, 0, 1, (24, 0), ((8, 1),), "E22-Checked")),
            (p.DRAWING, (236, 0, 1, (11, 0), ((12, 1),), (8200, ["E22-Checked", "Sheet1"])))])
