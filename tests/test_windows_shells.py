from contextlib import ExitStack
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_shells as shell
from swcli.hosts.windows_entity_observation import FaceBinding


def plane(spec):
    axis, sign, position, area = spec
    normal = [0, 0, 0]
    normal[axis] = sign
    point = [0, 0, 0]
    point[axis] = position
    return dict(surface_kind="plane", area_mm2=area, surface_geometry={
        "plane": {"outward_normal": normal, "point_mm": point},
    })


class WindowsShellTests(unittest.TestCase):
    def test_open_shell_rejects_closed_top_and_duplicate_planes(self):
        rows = [plane(spec) for spec in shell.SHELL_FACES]
        self.assertTrue(shell.matches_faces(rows, shell.SHELL_FACES))
        self.assertFalse(shell.matches_faces(rows[:-1] + [plane(shell.OPENING_FACE)], shell.SHELL_FACES))
        self.assertFalse(shell.matches_faces(rows[:-1] + rows[:1], shell.SHELL_FACES))

    def test_wrong_face_never_selects_or_inserts(self):
        selection = Mock()
        selection.GetSelectedObjectCount2.return_value = 0
        document = SimpleNamespace(
            GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
            GetConfigurationNames=["Default"], SelectionManager=selection,
            InsertFeatureShell=Mock(), ClearSelection2=Mock(),
        )
        state = {"editing": False, "configuration": "Default"}
        body = object()
        bindings = [FaceBinding(object(), body, bytes([i])) for i, _ in enumerate(shell.BOX_FACES)]
        observation = {"ok": True, "faces": [plane(spec) for spec in shell.BOX_FACES]}
        with ExitStack() as stack:
            stack.enter_context(patch.object(shell, "_state", return_value=(state, None, document)))
            stack.enter_context(patch.object(shell, "_same", side_effect=lambda _, a, b: a is b))
            stack.enter_context(patch.object(shell, "_running_command", return_value={"ui_active": False}))
            stack.enter_context(patch.object(shell, "_identical", side_effect=lambda _, a, b: a is b))
            stack.enter_context(patch.object(
                shell, "observe_part_faces_with_handles", return_value=(observation, bindings)
            ))
            result, feature = shell.create_box_shell_windows_with_handle(
                app=object(), document=document, binding=bindings[0], thickness_mm=2,
            )
        self.assertIsNone(feature)
        self.assertFalse(result["ok"])
        self.assertIn("sole allowed opening", result["error"]["message"])
        self.assertFalse(any(result["mutation"].values()))
        selection.CreateSelectData.assert_not_called()
        document.InsertFeatureShell.assert_not_called()
        document.ClearSelection2.assert_not_called()

    def test_native_direction_accepts_documented_int_and_observed_com_bool(self):
        for raw, expected in ((False, 0), (0, 0), (True, 1), (1, 1)):
            with self.subTest(raw=raw, expected=expected):
                self.assertEqual(shell.normalize_shell_direction(raw), expected)
        for raw in (None, "0", 0.0, -1, 2):
            with self.subTest(raw=raw), self.assertRaisesRegex(RuntimeError, "direction is unreadable"):
                shell.normalize_shell_direction(raw)

    def test_replaced_opening_is_not_cleared_or_used(self):
        selected = []
        selection = SimpleNamespace(CreateSelectData=SimpleNamespace(),
                                    GetSelectedObjectCount2=lambda _: len(selected),
                                    GetSelectedObjectMark=lambda _: 1,
                                    GetSelectedObject6=lambda *_: selected[0])
        doc = SimpleNamespace(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
                              GetConfigurationNames=["Default"], SelectionManager=selection,
                              InsertFeatureShell=Mock(), ClearSelection2=Mock())
        app = SimpleNamespace(ActiveDoc=doc, IsSame=lambda a, b: int(a is b))
        foreign = object()
        face = SimpleNamespace(Select4=lambda *_: selected.append(foreign) is None)
        body = object()
        bindings = [FaceBinding(face if spec == shell.OPENING_FACE else object(), body, bytes([i]))
                    for i, spec in enumerate(shell.BOX_FACES)]
        observation = dict(ok=True, faces=[plane(spec) for spec in shell.BOX_FACES])
        state = dict(editing=False, configuration="Default")
        with patch.multiple(shell, _state=lambda *_: (state, None, doc),
                            _running_command=lambda *_: dict(ui_active=False),
                            observe_part_faces_with_handles=lambda *_: (observation, bindings),
                            _volume=lambda *_: shell.INPUT_VOLUME_MM3, shell_features=lambda _: []):
            result, _ = shell.create_box_shell_windows_with_handle(
                app=app, document=doc, binding=bindings[shell.BOX_FACES.index(shell.OPENING_FACE)], thickness_mm=2)
        self.assertIn("selected face", result["error"]["message"])
        self.assertEqual(result["cleanup_errors"][0]["stage"], "clear-selection")
        self.assertEqual(selected, [foreign])
        doc.InsertFeatureShell.assert_not_called()
        doc.ClearSelection2.assert_not_called()
