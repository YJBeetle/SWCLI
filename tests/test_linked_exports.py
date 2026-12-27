"""Synthetic response checks for the linked project regression. No CAD here."""
from copy import deepcopy
import inspect
from itertools import product
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from swcli.hosts.windows_open_modes import _observe_assembly
from swcli.sdk import Client

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import audit_linked_exports as audit
    import verify_linked_exports as gate


def instance(name, source):
    return dict(name=name, status="within_limit", component_status="within_limit",
                solid_count=1, sheet_count=0, component_solid_count=1,
                source_face_count=6, component_face_count=6, referenced_configuration="cfg",
                source=dict(update_stamp=source["update_stamp"], readonly=True,
                            modified=False, view_only=False, configuration="cfg"))


class Linked(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.doc = dict(type=1, document_id="p", path=str(self.root / "part.SLDPRT"),
                        modified=False, active=True, update_stamp=10)
        self.names = ["p-1", "p-2"]
        self.census = dict(components=[instance(name, self.doc) for name in self.names], component_count=2,
                           assembly=dict(modified=False), needs_rebuild=0)

    def test_open_mode_match_cannot_mask_missing_dependencies(self):
        path = self.root / gate.ASSEMBLY
        doc = dict(self.doc, type=2, path=str(path))
        mode = dict(requested="resolved", actual_read_only=True, view_only=False, matches_request=True)
        host = mock.Mock(GetLargeDesignReviewState=0)
        host.GetComponents.return_value = [mock.Mock(GetSuppression2=i) for i in (2, 3)]
        mode["actual"] = _observe_assembly(host, mode)
        result = dict(document=doc, path=str(path), api_errors=0, api_warnings=2, open_mode=mode)
        self.assertIs(gate.check_open(result, path, True), doc)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            gate.check_open(dict(result, api_errors=2), path, True)
        pending = dict(result, api_warnings=32, open_mode=dict(mode, actual_read_only=False))
        self.assertIs(gate.check_open(pending, path, False), doc)
        for wrong in (dict(result, api_warnings=32), dict(pending, api_warnings=34),
                      dict(pending, api_errors=2), dict(pending, api_warnings=2)):
            with self.assertRaisesRegex(ValueError, "incomplete"):
                gate.check_open(wrong, path, wrong["open_mode"]["actual_read_only"])
        host.GetComponents.return_value.append(mock.Mock(GetSuppression2=0))
        mode["actual"] = _observe_assembly(host, mode)
        self.assertEqual(mode["actual"], "resolved")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            gate.check_open(result, path, True)

    def test_partial_different_or_stale_components(self):
        def check(report):
            gate.check_instances(report, self.names, self.doc, "cfg")
        check(self.census)
        for key, bad in (("name", "p-1"), ("name", "other"), ("component_face_count", 5), ("sheet_count", 1),
                         ("source_face_count", 4), ("component_status", "over_limit"),
                         ("referenced_configuration", "other"), ("source.update_stamp", 11),
                         ("source.readonly", False), ("source.view_only", True), ("source.modified", True)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                altered = deepcopy(self.census)
                row = altered["components"][1]
                if key.startswith("source."):
                    row = row["source"]
                row[key.split(".")[-1]] = bad
                check(altered)
        for change in (dict(component_count=1), dict(assembly=dict(modified=True)), dict(needs_rebuild=1)):
            with self.assertRaises(ValueError):
                check(dict(self.census, **change))

    def test_only_a_clean_strict_export_of_the_expected_file_counts(self):
        for fmt, head, tail in (("PDF", b"%PDF-1.4", b"%%EOF"), ("DWG", b"AC1032", b""),
                                ("STEP", b"ISO-10303-21;", b"END-ISO-10303-21;")):
            path = self.root / ("item." + fmt)
            payload = head + b"0" * 2500 + tail
            path.write_bytes(payload)
            result = dict(output=str(path), api_saved=True, save_attempted=True, save_errors=0, save_warnings=0,
                          artifact=dict(format=fmt, kind="cad-export", path=str(path), size_bytes=len(payload)))
            self.assertEqual(gate.verify_export(result, path), gate.fingerprint(path))
            for change in (dict(save_attempted=False), dict(output="alien"), dict(save_warnings=1),
                           dict(warnings=[{}]), dict(cleanup_errors=[{}]),
                           dict(artifact=dict(result["artifact"], path="foreign")),
                           dict(artifact=dict(result["artifact"], size_bytes=len(payload)-1))):
                with self.subTest(fmt=fmt, field=next(iter(change))), self.assertRaises(ValueError):
                    gate.verify_export(dict(result, **change), path)
            path.write_bytes(b"0" * len(payload))
            with self.assertRaises(ValueError):
                gate.verify_export(result, path)

    def test_refusal_must_be_a_pre_save_source_violation_on_the_same_document(self):
        output = self.root / "stale.PDF"
        drawing = dict(self.doc, type=3, modified=True)
        result = dict(action="document.export", output=str(output), ok=False, document=drawing,
                      error=dict(type="SourceNotClean", violations=[dict(code="source-modified")]))
        gate.verify_rejection(result, drawing, output)
        for change in (dict(error=dict(type="SourceNotClean", violations=[dict(code="source-needs-rebuild")])),
                       dict(document=dict(drawing, update_stamp=11)), dict(save_attempted=True),
                       dict(api_saved=True), dict(artifact={"size_bytes": 10})):
            with self.assertRaises(ValueError):
                gate.verify_rejection(dict(result, **change), drawing, output)
        output.touch()
        with self.assertRaises(ValueError):
            gate.verify_rejection(result, drawing, output)

    def test_public_assembly_stage_releases_source_and_checks_both_occurrences(self):
        project = object.__new__(gate.Project)
        project.client = Client()
        project.docs = project.client.document
        project.model = Path(self.doc["path"])
        project.assembly = self.root / gate.ASSEMBLY
        project.phase = "initial"
        assembly = dict(self.doc, path=str(project.assembly), type=2, document_id="a")
        project.open = mock.Mock(return_value=self.doc)
        project.lease = lambda d: "lease-" + d["document_id"]
        project.geometry = lambda d, depth: (dict(name="boss"), "cfg")
        project.unchanged = mock.Mock()
        project.inventory = mock.Mock()
        project.close = mock.Mock()
        project.export = mock.Mock()
        calls = []

        def checked(method, **kwargs):
            inspect.signature(method).bind(request_id="test", **kwargs)
            calls.append((method, kwargs))
            if method == project.docs.lease.release:
                return dict(released=True, lease=dict(lease_id=kwargs["lease_id"], document_id="p"))
            if method == project.docs.open:
                return dict(document=assembly, api_errors=0, api_warnings=0, path=kwargs["path"],
                            open_mode=dict(requested="resolved", actual="resolved", actual_read_only=True,
                                           view_only=False, matches_request=True, resolved_count=2,
                                           lightweight_count=0, suppressed_count=0, large_design_review_state=0))
            self.assertEqual(method, project.client.assembly.scan_preflight)
            return dict(self.census, document=assembly)

        project.call = checked
        project.verify_assembly(3, ("boss", "cfg"), self.names)
        self.assertEqual(calls[0], (project.docs.lease.release, {"lease_id": "lease-p"}))
        self.assertEqual(project.export.call_args_list, [mock.call(self.doc, "lease-p", "part", "STEP"),
                                                       mock.call(assembly, "lease-a", "assembly", "STEP")])
        project.close.assert_called_once_with(assembly, "lease-a", self.doc)
        project.phase = "reader"
        project.export.reset_mock()
        calls.clear()
        project.verify_assembly(5, ("boss", "cfg"), self.names)
        self.assertEqual([m for m, _ in calls], [project.docs.open, project.client.assembly.scan_preflight])
        project.export.assert_not_called()

    def test_rebuild_checks_the_readonly_part_before_saving(self):
        project = object.__new__(gate.Project)
        project.client = Client()
        project.docs = project.client.document
        project.record = mock.Mock()
        project.unchanged = mock.Mock()
        project.save = mock.Mock()
        asm = dict(self.doc, type=2, document_id="asm", path=str(self.root / gate.ASSEMBLY))
        rebuilt = dict(asm, modified=True, update_stamp=11)
        background = dict(self.doc, active=False)
        listing = dict(documents=[rebuilt, background], count=2)

        def checked(method, **kwargs):
            inspect.signature(method).bind(request_id="test", **kwargs)
            if method == project.docs.list:
                return listing
            self.assertEqual(method, project.docs.rebuild)
            self.assertTrue(kwargs["force"] and kwargs["top_only"])
            self.assertEqual(kwargs["document_id"], "asm")
            return dict(document=rebuilt, force=True, top_only=True, rebuilt=True, needs_rebuild_before=1,
                        needs_rebuild_after=0, diagnostics=dict(healthy=True, truncated=False, issues=[], issue_count=0))

        project.call = checked
        for drift in (dict(modified=True), dict(update_stamp=11), dict(modified=True, update_stamp=11)):
            listing["documents"][1] = dict(background, **drift)
            with self.assertRaisesRegex(ValueError, "document state changed"):
                project.refresh_assembly(asm, self.doc, "lease-a", 32)
            project.save.assert_not_called()
        listing["documents"][1] = background
        saved = dict(rebuilt, modified=False)

        def save(doc, lease):
            listing["documents"][0] = saved
            return saved
        project.save.side_effect = save
        self.assertIs(project.refresh_assembly(asm, self.doc, "lease-a", 32), saved)
        project.save.assert_called_once_with(rebuilt, "lease-a")

    def test_same_session_reader_rejected_before_file_access(self):
        client = Client()
        with self.assertRaisesRegex(ValueError, "independent reader"):
            gate.reader(client, dict(stage="linked-writer", session_id=client.session_id), self.root, None)


class ArtifactGeometry(TestCase):
    def test_step_uses_vertices_and_shared_prototype(self):
        def example(depth=5, occurrence=1, unit=".MILLI."):
            data = ["ISO-10303-21;", "SI_UNIT (" + unit + ",.METRE.);", "MANIFOLD_SOLID_BREP ('NONE', #79);"]
            # Ignore an unrelated construction point outside the part.
            data.append("#500 = CARTESIAN_POINT ('NONE', (50., 50., 50.));")
            for i, xyz in enumerate(product((-5, 5), (-3, 3), (0, depth)), 1):
                data.append(f"#{i} = CARTESIAN_POINT ('NONE', {xyz});")
                data.append(f"#{100+i} = VERTEX_POINT ('NONE', #{i});")
            if occurrence:
                for i, child in enumerate((1, occurrence)):
                    data.append(f"NEXT_ASSEMBLY_USAGE_OCCURRENCE ('i{i}', ' ', ' ', #99, #{child}, $);")
            return "\n".join([*data, "END-ISO-10303-21;"]).encode()

        audit.step(example(), 5, True)
        audit.step(example(occurrence=0), 5, False)
        for bad in (example(depth=3), example(occurrence=0), example(occurrence=2), example(unit="$"),
                    example().replace(b"#7);", b"#6);")):
            with self.assertRaises(ValueError):
                audit.step(bad, 5, True)

    def test_pdf_measures_the_drawn_edges_including_the_unchanged_front(self):
        def rectangle(y, width, height):
            points = [(0, y), (width, y), (width, y + height), (0, y + height)]
            ops = []
            for a, b in zip(points, points[1:] + points[:1]):
                ops.extend([([v * 72 / 25.4 for v in a], b"m"), ([v * 72 / 25.4 for v in b], b"l")])
            return [*ops, ([], b"S")]

        front = rectangle(120, 20, 12)
        top = rectangle(70, 20, 10)
        report = audit.outlines(front + top, 5)
        self.assertAlmostEqual(report["top_mm"][1], 10)
        for bad in (front + rectangle(70, 20, 6), top + rectangle(120, 22, 12), front + top[:-1],
                    front + top[2:4] + top[2:], [([1, 0, 0, 2, 0, 0], b"cm")] + front + top):
            with self.assertRaises(ValueError):
                audit.outlines(bad, 5)
