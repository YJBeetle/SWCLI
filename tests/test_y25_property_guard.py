"""Y25 product regression: synthetic COM only; no native acceptance claims."""

from contextlib import redirect_stdout
from copy import deepcopy
import io
import itertools
import json
import sys
import unittest
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser, main
from swcli.daemon.operations import execute_operation
from swcli.hosts import windows_custom_properties as host
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.property_write_guard import require_text_write
from swcli.sdk import BatchStep, Client, check_batch, parse_batch_plan
from swcli.sdk._batch_references import prepare_references
from swcli.sdk._batch_types import reference_type
import test_document_properties as fixtures
from test_sdk import envelope
from test_sdk_batch_references import ref, row

ADD, SET = "document.property-add", "document.property-set"


def plan(target="B"):
    return [dict(operation=ADD, parameters=dict(name="A", value="new")),
            dict(operation=SET, parameters=dict(name=target, value=ref(), expected_value="old")),
            dict(operation="document.save")]


def cli_check(value, *, typed=True):
    with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(value).encode()))), \
            redirect_stdout(io.StringIO()) as out:
        code = main(["batch-check", "-", *(["--include-types"] if typed else []), "--json"])
    return code, json.loads(out.getvalue())


class TextGuardTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.DocumentPropertiesTests()
        self.f.setUp()
        self.values = dict(name="B", value="new", expected_value="old", expected_type="text")
        for method in ("Set2", "Add3", "Delete2"):
            setattr(self.f.manager, method, Mock(return_value=0))
        self.f.document.SetSaveFlag = Mock()

    def edit(self, before, **changes):
        with patch.object(host, "_read_property", return_value=before):
            return host.edit_document_property_windows(app=self.f.app, document=self.f.document,
                action=SET, values={**self.values, **changes})

    def assert_no_setter(self, result):
        self.assertFalse(result["ok"])
        self.assertEqual(result["mutation"], dict(attempted=False, may_have_changed=False))
        for method in ("Set2", "Add3", "Delete2"):
            getattr(self.f.manager, method).assert_not_called()
        self.f.document.SetSaveFlag.assert_not_called()
        self.f.app.ActivateDoc3.assert_not_called()

    def test_guard_rejects_every_nontext_type_before_setter_including_noop(self):
        for name, code in host._PROPERTY_TYPES.items():
            if name == 30:
                continue
            for value in ("old", "new"):
                with self.subTest(code=name, value=value):
                    before = dict(row("B", "old", "old"), type=code, type_code=name)
                    self.assert_no_setter(self.edit(before, value=value))
        for code in (True, 30.0, "30", None, -1, 999):
            with self.subTest(code=code):
                self.assert_no_setter(self.edit(dict(row("B", "old", "old"), type_code=code)))

    def test_unknown_cached_linked_missing_and_unreadable_refuse_before_noop(self):
        for delta in (dict(type="unknown"), dict(linked=True), dict(linked=None),
                      dict(resolution="cached"), dict(was_resolved=False), dict(was_resolved=1),
                      dict(raw_value="different"), dict(evaluated_value="a\0b"),
                      dict(evaluated_value="\ud800"), dict(raw_value=None), dict(name="other")):
            with self.subTest(delta=delta):
                self.assert_no_setter(self.edit(dict(row("B", "old", "old"), **delta), value="old"))
        self.assert_no_setter(self.edit(None))

    def test_valid_noop_has_no_setter_or_dirty_mark(self):
        result = self.edit(row("B", "old", "old"), value="old")
        self.assertTrue(result["ok"])
        self.assertFalse(result["changed"])
        self.assertEqual(result["mutation"], dict(attempted=False, may_have_changed=False))
        self.f.manager.Set2.assert_not_called()
        self.f.document.SetSaveFlag.assert_not_called()

    def test_valid_text_round_trip_uses_one_setter_and_existing_state_checks(self):
        dirty = []
        self.f.document.GetSaveFlag = lambda: bool(dirty)
        self.f.document.SetSaveFlag.side_effect = lambda: dirty.append(True)
        with patch.object(host, "_read_property", side_effect=[row("B", "old", "old"), row("B", "new", "new")]):
            result = host.edit_document_property_windows(app=self.f.app, document=self.f.document,
                                                        action=SET, values=self.values)
        self.assertTrue(result["ok"])
        self.f.manager.Set2.assert_called_once_with("B", "new")
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))

    def test_unguarded_nontext_direct_edit_is_compatible(self):
        before = dict(row("B", "old", "old"), type="integer", type_code=3)
        after = dict(before, raw_value="new", evaluated_value="new")
        self.f.document.GetSaveFlag = lambda: True
        values = {k: v for k, v in self.values.items() if k != "expected_type"}
        with patch.object(host, "_read_property", side_effect=[before, after]):
            result = host.edit_document_property_windows(app=self.f.app, document=self.f.document,
                                                        action=SET, values=values)
        self.assertTrue(result["ok"])
        self.f.manager.Set2.assert_called_once_with("B", "new")

    def test_guard_parameters_are_not_coerced_or_silently_dropped(self):
        for key, bad in (("expected_type", "double"), ("expected_type", None),
                         ("expected_value", None), ("value", True), ("value", "x\0"),
                         ("value", "\ud800")):
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                require_text_write({**self.values, key: bad}, row("B", "old", "old"))
        with self.assertRaises(ValueError):
            validate_operation_request(SET, dict(name="B", value="new", expected_type="text"))
        for kind in ("integer", "double", "yes-no", True, None, {}, ref()):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                validate_operation_request(SET, {**self.values, "expected_type": kind})

    def test_native_setter_failure_stays_unknown_and_never_retries(self):
        self.f.manager.Set2.side_effect = RuntimeError("synthetic native failure")
        result = self.edit(row("B", "old", "old"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        self.f.manager.Set2.assert_called_once()


class GuardFrontendTests(unittest.TestCase):
    def test_cli_sdk_mcp_guard_wire_and_real_adapter_refusal(self):
        f = fixtures.DocumentPropertiesTests()
        f.setUp()
        doc = f.entry.document_id
        # Reuse the registered writer's existing lease, not another session.
        lease = f.documents.acquire_lease(f.entry, session_id="writer", ttl_seconds=60)
        token = lease["lease_id"]
        f.manager.Set2 = Mock()
        params = dict(name="B", value="new", expected_value="old", expected_type="text")
        sent = []

        def dispatch(operation, parameters, **context):
            sent.append(deepcopy(parameters))
            result = execute_operation(f.app, operation, parameters, documents=f.documents,
                session_id=context["session_id"], document_id=doc, lease_id=token, expected_update_stamp=7)
            reply = envelope(success=result["ok"], request_id=context["request_id"],
                             error=dict(code="OperationFailed", message=result["error"]["message"]))
            reply["result"] = result
            return reply

        args = build_parser().parse_args(["document", "property-set", "B", "new", "--if-type", "text",
            "--if-value", "old", "--document", doc, "--lease", token, "--if-update-stamp", "7", "--json"])
        self.assertEqual(_typed_operation(args)[1], params)
        with patch.object(host, "_get_value", return_value=(2, "old", "old", True, False)):
            f.manager.GetType2.return_value = 3
            with patch("swcli.sdk.client.call_daemon", side_effect=dispatch):
                reply = Client(endpoint="127.0.0.1:9", session_id="writer").document.property_set(
                    **params, document_id=doc, lease_id=token, expected_update_stamp=7)
                self.assertFalse(reply.ok)
                self.assertFalse(reply.result["mutation"]["attempted"])
            with patch("swcli.mcp.call_daemon", side_effect=dispatch):
                reply = DaemonBridge(endpoint="127.0.0.1:9", session_id="writer").call("execute", dict(
                    operation=SET, parameters=params, document_id=doc, lease_id=token, expected_update_stamp=7))
                self.assertFalse(reply["success"])
            with patch("swcli.cli.call_daemon", side_effect=dispatch), redirect_stdout(io.StringIO()) as out:
                code = main(["--session", "writer", "document", "property-set", "B", "new", "--if-type", "text",
                    "--if-value", "old", "--document", doc, "--lease", token, "--if-update-stamp", "7", "--json"])
                self.assertEqual(code, 1)
                self.assertFalse(json.loads(out.getvalue())["mutation"]["attempted"])
        self.assertEqual(sent, [params] * 3)
        f.manager.Set2.assert_not_called()

    def test_reference_plan_all_sets_receive_guard_without_mutating_input(self):
        raw = [dict(operation=SET, parameters=dict(name="A", value="literal", expected_value="old")),
               *plan()[1:]]
        original = deepcopy(raw)
        prepared = prepare_references(parse_batch_plan(raw), request_ids=["1", "2", "3"],
                                      document_id="d-ab12cd", session_id="test")
        self.assertEqual([i.preflight().parameters.get("expected_type") for i in prepared.steps],
                         ["text", "text", None])
        self.assertEqual(raw, original)
        for bad in ("double", None, False, ref()):
            invalid = deepcopy(raw)
            invalid[1]["parameters"]["expected_type"] = bad
            with self.subTest(bad=bad), patch("swcli.sdk.client.call_daemon") as send:
                with self.assertRaises(ValueError):
                    Client().execute_batch(parse_batch_plan(invalid), document_id="d-ab12cd",
                                           lease_id="l-ab12cd34ef56", expected_update_stamp=0)
                send.assert_not_called()

    def test_typed_offline_report_is_opt_in_and_frontends_agree_without_io(self):
        from test_batch_check import MODEL
        plans = [(plan(), "text"), (MODEL, "sketch-handle"),
                 ([*MODEL[:2], dict(operation="feature.inspect", parameters=dict(
                     feature_id=ref(2, "feature.feature_id")))], "feature-handle")]
        with patch("socket.socket", side_effect=AssertionError("network")), \
                patch("subprocess.Popen", side_effect=AssertionError("process")), \
                patch("swcli.mcp.DaemonManager") as manager:
            for raw, kind in plans:
                checked = check_batch(parse_batch_plan(raw), include_types=True)
                self.assertEqual(cli_check(raw), (0, checked))
                self.assertEqual(DaemonBridge().call("batch_check", dict(plan=raw, include_types=True))["result"], checked)
                bindings = [b for step in checked["steps"] for b in step["bindings"]]
                self.assertEqual(bindings[-1]["value_type"], kind)
                legacy = check_batch(parse_batch_plan(raw))
                self.assertNotIn("value_type", json.dumps(legacy))
            self.assertEqual(manager.return_value.mock_calls, [])
        with self.assertRaises(ValueError):
            check_batch(parse_batch_plan(plan()), include_types=1)
        self.assertFalse(DaemonBridge().call("batch_check", dict(plan=plan(), include_types="true"))["success"])

    def test_finite_type_routes_reject_cross_type_and_arbitrary_paths(self):
        for field in ("property.raw_value", "property.evaluated_value.extra", "document.update_stamp",
                      "sketch.sketch_id", "feature.feature_id", "property.evaluated_value[0]"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                reference_type(field, SET, "value")
        with self.assertRaises(ValueError):
            reference_type("property.evaluated_value", SET, "expected_value")

    def test_64_dependency_graphs_reject_forward_and_cycles_at_all_frontends(self):
        with patch("swcli.sdk.client.call_daemon") as send:
            for targets in itertools.product(range(4), repeat=3):
                raw = [dict(operation=ADD, parameters=dict(name=str(i), value=ref(n) if n else "text"))
                       for i, n in enumerate(targets)]
                allowed = all(n == 0 or n < i + 1 for i, n in enumerate(targets))
                with self.subTest(targets=targets):
                    self.assertEqual(cli_check(raw)[0], 0 if allowed else 2)
                    self.assertIs(DaemonBridge().call("batch_check", dict(plan=raw, include_types=True))["success"], allowed)
                    if not allowed:
                        with self.assertRaises(ValueError):
                            Client().execute_batch(parse_batch_plan(raw), document_id="d-ab12cd",
                                                   lease_id="l-ab12cd34ef56", expected_update_stamp=0)
            send.assert_not_called()


class BatchHostGuardTests(unittest.TestCase):
    def test_host_guard_stops_chain_with_prefix_retained_and_no_target_setter(self):
        for first, terminal in ((False, False), (False, True), (True, False)):
            with self.subTest(first=first, terminal=terminal):
                f = fixtures.DocumentPropertiesTests()
                f.setUp()
                doc = f.entry.document_id
                lease = f.documents.acquire_lease(f.entry, session_id="writer", ttl_seconds=60)["lease_id"]
                props = {"B": dict(row("B", "old", "old"), type="integer", type_code=3)}
                dirty = []
                f.document.GetSaveFlag = lambda: bool(dirty)
                f.document.SetSaveFlag = lambda: dirty.append(True)
                f.manager.Set2 = Mock()
                f.manager.Add3 = Mock(side_effect=lambda name, code, value, option:
                                     (props.update({name: row(name, value, value)}) or 0))
                requests, responses = [], []

                def dispatch(operation, parameters, **context):
                    requests.append(dict(operation=operation, parameters=deepcopy(parameters)))
                    self.assertNotEqual(operation, "document.save")
                    result = execute_operation(f.app, operation, parameters, documents=f.documents,
                        session_id=context["session_id"], document_id=doc, lease_id=lease,
                        expected_update_stamp=context["expected_update_stamp"])
                    raw = envelope(result, success=result["ok"], request_id=context["request_id"],
                        error=dict(code="OperationFailed", message=result.get("error", {}).get("message", "")))
                    raw["result"] = result
                    responses.append(raw)
                    return raw

                raw = plan()
                if first:
                    raw = [dict(operation=SET, parameters=dict(name="B", value="new", expected_value="old")),
                           dict(operation=ADD, parameters=dict(name="C", value=ref())), dict(operation="document.save")]
                if terminal:
                    raw = raw[:2]
                with patch.object(host, "_read_property", side_effect=lambda manager, name: deepcopy(props.get(name))), \
                        patch("swcli.sdk.client.call_daemon", side_effect=dispatch):
                    result = Client(endpoint="127.0.0.1:9", session_id="writer").execute_batch(
                        parse_batch_plan(raw), document_id=doc, lease_id=lease, expected_update_stamp=7)
                expected = ["failed", "not_executed", "not_executed"] if first else (
                    ["succeeded", "failed"] if terminal else ["succeeded", "failed", "not_executed"])
                self.assertEqual([r.status for r in result], expected)
                self.assertEqual(len(requests), 1 if first else 2)
                self.assertEqual(requests[-1]["parameters"]["expected_type"], "text")
                self.assertEqual(result[0].response.raw, responses[0])
                self.assertEqual(props["B"]["raw_value"], "old")
                if not first:
                    self.assertEqual(props["A"]["raw_value"], "new")
                else:
                    self.assertEqual(dirty, [])
                f.manager.Set2.assert_not_called()

    def test_old_host_rejection_never_retries_without_guard(self):
        from test_sdk_batch_references import receipt
        requests = []

        def send(operation, parameters, **context):
            requests.append(deepcopy(parameters))
            if len(requests) == 1:
                raw = receipt(context["request_id"], "A", "new", "new").response.raw
                raw["result"]["document"]["modified"] = True
                return raw
            self.assertEqual(parameters["expected_type"], "text")
            return envelope(success=False, request_id=context["request_id"],
                            error=dict(code="InvalidParameters", message="unsupported expected_type"))

        with patch("swcli.sdk.client.call_daemon", side_effect=send):
            result = Client(endpoint="127.0.0.1:9", session_id="test").execute_batch(
                parse_batch_plan(plan()), document_id="d-ab12cd", lease_id="l-ab12cd34ef56", expected_update_stamp=0)
        self.assertEqual(len(requests), 2)
        self.assertEqual([r.status for r in result], ["succeeded", "outcome_unknown", "not_executed"])


if __name__ == "__main__":
    unittest.main()
