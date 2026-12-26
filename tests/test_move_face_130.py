"""Offline contracts and native proof boundaries for planar Move Face."""
import json
import math
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

from swcli import move_face as c, PROTOCOL_VERSION
from swcli.cli import build_parser, _typed_operation
from swcli.daemon.move_face import execute
from swcli.hosts import windows_move_face as host
from swcli.hosts.windows_move_face_geometry import difference
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client, ProtocolError

CTX = dict(document_id="d-ab12cd", expected_update_stamp=11, lease_id="l-ab12cd34ef56")
REFS = dict(feature="ZmVhdA==", face="ZmFjZQ==")


def params(op, mode="offset"):
    p = dict(move_type=mode, amount=2., reverse=False)
    if op == c.CREATE:
        p["face_id"] = "e-abc123"
        if mode != "offset":
            p["direction_id"] = "e-xyz321"
    else:
        p["references"] = refs(mode)
    if op == c.EDIT:
        p["expected_amount"] = 1.
    return p


def refs(mode):
    return REFS.copy() if mode == "offset" else dict(REFS, direction="ZWRnZQ==")


def success(op, mode="offset"):
    write, edit, make = op != c.VERIFY, op == c.EDIT, op == c.CREATE
    mutation = dict(zip(c.MUTATION, (make, make, make, True, edit, edit, edit, True)))
    row = dict(ok=True, action=op, inputs=params(op, mode), session_id="move-test", feature_name="移动面1",
               initial_update_stamp=11, final_update_stamp=16 if write else 13, identity_verified=True,
               selection_released=True, mutation=mutation, cleanup_errors=[], references=refs(mode),
               measured_amount=2., unit="deg" if mode == "rotate" else "mm", volume_mm3=12000., face_count=6,
               document=dict(document_id=CTX["document_id"], active=True, title="Plate",
                             path="", type=1, modified=write, update_stamp=16 if write else 13))
    if write:
        row["rebuilt"] = True
    return row


class MoveFace(unittest.TestCase):
    def test_clients(self):
        client, bridge = Client(session_id="move-test"), DaemonBridge(session_id="move-test")
        parser = build_parser()
        for op in c.OPERATIONS:
            command = op.split(".")[1]
            method = getattr(client.feature, command.replace("-", "_"))
            for mode in c.MODES:
                with self.subTest(op=op, mode=mode):
                    p = params(op, mode)
                    validate_operation_request(op, p, **CTX)
                    args = ["feature", command, "--document", CTX["document_id"], "--if-update-stamp", "11",
                            "--lease", CTX["lease_id"]]
                    for k, v in p.items():
                        if v is not False:
                            args.extend(["--"+k.replace("_", "-"), json.dumps(v) if isinstance(v, dict) else str(v)])
                    self.assertEqual(_typed_operation(parser.parse_args(args)), (op, p, False, *CTX.values()))
                    row = success(op, mode)
                    validate_operation_result(op, row)
                    reply = dict(api_version=PROTOCOL_VERSION, request_id="move", duration_ms=1, success=True, result=row)
                    with patch("swcli.sdk.client.call_daemon", return_value=reply) as sdk:
                        self.assertEqual(method(**p, **CTX, request_id="move").require_result(), row)
                    with patch("swcli.mcp.call_daemon", return_value=reply) as mcp:
                        self.assertEqual(bridge.call("execute", dict(operation=op, parameters=p, request_id="move", **CTX)), reply)
                    for transport in (sdk, mcp):
                        self.assertEqual(transport.call_args.args, (op, p))
                        for key, value in CTX.items():
                            self.assertEqual(transport.call_args.kwargs[key], value)
                    row["inputs"]["reverse"] = True
                    with patch("swcli.sdk.client.call_daemon", return_value=reply), self.assertRaises(ProtocolError):
                        method(**p, **CTX, request_id="move")

    def test_invalid_inputs(self):
        for op in c.OPERATIONS:
            for extra in (dict(amount=True), dict(amount=float("nan")), dict(amount=0), dict(amount=90, move_type="rotate"),
                          dict(reverse=1), dict(move_type="rotate"), dict(direction_id="e-abc123")):
                with self.subTest(op=op, extra=extra), self.assertRaises(ValueError):
                    validate_operation_request(op, dict(params(op), **extra), **CTX)
            for extra in (dict(document_id="active"), dict(expected_update_stamp=False), dict(lease_id=None)):
                with self.assertRaises(ValueError):
                    validate_operation_request(op, params(op), **dict(CTX, **extra))
        for extra in (dict(expected_amount=2), dict(references=dict(REFS, face=REFS["feature"])),
                      dict(references=dict(REFS, feature="AAAA="))):
            with self.assertRaises(ValueError):
                validate_operation_request(c.EDIT, dict(params(c.EDIT), **extra), **CTX)

    def test_contradictory_result(self):
        for op in c.OPERATIONS:
            for invalid in (dict(identity_verified=False), dict(measured_amount=3), dict(final_update_stamp=11),
                            dict(selection_released=False), dict(unit="deg"),
                            dict(mutation=dict(success(op)["mutation"], may_have_changed=False))):
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(op, dict(success(op), **invalid))

    def test_plane_and_axis(self):
        old = ((0., 0., 1.), 10.)
        side = ((1., 0., 0.), 20.)
        axis = ((-2., 0., 10.), (2., 0., 10.))
        stock = old, axis, [side]
        for mode in ("offset", "translate"):
            self.assertEqual(difference([side, (old[0], 12.)], stock, mode, 2.), 2.)
        moved = ((0., -.5, math.sqrt(.75)), 10*math.sqrt(.75))
        self.assertAlmostEqual(difference([moved, side], stock, "rotate", 30.), 30.)
        for planes in ([moved], [moved, side, side], [(moved[0], 9.), side], [old, side]):
            with self.assertRaises(RuntimeError):
                difference(planes, stock, "rotate", 30.)

    def test_mark_order_native_units_and_failure_cleanup(self):
        for mode in c.MODES:
            feature = object()
            manager = Mock()
            picked = []
            manager.GetSelectedObjectCount2.side_effect = lambda mark: len(picked)
            manager.GetSelectedObjectMark.side_effect = lambda i: picked[i-1][1]
            manager.GetSelectedObjectType3.side_effect = lambda i, _: picked[i-1][0].kind
            manager.GetSelectedObject6.side_effect = lambda i, _: picked[i-1][0]
            doc = Mock()
            doc.ClearSelection2.side_effect = lambda _: picked.clear()
            doc.FeatureManager.InsertMoveFace3.return_value = feature
            def entity(kind):
                obj = SimpleNamespace(kind=kind)
                obj.Select4 = lambda append, data: picked.append((obj, data.Mark)) is None
                return obj
            face, edge = entity(2), entity(1)
            app = SimpleNamespace(ActiveDoc=doc, IsSame=lambda a,b: int(a is b))
            doc.SelectionManager = manager
            result = dict(inputs=params(c.CREATE, mode), mutation={}, cleanup_errors=[])
            def read(obj, key):
                return SimpleNamespace() if key == "CreateSelectData" else getattr(obj, key)
            with patch.object(host, "read", read), patch.object(host, "_null_dispatch", return_value=None):
                self.assertIs(host.create(app, doc, face, edge, result, lambda: None), feature)
                doc.FeatureManager.InsertMoveFace3.assert_called_once_with(
                    c.MODES.index(mode), False, math.radians(2) if mode == "rotate" else 0.,
                    0. if mode == "rotate" else .002, None, None, 0, 0.)
                self.assertFalse(picked)
                picked.append((entity(2), 1))
                with self.assertRaises(RuntimeError):
                    host.clear(app, doc, [(face,2,1)], None, result)
                self.assertEqual(len(picked), 1)
                self.assertEqual(result["cleanup_errors"][0]["stage"], "selection")

    def test_release_once_or_consumed(self):
        for attempted in (False, True):
            data = Mock()
            data.AccessSelections.return_value = True
            result = dict(mutation=dict(commit_attempted=attempted, committed=False), cleanup_errors=[])
            with patch.object(host, "_null_dispatch", return_value=None), patch.object(host, "read", return_value=data) as read:
                with self.assertRaisesRegex(RuntimeError, "first"):
                    with host.access(object(), object(), result, writing=True):
                        raise RuntimeError("first")
                self.assertEqual(read.call_count, 1 if attempted else 2)
                self.assertIs(result["selection_released"], not attempted)

    def test_wrong_lease_stops_before_access(self):
        ctx = Mock(operation=c.EDIT, session_id="move-test", **CTX)
        ctx.entry.document_id = ctx.document_id
        ctx.documents.resolve.return_value = ctx.entry
        ctx.documents.require_lease.return_value = None
        with patch("swcli.daemon.move_face.apply") as apply:
            result = execute(ctx, params(c.EDIT), Mock())
            apply.assert_not_called()
            self.assertFalse(any(result["mutation"].values()))
            self.assertFalse(result["ok"])
            validate_operation_result(c.EDIT, result)

    def test_native_definition_rejects_wrong_role_before_setter(self):
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        face, edge = object(), object()
        data = SimpleNamespace(MoveType=1, Distance=.002, ReverseDirection=False, EndCondition=0,
                               Faces=(face,), GetFacesCount=1)
        p = params(c.EDIT, "translate")
        doc = SimpleNamespace(Extension=object())
        raw = dict(face=face, direction=edge)
        with patch.object(host, "resolve_verified_reference", side_effect=lambda ext, ref: ref), \
                patch.object(host, "direction", return_value=edge) as direction, \
                patch.object(host, "source", return_value="source"):
            self.assertEqual(host.definition(app, doc, data, p, raw, 2.), "source")
            for key, value in (("Faces", (object(),)), ("GetFacesCount", True), ("EndCondition", 5),
                               ("Distance", .003), ("ReverseDirection", True)):
                with self.subTest(key=key), patch.object(data, key, value), self.assertRaises(RuntimeError):
                    host.definition(app, doc, data, p, raw, 2.)
            direction.return_value = object()
            with self.assertRaisesRegex(RuntimeError, "direction changed"):
                host.definition(app, doc, data, p, raw, 2.)

    def test_cleanup_error_keeps_first_failure(self):
        data = SimpleNamespace(AccessSelections=lambda *args: True,
                               ReleaseSelectionAccess=Mock(spec=lambda:None, side_effect=RuntimeError("release refused")))
        feature = SimpleNamespace(GetDefinition=data)
        result = dict(mutation=dict(commit_attempted=False), cleanup_errors=[])
        with patch.object(host, "_null_dispatch", return_value=None), self.assertRaisesRegex(RuntimeError, "first"):
            with host.access(feature, object(), result, writing=True):
                raise RuntimeError("first")
        self.assertEqual(result["cleanup_errors"], [dict(stage="release", error="release refused")])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertFalse(result["selection_released"])

    def test_edit_flow(self):
        from contextlib import ExitStack
        for fail in ("none", "lease", "commit", "deferred", "ignored", "wrong-staged"):
            with self.subTest(fail=fail), ExitStack() as stack:
                state = dict(update_stamp=11, modified=False, configuration="默认", editing=False)
                app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
                doc = SimpleNamespace(Extension=object(), GetPathName="", IsOpenedReadOnly=False, GetType=1,
                                      SelectionManager=SimpleNamespace(GetSelectedObjectCount2=lambda mark: 0),
                                      EditRebuild3=Mock(spec=lambda:None, return_value=True))
                app.ActiveDoc = doc
                def advance(*args):
                    state["update_stamp"] += 1
                    return True
                data = SimpleNamespace(AccessSelections=Mock(side_effect=advance), Distance=.001, MoveType=0,
                                       ReverseDirection=False, GetFacesCount=1, Faces=(b"face",),
                                       ReleaseSelectionAccess=Mock(spec=lambda:None, side_effect=advance))
                def commit(*args):
                    if fail == "commit":
                        raise RuntimeError("RPC refused")
                    if fail == "deferred":
                        data.Distance = .002
                    state["modified"] = True
                    return advance()
                feat = SimpleNamespace(GetDefinition=data, ModifyDefinition=Mock(side_effect=commit),
                                       Name="MoveFace1", GetTypeName2="MoveFace")
                support = ((1.,0.,0.), 9.)
                stock = ((0.,0.,1.),10.), None, [support]
                for key, value in {"_supported_chamfer_host": True, "_null_dispatch": None,
                                   "_running_command": {"ui_active":False}, "_list_features":[feat],
                                   "_healthy": True, "check_controls": None, "source":stock,
                                   "volume":12000}.items():
                    stack.enter_context(patch.object(host, key, return_value=value))
                stack.enter_context(patch.object(host, "_state", side_effect=lambda *a: (dict(state),None,doc)))
                stack.enter_context(patch.object(host, "resolve_verified_reference",
                                    side_effect=lambda ext, ref: feat if ref == b"feat" else data.Faces[0]))
                stack.enter_context(patch.object(host, "supports", side_effect=[
                    [support, ((0.,0.,1.),11.)], [support, ((0.,0.,1.),12.)]]))
                def put(value):
                    if fail not in ("deferred", "ignored"):
                        data.Distance = .004 if fail == "wrong-staged" else value
                setter = Mock(side_effect=put)
                stack.enter_context(patch.object(host, "_accessors", return_value=(lambda: data.Distance, setter)))
                def guard(stamp):
                    self.assertEqual(stamp, state["update_stamp"])
                    if fail == "lease" and data.Distance == .002:
                        raise RuntimeError("lease changed")
                row = dict(ok=False, action=c.EDIT, inputs=params(c.EDIT), initial_update_stamp=11, cleanup_errors=[],
                           mutation=dict.fromkeys(c.MUTATION, False))
                if fail in ("none", "deferred"):
                    host.apply(app, doc, row, {}, guard)
                    self.assertTrue(row["ok"])
                    self.assertAlmostEqual(data.Distance, .002)
                    self.assertEqual(row["measured_amount"], 2.)
                    self.assertEqual(row["final_update_stamp"], 15)
                    self.assertEqual(data.AccessSelections.call_count, 2)
                elif fail == "ignored":
                    with self.assertRaisesRegex(RuntimeError, "fresh after rebuild .*staged=0.001.*actual_m=0.001"):
                        host.apply(app, doc, row, {}, guard)
                    self.assertTrue(row["mutation"]["committed"] and row["rebuilt"])
                    self.assertFalse(row["ok"])
                else:
                    with self.assertRaisesRegex(RuntimeError, "lease changed|RPC refused|unexpected staged"):
                        host.apply(app, doc, row, {}, guard)
                    self.assertFalse(row["ok"])
                    self.assertEqual(data.AccessSelections.call_count, 1)
                self.assertEqual(data.ReleaseSelectionAccess.call_count, int(fail != "commit"))
                setter.assert_called_once_with(.002)
                self.assertEqual(feat.ModifyDefinition.call_count, int(fail not in ("lease", "wrong-staged")))
                self.assertEqual(doc.EditRebuild3.call_count, int(fail in ("none", "deferred", "ignored")))

    def test_runner_independent_read_and_hash(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from scripts.ci import verify_moveface_130 as gate

        with TemporaryDirectory() as folder:
            base = Path(folder)
            path = base/"move-offset.SLDPRT"
            path.write_bytes(b"isolated part")
            meta = path.with_suffix(".json")
            meta.write_text(json.dumps(dict(mode="offset", sha256=gate.sha(path), references=REFS,
                                            feature_name="移动面1", volume=14400.)), encoding="utf-8")
            part = dict(success(c.VERIFY)["document"], path=str(path), modified=False)
            actions = []
            def operation(name, result):
                def invoke(**kw):
                    actions.append((name, kw))
                    return SimpleNamespace(replayed=False, raw=dict(result=result), require_result=lambda: result)
                return invoke
            reader = SimpleNamespace(session_id="move-test", daemon=SimpleNamespace(
                runtime_status=operation("runtime", dict(daemon_sw_owned=True, other_sw_running=False))),
                document=SimpleNamespace(
                    list=operation("list", dict(count=0)),
                    open=operation("open",dict(document=part, api_errors=0, api_warnings=0, open_mode=dict(
                        actual="resolved", actual_read_only=True, view_only=False, matches_request=True))),
                    lease=SimpleNamespace(acquire=operation("lease",dict(lease=dict(
                        session_id="move-test", document_id=part["document_id"], lease_id=CTX["lease_id"])))),
                    close=operation("close",dict(closed=True))),
                feature=SimpleNamespace(verify_move_face=operation("verify", dict(success(c.VERIFY),
                    document=dict(part,update_stamp=15), volume_mm3=14400.))))
            with patch.object(gate,"Client",return_value=reader):
                gate.run("readoffset", "unused", base, lambda **r: json.dumps(r))
                self.assertEqual([k for k, _ in actions], ["runtime","list","open","lease","verify","close","list"])
                self.assertEqual(actions[-2][1]["expected_update_stamp"], 15)
                path.write_bytes(b"different")
                actions.clear()
                with self.assertRaisesRegex(RuntimeError, "unverified input"):
                    gate.run("readoffset", "unused", base, lambda **r: None)
                self.assertEqual([k for k, _ in actions], ["runtime","list"])

    def test_official_dispatch_reads_and_puts_r8_once(self):
        import sys
        pythoncom = SimpleNamespace(IID_IDispatch="IDispatch", DISPATCH_PROPERTYGET=2,
                                    DISPATCH_PROPERTYPUT=4, VT_R8=5, VT_VOID=24)
        with patch.dict(sys.modules, pythoncom=pythoncom), \
                patch("swcli.hosts.windows_assembly_target_observation.OfficialInterfaces") as official:
            for key in ("Distance", "Angle"):
                info = official.return_value.info.return_value
                info.GetTypeAttr.return_value.iid = "move-interface"
                info.GetDocumentation.return_value = (key,)
                app, data = object(), Mock()
                raw = data._oleobj_.QueryInterface.return_value
                raw.GetIDsOfNames.return_value = 79
                raw.InvokeTypes.side_effect = [.001, None]
                get, put = host._accessors(app, data, key)
                self.assertEqual(get(), .001)
                self.assertIsNone(put(.002))
                official.assert_called_with(app)
                official.return_value.info.assert_called_with("IMoveFaceFeatureData")
                data._oleobj_.QueryInterface.assert_called_once_with("move-interface", "IDispatch")
                raw.GetIDsOfNames.assert_called_once_with(key)
                self.assertEqual([c.args for c in raw.InvokeTypes.call_args_list],
                                 [(79, 0, 2, (5, 0), ()), (79, 0, 4, (24, 0), ((5, 1),), .002)])
                info.GetDocumentation.return_value = ("OffsetDistance",)
                with self.assertRaisesRegex(RuntimeError, "unexpected Move Face property"):
                    host._accessors(app, data, key)
                self.assertEqual(raw.InvokeTypes.call_count, 2)
