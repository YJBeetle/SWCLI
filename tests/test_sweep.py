"""Portable controls for the bounded sweep and its failure receipts."""

import math
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from swcli.cli import _typed_operation, build_parser
from swcli.hosts import windows_sweeps as native
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import validate_operation_result
from swcli.sweep_geometry import verify_sweep_metrics

PARAMETERS = {"sketch_id": "s-circle", "path_sketch_id": "s-linexx"}


def test_sweep_cli_catalog_and_cas():
    args = build_parser().parse_args([
        "feature", "sweep", "s-circle", "s-linexx", "--document", "d-target",
        "--if-update-stamp", "12", "--lease", "l-abcdefghjkmn", "--json",
    ])
    assert _typed_operation(args) == (
        "feature.sweep", PARAMETERS, True, "d-target", 12, "l-abcdefghjkmn",
    )
    assert OPERATION_CATALOG["feature.sweep"].lease_guarded
    with pytest.raises(ValueError, match="expected_update_stamp"):
        validate_operation_request("feature.sweep", PARAMETERS, document_id="d-target")


def test_cylinder_oracle():
    metrics = dict(solid_body_count=1, volume_mm3=750 * math.pi,
                   surface_area_mm2=350 * math.pi, centroid_mm=dict(x=0, y=15, z=0))
    verify_sweep_metrics(metrics)
    with pytest.raises(ValueError, match="centroid"):
        verify_sweep_metrics(dict(metrics, centroid_mm=dict(x=0, y=0, z=15)))


@pytest.fixture
def host(monkeypatch):
    profile = Mock()
    path = Mock()
    selected = {1: profile, 4: path}
    selected_count = iter((0, 2, 0))
    selection = SimpleNamespace(
        GetSelectedObjectCount2=lambda mark: next(selected_count) if mark == -1 else 1,
        GetSelectedObject6=lambda index, mark: selected[mark],
    )
    feature = SimpleNamespace(GetTypeName2=lambda: "Sweep", Name="Boss")
    manager = SimpleNamespace(CreateDefinition=Mock(return_value=SimpleNamespace()),
                              CreateFeature=Mock(return_value=feature))
    document = SimpleNamespace(
        GetType=lambda: 1, IsOpenedReadOnly=lambda: False, IsOpenedViewOnly=lambda: False,
        GetConfigurationCount=lambda: 1, SelectionManager=selection, GetBodies2=Mock(return_value=None),
        FeatureManager=manager, ClearSelection2=Mock(),
    )
    profile.Select2.return_value = path.Select2.return_value = True
    monkeypatch.setattr(native, "_native_sweep_id", lambda app: 77)
    monkeypatch.setattr(native, "_state", lambda app, doc: (
        dict(configuration="Default", editing=False, update_stamp=1), None, document))
    monkeypatch.setattr(native, "_same", lambda app, left, right: left is right)
    monkeypatch.setattr(native, "_is_source", lambda app, left, right: left is right)
    monkeypatch.setattr(native, "_running_command", lambda app: dict(ui_active=False))
    monkeypatch.setattr(native, "_unabsorbed_profile", lambda app, doc, feature: feature)
    monkeypatch.setattr(native, "verify_sweep_source_geometry", Mock())
    return SimpleNamespace(document=document, profile=profile, path=path, manager=manager, feature=feature)


def test_existing_body_rejects_before_selection_or_creation(host):
    host.document.GetBodies2.return_value = (object(),)
    result, feature = native.create_sweep_windows_with_handle(
        app=object(), document=host.document, profile=host.profile, path=host.path, expected_update_stamp=1)
    assert feature is None
    assert result["error"]["type"] == "SweepBodyConflict"
    assert not any(result["mutation"].values())
    host.profile.Select2.assert_not_called()
    host.manager.CreateDefinition.assert_not_called()
    validate_operation_result("feature.sweep", dict(result, **PARAMETERS))


def test_definition_first_failure_retains_created_feature_and_cleanup(host, monkeypatch):
    def fail(*args):
        raise RuntimeError("first native readback error")

    monkeypatch.setattr(native, "observe_sweep_definition", fail)
    host.document.ClearSelection2.side_effect = (None, RuntimeError("cleanup error"))
    result, feature = native.create_sweep_windows_with_handle(
        app=object(), document=host.document, profile=host.profile, path=host.path, expected_update_stamp=1)
    host.profile.Select2.assert_called_once_with(False, 1)
    host.path.Select2.assert_called_once_with(True, 4)
    host.manager.CreateDefinition.assert_called_once_with(77)
    assert feature is host.feature
    assert result["error"]["message"] == "first native readback error"
    assert result["error"]["stage"] == "read-definition"
    assert all(result["mutation"].values()) and len(result["cleanup_errors"]) == 1
    validate_operation_result("feature.sweep", dict(result, **PARAMETERS))


def test_stamp_is_rechecked_in_the_activated_part(host):
    result, feature = native.create_sweep_windows_with_handle(
        app=object(), document=host.document, profile=host.profile, path=host.path,
        expected_update_stamp=2)
    assert feature is None
    assert result["error"]["type"] == "DocumentUpdateConflict"
    assert not any(result["mutation"].values())
    host.profile.Select2.assert_not_called()
