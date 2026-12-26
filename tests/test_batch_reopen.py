"""A fresh host must prove the saved result without touching the writer."""
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swcli.mcp import DaemonBridge
from swcli.sdk import BatchReceipt, Client, check_batch, parse_batch_plan
from swcli.sdk._batch_reopen import REOPEN, _geometry, _read
from test_batch_inspect_preflight import cli
from test_batch_profile import CTX, plan


def reply(**result):
    return Mock(replayed=False, require_result=Mock(return_value=result))


def fixture():
    return plan() + [{"operation": "document.save"}, {"operation": REOPEN}]


def surfaces():
    def row(kind, size, **kwargs):
        return dict(surface_kind=kind, area_mm2=size, surface_geometry=dict(
            available=True, coordinate_system="part-model", **kwargs))
    yield row("plane", 100., plane=dict(point_mm=[0., 0., 0.], outward_normal=[0., 0., -1.]))
    yield row("plane", 100., plane=dict(point_mm=[0., 0., 6.], outward_normal=[0., 0., 1.]))
    yield row("cylinder", 12*math.pi, face_normal_opposes_surface=True,
              cylinder=dict(radius_mm=1., axis_point_mm=[1., 2., 6.], axis_direction=[0., 0., -1.]))


def host(pid):
    client = Mock(endpoint=f"127.0.0.1:{9000+pid}", session_id="test")
    client.daemon.runtime_status.return_value = reply(host_connected=True, daemon_state="ready",
        pid_namespace="windows", daemon_sw_pid=pid, daemon_sw_owned=True)
    client.document.list.return_value = reply(count=0, documents=[])
    return client


class ReopenPlan(unittest.TestCase):
    def test_offline_validation_consistent(self):
        rows = fixture()
        expected = check_batch(parse_batch_plan(rows))
        self.assertEqual(expected["steps"][-1], dict(step=4, operation=REOPEN, stamp_source="reopened", bindings=[]))
        self.assertEqual(cli(rows), (0, expected))
        self.assertEqual(DaemonBridge().call("batch_check", {"plan": rows})["result"], expected)
        for bad in (rows[-1:], plan()+rows[-1:], rows+rows[-1:],
                    rows[:-1]+[dict(operation=REOPEN, parameters={"path": "other"})],
                    rows[:-1]+[dict(operation=REOPEN, expected_update_stamp=0)]):
            with self.assertRaises(ValueError):
                check_batch(parse_batch_plan(bad))

    def test_missing_reader_and_wrong_endpoint_precede_writes(self):
        writer = Client(endpoint="127.0.0.1:8100")
        with patch("swcli.sdk.client.call_daemon") as send:
            for reader in (None, writer, Client(endpoint="other:8100")):
                with self.assertRaises(ValueError):
                    writer.execute_batch(parse_batch_plan(fixture()), **CTX, reader=reader)
            with self.assertRaises(ValueError):
                writer.execute_batch(parse_batch_plan(plan()), **CTX, reader=host(2))
            send.assert_not_called()

    def test_reader_must_be_owned_empty_and_distinct(self):
        from swcli.sdk._batch_reopen import _compatible
        for bad in ("occupied", "foreign", "shared", "replay"):
            writer, reader = host(1), host(2)
            if bad == "occupied":
                reader.document.list.return_value = reply(count=1, documents=[{}])
            elif bad == "foreign":
                reader.daemon.runtime_status.return_value.require_result.return_value["daemon_sw_owned"] = False
            elif bad == "shared":
                reader.daemon.runtime_status.return_value.require_result.return_value["daemon_sw_pid"] = 1
            else:
                reader.daemon.runtime_status.return_value.replayed = True
            with self.assertRaises(ValueError):
                _compatible(writer, reader)
            reader.document.open.assert_not_called()

    def test_attached_reader_requires_explicit_pid_and_empty_inventory(self):
        from swcli.sdk._batch_reopen import _compatible
        writer, reader = host(1), host(2)
        reader.daemon.runtime_status.return_value.require_result.return_value["daemon_sw_owned"] = False
        for value in (None, True, 2.0, 1, 3, -4):
            with self.assertRaises(ValueError):
                _compatible(writer, reader, value)
        self.assertEqual(_compatible(writer, reader, 2), (1, 2))
        reader.document.list.return_value = reply(count=1, documents=[{}])
        with self.assertRaisesRegex(ValueError, "empty"):
            _compatible(writer, reader, 2)

    @patch("swcli.sdk._batch_reopen.profile_index")
    def test_reopened_locations_and_diameter_independent_of_mass(self, index):
        from swcli.revolve_geometry import FRONT_REVOLVE_FRAME
        sketch = dict(session_id="s", document=dict(document_id="d", update_stamp=1),
                      sketch=dict(sketch_id="s"), model_to_sketch_transform=FRONT_REVOLVE_FRAME, segments=[])
        shape = SimpleNamespace(holes=[((1., 2.), 1.)], signed_area_mm2=100.)
        index.return_value = {"test": SimpleNamespace(geometry=shape)}
        metrics = dict(solid_body_count=1, volume_mm3=600., surface_area_mm2=444.)
        boss = dict(profile_id="test", plane="front", depth_mm=6., reverse=False,
                    geometry_verification=dict(face_count=3, hole_count=1, solid_body_count=1,
                                               volume_mm3=600., area_mm2=444.))
        self.assertEqual(_geometry(sketch, boss, metrics, list(surfaces()))["holes"],
                         [dict(center_mm=[1., 2.], diameter_mm=2.)])
        for change in (lambda f: f[2]["surface_geometry"]["cylinder"].update(axis_point_mm=[1., 2.1, 6.]),
                       lambda f: f[2]["surface_geometry"]["cylinder"].update(radius_mm=1.01),
                       lambda f: f[2]["surface_geometry"].update(face_normal_opposes_surface=False),
                       lambda f: f[1]["surface_geometry"]["plane"].update(point_mm=[0., 0., 6.1]),
                       lambda f: f.pop(), lambda f: f[2].update(area_mm2=20.)):
            faces = list(surfaces())
            change(faces)
            with self.assertRaises(ValueError):
                _geometry(sketch, boss, metrics, faces)
        with self.assertRaises(ValueError):
            _geometry(sketch, boss, dict(metrics, volume_mm3=602.), list(surfaces()))

    def test_read_failure_preserves_primary_error_and_never_discards(self):
        reader = host(2)
        path = Path("part.SLDPRT")
        doc = dict(active=True, type=1, modified=False, path=str(path), document_id="d-test01", update_stamp=7)
        reader.document.open.return_value = reply(document=doc, api_errors=0, api_warnings=0,
            open_mode=dict(actual_read_only=True, view_only=False, actual="resolved"))
        reader.document.diagnose.side_effect = ValueError("primary")
        reader.document.list.return_value = reply(count=1, documents=[dict(doc, modified=True)])
        report = {}
        with self.assertRaisesRegex(ValueError, "primary"):
            _read(reader, path, 2, {}, {}, report)
        self.assertIn("refusing to close", report["cleanup_error"])
        reader.document.close.assert_not_called()
        reader.document.save.assert_not_called()

    def test_stop_at_first_failure_never_repeats_save(self):
        from swcli.sdk._batch_reopen import execute_reopen
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "part.SLDPRT"
            path.write_bytes(b"model")
            writer, reader = host(1), host(2)
            doc = dict(document_id="part", active=True, update_stamp=1, type=1, path=str(path))
            writer.document.list.return_value = reply(documents=[doc])
            writer.execute_batch.return_value = (BatchReceipt("document.save", "id", "outcome_unknown"),)
            result = execute_reopen(writer, reader, parse_batch_plan(fixture()), "part", "lease", 1)
            self.assertEqual([r.status for r in result], ["outcome_unknown", "not_executed"])
            writer.execute_batch.assert_called_once()
            reader.document.open.assert_not_called()
