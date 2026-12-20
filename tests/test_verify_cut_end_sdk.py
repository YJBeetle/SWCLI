"""Synthetic public SDK receipts for the two-stage cut-end gate."""

import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_cut_end_sdk as gate


def response(**result):
    reply = Mock()
    reply.require_result.return_value = result
    return reply


class VerifyCutEndSDKTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "part.SLDPRT"
        self.references = {"cut": "native-cut", "face": "native-face"}

    def document(self, stamp, *, identity="d-writer", saved=True, modified=False):
        return dict(document_id=identity, update_stamp=stamp, active=True, type=1,
                    path=str(self.path) if saved else "", modified=modified)

    def discovery(self, client, document, *, offset=0, suffix="writer"):
        client.feature.list.return_value = response(
            count=2, document=document,
            features=[dict(native_type="Extrusion", feature_id="other"),
                      dict(native_type="Cut", feature_id="cut-" + suffix)])
        plane = {"point_mm": [20, -15, 10], "outward_normal": [0, 0, 1]}
        other = dict(surface_kind="cylinder", surface_geometry={})
        count = 8 if offset else 7
        client.entity.list.return_value = response(
            document=document, body_count=1, face_count=count,
            entities=[other] * (count - 1) + [
                dict(surface_kind="plane", surface_geometry={"plane": plane}, entity_id="face-" + suffix)])

    def edited(self, document, offset):
        depth = 10 - offset
        return response(offset_mm=offset, references=self.references, document=document,
                        geometry=dict(depth_mm=depth, volume_mm3=12000 - 9 * math.pi * depth))

    def writer_host(self, offset, *, saved_modified=False):
        client = Mock()
        doc = client.document
        doc.list.return_value = response(count=0)
        doc.create.return_value = response(document=self.document(140, saved=False))
        doc.lease.acquire.side_effect = [response(lease={"lease_id": lease}) for lease in ("initial", "reopen")]
        for method, stamp, sketch in ((client.sketch.rectangle, 141, "rectangle"),
                                      (client.sketch.circle, 143, "circle")):
            method.return_value = response(document=self.document(stamp, saved=False), sketch={"sketch_id": sketch})
        client.feature.extrude.return_value = response(document=self.document(142, saved=False, modified=True))
        client.feature.cut_extrude.return_value = response(
            document=self.document(144, saved=False, modified=True), end_condition="through-all", depth_mm=None,
            measurement_after=dict(volume_mm3=(1200 - 9 * math.pi) * 10))

        def save_as(**kwargs):
            self.path.write_bytes(b"baseline")
            return response(api_saved=True, save_errors=0, save_warnings=0, document=self.document(145))

        doc.save_as.side_effect = save_as
        doc.close.return_value = response(closed=True, document=self.document(149))
        reopened = self.document(146)
        doc.open.return_value = response(open_mode=dict(actual="resolved", actual_read_only=False, view_only=False),
                                         document=reopened)
        self.discovery(client, reopened)
        client.feature.set_cut_end.return_value = self.edited(self.document(147, modified=True), offset)

        def save(**kwargs):
            self.path.write_bytes(b"edited")
            return response(api_saved=True, save_errors=0, save_warnings=0,
                            document=self.document(147, modified=True),
                            document_after=dict(path=str(self.path), type=1, update_stamp=148, modified=saved_modified))

        doc.save.side_effect = save
        return client

    def test_writer_reopens_before_edit_and_checks_document_after_save(self):
        client = self.writer_host(2)
        receipt = gate.writer(client, self.path, 2)
        self.assertEqual(receipt, dict(sha256=gate.digest(self.path), offset_mm=2, references=self.references))
        self.assertEqual(self.path.read_bytes(), b"edited")
        client.feature.set_cut_end.assert_called_once_with(feature_id="cut-writer", face_id="face-writer",
                                                           offset_mm=2, document_id="d-writer", lease_id="reopen",
                                                           expected_update_stamp=146)
        client.document.save.assert_called_once_with(document_id="d-writer", lease_id="reopen",
                                                     expected_update_stamp=147)
        self.assertEqual([call.kwargs["expected_update_stamp"] for call in client.document.close.call_args_list],
                         [145, 148])
        operations = [call[0] for call in client.mock_calls]
        self.assertLess(operations.index("document.close"), operations.index("document.open"))
        self.assertLess(operations.index("document.open"), operations.index("feature.set_cut_end"))

    def test_writer_rejects_dirty_after_save_even_with_api_success(self):
        client = self.writer_host(0, saved_modified=True)
        with self.assertRaisesRegex(ValueError, "part state"):
            gate.writer(client, self.path, 0)
        self.assertEqual(client.document.close.call_count, 1)

    def test_reader_uses_rediscovered_ids_and_final_stamp_without_saving(self):
        for offset in (0, 2):
            with self.subTest(offset=offset):
                client = Mock()
                self.path.write_bytes(b"edited")
                receipt = dict(sha256=gate.digest(self.path), offset_mm=offset, references=self.references)
                opened = self.document(50, identity="d-reader")
                client.document.list.return_value = response(count=0)
                client.document.open.return_value = response(
                    document=opened, open_mode=dict(actual="resolved", actual_read_only=True, view_only=False))
                client.document.lease.acquire.return_value = response(lease={"lease_id": "reader-lease"})
                self.discovery(client, opened, offset=offset, suffix="reader")
                final = self.document(52, identity="d-reader")
                client.feature.verify_cut_end.return_value = self.edited(final, offset)
                client.document.close.return_value = response(closed=True, document=final)
                self.assertEqual(gate.reader(client, self.path, receipt), receipt)
                client.feature.verify_cut_end.assert_called_once_with(
                    feature_id="cut-reader", face_id="face-reader", expected_offset_mm=offset,
                    references=self.references, document_id="d-reader", lease_id="reader-lease",
                    expected_update_stamp=50)
                client.document.close.assert_called_once_with(document_id="d-reader", lease_id="reader-lease",
                                                              expected_update_stamp=52)
                client.document.save.assert_not_called()
                client.document.save_as.assert_not_called()

    def test_reader_rejects_wrong_digest_before_open(self):
        self.path.write_bytes(b"wrong")
        client = Mock()
        receipt = dict(sha256="unrelated", offset_mm=2, references=self.references)
        with self.assertRaisesRegex(ValueError, "differs"):
            gate.reader(client, self.path, receipt)
        client.document.open.assert_not_called()
