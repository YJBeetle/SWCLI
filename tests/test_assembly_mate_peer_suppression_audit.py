from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ci/audit-assembly-mate-peer-suppression.py"
SPEC = spec_from_file_location("assembly_mate_peer_suppression_audit", SCRIPT)
audit = module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def digest(data):
    return sha256(data).hexdigest()


class PeerSuppressionAuditTests(unittest.TestCase):
    def peer_archive(self, path, *, discard=True, mutation=False):
        source, saved = b"fixture part", b"saved assembly"
        doc = {"document_id": "d-peer01", "update_stamp": 146, "modified": True}
        row = {"active": "SWCLI-Isolation-Peer", "configuration_ids": audit.CONFIGURATIONS,
               "flags": {"readonly": True, "view_only": False, "modified": True},
               "mates": [{"name": "平行1", "type": "MateParallel", "suppressed": True}],
               "stamp_before": 146, "stamp_after": 146, "instances": {}}
        parent = {"source_commit": audit.PEER[0], "success": True, "daemon_exit": 0, "held_cad_exit": 0,
                  "native_before": [], "native_after": [], "cleanup_errors": [], "first_error": None,
                  "host": {"pid": 1, "creation_timestamp": 2}, "requests": {}}
        prefix = audit.PARENT
        with ZipFile(path, "w") as archive:
            for label, operation, result in (
                ("readonly-peer", "document.open",
                 {"document": doc, "configuration": row["active"], "read_only": True,
                  "open_mode": {"requested": "resolved", "actual": "resolved", "matches_request": True,
                                "actual_read_only": True, "view_only": False}}),
                ("close-readonly-peer", "document.close", {"document": doc, "closed": True, "discard": discard}),
            ):
                parent["requests"][label] = label
                wire = f"{prefix}wire/{label}/"
                request = json.dumps({"request_id": label, "operation": operation}).encode()
                response = json.dumps({"request_id": label, "success": True, "result": result}).encode()
                archive.writestr(wire + "request.bin", request)
                archive.writestr(wire + "response.bin", response)
                archive.writestr(wire + "receipt.json", json.dumps({
                    "request_id": label, "operation": operation, "forward_attempts": 1, "success": True,
                    "request_sha256": digest(request), "response_sha256": digest(response),
                }))
            for name, value in {
                prefix + "parent-report.json": parent,
                "output/supervisor-report.json": {"success": True, "parent_exit": 0, "first_error": None},
                "bootstrap-exit.json": {"exit": 0, "supervisor_exit": 0},
                "supervisor-exit.json": {"exit": 0},
                prefix + "configuration-reopen-peer.json": {"before": digest(saved), "source": digest(source),
                                                            "observations": {"peer_reopened": row}},
            }.items():
                archive.writestr(name, json.dumps(value))
            for name, data in {"fixtures/coincident-aligned-component.SLDPRT": source,
                               "fixtures/configuration-baseline.SLDASM": saved,
                               prefix + "work/mate-result.SLDASM": saved}.items():
                archive.writestr(name, data)
            trace = ""
            if mutation:
                trace = "\n".join(json.dumps({"event": "swcli.native-call", "phase": phase,
                    "call": "ModelDoc2.Save3", "request_id": "readonly-peer", "sequence": 1})
                    for phase in ("begin", "end"))
            archive.writestr(prefix + "daemon.stderr", trace)
        return (audit.PEER[0], digest(path.read_bytes()), 0), digest(source), digest(saved)

    def test_dirty_peer_is_readonly_and_discarded_without_writes(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "peer.zip"
            ticket, source, saved = self.peer_archive(path)
            with patch.multiple(audit, SOURCE=source, SAVED=saved):
                result = audit.audit_ticket(path, ticket, peer=True)
            self.assertTrue(result["reopened"]["flags"]["modified"])
            self.assertEqual(result["exits"]["cad"], 0)

    def test_refuses_peer_save_or_close_without_discard(self):
        for settings, message in (({"mutation": True}, "native write"),
                                  ({"discard": False}, "native reopen differs")):
            with self.subTest(settings=settings), TemporaryDirectory() as temp:
                path = Path(temp) / "peer.zip"
                ticket, source, saved = self.peer_archive(path, **settings)
                with patch.multiple(audit, SOURCE=source, SAVED=saved), self.assertRaisesRegex(ValueError, message):
                    audit.audit_ticket(path, ticket, peer=True)

    def test_refuses_unpinned_bytes_before_parsing(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "peer.zip"
            path.write_bytes(b"not the original")
            with self.assertRaisesRegex(ValueError, "archive SHA-256 differs"):
                audit.audit_ticket(path, audit.PEER, peer=True)
