import hashlib
import importlib.util
import io
import json
import unittest
from pathlib import Path
from zipfile import ZipFile

spec = importlib.util.spec_from_file_location(
    "archive_checks", Path(__file__).resolve().parents[1] / "scripts/ci/check_project_archives.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def sample(changed=False, *, dirty=None, width=None, extra_pdf=False, failure=False):
    value = 12 if changed else 10
    state = dict(modified=changed if dirty is None else dirty, rebuild=0, stamp=103)
    rows = [{}, dict(owned=dict(pid=4)), dict(bounds=[0, value]), dict(first=state),
            dict(dimension=value / 1000 if width is None else width, before=state, override=False),
            dict(after=state, exists=not changed, value=value / 1000), dict(business=True),
            dict(close_pid=4, count=0), dict(exit_pid=4, code=int(failure)), dict(complete=True)]
    stream = io.BytesIO()
    with ZipFile(stream, "w") as z:
        z.writestr("run/status.jsonl", "\n".join(map(json.dumps, rows)))
        z.writestr("run/task.exit", "0")
        for name in ("p.SLDPRT", "d.SLDDRW"):
            z.writestr("run/copy/" + name, str(value) if name == "p.SLDPRT" else "drawing")
            z.writestr("run/copy/" + name + ".json", json.dumps(dict(
                ok=True, open_mode=dict(actual_read_only=True, actual="resolved"))))
        result = dict(ok=not changed, api_saved=not changed, save_errors=0, save_warnings=0)
        if changed:
            result["error"] = dict(type="SourceNotClean", violations=[dict(code="source-modified")])
        z.writestr("run/copy/gate-result.json", json.dumps(result))
        if not changed or extra_pdf:
            z.writestr("run/copy/strict.pdf", b"%PDF-test")
    return ZipFile(stream)


class ProjectArchivesTests(unittest.TestCase):
    def test_control_and_modified(self):
        for changed in (False, True):
            with sample(changed) as z:
                self.assertIn(".SLDDRW", audit.drawing(z, changed))

    def test_reject_stale_or_inconsistent_evidence(self):
        for args in [dict(width=.010), dict(dirty=False), dict(extra_pdf=True), dict(failure=True)]:
            with self.subTest(args=args), sample(True, **args) as z, self.assertRaises(ValueError):
                audit.drawing(z, True)

    def test_four_part_batch(self):
        for issue in (None, "duplicate", "dirty", "corrupt", "changed"):
            with self.subTest(issue=issue), ZipFile(io.BytesIO(), "w") as z:
                rows = [{}, {"owned": {"pid": 4}}]
                docs = []
                hashes = []
                for i in range(4):
                    path = f"C:/part{i}.SLDPRT"
                    hashes.append(hashlib.sha256(path.encode()).hexdigest())
                    doc = dict(path=path, modified=issue == "dirty", type=1)
                    opened = dict(ok=True, path=path, document=doc,
                                  open_mode=dict(actual_read_only=True, actual="resolved"))
                    docs = [dict(d, active=False) for d in docs]
                    docs.append(dict(doc, active=True, document_id=str(0 if issue == "duplicate" else i)))
                    data = b"ISO-10303-21;" + bytes([i])
                    target = f"C:/part{i}.STEP"
                    z.writestr(f"run/part{i}.STEP", data)
                    result = dict(ok=True, api_saved=True, save_attempted=True, output=target,
                                  needs_rebuild=1, save_errors=0, save_warnings=0,
                                  artifact=dict(path=target, format="STEP", size_bytes=len(data)))
                    rows.extend([dict(open_result=opened), dict(snapshot=dict(documents=docs)),
                                 dict(export=result), dict(output_sha="bad" if issue == "corrupt"
                                                          else hashlib.sha256(data).hexdigest())])
                rows.extend([dict(original=hashes, final=[] if issue == "changed" else hashes),
                             dict(business=True), dict(count=0, close_pid=4),
                             dict(exit_pid=4, code=0), dict(complete=True)])
                z.writestr("run/status.jsonl", "\n".join(map(json.dumps, rows)))
                z.writestr("run/task.exit", "0")
                if issue:
                    with self.assertRaises(ValueError):
                        audit.parts(z)
                else:
                    self.assertEqual(audit.parts(z), 4)

    def test_topology_pairs_sources_and_references_without_relying_on_order(self):
        originals = [hashlib.sha256(bytes([i])).hexdigest() for i in range(4)]
        for issue in (None, "sha", "reference", "count", "state"):
            with self.subTest(issue=issue), ZipFile(io.BytesIO(), "w") as z:
                rows = [dict(mode="topology"), dict(owned=dict(pid=4))]
                for i, source in enumerate(originals):
                    for phase in ("capture", "resolve"):
                        for kind in ("face", "edge"):
                            rows.append(dict(part=i, source=source, phase=phase, kind=kind, count=4,
                                             match=int(phase == "resolve"),
                                             reference=hashlib.sha256((source + kind).encode()).hexdigest()))
                        rows.append(dict(part=i, closed=phase, sha=source, unchanged=True, stamp=5))
                if issue == "sha":
                    rows[-1]["sha"] = originals[0]
                if issue == "reference":
                    rows[-2]["reference"] = rows[-3]["reference"]
                if issue == "count":
                    rows[-2]["count"] += 1
                if issue == "state":
                    rows[-1]["unchanged"] = False
                rows.extend([dict(business=True), dict(count=0, close_pid=4),
                             dict(exit_pid=4, code=0), dict(complete=True)])
                z.writestr("run/status.jsonl", "\n".join(map(json.dumps, rows)))
                z.writestr("run/task.exit", "0")
                if issue:
                    with self.assertRaises(ValueError):
                        audit.topology(z, originals)
                else:
                    self.assertEqual(audit.topology(z, originals), 8)
