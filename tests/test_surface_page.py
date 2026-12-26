"""Read-only, bounded traversal through the worker, including cross-page drift."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest import mock

from swcli import cli, mcp
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.surface_page import OP, TOTAL_LIMIT, validate_reply
from test_multibody_references import MultibodyFixture


class SurfacePageTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        from swcli.hosts import windows_surface_page as pages
        dispatch = mock.patch.object(pages, "_member", pages._com_value)
        dispatch.start()
        self.addCleanup(dispatch.stop)
        self.large(3, 2)

    def large(self, *lengths):
        self.read_count = self.classified = 0
        self.bodies = []
        for b, n in enumerate(lengths):
            body = self.body(str(b))
            self.bodies.append(body)
            body.GetFaces = body.GetEdges = mock.Mock(side_effect=AssertionError("fetched entire array"))
            body.faces[:] = [self.face(body, b, i) for i in range(n)]
            body.GetFirstFace = lambda body=body: body.faces[0]

    def face(self, body, b, i):
        cylinder = i % 3 == 2
        surface = SimpleNamespace(IsPlane=not cylinder, IsCylinder=cylinder,
                                  CylinderParams=(i / 1000, 0, 0, 0, 0, 1, 0.002),
                                  PlaneParams=(0, 0, 1, 0, 0, 0))
        def classify():
            self.classified += 1
            return surface
        def area():
            self.read_count += 1
            return (i + 1) * 1e-6
        return self.native_object(f"native-{b}-{i}", GetSurface=classify, GetArea=area,
                                  FaceInSurfaceSense=False, Normal=(0, 0, 1),
                                  GetBody=lambda: body, GetNextFace=lambda: (
                                      body.faces[i + 1] if i + 1 < len(body.faces) else None))

    def read(self, **kw):
        return self.call(OP, kw, expected_update_stamp=12)

    def reject(self, **kw):
        r = self.read(**kw)
        self.assertFalse(r["ok"], r)
        self.assertIn("error", r)
        self.assertTrue({"faces", "next_cursor", "offset", "visited_count"}.isdisjoint(r))

    def test_filtered_empty_page_then_change_in_solid_order(self):
        p = self.read(page_size=2, surface_kind="cylinder")
        self.assertTrue(p["ok"], p)
        self.assertEqual((p["faces"], p["visited_count"], p["total_face_count"]), ([], 2, 5))
        self.assertEqual((self.read_count, self.classified), (0, 2))
        self.bodies.reverse()
        q = self.read(cursor=p["next_cursor"])
        self.assertEqual((q["body_face_counts"], q["offset"], q["visited_count"]), ([3, 2], 2, 2))
        row, = q["faces"]
        self.assertEqual((row["body_index"], row["face_index"]), (0, 2))
        self.assertEqual(row["face"]["surface_geometry"]["cylinder"]["radius_mm"], 2)
        self.assertNotIn("entity_id", row["face"])
        r = self.read(cursor=q["next_cursor"])
        self.assertEqual((r["offset"], r["visited_count"], r["has_more"], r["faces"]), (4, 1, False, []))
        self.assertNotIn("next_cursor", r)
        self.assertEqual((self.read_count, self.classified), (1, 5))
        self.assertFalse(self.entry.surface_cursors)
        self.app.ActivateDoc3.assert_not_called()
        for body in self.bodies:
            body.GetFaces.assert_not_called()

    def test_large_parts_bounded_first_page_and_linear_walk(self):
        for n in (64, 65, 128, 129, 435, 463, 745, 762, 1001):
            with self.subTest(n=n):
                self.large(n)
                comparisons = 0
                def same(a, b):
                    nonlocal comparisons
                    comparisons += 1
                    return int(a is b)
                self.app.IsSame = same
                p = self.read(page_size=32)
                self.assertEqual(self.classified, 32)
                indices = []
                while True:
                    self.assertTrue(p["ok"], p.get("error"))
                    self.assertEqual((p["total_face_count"], p["offset"]), (n, len(indices)))
                    indices.extend(f["face_index"] for f in p["faces"])
                    if not p["has_more"]:
                        break
                    p = self.read(cursor=p["next_cursor"])
                self.assertEqual(indices, list(range(n)))
                self.assertEqual(self.classified, n)
                self.assertLess(comparisons, 5 * n)
                self.bodies[0].GetFaces.assert_not_called()

    def test_exact_body_boundary_and_final_page(self):
        first = self.read(page_size=3)
        self.assertEqual([r["body_index"] for r in first["faces"]], [0] * 3)
        last = self.read(cursor=first["next_cursor"])
        self.assertEqual([r["body_index"] for r in last["faces"]], [1, 1])
        self.assertFalse(last["has_more"])

    def test_bound_oversized_census_before_first_face(self):
        self.bodies[0].GetFaceCount = TOTAL_LIMIT
        self.bodies[0].GetFirstFace = mock.Mock()
        self.reject()
        self.bodies[0].GetFirstFace.assert_not_called()

    def test_session_document_and_one_use_binding(self):
        token = self.read(page_size=2)["next_cursor"]
        for session, document in (("other", self.entry), ("reader", self.registry.register(self.foreground))):
            with self.assertRaisesRegex(ValueError, "foreign"):
                execute_operation(self.app, OP, {"cursor": token}, documents=self.registry,
                                  session_id=session, document_id=document.document_id, expected_update_stamp=12)
        self.assertTrue(self.read(cursor=token)["ok"])
        with self.assertRaisesRegex(ValueError, "expired"):
            self.read(cursor=token)
        first = self.read(page_size=1)["next_cursor"]
        for _ in range(4):
            self.read(page_size=1)
        self.assertEqual(len(self.entry.surface_cursors), 4)
        with self.assertRaisesRegex(ValueError, "expired"):
            self.read(cursor=first)

    def test_cursor_filter_size_and_state_are_frozen(self):
        self.reject(cursor=self.read(page_size=1)["next_cursor"], surface_kind="cylinder")
        self.reject(cursor=self.read(page_size=1)["next_cursor"], page_size=2)
        token = self.read(page_size=1)["next_cursor"]
        self.doc.ConfigurationManager.ActiveConfiguration.Name = "Alternate"
        self.reject(cursor=token)
        token = self.read(page_size=1)["next_cursor"]
        self.doc.GetSaveFlag = True
        self.reject(cursor=token)
        token = self.read(page_size=1)["next_cursor"]
        self.doc.GetUpdateStamp = lambda: 13
        with self.assertRaises(DocumentUpdateConflict):
            self.read(cursor=token)
        r = self.call(OP, {"cursor": token}, expected_update_stamp=13)
        self.assertFalse(r["ok"])
        self.assertNotIn("faces", r)

    def test_cross_page_repetition_owner_and_boundary(self):
        b = self.bodies[0]
        a, second, third = b.faces
        token = self.read(page_size=1)["next_cursor"]
        a.GetNextFace = lambda: third
        self.reject(cursor=token)
        a.GetNextFace = lambda: second
        token = self.read(page_size=2)["next_cursor"]
        third.GetBody = lambda: self.bodies[1]
        self.reject(cursor=token)
        third.GetBody = lambda: b
        second.GetNextFace = lambda: a
        token = self.read(page_size=2)["next_cursor"]
        self.reject(cursor=token)

    def test_missing_extra_and_changed_bodies(self):
        b = self.bodies[0]
        b.faces[2].GetNextFace = lambda: b.faces[0]
        self.reject()
        b.faces[0].GetNextFace = lambda: None
        self.reject()
        self.large(2, 2)
        token = self.read(page_size=1)["next_cursor"]
        self.bodies[1] = self.body("replacement")
        self.reject(cursor=token)
        self.large(3)
        self.bodies[0].GetFaceCount = mock.Mock(side_effect=[3, 4])
        self.reject(page_size=2)

    def test_reject_native_identity_failure_and_document_drift(self):
        self.resolution.side_effect = lambda *_: (None, 1)
        self.reject()
        self.resolution.side_effect = self.resolve_native
        self.bodies[0].faces[0].GetArea = lambda: setattr(self.doc, "GetSaveFlag", True) or 1.0
        self.reject()
        self.assertFalse(self.entry.surface_cursors)

    def test_refuse_forged_results(self):
        result = self.read(page_size=2)
        for update in (dict(total_face_count=999), dict(visited_count=1), dict(offset=1),
                       dict(has_more=False), dict(surface_kind="cylinder"), dict(faces=[]),
                       dict(faces=result["faces"][::-1])):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **update))
        for key in ("next_cursor", "observation"):
            invalid = deepcopy(result)
            del invalid[key]
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, invalid)
        result["faces"][0]["face"]["entity_id"] = "e-123456"
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, result)

    def test_request_and_transport(self):
        ctx = dict(document_id=self.entry.document_id, expected_update_stamp=12)
        for bad in (dict(document_id="active"), dict(expected_update_stamp=None), dict(lease_id="lease")):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, {}, **dict(ctx, **bad))
        for bad in (dict(page_size=0), dict(page_size=65), dict(page_size=True), dict(surface_kind="all "),
                    dict(cursor="sfpg-"+"a"*32+"\n"), dict(cursor="invalid"), dict(offset=1)):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, bad, **ctx)
        params = dict(page_size=2, surface_kind="plane")
        args = cli.build_parser().parse_args(["entity", "surface-page", "--document", self.entry.document_id,
                                              "--if-update-stamp", "12", "--page-size", "2",
                                              "--surface-kind", "plane", "--json"])
        self.assertEqual(cli._typed_operation(args), (OP, params, True, self.entry.document_id, 12, None))
        response = dict(api_version="swcli/v1", request_id="page", duration_ms=1,
                        success=True, result=self.read(**params))
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as bridge:
            Client(session_id="reader").entity.surface_page(request_id="page", **ctx, **params).require_result()
            mcp.DaemonBridge(session_id="reader").call("execute", dict(operation=OP, parameters=params,
                                                                     request_id="page", **ctx))
        for wire in (sdk, bridge):
            self.assertEqual(wire.call_args.args, (OP, params))
            self.assertEqual(wire.call_args.kwargs["expected_update_stamp"], 12)

    def test_bind_page_to_submitted_context_and_mode(self):
        request = dict(request_id="page", session_id="reader", document_id=self.entry.document_id,
                       expected_update_stamp=12, parameters=dict(page_size=2, surface_kind="plane"))
        first = self.read(**request["parameters"])
        response = dict(api_version="swcli/v1", request_id="page", duration_ms=1, success=True, result=first)
        validate_reply(OP, response, request)
        for wrong in (dict(session_id="other"), dict(document_id="d-123456"), dict(expected_update_stamp=10),
                      dict(parameters={}), dict(parameters={"page_size": 2, "surface_kind": "cylinder"}),
                      dict(parameters={"cursor": first["next_cursor"]})):
            with self.assertRaises(ValueError):
                validate_reply(OP, response, dict(request, **wrong))
        continuation = dict(request, parameters={"cursor": first["next_cursor"]})
        response["result"] = self.read(**continuation["parameters"])
        validate_reply(OP, response, continuation)
        with self.assertRaises(ValueError):
            validate_reply(OP, response, request)
        response["result"]["next_cursor"] = first["next_cursor"]
        with self.assertRaises(ValueError):
            validate_reply(OP, response, continuation)

    def test_forget_or_path_change_releases_continuations(self):
        token = self.read(page_size=1)["next_cursor"]
        self.doc.GetPathName = lambda: r"C:\models\renamed.SLDPRT"
        self.registry.refresh_key(self.entry)
        with self.assertRaisesRegex(ValueError, "expired"):
            self.read(cursor=token)
        self.read(page_size=1)
        self.registry.forget(self.entry.document_id)
        self.assertFalse(self.entry.surface_cursors)

    def test_duplicate_different_wrapper_resolving_to_earlier_face(self):
        first, _, alias = self.bodies[0].faces
        self.objects[alias.reference] = first
        self.app.IsSame = lambda a, b: int(a is b or (a is first and b is alias) or (a is alias and b is first))
        self.reject(cursor=self.read(page_size=2)["next_cursor"])

    def test_no_float_array_positions(self):
        result = self.read(page_size=1)
        result["faces"][0]["body_index"] = 0.0
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, result)


class PageDispatchTests(unittest.TestCase):
    def test_page_surface_resolves_names_and_rejects_wrong_dispatch_ids(self):
        from swcli.hosts import windows_surface_page as pages
        raw = mock.Mock(spec=["GetIDsOfNames", "Invoke"])
        surface = pages._Surface(raw)
        for name, member, kind in (
                ("IsPlane", 6, 1), ("IsCylinder", 7, 1), ("IsCone", 8, 1),
                ("PlaneParams", 1, 2), ("CylinderParams", 2, 2), ("ConeParams2", 82, 2)):
            raw.reset_mock()
            raw.GetIDsOfNames.side_effect = [member, float(member), -1]
            raw.Invoke.return_value = 1
            self.assertIs(type(pages._com_value(surface, name)), int)
            raw.GetIDsOfNames.assert_called_once_with(name)
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, "unexpected surface member"):
                    pages._com_value(surface, name)
            raw.Invoke.assert_called_once_with(member, 0, kind, True)

    def test_cone_classification_feeds_geometry_with_all_eleven_parameters(self):
        from swcli.hosts import windows_surface_page as pages
        raw = mock.Mock(spec=["GetIDsOfNames", "Invoke"])
        raw.GetIDsOfNames.side_effect = {"IsPlane": 6, "IsCylinder": 7, "IsCone": 8,
                                         "ConeParams2": 82}.__getitem__
        raw.Invoke.side_effect = [False, False, True, (0, 0, .01, 0, 0, 1, .006, .75, 0, 0, 0)]
        face = SimpleNamespace(GetArea=.001, FaceInSurfaceSense=False)
        surface, kind = pages.classify_surface(pages._Surface(raw))
        row = pages._surface_record(face, surface, kind)
        self.assertEqual(row["surface_kind"], "cone")
        self.assertEqual(row["surface_geometry"]["cone"]["radius_mm"], 6.)
        raw.Invoke.assert_called_with(82, 0, 2, True)

    def test_page_uses_raw_owner_and_lazy_surface_and_successor(self):
        from swcli.hosts.windows_surface_page import _member, _Surface
        wrap = mock.Mock(spec=[])
        with mock.patch.dict("sys.modules", {"win32com.client.dynamic": SimpleNamespace(DumbDispatch=wrap)}):
            for name, member in (("GetBody", 32), ("GetNextFace", 2), ("GetSurface", 3)):
                with self.subTest(method=name):
                    raw = mock.Mock(spec=["GetIDsOfNames", "InvokeTypes"])
                    raw.GetIDsOfNames.return_value = member
                    wrap.reset_mock()
                    result = _member(SimpleNamespace(_oleobj_=raw), name)
                    raw.GetIDsOfNames.assert_called_once_with(name)
                    raw.InvokeTypes.assert_called_once_with(member, 0, 1, (9, 0), ())
                    if name == "GetBody":
                        self.assertIs(result, raw.InvokeTypes.return_value)
                        wrap.assert_not_called()
                    elif name == "GetSurface":
                        self.assertIsInstance(result, _Surface)
                        self.assertIs(result._raw, raw.InvokeTypes.return_value)
                        wrap.assert_not_called()
                    else:
                        wrap.assert_called_once_with(raw.InvokeTypes.return_value)
                        self.assertIs(result, wrap.return_value)
                    raw.InvokeTypes.return_value = None
                    self.assertIsNone(_member(raw, name))
                    raw.GetIDsOfNames.return_value = -1
                    with self.assertRaisesRegex(RuntimeError, "unexpected face method"):
                        _member(raw, name)
                    self.assertEqual(raw.InvokeTypes.call_count, 2)
