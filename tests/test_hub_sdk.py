"""Stop the public hub workflow on conflicts without retrying or discarding."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_hub_sdk as hub


class HubSdkTests(unittest.TestCase):
    def test_occupied_host_or_existing_output_never_creates(self):
        client = Mock()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "hub.SLDPRT"
            for count in (1, 0):
                if not count:
                    path.write_bytes(b"existing part")
                client.document.list.return_value.require_result.return_value = dict(count=count)
                with self.assertRaises(ValueError):
                    hub.run_stage(client, path)
            self.assertEqual(path.read_bytes(), b"existing part")
        client.document.create.assert_not_called()
        client.document.close.assert_not_called()

    def test_changed_reader_source_is_not_opened(self):
        client = Mock()
        client.document.list.return_value.require_result.return_value = dict(count=0)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "hub.SLDPRT"
            path.write_bytes(b"a")
            old = hub.digest(path)
            path.write_bytes(b"b")
            with self.assertRaisesRegex(ValueError, "digest"):
                hub.run_stage(client, path, old)
        client.document.open.assert_not_called()
        client.document.create.assert_not_called()

    def test_first_write_conflict_does_not_feed_extrusion(self):
        client = Mock()
        ctx = dict(document_id="d-a", lease_id="l-test", expected_update_stamp=12)
        client.sketch.circle.return_value = dict(document=dict(document_id="d-b", active=True, update_stamp=14))
        with self.assertRaisesRegex(ValueError, "target changed"):
            hub.build(client, ctx, lambda r: r)
        client.sketch.circle.assert_called_once()
        client.feature.extrude.assert_not_called()
        self.assertEqual(ctx["expected_update_stamp"], 12)

    def test_passes_returned_stamp_and_sketch_id_then_stops_on_failure(self):
        client = Mock()
        ctx = dict(document_id="d-a", lease_id="l-test", expected_update_stamp=12)
        client.sketch.circle.return_value = dict(document=dict(document_id="d-a", active=True, update_stamp=15),
                                                 sketch=dict(sketch_id="s-first"))
        client.feature.extrude.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            hub.build(client, ctx, lambda r: r)
        client.feature.extrude.assert_called_once_with(sketch_id="s-first", depth_mm=10, reverse=False,
            merge=True, document_id="d-a", expected_update_stamp=15, lease_id="l-test")
        client.sketch.circle.assert_called_once()

    def test_ambiguous_rim_refused(self):
        edge = dict(curve_kind="circle", curve_geometry=dict(circle=dict(center_mm=[2, 1, 10], radius_mm=8)),
                    entity_id="e-a")
        self.assertEqual(hub.outer_rim([edge]), "e-a")
        with self.assertRaises(ValueError):
            hub.outer_rim([edge, dict(edge, entity_id="e-b")])
