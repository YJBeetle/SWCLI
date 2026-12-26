"""Portable dispatch probes for the SOLIDWORKS 2025 SP5 face traversal methods."""
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.hosts import windows_assembly_target_observation as targets


# Independent expectations from the 33.0 type library. GetFaces returns a
# VARIANT, whereas the three single-object methods return IDispatch.
BODY = "{3A075BFD-9962-4431-8321-7AF4903C55AD}"
FACE = "{4A8BA4D8-DA25-4B75-8E2D-4922B74D81ED}"
METHODS = {
    "GetFaces": (BODY, 185, 12),
    "GetFirstFace": (BODY, 1, 9),
    "GetBody": (FACE, 32, 9),
    "GetNextFace": (FACE, 2, 9),
}


class ScanFaceDispatchTests(TestCase):
    def setUp(self):
        self.iid = mock.Mock(spec=[], side_effect=lambda name: ("IID", name))
        self.dispatch = object()
        modules = {
            "pythoncom": SimpleNamespace(IID_IDispatch=self.dispatch, DISPATCH_METHOD=1,
                                         VT_DISPATCH=9, VT_VARIANT=12),
            "pywintypes": SimpleNamespace(IID=self.iid),
        }
        patcher = mock.patch.dict("sys.modules", modules)
        patcher.start()
        self.addCleanup(patcher.stop)

    def receiver(self, wrapped):
        queried = SimpleNamespace(InvokeTypes=mock.Mock(spec=[]))
        raw = SimpleNamespace(QueryInterface=mock.Mock(spec=[], return_value=queried),
                              GetIDsOfNames=mock.Mock(spec=[], side_effect=lambda name: METHODS[name][1]),
                              InvokeTypes=mock.Mock(spec=[]))
        native = SimpleNamespace(_oleobj_=raw) if wrapped else raw
        # A retry through dynamic dispatch could hide the first COM failure.
        for obj in ((native, raw, queried) if wrapped else (raw, queried)):
            for name in METHODS:
                method = mock.Mock(spec=[], side_effect=AssertionError("dynamic face call"))
                setattr(obj, name, method)
                self.addCleanup(method.assert_not_called)
        return native, raw, queried

    def test_exact_query_and_invoke_preserve_raw_results(self):
        for wrapped in (False, True):
            for name, (iid, dispid, vt) in METHODS.items():
                with self.subTest(wrapped=wrapped, method=name):
                    native, raw, queried = self.receiver(wrapped)
                    result = (object(), object()) if name == "GetFaces" else object()
                    receiver = raw if iid == FACE else queried
                    receiver.InvokeTypes.return_value = result
                    self.iid.reset_mock()
                    self.assertIs(targets._scan_member(native, name), result)
                    if iid == FACE:
                        raw.GetIDsOfNames.assert_called_once_with(name)
                        raw.QueryInterface.assert_not_called()
                        queried.InvokeTypes.assert_not_called()
                    else:
                        raw.GetIDsOfNames.assert_not_called()
                        self.iid.assert_called_once_with(iid)
                        raw.QueryInterface.assert_called_once_with(("IID", iid), self.dispatch)
                    receiver.InvokeTypes.assert_called_once_with(dispid, 0, 1, (vt, 0), ())

    def test_null_chain_end_is_returned_unchanged(self):
        native, queried, _ = self.receiver(False)
        queried.InvokeTypes.return_value = None
        self.assertIsNone(targets._scan_member(native, "GetNextFace"))
        queried.InvokeTypes.assert_called_once_with(2, 0, 1, (9, 0), ())

    def test_reject_wrong_face_member_before_invoking(self):
        for value in (True, 32., 2, None):
            native, raw, _ = self.receiver(False)
            raw.GetIDsOfNames.side_effect = None
            raw.GetIDsOfNames.return_value = value
            with self.assertRaises(targets.AssemblyTargetObservationError):
                targets._scan_member(native, "GetBody")
            raw.InvokeTypes.assert_not_called()
            raw.QueryInterface.assert_not_called()

    def test_first_dispatch_failure_propagates_without_retry(self):
        for wrapped in (False, True):
            for stage in ("QueryInterface", "GetIDsOfNames", "InvokeTypes"):
                with self.subTest(wrapped=wrapped, stage=stage):
                    native, raw, queried = self.receiver(wrapped)
                    failure = RuntimeError(stage)
                    method = "GetFaces" if stage == "QueryInterface" else "GetBody"
                    getattr(raw, stage).side_effect = failure
                    with self.assertRaises(RuntimeError) as caught:
                        targets._scan_member(native, method)
                    self.assertIs(caught.exception, failure)
                    self.assertEqual(raw.QueryInterface.call_count, int(method == "GetFaces"))
                    self.assertEqual(raw.GetIDsOfNames.call_count, int(method == "GetBody"))
                    self.assertEqual(raw.InvokeTypes.call_count, int(stage == "InvokeTypes"))
                    queried.InvokeTypes.assert_not_called()

    def test_unknown_member_rejected_before_query_or_dynamic_lookup(self):
        native, raw, queried = self.receiver(True)
        native.GetFaceCount = mock.Mock(spec=[])
        with self.assertRaises(KeyError):
            targets._scan_member(native, "GetFaceCount")
        native.GetFaceCount.assert_not_called()
        raw.QueryInterface.assert_not_called()
        queried.InvokeTypes.assert_not_called()

    def test_only_large_scan_bodies_use_typed_array_before_chain(self):
        for count, limit, typed in ((16, 16, False), (17, 16, True), (42, None, False)):
            with self.subTest(count=count, limit=limit):
                faces = tuple(object() for _ in range(count))
                body = SimpleNamespace(GetFaceCount=count, GetFaces=mock.Mock(spec=[], return_value=faces))
                with mock.patch.object(targets, "_scan_member", return_value=faces) as direct:
                    rows, read = targets._bounded_faces(body, "source", 2048, scan_limit=limit)
                    self.assertEqual(rows, faces)
                    self.assertIs(read, direct if typed else targets.value)
                    if typed:
                        direct.assert_called_once_with(body, "GetFaces")
                        body.GetFaces.assert_not_called()
                    else:
                        direct.assert_not_called()
                        body.GetFaces.assert_called_once_with()
