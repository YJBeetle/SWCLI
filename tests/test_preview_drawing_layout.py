"""No CAD. Synthetic public fixture follows 49022047789; legacy inputs use 48998737128."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import runpy
import tempfile
from unittest import TestCase, mock
from xml.etree import ElementTree as ET

from test_drawing_view_layout import sample, frame


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/dev/preview-drawing-layout.py"
main = runpy.run_path(str(SCRIPT))["main"]
NS = "{http://www.w3.org/2000/svg}"


def write(path, data):
    path.write_text(json.dumps(data), "utf-8")


def public(root):
    (root / "reader").mkdir()
    files = {}
    for name in ("plate.SLDPRT", "original.SLDDRW", "shifted.SLDDRW", "three.SLDDRW"):
        (root / name).write_bytes(name.encode())
        files[name] = hashlib.sha256(name.encode()).hexdigest()
    identity = dict(sheet="Sheet1", view="Drawing View1", configuration="Default")
    for reader in (False, True):
        folder = root / "reader" if reader else root
        session = "reader" if reader else "writer"
        write(folder / "report.json", dict(success=True, session=session,
                                            business=dict(identity=identity, files=files)))

        def receipt(label, action, document, **fields):
            write(folder / (label + ".json"), dict(action=action, ok=True, request_id=label,
                  session_id=session, document=document, **fields))

        def document(key, name, kind):
            return dict(active=True, current=True, document_id=key, modified=False,
                        path="D:\\test\\" + name if name else "", title="test", type=kind, update_stamp=103)

        source = document("d-000001", "plate.SLDPRT", 1)
        doc = document("d-000003" if reader else "d-000002",
                       "shifted.SLDDRW" if reader else "original.SLDDRW", 3)
        mode = dict(actual="resolved", actual_read_only=True, matches_request=True,
                    options={}, requested="resolved", view_only=False)
        opened = dict(api_errors=0, api_warnings=0, read_only=True, configuration=None)
        receipt("source", "document.open", source, path=source["path"], open_mode=mode, **opened)
        if reader:
            receipt("reopen", "document.open", doc, path=doc["path"], open_mode=dict(mode,
                    detailing_mode=False, lightweight_count=0, resolved_count=1, unloaded_count=0), **opened)
        else:
            receipt("drawing", "document.create", dict(doc, path=""), cleanup_errors=[], created=True,
                    diagnostics=dict(healthy=True, issue_count=0, issues=[], limit=500,
                                     scanned_feature_count=8, truncated=False),
                    sheet=frame(sample())["sheet"], views=[], warnings=[],
                    template=dict(ok=True, path=r"D:\test\gb.drwdot", source="explicit"))
        for move in ([False] if reader else [False, True]):
            dx = .001 if reader or move else 0
            extra = {} if reader else dict(snapshot_id="dv-" + "a"*64)
            if move:
                extra.update(cleanup_errors=[], mutation=dict(attempted=True, may_have_changed=True,
                                                              native_succeeded=True))
            verb = "move" if move else "position"
            receipt(verb, "drawing.view." + verb, dict(doc, modified=move), **identity, **extra,
                    source_document_id=source["document_id"], read_only=reader, update_stamp=103,
                    scale_ratio=[2, 1], use_sheet_scale=True, use_parent_scale=False,
                    position_m=[.1485+dx, .125], outline_m=[.1363+dx, .0908, .1607+dx, .1592],
                    scope="single-right-drilled-plate-v1",
                    transform=[0,0,1,0,1,0,-1,0,0,.1565+dx,.125,0,2,0,0,0])


class LayoutPreview(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def invoke(self, path, *args, invalid=False):
        with ExitStack() as stack:
            for name in ("socket.socket", "subprocess.Popen", "swcli.sdk.client.Client.__init__"):
                stack.enter_context(mock.patch(name, side_effect=AssertionError(name)))
            out = stack.enter_context(redirect_stdout(io.StringIO()))
            err = stack.enter_context(redirect_stderr(io.StringIO()))
            code = main([str(path), *args])
        if invalid:
            self.assertEqual((code, out.getvalue()), (2, ""))
            self.assertIn("Cannot preview", err.getvalue())
            return
        self.assertEqual((code, err.getvalue()), (0, ""))
        text = out.getvalue()
        self.assertNotIn("snapshot_id", text)
        self.assertNotIn("SLDDRW", text)
        self.assertNotIn("href", text)
        svg = ET.fromstring(text)
        return svg, json.loads(svg.findtext(NS + "metadata"))

    def test_public_overlay_and_reopened_baseline(self):
        public(self.root)
        svg, data = self.invoke(self.root, "--translate", "Drawing View1", "160", "-130")
        self.assertEqual(data["position_mm"], [[148.5, 125], [149.5, 125]])
        self.assertTrue(data["hypothetical"]["any_outside"])
        self.assertEqual(data["hypothetical"]["views"][0]["outside_edges"], ["bottom", "right"])
        paper, before, after, simulated = svg.findall(NS + "rect")[-4:]
        scale = float(paper.get("width")) / 297
        self.assertAlmostEqual(float(after.get("x")) - float(before.get("x")), scale)
        self.assertAlmostEqual(float(simulated.get("x")) - float(after.get("x")), 160 * scale)
        self.assertAlmostEqual(float(simulated.get("y")) - float(after.get("y")), 130 * scale)
        self.assertIn("WHAT-IF ONLY   /   NOT EXECUTED", list(svg.itertext()))

    def test_reject_different_files_and_identity(self):
        public(self.root)
        for name, field, value in (("reader/report", "success", False), ("reader/position", "sheet", "Other"),
                                   ("move", "snapshot_id", "dv-" + "b"*64),
                                   ("move", "source_document_id", "d-000008"),
                                   ("reader/position", "session_id", "writer")):
            path = self.root / (name + ".json")
            raw = path.read_bytes()
            write(path, dict(json.loads(raw), **{field: value}))
            self.invoke(self.root, invalid=True)
            path.write_bytes(raw)
        (self.root / "original.SLDDRW").write_bytes(b"changed")
        self.invoke(self.root, invalid=True)

    def test_three_view_overlap_and_invalid_shifts(self):
        path = self.root / "worker.json"
        write(path, sample())
        _, data = self.invoke(path, "--translate", "Drawing View3", "-50", "0")
        self.assertAlmostEqual(data["observed"]["minimum_pair_gap_mm"], 37.6)
        self.assertTrue(data["hypothetical"]["any_overlap"])
        worker = sample()
        frame(worker)["views"][2]["outline"] = [.161025, .05, .19, .11]
        write(path, worker)
        svg, _ = self.invoke(path, "--translate", "Drawing View3", "-50", "0")
        self.assertIn("What-if   /   touching", list(svg.itertext()))
        for tail in (("wrong", "1", "0"), ("Drawing View1", "nan", "0"),
                     ("Drawing View1", "0", "0", "--translate", "Drawing View2", "1", "2")):
            self.invoke(path, "--translate", *tail, invalid=True)

    def test_escape_view_name_and_reject_duplicate_keys(self):
        worker = sample("single/view-reader")
        frame(worker)["views"][0]["name"] = "<script>&"
        path = self.root / "worker.json"
        write(path, worker)
        svg, _ = self.invoke(path)
        self.assertFalse(svg.findall(".//" + NS + "script"))
        self.assertIn("<script>&", list(svg.itertext()))
        path.write_text('{"case":1,"case":2}', "utf-8")
        self.invoke(path, invalid=True)
