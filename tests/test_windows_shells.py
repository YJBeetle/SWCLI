from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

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


def test_open_shell_rejects_closed_top_and_duplicate_planes():
    rows = [plane(spec) for spec in shell.SHELL_FACES]
    assert shell.matches_faces(rows, shell.SHELL_FACES)
    assert not shell.matches_faces(rows[:-1] + [plane(shell.OPENING_FACE)], shell.SHELL_FACES)
    assert not shell.matches_faces(rows[:-1] + rows[:1], shell.SHELL_FACES)


def test_wrong_face_never_selects_or_inserts():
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
    with (
        patch.object(shell, "_state", return_value=(state, None, document)),
        patch.object(shell, "_same", side_effect=lambda _, a, b: a is b),
        patch.object(shell, "_running_command", return_value={"ui_active": False}),
        patch.object(shell, "_identical", side_effect=lambda _, a, b: a is b),
        patch.object(shell, "observe_part_faces_with_handles", return_value=(observation, bindings)),
    ):
        result, feature = shell.create_box_shell_windows_with_handle(
            app=object(), document=document, binding=bindings[0], thickness_mm=2,
        )
    assert feature is None and not result["ok"]
    assert "sole allowed opening" in result["error"]["message"]
    assert not any(result["mutation"].values())
    selection.CreateSelectData.assert_not_called()
    document.InsertFeatureShell.assert_not_called()
    document.ClearSelection2.assert_not_called()



def test_native_direction_accepts_documented_int_and_observed_com_bool():
    assert shell.normalize_shell_direction(False) == shell.normalize_shell_direction(0) == 0
    assert shell.normalize_shell_direction(True) == shell.normalize_shell_direction(1) == 1
    for value in (None, "0", 0.0, -1, 2):
        with pytest.raises(RuntimeError, match="direction is unreadable"):
            shell.normalize_shell_direction(value)
