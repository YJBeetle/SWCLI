import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "receipts", Path(__file__).resolve().parents[1] / "scripts/ci/check_project_receipts.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def report(case, *results):
    return dict(success=True, state="completed", cleanup_errors=[], cases=[case], session_id="s",
                events=[dict(returncode=0, result=dict(ok=True, session_id="s", **r)) for r in results])


class ProjectReceiptTests(unittest.TestCase):
    def test_drawing_requires_clean_new_handle_and_rebuild_state(self):
        doc = dict(path="A.SLDDRW", document_id="first", type=3, modified=False)
        reopened = dict(doc, document_id="second")
        data = report("drawing-save-reopen",
                      dict(action="document.save", document=dict(doc, modified=True), document_after=doc,
                           api_saved=True, save_errors=0, save_warnings=0),
                      dict(action="document.close", closed=True, document=doc),
                      dict(action="document.open", document=reopened, read_only=True,
                           open_mode=dict(actual_read_only=True)),
                      dict(action="document.inspect", document=reopened, needs_rebuild=0))
        self.assertTrue(audit.check_reopen(data, 3))
        opened = data["events"][2]["result"]
        mode = opened.pop("open_mode")
        with self.assertRaisesRegex(ValueError, "native read-only"):
            audit.check_reopen(data, 3)
        for missing in ({}, None, {"actual_read_only": False}, {"actual_read_only": None},
                        {"actual_read_only": 1}):
            with self.subTest(mode=missing), self.assertRaisesRegex(ValueError, "native read-only"):
                opened["open_mode"] = missing
                audit.check_reopen(data, 3)
        opened["open_mode"] = mode
        for key, value in (("document_id", "first"), ("path", "B.SLDDRW"), ("modified", True)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                data["events"][2]["result"]["document"] = dict(reopened, **{key: value})
                audit.check_reopen(data, 3)
        data["events"][2]["result"]["document"] = reopened
        data["events"][3]["result"]["needs_rebuild"] = 1
        with self.assertRaises(ValueError):
            audit.check_reopen(data, 3)

    def test_export_session_and_duplicate_path(self):
        data = report("sample-exports", *(dict(action="document.export", document=dict(document_id="d"),
                      api_saved=True, artifact=dict(format="STEP", size_bytes=20, path=path))
                      for path in ("x.step", "y.step")))
        self.assertEqual(audit.check_exports(data), 2)
        row = data["events"][1]["result"]
        row["session_id"] = "other"
        with self.assertRaises(ValueError):
            audit.check_exports(data)
        row["session_id"] = "s"
        row["artifact"]["path"] = "X.STEP"
        with self.assertRaises(ValueError):
            audit.check_exports(data)
