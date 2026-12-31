"""Typed operations executed by the resident COM worker."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .. import drawing_table_instances as instance
from ..weldment_contract import WELDMENT_OPERATION
from ..revolve_geometry import (STANDARD_PLANE_REVOLVE_ANGLE, offset_revolve_intent,
                               public_revolve_intent_supported)
from .. import assembly_pose
from ..assembly_mate_contracts import OPERATIONS as ASSEMBLY_MATE_OPERATIONS
from ..operation_schemas import (
    OPERATIONS,
    OPERATION_SCHEMAS,
    OPERATION_CATALOG,
    validate_operation_request,
)
from ..document_open_modes import ASSEMBLY_OPEN_OPTIONS
from ..hosts.windows_documents import (
    open_windows_document_with_handle,
    close_active_windows_document,
    diagnose_active_windows_document,
    export_active_windows_document,
    inspect_active_windows_document,
    rebuild_active_windows_document,
    render_active_windows_document,
    save_active_windows_document,
)
from ..hosts.windows_custom_properties import (
    read_document_properties_windows, read_property_summary_windows, edit_document_property_windows,
)
from ..hosts.windows_document_tables import (
    read_document_hole_table_options_windows, read_document_table_options_windows,
    set_document_hole_table_option_windows, set_document_table_option_windows,
)
from ..hosts.windows_document_summary import read_document_summary_windows, set_document_summary_windows
from ..hosts.windows_document_detailing import (
    read_document_detailing_options_windows, set_document_detailing_option_windows,
)
from ..hosts.windows_document_detailing_lines import (
    read_document_detailing_line_options_windows, set_document_detailing_line_option_windows,
)
from ..hosts.windows_document_detailing_part_slot import (
    read_part_slot_options_windows, set_assembly_option_windows, set_part_slot_option_windows,
)
from ..hosts.windows_document_line_font import read_document_line_font_windows, set_document_line_font_windows
from ..hosts.windows_diameter_precision import (
    read_diameter_precision_windows, read_diameter_precision_profile_windows, set_diameter_precision_windows,
)
from ..hosts.windows_dimension_format import read_dimension_format_windows, set_dimension_format_windows
from ..hosts.windows_document_image_quality import read_document_image_quality_windows, set_document_image_quality_windows
from ..hosts.windows_document_units import read_document_units_windows, set_document_units_windows
from ..hosts.windows_document_tolerances import read_document_tolerances_windows, set_document_tolerance_windows
from ..document_font_scopes import DRAWING_FONT_CAS
from ..hosts.windows_document_font_scopes import (
    read_document_font_scopes_windows, set_document_font_scope_windows,
)
from ..hosts.windows_document_unit_profile import read_document_unit_profile_windows, set_document_unit_profile_windows
from ..hosts.windows_document_annotations import (
    read_document_annotation_options_windows, set_document_annotation_option_windows,
)
from ..hosts.windows_document_annotation_fonts import (
    read_document_annotation_font_windows, set_document_annotation_font_windows,
)
from ..hosts.windows_document_display_options import (
    read_document_display_options_windows, set_document_display_option_windows,
)
from ..hosts.windows_document_drafting_standard import (
    read_document_drafting_standard_windows, set_document_drafting_standard_windows,
    read_document_drafting_standard_identity_windows,
)
from ..hosts.windows_parts import (
    create_box_part_windows_with_handle,
    create_part_windows_with_handle,
)
from ..hosts.windows_assemblies import (
    create_assembly_windows_with_handle,
    add_part_component_windows,
)
from ..hosts.windows_sketches import (
    create_rectangle_sketch_windows_with_handle,
    create_circle_sketch_windows_with_handle,
)
from ..hosts.windows_rectangle_constraints import (
    fix_rectangle_center_windows_with_handle,
)
from ..hosts.windows_rectangle_dimensions import (
    create_rectangle_dimensions_windows_with_handles,
)
from ..hosts.windows_linear_dimensions import (
    inspect_rectangle_dimension_windows,
    set_rectangle_dimension_windows,
)
from ..hosts.windows_polygons import create_polygon_sketch_windows_with_handle
from ..hosts.windows_features import extrude_sketch_windows_with_handle
from ..hosts.windows_native_files import save_as_native_windows
from ..hosts.windows_dimxpert_flatness import read_dimxpert_flatness_windows
from ..hosts.windows_dimxpert import read_dimxpert_features_windows
from ..hosts.windows_measurements import measure_part_windows
from ..hosts.windows_cuts import cut_extrude_sketch_windows_with_handle
from ..hosts.windows_sketch_inspection import inspect_sketch_windows
from ..hosts.windows_dimensions import (
    create_circle_diameter_windows_with_handle,
    inspect_dimension_windows,
    set_dimension_windows,
)
from ..hosts.windows_dimension_discovery import (
    discover_circle_diameter_windows_with_handle,
)
from ..hosts.windows_rectangle_dimension_discovery import (
    discover_rectangle_dimensions_windows_with_handles,
)
from ..result_schemas import (
    validate_operation_result,
    OperationResultInvalid,
    validate_dimension_discovery_observation,
    validate_rectangle_creation_observation,
    validate_rectangle_discovery_observation,
    validate_feature_observation,
    validate_entity_observation,
)
from .documents import (
    DEFAULT_SESSION_ID,
    DocumentEntry,
    DocumentRegistry,
    LineLengthBinding,
    PlateDepthBinding,
)

LEASE_GUARDED_OPERATIONS = frozenset(
    name for name, spec in OPERATION_CATALOG.items() if spec.lease_guarded
)
LEASE_TOKEN_OPERATIONS = frozenset(
    name
    for name, schema in OPERATION_SCHEMAS.items()
    if schema["x-swcli-context"]["lease_id"] != "forbidden"
)
UPDATE_STAMP_OPERATIONS = frozenset(
    name
    for name, schema in OPERATION_SCHEMAS.items()
    if schema["x-swcli-context"]["expected_update_stamp"] != "forbidden"
)


class DocumentUpdateConflict(RuntimeError):
    """The selected document changed after the caller last observed it."""


class DocumentUpdateStampUnavailable(RuntimeError):
    """The selected host cannot provide a native document update stamp."""


class UnsupportedDimensionKind(RuntimeError):
    """The registered native dimension/profile pair has no public adapter."""


def _lease_ttl(parameters: Dict[str, Any]) -> float:
    value = parameters.get("ttl_seconds", 60)
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not 1 <= value <= 3600
    ):
        raise ValueError("ttl_seconds must be between 1 and 3600")
    return float(value)


def _with_document(
    result: Dict[str, Any],
    documents: DocumentRegistry,
    entry: DocumentEntry,
    *,
    session_id: str,
    descriptor: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if descriptor is None:
        descriptor = documents.describe(entry, session_id=session_id)
    if isinstance(result.get("document"), dict):
        result["document"].update(
            {
                "document_id": descriptor["document_id"],
                "current": descriptor["current"],
                "active": descriptor["active"],
            }
        )
    else:
        result["document"] = descriptor
    result["session_id"] = session_id
    return result


@dataclass
class OperationContext:
    app: Any
    operation: str
    documents: Optional[DocumentRegistry]
    session_id: str
    document_id: Optional[str]
    lease_id: Optional[str]
    entry: Optional[DocumentEntry] = None
    expected_update_stamp: Optional[int] = None
    revolve_preflight_plane: Optional[str] = None
    revolve_preflight_axis: Any = None
    component_preflight: Optional[Callable[[Any], None]] = None


_HANDLERS = {}


def _register_handler(handler):
    if handler.__name__ in _HANDLERS:
        raise RuntimeError(f"duplicate operation handler: {handler.__name__}")
    _HANDLERS[handler.__name__] = handler
    return handler


@_register_handler
def document_create(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    from ..hosts.windows_drawings import create_drawing_windows_with_handle
    from ..hosts.windows_sheet_metal import calibrated_part_template

    kind = values.get("type", "part")
    template = values.get("template")
    template_checks = []

    def observe_template(path):
        template_checks.append(calibrated_part_template(path))

    create = (
        create_drawing_windows_with_handle if kind == "drawing"
        else create_assembly_windows_with_handle
        if kind == "assembly"
        else create_part_windows_with_handle
    )
    options = {}
    if kind == "drawing":
        options["projection"] = values["projection"]
    if (kind == "part" and context.documents is not None and template
            and Path(template).name.casefold() == "gb_part.prtdot"):
        options["observe_template"] = observe_template
    result, created_document = create(app=context.app, template=template, **options)
    if context.documents is not None and created_document is not None:
        context.entry = context.documents.register(created_document)
        context.entry.calibrated_sheet_metal_template = result["ok"] and template_checks == [True, True]
        context.documents.set_current(context.entry, session_id=context.session_id)
        return _with_document(
            result, context.documents, context.entry, session_id=context.session_id
        )
    return result


@_register_handler
def drawing_dimension_preflight(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .drawing_dimension_operations import run
    return run(context, values)


@_register_handler
def drawing_projected_view_inspect(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .projected_view_operations import run
    return run(context, values)


@_register_handler
def drawing_dimension_create(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_dimension_preflight(context, values)


@_register_handler
def drawing_projected_view_create(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_projected_view_inspect(context, values)


@_register_handler
def drawing_view_insert(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .drawing_view_operations import run
    return run(context, values)


@_register_handler
def drawing_view_position(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_view_insert(context, values)


@_register_handler
def drawing_view_move(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_view_insert(context, values)


@_register_handler
def drawing_view_scale(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_view_insert(context, values)


@_register_handler
def drawing_sheet_edit_inspect(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .drawing_sheet_edit_operations import run
    return run(context, values)


@_register_handler
def drawing_sheet_rename(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_sheet_edit_inspect(context, values)


@_register_handler
def drawing_sheet_reorder(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_sheet_edit_inspect(context, values)


@_register_handler
def drawing_sheet_list(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_drawing_sheets import drawing_sheet

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")

    def check_lease():
        if context.documents.require_lease(
                context.entry, session_id=context.session_id, lease_id=context.lease_id) is None:
            raise DocumentUpdateConflict("Drawing sheet writer lease changed")

    before = context.documents.describe(context.entry, session_id=context.session_id)
    result = drawing_sheet(context.app, context.entry.document, context.operation,
                           path=before["path"], stamp=context.expected_update_stamp,
                           check_lease=check_lease, **values)
    result = _with_document_or_observation_error(result, context)
    if result["ok"]:
        doc = result["document"]
        if (doc["path"] != before["path"] or doc["type"] != 3 or not doc["active"]
                or doc["modified"] or doc["update_stamp"] != context.expected_update_stamp):
            result.update(ok=False, error={"type": "DocumentUpdateConflict",
                                           "message": "drawing changed during sheet observation"})
    return result


@_register_handler
def drawing_sheet_current(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_sheet_list(context, values)


@_register_handler
def drawing_sheet_activate(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_sheet_list(context, values)


@_register_handler
def drawing_detail(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_drawing_details import drawing_detail_windows

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = drawing_detail_windows(app=context.app, document=context.entry.document,
                                    section=context.operation.startswith("drawing.section"), **values)
    if context.operation in ("drawing.detail", "drawing.section"):
        return _with_document(result, context.documents, context.entry, session_id=context.session_id)
    return result


@_register_handler
def drawing_detail_label_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_drawing_details import drawing_detail_label_set_windows

    if context.entry is None:
        raise RuntimeError("document registry is unavailable")
    return drawing_detail_label_set_windows(app=context.app, document=context.entry.document, **values)


@_register_handler
def drawing_detail_create(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_detail(context, values)


@_register_handler
def drawing_section(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_detail(context, values)


@_register_handler
def drawing_section_create(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return drawing_detail(context, values)


@_register_handler
def drawing_standard_views(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_drawings import insert_standard_views_windows

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    source = context.documents.resolve(values["source_document_id"], session_id=context.session_id)
    result = insert_standard_views_windows(
        app=context.app, document=context.entry.document,
        source_document=source.document, configuration=values["configuration"],
    )
    # SOLIDWORKS can rename an unsaved drawing after assigning model views.
    # Preserve its exact live handle and lease rather than letting the next
    # registry sync mistake the changed title for a closed/reopened document.
    try:
        context.documents.refresh_key(context.entry)
    except Exception as exc:
        result["ok"] = False
        result.setdefault("cleanup_errors", []).append(
            {"stage": "refresh-drawing-key", "error": str(exc)}
        )
        result.setdefault("error", {"type": "DocumentRegistrationFailed", "message": str(exc)})
    result["source_document_id"] = source.document_id
    return result


@_register_handler
def drawing_bom_list(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_drawing_bom import list_drawing_bom_windows

    if context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = list_drawing_bom_windows(context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def drawing_bom_edit(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_drawing_bom_cell_edit import edit_drawing_bom_cell_windows

    if context.entry is None:
        raise RuntimeError("document registry is unavailable")

    def check_target():
        state = context.documents.describe(context.entry, session_id=context.session_id)
        if state.get("update_stamp") != context.expected_update_stamp:
            raise DocumentUpdateConflict("drawing update stamp changed before BOM cell edit")
        context.documents.require_lease(context.entry, session_id=context.session_id, lease_id=context.lease_id)

    return edit_drawing_bom_cell_windows(
        app=context.app, document=context.entry.document, check_target=check_target, **values
    )


@_register_handler
def drawing_bom_insert(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_drawing_bom import insert_drawing_bom_windows

    if context.entry is None:
        raise RuntimeError("document registry is unavailable")
    source = context.documents.resolve(values["source_document_id"], session_id=context.session_id)
    parameters = {name: value for name, value in values.items() if name != "source_document_id"}

    def check_target():
        state = context.documents.describe(context.entry, session_id=context.session_id)
        if state.get("update_stamp") != context.expected_update_stamp:
            raise DocumentUpdateConflict("drawing update stamp changed before BOM insertion")
        context.documents.require_lease(context.entry, session_id=context.session_id, lease_id=context.lease_id)

    result = insert_drawing_bom_windows(
        app=context.app, document=context.entry.document, source_document=source.document,
        check_target=check_target, **parameters,
    )
    if result["mutation"]["attempted"]:
        try:
            context.documents.refresh_key(context.entry)
        except Exception as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
            result["ok"] = False
            result.setdefault("error", error)
            result["cleanup_errors"].append({"stage": "refresh-drawing-key", "error": error})
    return result


def _drawing_table_instance(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_drawing_table_instances import hole_table_windows, revision_table_windows
    from ..hosts.windows_revision_virtual_print import print_revision_pdf_windows

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")

    def check_target():
        state = context.documents.describe(context.entry, session_id=context.session_id)
        if state.get("update_stamp") != context.expected_update_stamp:
            raise DocumentUpdateConflict("drawing update stamp changed before the table operation")
        context.documents.require_lease(context.entry, session_id=context.session_id, lease_id=context.lease_id)

    parameters = dict(values)
    native = dict(app=context.app, document=context.entry.document)
    if context.operation in instance.HOLE_OPERATIONS:
        source = context.documents.resolve(parameters.pop("source_document_id"), session_id=context.session_id)
        result = hole_table_windows(context.operation, source=source.document, check_target=check_target,
                                    **native, **parameters)
    elif context.operation == instance.REVISION_PRINT:
        result = print_revision_pdf_windows(**native, **parameters)
    else:
        result = revision_table_windows(context.operation, check_target=check_target, **native, **parameters)
    result["action"] = context.operation
    if context.operation in instance.WRITE_OPERATIONS:
        return result
    try:
        return _with_document(result, context.documents, context.entry, session_id=context.session_id)
    except Exception as exc:
        if context.operation != instance.REVISION_PRINT:
            raise
        result["ok"] = False
        result.setdefault("error", {"type": type(exc).__name__, "message": str(exc)})
        return result


for _table_operation in instance.OPERATIONS:
    _HANDLERS[_table_operation.replace(".", "_").replace("-", "_")] = _drawing_table_instance


def _component_insertion_guard(context):
    """Capture the selected assembly before temporary activation can change it."""
    from ..hosts.windows_assembly_mates import integer, read, same, text

    entry, app = context.entry, context.app
    target = entry.document

    def state():
        active = read(read(target, "ConfigurationManager"), "ActiveConfiguration")
        return (read(target, "GetPathName"), text(read(active, "Name"), "assembly configuration"),
                integer(read(active, "GetID"), "assembly configuration ID"),
                integer(read(target, "GetUpdateStamp"), "assembly update stamp"))

    def verify_registry():
        entry.assembly_targets.live()
        if not same(app, target, entry.assembly_targets.document):
            raise DocumentUpdateConflict("registered assembly identity changed")
        context.documents.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)

    verify_registry()
    if read(target, "GetType") != 2:
        return None
    original = state()
    if context.expected_update_stamp is not None and original[-1] != context.expected_update_stamp:
        raise DocumentUpdateConflict("assembly update stamp changed before activation")

    def confirm(document):
        if not same(app, target, document) or state() != original:
            raise DocumentUpdateConflict("assembly document, configuration or stamp changed before insertion")
        verify_registry()
        if not same(app, target, read(app, "ActiveDoc")):
            raise DocumentUpdateConflict("requested assembly is no longer active")

    return confirm


@_register_handler
def assembly_add_component(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    return add_part_component_windows(
        app=context.app, document=context.entry.document, verify_target=context.component_preflight, **values
    )


@_register_handler
def document_open(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_blank_sheet_rename import bind_opened, opening_source
    sheet_source = opening_source(values, context.app)
    from ..hosts import windows_subtract_scope
    subtract_source = windows_subtract_scope.begin_open(context.app, context.documents, context.session_id, values)
    result, opened_document = open_windows_document_with_handle(
        str(values["path"]),
        read_only=bool(values.get("read_only", False)),
        configuration=str(values.get("configuration", "")),
        app=context.app,
        **{name: values[name] for name in ("mode", *ASSEMBLY_OPEN_OPTIONS) if name in values},
    )
    if values.get("explain_load") and "api_errors" in result and "api_warnings" in result:
        from ..document_load import explain
        result["load_diagnostics"] = explain(result["api_errors"], result["api_warnings"])
    if context.documents is not None and result.get("ok"):
        if opened_document is None:
            raise RuntimeError(
                "SOLIDWORKS returned no document after a successful open"
            )
        context.entry = context.documents.register(opened_document)
        bind_opened(sheet_source, context.entry, context.session_id, result)
        windows_subtract_scope.finish_open(context.app, context.documents, context.entry,
                                           context.session_id, subtract_source, result)
        context.documents.set_current(context.entry, session_id=context.session_id)
        return _with_document(
            result, context.documents, context.entry, session_id=context.session_id
        )
    return result


@_register_handler
def document_list(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None:
        raise RuntimeError("document registry is unavailable")
    return context.documents.list(session_id=context.session_id)


@_register_handler
def document_use(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None:
        raise RuntimeError("document registry is unavailable")
    if context.document_id is None:
        raise ValueError("document.use requires document_id")
    context.entry = context.documents.use(
        context.document_id, session_id=context.session_id
    )
    return {
        "ok": True,
        "action": "document.use",
        "session_id": context.session_id,
        "document": context.documents.describe(
            context.entry, session_id=context.session_id
        ),
    }


@_register_handler
def document_lease_renew(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None:
        raise RuntimeError("document registry is unavailable")
    if context.lease_id is None:
        raise ValueError("document.lease.renew requires lease_id")
    lease = context.documents.renew_lease(
        context.lease_id,
        session_id=context.session_id,
        ttl_seconds=_lease_ttl(values),
    )
    return {
        "ok": True,
        "action": context.operation,
        "session_id": context.session_id,
        "lease": lease,
    }


@_register_handler
def document_lease_release(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None:
        raise RuntimeError("document registry is unavailable")
    if context.lease_id is None:
        raise ValueError("document.lease.release requires lease_id")
    lease = context.documents.release_lease(
        context.lease_id, session_id=context.session_id
    )
    return {
        "ok": True,
        "action": context.operation,
        "session_id": context.session_id,
        "released": True,
        "lease": lease,
    }


@_register_handler
def document_lease_acquire(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    lease = context.documents.acquire_lease(
        context.entry,
        session_id=context.session_id,
        ttl_seconds=_lease_ttl(values),
    )
    return {
        "ok": True,
        "action": context.operation,
        "session_id": context.session_id,
        "lease": lease,
        "document": context.documents.describe(
            context.entry, session_id=context.session_id
        ),
    }


@_register_handler
def document_lease_status(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    lease = context.documents.active_lease(context.entry)
    if lease is not None and lease["session_id"] != context.session_id:
        lease = {key: value for key, value in lease.items() if key != "lease_id"}
    return {
        "ok": True,
        "action": context.operation,
        "session_id": context.session_id,
        "leased": lease is not None,
        "owned_by_session": lease is not None
        and lease["session_id"] == context.session_id,
        "lease": lease,
        "document": context.documents.describe(
            context.entry, session_id=context.session_id
        ),
    }


@_register_handler
def document_inspect(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    result = inspect_active_windows_document(
        detail=str(values.get("detail", "summary")),
        max_features=int(values.get("max_features", 500)),
        app=context.app,
        document=context.entry.document if context.entry is not None else None,
    )
    return (
        _with_document(
            result, context.documents, context.entry, session_id=context.session_id
        )
        if context.documents is not None and context.entry is not None
        else result
    )


@_register_handler
def document_properties(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_properties_windows(
        app=context.app, document=context.entry.document, name=values.get("name"),
        configuration=values.get("configuration"),
    )
    return _with_document(
        result, context.documents, context.entry, session_id=context.session_id
    )


@_register_handler
def document_property_summary(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_property_summary_windows(app=context.app, document=context.entry.document, name=values.get("name"))
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


def _edit_document_property(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = edit_document_property_windows(
        app=context.app, document=context.entry.document, action=context.operation, values=values,
    )
    return _with_document_or_observation_error(result, context)


@_register_handler
def document_property_add(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return _edit_document_property(context, values)


@_register_handler
def document_property_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return _edit_document_property(context, values)


@_register_handler
def document_property_delete(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return _edit_document_property(context, values)


def _with_table_document(context: OperationContext, result: Dict[str, Any]) -> Dict[str, Any]:
    # Stop native observation after the first adapter failure. In particular,
    # re-describing a closed target must not erase an entered setter's receipt.
    result["session_id"] = context.session_id
    if result.get("ok") is False:
        return result
    try:
        return _with_document(result, context.documents, context.entry, session_id=context.session_id)
    except Exception as exc:
        result.pop("document", None)
        result.update(ok=False, error={"type": type(exc).__name__, "message": str(exc)})
        return result


@_register_handler
def document_table_options(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_table_options_windows(app=context.app, document=context.entry.document)
    return _with_table_document(context, result)


@_register_handler
def document_table_option_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_table_option_windows(app=context.app, document=context.entry.document, **values)
    return _with_table_document(context, result)


@_register_handler
def document_hole_table_options(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_hole_table_options_windows(app=context.app, document=context.entry.document)
    return _with_table_document(context, result)


@_register_handler
def document_hole_table_option_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_hole_table_option_windows(app=context.app, document=context.entry.document, **values)
    return _with_table_document(context, result)


@_register_handler
def document_font_scopes(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_font_scopes_windows(app=context.app, document=context.entry.document, **values)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_font_scope_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    binding = {}
    if values["scope"] in DRAWING_FONT_CAS:
        def check_binding():
            entry = context.documents.resolve(context.document_id, session_id=context.session_id)
            if entry is not context.entry or context.documents.require_lease(
                    entry, session_id=context.session_id, lease_id=context.lease_id) is None:
                label = "General table" if values["scope"] == "general_table" else "Linear"
                raise DocumentUpdateConflict(f"{label} document or writer lease changed")

        binding = dict(expected_update_stamp=context.expected_update_stamp, check_binding=check_binding)
    result = set_document_font_scope_windows(app=context.app, document=context.entry.document, **values, **binding)
    try:
        return _with_document(result, context.documents, context.entry, session_id=context.session_id)
    except Exception as exc:
        # The native boundary has already supplied a trustworthy receipt. A
        # descriptor getter must not erase it or replace the first native error.
        result["ok"] = False
        detail = {"type": type(exc).__name__, "message": str(exc)}
        if "error" in result:
            result.setdefault("warnings", []).append({
                "code": "font-document-postflight-failed", "message": str(exc)})
        else:
            result["error"] = detail
        result["session_id"] = context.session_id
        return result


@_register_handler
def document_line_font(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_line_font_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_line_font_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_line_font_windows(app=context.app, document=context.entry.document, **values)
    try:
        return _with_document(result, context.documents, context.entry, session_id=context.session_id)
    except Exception as exc:
        # The adapter's receipt is the only source of mutation facts. A failed
        # descriptor cannot erase it or replace an earlier native error.
        result["ok"] = False
        detail = {"type": type(exc).__name__, "message": str(exc)}
        result["finalization_error"] = detail
        if "error" not in result:
            result["error"] = {"type": type(exc).__name__,
                               "message": "line font document finalization failed: " + str(exc)}
        result["session_id"] = context.session_id
        return result


def preserve_image_quality_finalization_failure(operation, result, exc, *, session_id):
    """Preserve known mutation and first business error; no native retry/rollback."""
    failed = dict(result)
    fault = {"type": type(exc).__name__, "message": str(exc)}
    first = failed.get("error")
    if not (isinstance(first, dict) and type(first.get("type")) is str and type(first.get("message")) is str):
        first = {"type": "DocumentImageQualityFinalizationFailed", "message": str(exc)}
    failed.update(ok=False, action=operation, session_id=session_id, error=first, finalization_error=fault)
    try:
        validate_operation_result(operation, failed)
        return failed
    except Exception:
        # An incomplete descriptor must not hide a valid adapter receipt.
        failed.pop("document", None)
    try:
        validate_operation_result(operation, failed)
        return failed
    except Exception:
        # If a late validator rejected other payload fields, retain only known
        # serializable facts rather than publish an invalid success or erase the
        # mutation in the worker's generic exception branch.
        minimal = {key: failed[key] for key in ("ok", "action", "session_id", "error", "finalization_error")}
        mutation = result.get("mutation")
        if operation.endswith("-set") and isinstance(mutation, dict) and all(
                type(mutation.get(key)) is bool for key in ("attempted", "may_have_changed")):
            minimal["mutation"] = {key: mutation[key] for key in ("attempted", "may_have_changed")}
        validate_operation_result(operation, minimal)
        return minimal


def _with_image_quality_document(context, result, operation):
    payload = dict(result)
    try:
        _with_document(payload, context.documents, context.entry, session_id=context.session_id)
        validate_operation_result(operation, payload)
        return payload
    except Exception as exc:
        return preserve_image_quality_finalization_failure(operation, payload, exc, session_id=context.session_id)


@_register_handler
def document_image_quality(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_image_quality_windows(app=context.app, document=context.entry.document)
    return _with_image_quality_document(context, result, "document.image-quality")


@_register_handler
def document_image_quality_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_image_quality_windows(app=context.app, document=context.entry.document, **values)
    return _with_image_quality_document(context, result, "document.image-quality-set")


@_register_handler
def document_annotation_options(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_annotation_options_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_annotation_option_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_annotation_option_windows(
        app=context.app, document=context.entry.document, field=values["field"],
        value=values["value"], expected_value=values["expected_value"],
    )
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


def _with_preference_receipt(result, context):
    """Descriptor postflight cannot erase this adapter's mutation or first error."""
    candidate = dict(result)
    if isinstance(candidate.get('document'), dict):
        candidate['document'] = dict(candidate['document'])
    try:
        enriched = _with_document(candidate, context.documents, context.entry, session_id=context.session_id)
        result.update(enriched)
        return result
    except Exception as exc:
        partial = dict(result)
        partial['ok'] = False
        partial['session_id'] = context.session_id
        detail = {'type': type(exc).__name__, 'message': str(exc)}
        previous = partial.get('error')
        if isinstance(previous, dict) and isinstance(previous.get('type'), str) and isinstance(previous.get('message'), str):
            partial['error'] = dict(previous, descriptor_error=detail)
        else:
            partial['error'] = dict(detail, descriptor_error=detail)
        result.update(partial)
        return result


@_register_handler
def document_annotation_font(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_annotation_font_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_annotation_font_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_annotation_font_windows(
        app=context.app, document=context.entry.document, field=values["field"],
        value=values["value"], expected_font=values["expected_font"],
    )
    return _with_preference_receipt(result, context)


@_register_handler
def document_display_options(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_display_options_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_display_option_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_display_option_windows(
        app=context.app, document=context.entry.document, field=values["field"],
        value=values["value"], expected_value=values["expected_value"],
    )
    return _with_preference_receipt(result, context)


@_register_handler
def document_drafting_standard(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_drafting_standard_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_drafting_standard_identity(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_drafting_standard_identity_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_drafting_standard_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_drafting_standard_windows(
        app=context.app, document=context.entry.document,
        value=values["value"], expected_snapshot=values["expected_snapshot"],
    )
    return _with_preference_receipt(result, context)


@_register_handler
def document_detailing_options(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_detailing_options_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_detailing_option_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_detailing_option_windows(
        app=context.app, document=context.entry.document, **values,
    )
    try:
        return _with_document(result, context.documents, context.entry, session_id=context.session_id)
    except Exception as exc:
        # A final descriptor failure must not erase a setter's partial-mutation
        # receipt. Failure results permit an unavailable document descriptor.
        result["ok"] = False
        detail = "final drawing observation failed: " + str(exc)
        if "error" in result:
            result["error"]["message"] += "; " + detail
        else:
            result["error"] = {"type": type(exc).__name__, "message": detail}
        result["session_id"] = context.session_id
        return result


@_register_handler
def document_detailing_line_options(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_detailing_line_options_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_detailing_line_option_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_detailing_line_option_windows(app=context.app, document=context.entry.document, **values)
    return _with_preference_receipt(result, context)


@_register_handler
def document_detailing_part_slot_options(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_part_slot_options_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_detailing_part_slot_option_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_part_slot_option_windows(app=context.app, document=context.entry.document, **values)
    return _with_preference_receipt(result, context)


@_register_handler
def document_detailing_assembly_option_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_assembly_option_windows(app=context.app, document=context.entry.document, **values)
    return _with_preference_receipt(result, context)


@_register_handler
def document_tolerances(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_tolerances_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_tolerance_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_tolerance_windows(app=context.app, document=context.entry.document, **values)
    try:
        return _with_document(result, context.documents, context.entry, session_id=context.session_id)
    except Exception as exc:
        observation_error = {"type": type(exc).__name__, "message": str(exc)}
        original_error = result.get("error")
        result.update(ok=False, session_id=context.session_id)
        result.pop("document", None)  # Never fabricate current metadata after a failed observation.
        result["error"] = (dict(original_error, document_observation_error=observation_error)
                           if isinstance(original_error, dict) else
                           {"type": "DocumentObservationFailed", "message": str(exc),
                            "document_observation_error": observation_error})
        return result


@_register_handler
def document_diameter_precision(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_diameter_precision_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_diameter_precision_profile(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_diameter_precision_profile_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_diameter_precision_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")

    def check_binding():
        entry = context.documents.resolve(context.document_id, session_id=context.session_id)
        if entry is not context.entry or context.documents.require_lease(
                entry, session_id=context.session_id, lease_id=context.lease_id) is None:
            raise DocumentUpdateConflict("Diameter precision document or writer lease changed")

    result = set_diameter_precision_windows(app=context.app, document=context.entry.document,
        expected_update_stamp=context.expected_update_stamp, check_binding=check_binding, **values)
    return _with_document_or_observation_error(result, context)


@_register_handler
def document_dimension_format(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_dimension_format_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_dimension_format_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_dimension_format_windows(app=context.app, document=context.entry.document, **values)
    try:
        return _with_document(result, context.documents, context.entry, session_id=context.session_id)
    except Exception as error:
        # A failed final observation cannot erase an already attempted mutation
        # or replace the first native/business failure. Never retry the write.
        result["ok"] = False
        if "error" not in result:
            result["error"] = {"type": type(error).__name__, "message": str(error)}
        result.setdefault("warnings", []).append({
            "code": "DocumentObservationFailed",
            "message": "final document observation failed: " + str(error),
        })
        result["session_id"] = context.session_id
        return result


def _with_document_or_observation_error(result: Dict[str, Any], context: OperationContext) -> Dict[str, Any]:
    # The adapter receipt is the mutation boundary. Descriptor failure must
    # never turn a possibly changed document into an unqualified worker error.
    try:
        if context.documents is None or context.entry is None:
            raise RuntimeError("document registry unavailable during metadata finalization")
        return _with_document(result, context.documents, context.entry, session_id=context.session_id)
    except Exception as error:
        result['ok']=False
        result.setdefault('error',{'type':type(error).__name__,'message':str(error)})
        result.setdefault('warnings',[]).append({'code':'document-descriptor-unavailable',
            'message':type(error).__name__+': '+str(error)})
        result['session_id']=context.session_id
        return result


@_register_handler
def document_unit_profile(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_unit_profile_windows(app=context.app, document=context.entry.document)
    return _with_document_or_observation_error(result, context)


@_register_handler
def document_unit_profile_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_unit_profile_windows(app=context.app, document=context.entry.document,
        field=values["field"], value=values["value"], expected_snapshot=values["expected_snapshot"])
    return _with_document_or_observation_error(result, context)


@_register_handler
def document_units(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_units_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_units_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_units_windows(
        app=context.app, document=context.entry.document,
        length_unit=values.get("length_unit"), decimal_places=values.get("decimal_places"),
        expected_length_unit=values.get("expected_length_unit"),
        expected_decimal_places=values.get("expected_decimal_places"),
    )
    return _with_document_or_observation_error(result, context)


@_register_handler
def document_summary(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_document_summary_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_summary_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = set_document_summary_windows(
        app=context.app, document=context.entry.document, field=values["field"],
        value=values["value"], expected_value=values.get("expected_value"),
    )
    return _with_document_or_observation_error(result, context)


@_register_handler
def document_dimxpert_flatness(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_dimxpert_flatness_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_dimxpert_features(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = read_dimxpert_features_windows(app=context.app, document=context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def document_measure(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result = measure_part_windows(
        document=context.entry.document, max_bodies=values.get("max_bodies", 1000)
    )
    return _with_document(
        result, context.documents, context.entry, session_id=context.session_id
    )


@_register_handler
def document_close(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    descriptor = (
        context.documents.describe(context.entry, session_id=context.session_id)
        if context.documents is not None and context.entry is not None
        else None
    )
    result = close_active_windows_document(
        discard=bool(values.get("discard", False)),
        app=context.app,
        document=context.entry.document if context.entry is not None else None,
    )
    if context.documents is not None and context.entry is not None:
        confirmed = result.get("ok") is True and result.get("closed") is True
        if result.get("ok") and not confirmed:
            result.update(ok=False, closed=False, error={
                "type": "CloseUnverified",
                "message": "closing the selected document was not confirmed",
            })
        if confirmed and descriptor is not None:
            descriptor = dict(descriptor)
            descriptor.update({"active": False, "current": False})
        result = _with_document(
            result,
            context.documents,
            context.entry,
            session_id=context.session_id,
            descriptor=descriptor,
        )
        if confirmed:
            context.documents.forget_closed(context.entry.document_id)
    return result


@_register_handler
def document_save(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    result = save_active_windows_document(
        app=context.app,
        document=context.entry.document if context.entry is not None else None,
    )
    if context.documents is None or context.entry is None:
        return result
    result = _with_document_or_observation_error(result, context)
    if not result["ok"] and "api_saved" in result:
        result["error"].update(save_attempted=True, may_have_changed=True)
    return result


def _equation_operation(context, values):
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    if not context.documents.is_active(context.entry):
        result = dict(ok=False, action=context.operation,
                      error=dict(type="InactiveDocument", message="equations require the active part or assembly"))
        if context.operation == "document.set-equation":
            result.update(attempted=False, may_have_changed=False)
    else:
        from ..hosts.windows_equation_edit import execute
        result = execute(context, values)
    return _with_document_or_observation_error(result, context)


_HANDLERS["document_equations"] = _equation_operation
_HANDLERS["document_set_equation"] = _equation_operation


@_register_handler
def document_diagnose(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    result = diagnose_active_windows_document(
        **({"parametric": True} if values.get("parametric") else {}),
        **{k: values[k] for k in ("assembly_references", "reference_pair", "check_reference_files") if k in values},
        max_features=int(values.get("max_features", 500)),
        app=context.app,
        document=context.entry.document if context.entry is not None else None,
    )
    return (
        _with_document(
            result, context.documents, context.entry, session_id=context.session_id
        )
        if context.documents is not None and context.entry is not None
        else result
    )


@_register_handler
def document_preview_experiment(context, values):
    from ..experiments import METRICS
    from ..hosts.windows_experiments import preview
    result = preview(context, values)
    reply = _with_document_or_observation_error(result, context)
    if not reply["ok"]:
        for key in (*METRICS, "preview_id"):
            reply.pop(key, None)
    return reply


@_register_handler
def document_apply_experiment(context, values):
    from ..hosts.windows_experiments import apply
    return _with_document_or_observation_error(apply(context, values), context)


@_register_handler
def document_preview_variables(context, values):
    from ..hosts.windows_variable_preview import preview
    result = preview(context, values)
    metrics = {key: result.pop(key) for key in tuple(result) if key.endswith("_mm3") or key == "preview_id"}
    reply = _with_document_or_observation_error(result, context)
    if reply["ok"]:
        reply.update(metrics)
    return reply


@_register_handler
def document_apply_variables(context, values):
    from ..hosts.windows_variable_preview import apply_preview
    return _with_document_or_observation_error(apply_preview(context, values), context)


def _parametric_edit(context, values):
    from ..hosts.windows_parametric_edits import edit
    return _with_document_or_observation_error(edit(context, values), context)


@_register_handler
def document_set_variables(context, values):
    return _parametric_edit(context, values)


@_register_handler
def document_set_curve(context, values):
    return _parametric_edit(context, values)


@_register_handler
def document_edit_loft(context, values):
    return _parametric_edit(context, values)


@_register_handler
def document_verify_loft_scope(context, values):
    return _parametric_edit(context, values)


@_register_handler
def document_check_rollback(context, values):
    return _parametric_edit(context, values)


@_register_handler
def document_rebuild(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    result = rebuild_active_windows_document(
        force=bool(values.get("force", False)),
        top_only=bool(values.get("top_only", False)),
        max_features=int(values.get("max_features", 500)),
        app=context.app,
        document=context.entry.document if context.entry is not None else None,
    )
    return (
        _with_document(
            result, context.documents, context.entry, session_id=context.session_id
        )
        if context.documents is not None and context.entry is not None
        else result
    )


@_register_handler
def document_render(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    kwargs = {
        "width": int(values.get("width", 1024)),
        "height": int(values.get("height", 768)),
        "view": str(values.get("view", "current")),
        "fit": bool(values.get("fit", True)),
        "overwrite": bool(values.get("overwrite", False)),
        "app": context.app,
        "document": context.entry.document if context.entry is not None else None,
    }
    if "include_content" in values:
        kwargs["include_content"] = values["include_content"]
    return render_active_windows_document(str(values["output"]), **kwargs)


def preserve_save_finalization_failure(operation, result, exc, *, session_id):
    """Retain the actual save receipt and first error after late bookkeeping fails."""
    failed = dict(result)
    failed.update(ok=False, action=operation, session_id=session_id,
                  finalization_error={"type": type(exc).__name__, "message": str(exc)})
    failed.setdefault("error", {"type": "SaveFinalizationFailed", "message": str(exc)})
    try:
        validate_operation_result(operation, failed)
    except Exception:
        failed.pop("document", None)
        validate_operation_result(operation, failed)
    return failed


@_register_handler
def document_save_as(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    output = str(Path(values["output"]).expanduser().resolve())
    context.documents.require_new_path(context.entry, output)
    result = save_as_native_windows(output, document=context.entry.document)
    try:
        # COM may adopt the name even when a later check fails. Refresh only
        # registry bookkeeping, and retain the save receipt if observation fails.
        context.documents.refresh_key(context.entry)
    except Exception as exc:
        return preserve_save_finalization_failure(context.operation, result, exc, session_id=context.session_id)
    return result


@_register_handler
def document_export(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    kwargs = {
        "overwrite": bool(values.get("overwrite", False)),
        "strict": bool(values.get("strict", False)),
        "app": context.app,
        "document": context.entry.document if context.entry is not None else None,
    }
    if "stl_options" in values:
        kwargs["stl_options"] = values["stl_options"]
    for name in ("allow_part_rebuild_1", "step_protocol", "step_geometry", "step_split_periodic_faces", "step_normalize_ids", "glb_mode"):
        if name in values:
            kwargs[name] = values[name]
    if "include_content" in values:
        kwargs["include_content"] = values["include_content"]
    return export_active_windows_document(str(values["output"]), **kwargs)


@_register_handler
def sketch_rectangle(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result, feature = create_rectangle_sketch_windows_with_handle(
        app=context.app,
        document=context.entry.document,
        plane=values["plane"],
        width_mm=float(values["width_mm"]),
        height_mm=float(values["height_mm"]),
        center_x_mm=float(values.get("center_x_mm", 0.0)),
        center_y_mm=float(values.get("center_y_mm", 0.0)),
    )
    if feature is not None and isinstance(result.get("sketch"), dict):
        result["sketch"]["sketch_id"] = context.documents.register_sketch(
            context.entry, feature
        )
    return result


@_register_handler
def sketch_list(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_sketch_inspection import list_sketches_windows_with_handles

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result, features = list_sketches_windows_with_handles(
        app=context.app,
        document=context.entry.document,
        max_sketches=values.get("max_sketches", 1000),
    )
    if result.get("ok"):
        sketches = result["sketches"]
        if len(sketches) != len(features) or result["count"] != len(sketches):
            raise RuntimeError("native sketch discovery returned inconsistent handles")
        if any(feature is None for feature in features):
            raise RuntimeError("native sketch discovery returned an absent feature")
        for sketch, feature in zip(result["sketches"], features):
            sketch["sketch_id"] = context.documents.register_sketch(
                context.entry, feature
            )
    return _with_document(
        result, context.documents, context.entry, session_id=context.session_id
    )


@_register_handler
def feature_list(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_feature_inspection import (
        list_extrusion_features_windows_with_handles,
    )

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result, features = list_extrusion_features_windows_with_handles(
        app=context.app,
        document=context.entry.document,
        max_features=values.get("max_features", 1000),
        **{family: True for family in ("revolves", "chamfers", "fillets", "circular_patterns", "reference_axes", "simple_holes", "loft_cuts") if values.get(family)},
    )
    result = _with_document(
        result, context.documents, context.entry, session_id=context.session_id
    )
    validate_feature_observation("feature.list", result)
    if result["ok"]:
        if (result["scope"] == "part-loft-cuts") != bool(values.get("loft_cuts")):
            raise OperationResultInvalid("feature.list: inconsistent loft cut family")
        if (result["scope"] == "part-simple-holes") != bool(values.get("simple_holes")):
            raise OperationResultInvalid("feature.list: inconsistent simple hole family")
        if len(features) != result["count"] or any(
            feature is None for feature in features
        ):
            raise OperationResultInvalid(
                "feature.list: inconsistent exact native handles"
            )
        for descriptor, feature in zip(result["features"], features):
            descriptor["feature_id"] = context.documents.register_feature(
                context.entry, feature
            )
    return result


def _observe_entities(context: OperationContext, kind: str, limit: int = 64):
    from ..hosts.windows_entity_observation import observe_part_faces_with_handles
    from ..hosts.windows_edge_observation import observe_part_edges_with_handles

    if (
        context.documents is None
        or context.entry is None
        or context.entry.entities is None
    ):
        raise RuntimeError("document entity registry is unavailable")
    observe = (
        observe_part_faces_with_handles if kind == "face"
        else observe_part_edges_with_handles
    )
    result, bindings = observe(
        context.app, context.entry.document, **{f"max_{kind}s": limit}
    )
    result["action"] = "entity.list"
    if result.get("ok"):
        result["scope"] = f"single-solid-part-{kind}s"
        result["entities"] = result.pop(f"{kind}s")
    result = _with_document(
        result, context.documents, context.entry, session_id=context.session_id
    )
    validate_entity_observation("entity.list", result)
    # Both native state reads can be valid even when geometry or the unchanged
    # check failed. Retire observed scopes in order, but never register partial
    # bindings or replace the first native failure with a successful result.
    observation = result.get("observation", {})
    for boundary in ("before", "after"):
        if boundary in observation:
            state = observation[boundary]
            context.entry.entities.observe_scope(
                configuration=state["configuration"],
                update_stamp=state["update_stamp"],
            )
    if result["ok"] and len(bindings) != result[f"{kind}_count"]:
        raise OperationResultInvalid("entity.list: inconsistent exact native bindings")
    return result, bindings


def _register_entities(context: OperationContext, result, bindings, kind):
    state = result["observation"]["after"]
    register = (
        context.entry.entities.register_faces if kind == "face"
        else context.entry.entities.register_edges
    )
    return register(
        bindings,
        configuration=state["configuration"],
        update_stamp=state["update_stamp"],
    )


@_register_handler
def assembly_reference_snapshot(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_references import assembly_reference_operation
    return assembly_reference_operation(context, values, with_document=_with_document)


@_register_handler
def assembly_reference_compare(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_references import assembly_reference_operation
    return assembly_reference_operation(context, values, with_document=_with_document)


@_register_handler
def assembly_scan_preflight(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_scan_preflight import observe

    result = observe(context.app, context.entry.document, context.expected_update_stamp)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def assembly_targets_list(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_target_operations import run
    return run(context, values)


@_register_handler
def assembly_targets_validate(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_target_operations import run
    return run(context, values)


@_register_handler
def assembly_pose_preview(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_pose_operations import run
    return run(context, values)


@_register_handler
def assembly_pose_move(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_pose_operations import run
    return run(context, values)


@_register_handler
def assembly_mates_list(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_mate_operations import run
    return run(context, values)


@_register_handler
def assembly_mates_configurations(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_mate_operations import run
    return run(context, values)


@_register_handler
def assembly_mates_targets(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_mate_operations import run_write
    return run_write(context, values)


@_register_handler
def assembly_mates_create(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_mate_operations import run_write
    return run_write(context, values)


@_register_handler
def assembly_mates_edit(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_mate_operations import run_write
    return run_write(context, values)


@_register_handler
def assembly_mates_delete(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_mate_operations import run_write
    return run_write(context, values)


@_register_handler
def assembly_mates_suppression_targets(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_mate_operations import run_suppression
    return run_suppression(context, values)


@_register_handler
def assembly_mates_suppress(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .assembly_mate_operations import run_suppression
    return run_suppression(context, values)


@_register_handler
def assembly_scan_cylinders(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..assembly_motion_contract import OP
    from ..hosts.windows_assembly_motion import scan_cylinders
    return _motion_scan(context, values, OP, scan_cylinders)


@_register_handler
def assembly_scan_solids(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..assembly_motion_contract import SOLIDS
    from ..hosts.windows_assembly_motion import scan_gear_pair, scan_solids
    scanner = scan_gear_pair if "driver_gear" in values else scan_solids
    return _motion_scan(context, values, SOLIDS, scanner)


def _motion_scan(context, values, operation, scanner):
    from ..assembly_motion_contract import (
        CUSTOM, SCAN_OPTIONS, NAMED, OP, PROFILE, SOLID_PROFILE, TRANSLATIONS,
        follower_params, gear_params, motion_params, selected_roles, valid_instance_body_info,
    )
    from ..hosts.windows import _error

    try:
        part = context.documents.resolve(values["part_document_id"], session_id=context.session_id)
        separate = {}
        if "moving_part_document_id" in values:
            moving = context.documents.resolve(values["moving_part_document_id"], session_id=context.session_id)
            separate = dict(moving_part=moving.document, moving_stamp=values["moving_part_update_stamp"])
        roles = selected_roles(values)
        gears = gear_params(values)
        separate.update({k: values[k] for k in SCAN_OPTIONS if k in values})
        follower = follower_params(values)
        motion = motion_params(values)
        divisions = values.get("transition_divisions", 1)
        if operation == OP:
            separate["measure_gap"] = values.get("measure_gap", False)
        for key in ("peer_component", "selected_pair_only", "snapshot_pose", "instance_configurations", "instance_body_info"):
            if key in values:
                separate[key] = values[key]
        if values.get("trace_interference_faces"):
            separate["trace_interference_faces"] = True
        if values.get("interference_faces"):
            separate["interference_faces"] = True
        if values.get("interference_details"):
            separate["interference_details"] = True
        if values.get("observe_distance"):
            separate["observe_distance"] = True
        if TRANSLATIONS in values:
            separate[TRANSLATIONS] = [list(row) for row in values[TRANSLATIONS]]
        if "moving_translation_mm" in values:
            separate["moving_translation_mm"] = list(values["moving_translation_mm"])
        report = scanner(context.app, context.entry.document, part.document, values["angles_deg"],
                         stamp=context.expected_update_stamp, part_stamp=values["part_update_stamp"],
                         transition_divisions=divisions, **roles, **motion, **separate, **gears,
                         **({"follower": follower} if follower else {}))
        if ("instance_body_info" in report) != ("instance_body_info" in values) or (
                "instance_body_info" in report and (not valid_instance_body_info(report["instance_body_info"])
                or report["instance_body_info"] != values["instance_body_info"])):
            raise ValueError("host instance body flags differ from request")
        if ("instance_configurations" in report) != ("instance_configurations" in values) or (
                report.get("instance_configurations") != values.get("instance_configurations")):
            raise ValueError("host instance configurations differ from request")
        for key in ("selected_pair_only", "snapshot_pose"):
            if (key in report) != (key in values) or report.get(key) is not values.get(key):
                raise ValueError(f"host pair scope differs from request: {key}")
        for key in ("moving_translation_mm", TRANSLATIONS):
            if (key in report) != (key in values) or report.get(key) != values.get(key):
                raise ValueError("host translation differs from request")
        if (report.get("adaptive_depth") != values.get("adaptive_depth")
                or report.get("follower_offset_mm", 0.) != values.get("follower_offset_mm", 0.)):
            raise ValueError("host refinement or offset differs from request")
        if gears:
            report = dict(report)
            motion = dict(report.pop("gear_motion"))
            follower = motion.pop("follower")
            if (motion.pop("driver_teeth") != gears["driver"].teeth
                    or motion.pop("follower_teeth") != gears["follower"].teeth):
                raise ValueError("host gear counts differ from request")
        profile = (NAMED if roles else CUSTOM if motion else PROFILE) if operation == OP else SOLID_PROFILE
        result = dict(values, action=operation, ok=True, profile=profile,
                      transition_divisions=divisions, **motion, **follower,
                      assembly_update_stamp=context.expected_update_stamp, **report)
        descriptor = context.documents.describe(context.entry, session_id=context.session_id)
        if (descriptor["update_stamp"] != context.expected_update_stamp or descriptor["modified"]
                or not descriptor["active"] or descriptor["type"] != 2):
            raise ValueError("assembly changed during scan finalization")
    except Exception as exc:
        return dict(action=operation, ok=False, error=_error(exc), session_id=context.session_id)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id,
                          descriptor=descriptor)


@_register_handler
def entity_volume_diff(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_volume_diff import compare

    return _with_document(compare(context, values, large_parts=True), context.documents, context.entry,
                          session_id=context.session_id)


@_register_handler
def entity_compare_samples(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_sample_comparison import compare

    return _with_document(compare(context, values), context.documents, context.entry, session_id=context.session_id)


@_register_handler
def entity_closest_points(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_multibody_references import observe_surfaces

    result = observe_surfaces(context.app, context.entry.document, points=values["points_mm"],
                              normals=values.get("normals", False), tie_details=values.get("tie_details", False),
                              face_ids=values.get("face_ids"),
                              registry=context.entry.entities)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def entity_face_trace(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .face_trace import face_trace_operation
    return face_trace_operation(context, values, with_document=_with_document)


@_register_handler
def entity_edge_page(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from secrets import token_hex
    from ..hosts.windows_edge_page import observe
    from ..result_schemas import validate_operation_result

    # Share the four-walk retention budget and document invalidation hooks.
    cursors = context.entry.surface_cursors
    token = values.get("cursor")
    walk = None
    if token is not None:
        if token not in cursors or cursors[token][0] != context.session_id:
            raise ValueError("unknown, expired or foreign edge cursor")
        _, walk = cursors.pop(token)
    result, continuation = observe(context.app, context.entry.document, context.entry.entities,
                                   context.expected_update_stamp, walk, values)
    _with_document(result, context.documents, context.entry, session_id=context.session_id)
    if continuation is not None:
        token = "edpg-" + token_hex(16)
        result["next_cursor"] = token
        validate_operation_result(context.operation, result)
        if len(cursors) >= 4:
            del cursors[next(iter(cursors))]
        cursors[token] = (context.session_id, continuation)
    return result


@_register_handler
def entity_surface_page(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from secrets import token_hex
    from ..hosts.windows_surface_page import observe
    from ..result_schemas import validate_operation_result

    from ..surface_page import match_offsets

    compact = values.get("samples_only", False)
    cursors = context.entry.surface_cursors
    token = values.get("cursor")
    walk = None
    if token is not None:
        if token not in cursors or cursors[token][0] != context.session_id:
            raise ValueError("unknown, expired or foreign surface cursor")
        _, walk = cursors.pop(token)
    result, continuation = observe(
        context.app, context.entry.document, context.expected_update_stamp, walk,
        page_size=values.get("page_size"), surface_kind=values.get("surface_kind"),
        points_mm=values.get("points_mm"), samples_only=compact,
        small_face_mm2=values.get("small_face_mm2"), tessellation=values.get("tessellation", False),
        region_mm=values.get("region_mm"))
    _with_document(result, context.documents, context.entry, session_id=context.session_id)
    if continuation is not None:
        token = "sfpg-" + token_hex(16)
        result["next_cursor"] = token
    if compact and result["ok"]:
        # Check native descriptors and filtering before dropping any evidence.
        validate_operation_result(context.operation, result)
        result["matched_offsets"] = match_offsets(result)
        del result["faces"]
    if continuation is not None:
        validate_operation_result(context.operation, result)
        if len(cursors) >= 4:
            del cursors[next(iter(cursors))]
        cursors[token] = (context.session_id, continuation)
    return result


@_register_handler
def entity_counts(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_multibody_references import observe_counts

    result = observe_counts(context.app, context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def entity_surfaces(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_multibody_references import observe_surfaces

    result = observe_surfaces(context.app, context.entry.document)
    return _with_document(result, context.documents, context.entry, session_id=context.session_id)


@_register_handler
def entity_list(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    kind = values.get("kind", "face")
    result, bindings = _observe_entities(context, kind, values.get(f"max_{kind}s", 64))
    if result["ok"]:
        tokens = _register_entities(context, result, bindings, kind)
        for entity, token in zip(result["entities"], tokens):
            entity["entity_id"] = token
    return result


@_register_handler
def entity_inspect(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_feature_inspection import _state

    if (
        context.documents is None
        or context.entry is None
        or context.entry.entities is None
    ):
        raise RuntimeError("document entity registry is unavailable")
    # Unknown/stale targets fail before a full native traversal. Fresh scope is
    # mandatory; an old handle must never be silently rebound after an edit.
    state, _, _ = _state(context.app, context.entry.document)
    token = values["entity_id"]
    kind = values.get("kind", "face")
    context.entry.entities.resolve(
        token, kind=kind, configuration=state["configuration"],
        update_stamp=state["update_stamp"],
    )
    result, bindings = _observe_entities(context, kind)
    result["action"] = "entity.inspect"
    if result["ok"]:
        state = result["observation"]["after"]
        context.entry.entities.resolve(
            token,
            kind=kind,
            configuration=state["configuration"],
            update_stamp=state["update_stamp"],
        )
        tokens = _register_entities(context, result, bindings, kind)
        result["entity"] = result.pop("entities")[tokens.index(token)]
        result["entity"]["entity_id"] = token
    return result


@_register_handler
def entity_reference_create(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .topology_references import reference_operation
    return reference_operation(context, values, observe=_observe_entities,
                               register=_register_entities, with_document=_with_document)


@_register_handler
def entity_reference_resolve(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .topology_references import reference_operation
    return reference_operation(context, values, observe=_observe_entities,
                               register=_register_entities, with_document=_with_document)


@_register_handler
def entity_reference_snapshot(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .multibody_references import multibody_reference_operation
    return multibody_reference_operation(context, values, with_document=_with_document)


@_register_handler
def entity_reference_compare(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .multibody_references import multibody_reference_operation
    return multibody_reference_operation(context, values, with_document=_with_document)


@_register_handler
def feature_fillet(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_fillets import create_edge_fillet_windows_with_handle
    from .fillet_radius_edits import create_bound_fillet
    return create_bound_fillet(context, values, _create_entity_feature, create_edge_fillet_windows_with_handle)


@_register_handler
def feature_move_face(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .move_face import execute
    return execute(context, values, _with_document)


@_register_handler
def feature_set_move_face(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .move_face import execute
    return execute(context, values, _with_document)


@_register_handler
def feature_verify_move_face(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .move_face import execute
    return execute(context, values, _with_document)


@_register_handler
def feature_guided_loft(context, values):
    from ..hosts.windows_guided_loft import create
    return _with_document_or_observation_error(create(context, values), context)


@_register_handler
def feature_set_cut_end(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .cut_end import execute
    return execute(context, values, _with_document)


@_register_handler
def feature_verify_cut_end(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .cut_end import execute
    return execute(context, values, _with_document)


@_register_handler
def feature_fillet_edges(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .fillet_edges import execute
    return execute(context, values, _with_document)


@_register_handler
def feature_set_fillet_radius(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .fillet_radius_edits import set_fillet_radius
    return set_fillet_radius(context, values, _with_document)


@_register_handler
def feature_chamfer(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_fillets import create_edge_chamfer_windows_with_handle
    return _create_entity_feature(context, values, "feature.chamfer", ("distance_mm",),
                                create_edge_chamfer_windows_with_handle)


@_register_handler
def feature_shell(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_shells import create_box_shell_windows_with_handle
    from .shell_results import shell_result

    created = {}

    def create(**arguments):
        native, feature = create_box_shell_windows_with_handle(**arguments)
        created.update(feature=feature, opening_reference=arguments["binding"].reference)
        return shell_result(native), feature

    result = _create_entity_feature(context, values, "feature.shell", ("thickness_mm",), create,
                                    kind="face", creation_key="feature_identified")
    if result.get("ok"):
        from .shell_edits import remember_creation
        try:
            remember_creation(context, result, **created)
        except Exception as exc:
            result["ok"] = False
            result.setdefault("error", {"type": type(exc).__name__, "message": str(exc)})
            result["cleanup_errors"].append({"stage": "bind-shell-edit", "error": str(exc)})
    return result


@_register_handler
def feature_set_shell_thickness(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .shell_edits import run
    return run(context, values)


@_register_handler
def feature_inspect_shell(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .shell_edits import run
    return run(context, values, with_document=_with_document)


@_register_handler
def feature_verify_shell_opening(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .shell_edits import run
    return run(context, values, with_document=_with_document)


@_register_handler
def feature_linear_pattern(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_linear_patterns import create_linear_pattern
    from .linear_pattern_edits import record_created

    seed = context.documents.resolve_feature(context.entry, values["feature_id"])
    created = {}

    def create(*, app, document, binding, pitch_mm, total_instances, **unused):
        result, pattern = create_linear_pattern(app=app, document=document, binding=binding, seed=seed,
                                               pitch_mm=pitch_mm, total_instances=total_instances)
        created.update(pattern=pattern, seed=seed, direction=binding.edge)
        return result, pattern

    result = _create_entity_feature(context, values, "feature.linear-pattern",
                                   ("feature_id", "pitch_mm", "total_instances"), create)
    return record_created(context, values, result, created)


@_register_handler
def feature_linear_pattern_set_pitch(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .linear_pattern_edits import execute
    return execute(context, values, _with_document)


@_register_handler
def feature_linear_pattern_verify_axis(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .linear_pattern_edits import execute
    return execute(context, values, _with_document)


@_register_handler
def feature_linear_pattern_inspect(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .linear_pattern_edits import execute
    return execute(context, values, _with_document)


@_register_handler
def feature_radial_pattern(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_radial_pattern import execute
    return execute(context, values, _with_document_or_observation_error)


@_register_handler
def feature_verify_radial_pattern(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return feature_radial_pattern(context, values)


@_register_handler
def feature_full_circle_pattern(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_full_circle import create_full_circle

    from .circle_counts import create_bound_pattern
    return create_bound_pattern(context, values, _create_entity_feature, create_full_circle)


@_register_handler
def feature_lifecycle(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .feature_lifecycle import change
    return change(context, values, _with_document)


@_register_handler
def feature_set_circle_count(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .circle_counts import set_count
    return set_count(context, values, _with_document)


@_register_handler
def feature_circular_pattern(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_circular_patterns import create_circular_pattern

    seed = context.documents.resolve_feature(context.entry, values["feature_id"])

    def create(*, app, document, binding, pitch_deg, total_instances, **unused):
        return create_circular_pattern(app=app, document=document, binding=binding, seed=seed,
                                       pitch_deg=pitch_deg, total_instances=total_instances)

    return _create_entity_feature(context, values, "feature.circular-pattern",
                                ("feature_id", "pitch_deg", "total_instances"), create)


def _mirror_finalization_failed(result, exc, stage):
    result["ok"] = False
    result["cleanup_errors"].append({"stage": stage, "error": str(exc)})
    result.setdefault("error", {"type": "MirrorFinalizationFailed", "message": str(exc)})
    return result


@_register_handler
def feature_set_mirror_seed_depth(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .mirror_seed_depth import execute

    return execute(context, values)


@_register_handler
def feature_mirror(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_mirrors import create_mirror

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    seed = context.documents.resolve_feature(context.entry, values["feature_id"])
    result, feature = create_mirror(
        app=context.app, document=context.entry.document, seed=seed, plane=values["plane"],
        expected_update_stamp=context.expected_update_stamp,
    )
    result.update(feature_id=values["feature_id"], plane=values["plane"])
    if context.entry.entities is not None and (result["mutation"]["may_have_changed"] or result["cleanup_errors"]):
        try:
            context.entry.entities.retire_scope()
        except Exception as exc:
            _mirror_finalization_failed(result, exc, "retire-entity-scope")
    if feature is not None:
        try:
            result.setdefault("feature", {})["feature_id"] = context.documents.register_feature(context.entry, feature)
        except Exception as exc:
            _mirror_finalization_failed(result, exc, "register-created-feature")
    return result


def _create_entity_feature(context, values, action, fields, create, *, kind="edge",
                           creation_key="creation_returned"):
    from ..hosts.windows_feature_inspection import _state

    if context.documents is None or context.entry is None or context.entry.entities is None:
        raise RuntimeError("document entity registry is unavailable")
    registry = context.entry.entities
    token = values["entity_id"]
    requested = {key: values[key] for key in fields}
    state, _, _ = _state(context.app, context.entry.document)
    registry.resolve(token, kind=kind, configuration=state["configuration"],
                     update_stamp=state["update_stamp"])
    # Reobserve the complete native entity set, not just the cached target. A
    # coordinate, wrapper identity or matching reference bytes alone is not
    # authority to mutate this document/body.
    observation, bindings = _observe_entities(context, kind)
    if not observation["ok"]:
        return {
            "ok": False, "action": action, "entity_id": token,
            **requested,
            "mutation": {"attempted": False, creation_key: False,
                         "may_have_changed": False},
            "cleanup_errors": [], "error": observation["error"],
        }
    _register_entities(context, observation, bindings, kind)
    state = observation["observation"]["after"]
    target = registry.resolve(token, kind=kind, configuration=state["configuration"],
                              update_stamp=state["update_stamp"])
    try:
        result, feature = create(
            app=context.app, document=context.entry.document,
            binding=target.binding, **requested,
        )
    except Exception:
        # Unexpected adapter exceptions have no trustworthy mutation boundary.
        registry.retire_scope()
        raise
    result.update(entity_id=token, **requested)
    if result["mutation"]["may_have_changed"] or result.get("cleanup_errors"):
        registry.retire_scope()
    if feature is not None:
        try:
            feature_id = context.documents.register_feature(context.entry, feature)
            result.setdefault("feature", {})["feature_id"] = feature_id
        except Exception as exc:
            result["ok"] = False
            result.setdefault("cleanup_errors", []).append(
                {"stage": "register-created-feature", "error": str(exc)}
            )
            result.setdefault("error", {
                "type": "FeatureRegistrationFailed",
                "message": "creation returned an object but its exact handle could not be registered",
            })
    return result


@_register_handler
def feature_inspect(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    from ..hosts.windows_feature_inspection import (
        inspect_extrusion_feature_windows,
    )

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    feature_id = values["feature_id"]
    feature = context.documents.resolve_feature(context.entry, feature_id)
    result = inspect_extrusion_feature_windows(
        app=context.app, document=context.entry.document, feature=feature
    )
    result = _with_document(
        result, context.documents, context.entry, session_id=context.session_id
    )
    validate_feature_observation("feature.inspect", result)
    if result["ok"]:
        result["feature"]["feature_id"] = feature_id
    return result


@_register_handler
def feature_set_revolve_angle(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_revolve_angle_edit import edit_offset_revolve_angle
    from ..hosts.windows_feature_inspection import _FeatureError

    feature_id = values["feature_id"]
    feature = context.documents.resolve_feature(context.entry, feature_id)
    result = dict(ok=False, action="feature.set-revolve-angle", feature_id=feature_id)
    try:
        edit_offset_revolve_angle(context.app, context.entry.document, feature,
                                  expected_update_stamp=context.expected_update_stamp,
                                  angle_deg=values["angle_deg"], evidence=result)
        result["ok"] = True
    except Exception as exc:
        result["error"] = {"type": exc.code if isinstance(exc, _FeatureError) else type(exc).__name__,
                           "message": str(exc)}
    # The native observer uses coordinate tuples. Publish arrays before the
    # daemon's result validator runs, including observations on failed edits.
    for phase in ("before", "after"):
        definition = result.get(phase, {}).get("definition", {})
        points = definition.get("axis_points_mm")
        if points is not None:
            definition["axis_points_mm"] = [list(point) for point in points]
    if result["mutation"]["setter_attempted"] and context.entry.entities is not None:
        try:
            context.entry.entities.retire_scope()
        except Exception as exc:
            result["ok"] = False
            result.setdefault("error", {"type": "FeatureFinalizationFailed", "message": str(exc)})
            result.setdefault("cleanup_error", str(exc))
    return result


@_register_handler
def feature_set_chamfer_width(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_chamfer_width_edit import edit_chamfer_width
    from ..hosts.windows_feature_inspection import _FeatureError

    feature_id = values["feature_id"]
    feature = context.documents.resolve_feature(context.entry, feature_id)
    result = dict(ok=False, action="feature.set-chamfer-width", feature_id=feature_id)
    try:
        edit_chamfer_width(context.app, context.entry.document, feature,
                           expected_update_stamp=context.expected_update_stamp,
                           distance_mm=values["distance_mm"], evidence=result)
        result["ok"] = True
    except Exception as exc:
        result["error"] = {"type": exc.code if isinstance(exc, _FeatureError) else type(exc).__name__,
                           "message": str(exc)}
    if result["mutation"]["setter_attempted"] and context.entry.entities is not None:
        try:
            context.entry.entities.retire_scope()
        except Exception as exc:
            result["ok"] = False
            result.setdefault("error", {"type": "FeatureFinalizationFailed", "message": str(exc)})
            result.setdefault("cleanup_error", str(exc))
    return result


@_register_handler
def feature_set_depth(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    from ..hosts.windows_feature_depth_edits import set_extrusion_depth_windows
    from .feature_depth_results import feature_depth_result

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    feature_id = values["feature_id"]
    feature = context.documents.resolve_feature(context.entry, feature_id)

    guarded = False
    creation = context.entry.plate_depth_binding
    editing_plate = creation is not None and creation.feature_id == feature_id

    def check_target(stamp, *, initial):
        nonlocal guarded
        guarded = True
        if (context.document_id != context.entry.document_id or not context.lease_id
                or context.expected_update_stamp is None):
            raise DocumentUpdateConflict("guarded depth requires explicit document, lease and update stamp")
        entry = context.documents.resolve(context.document_id, session_id=context.session_id)
        if entry is not context.entry or context.documents.resolve_feature(entry, feature_id) is not feature:
            raise DocumentUpdateConflict("guarded depth document or feature binding changed")
        state = context.documents.describe(entry, session_id=context.session_id)
        if (not state["active"] or state["update_stamp"] != stamp
                or (initial and context.expected_update_stamp != stamp)):
            raise DocumentUpdateConflict("guarded depth document changed during depth edit")
        context.documents.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
        if editing_plate:
            from ..hosts.windows_feature_depth_profiles import _owned_profile
            from ..hosts.windows_feature_inspection import _same

            binding = entry.plate_depth_binding
            if (binding is None or binding is not creation or state["path"] or not state["modified"]
                    or binding.session_id != context.session_id or binding.lease_id != context.lease_id
                    or binding.update_stamp != context.expected_update_stamp):
                raise DocumentUpdateConflict("expected the original unsaved generated plate and creation lease")
            profile = context.documents.resolve_sketch(entry, binding.sketch_id)
            parent, _, _ = _owned_profile(context.app, entry.document, feature)
            if not _same(context.app, profile, parent):
                raise DocumentUpdateConflict("generated plate sketch binding changed")

    native = set_extrusion_depth_windows(
        app=context.app,
        document=context.entry.document,
        feature=feature,
        depth_mm=values["depth_mm"],
        check_target=check_target,
        **({"expect_plate": True} if editing_plate else {}),
    )
    if editing_plate and native["mutation"]["staging_attempted"]:
        context.entry.plate_depth_binding = None
    if guarded and native["mutation"]["staging_attempted"] and context.entry.entities is not None:
        try:
            context.entry.entities.retire_scope()
        except Exception as exc:
            native["ok"] = False
            native.setdefault("error", {"type": "FeatureFinalizationFailed", "message": str(exc)})
    return feature_depth_result(native, feature_id)


def _line_result(context, result, *, writing):
    result = _with_document_or_observation_error(result, context)
    if result["ok"]:
        doc = result["document"]
        if (doc["document_id"] != context.document_id or not doc["active"]
                or doc["update_stamp"] != result["update_stamp"]
                or (writing and (doc["path"] or not doc["modified"]))):
            result.update(ok=False, error=dict(type="DocumentUpdateConflict", message="constraint document changed"))
    return result


@_register_handler
def sketch_perpendicular_lines(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_perpendicular_lines import create_perpendicular

    registry, entry = context.documents, context.entry
    if registry is None or entry is None:
        raise RuntimeError("document registry is unavailable")

    def check_target(stamp):
        if registry.resolve(context.document_id, session_id=context.session_id) is not entry:
            raise DocumentUpdateConflict("perpendicular document changed")
        state = registry.describe(entry, session_id=context.session_id)
        if (state["document_id"] != context.document_id or state["type"] != 1
                or state["active"] is not True or state["path"]
                or type(state["update_stamp"]) is not int or state["update_stamp"] != stamp):
            raise DocumentUpdateConflict("expected active unsaved perpendicular part and matching stamp")
        if registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None:
            raise DocumentUpdateConflict("perpendicular writer lease expired")

    result, profile = create_perpendicular(context.app, entry.document, context.expected_update_stamp, check_target)
    if profile is not None:
        try:
            result["sketch_id"] = registry.register_sketch(entry, profile)
        except Exception as exc:
            result["ok"] = False
            result.setdefault("error", dict(type="SketchRegistrationFailed", message=str(exc)))
            result.setdefault("warnings", []).append(dict(code="sketch-id-unavailable", message=str(exc)))
    # No continuation token: only creation in an empty part is supported.
    return _line_result(context, result, writing=True)


@_register_handler
def sketch_perpendicular_lines_inspect(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_perpendicular_lines import inspect_perpendicular

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    profile = context.documents.resolve_sketch(context.entry, values["sketch_id"])
    result = inspect_perpendicular(context.app, context.entry.document, profile)
    result["sketch_id"] = values["sketch_id"]
    return _line_result(context, result, writing=False)


@_register_handler
def sketch_line_constraints(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_line_constraints import create_constraints

    registry, entry = context.documents, context.entry
    if registry is None or entry is None:
        raise RuntimeError("document registry is unavailable")

    def check_target(stamp):
        if registry.resolve(context.document_id, session_id=context.session_id) is not entry:
            raise DocumentUpdateConflict("constraint document changed")
        state = registry.describe(entry, session_id=context.session_id)
        if not state["active"] or type(state["update_stamp"]) is not int or state["update_stamp"] != stamp:
            raise DocumentUpdateConflict("active constraint document or stamp changed")
        if registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None:
            raise DocumentUpdateConflict("constraint writer lease expired")

    result, profile = create_constraints(context.app, entry.document, context.expected_update_stamp, check_target)
    if profile is not None:
        try:
            result["sketch_id"] = registry.register_sketch(entry, profile)
        except Exception as exc:
            result["ok"] = False
            result.setdefault("error", dict(type="SketchRegistrationFailed", message=str(exc)))
            result.setdefault("warnings", []).append(dict(code="sketch-id-unavailable", message=str(exc)))
    result = _line_result(context, result, writing=True)
    if result["ok"] and profile is not None and context.lease_id:
        validate_operation_result(context.operation, result)
        entry.line_length_binding = LineLengthBinding(
            result["sketch_id"], context.session_id, context.lease_id, result["update_stamp"]
        )
    return result


@_register_handler
def sketch_edit_segment(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_segment_edit import edit_segment
    return _edit_circle_group(context, values, edit_segment)


@_register_handler
def sketch_link_diameter(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_linked_diameter import link_diameter
    return _edit_circle_group(context, values, link_diameter)


@_register_handler
def sketch_constrain(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_sketch_constraints import constrain
    guide_id = values.get("guide_sketch_id")
    if values.get("bind_driver"):
        from .point_distances import register
        return register(context, values, _edit_circle_group)
    if not guide_id:
        return _edit_circle_group(context, values, constrain)
    registry, entry = context.documents, context.entry
    if registry is None or entry is None:
        raise RuntimeError("document registry is unavailable")
    guide = registry.resolve_sketch(entry, guide_id)

    def edit(app, doc, feature, scope, params, guard):
        def checked():
            guard()
            if registry.resolve_sketch(entry, guide_id) is not guide:
                raise DocumentUpdateConflict("guide sketch changed")
        return constrain(app, doc, feature, scope, params, checked, guide=guide)
    return _edit_circle_group(context, values, edit)


@_register_handler
def sketch_dimension_pitch(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_dimension_pitch import dimension_pitch
    return _edit_circle_group(context, values, dimension_pitch)


@_register_handler
def sketch_set_grid(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_hole_pitch import set_grid
    return _edit_circle_group(context, values, set_grid)


@_register_handler
def sketch_set_pitch(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_hole_pitch import set_pitch
    return _edit_circle_group(context, values, set_pitch)


def _edit_circle_group(context, values, edit):
    registry, entry = context.documents, context.entry
    if registry is None or entry is None:
        raise RuntimeError("document registry is unavailable")
    feature = registry.resolve_sketch(entry, values["sketch_id"])

    def guard():
        if (registry.resolve(context.document_id, session_id=context.session_id) is not entry
                or registry.resolve_sketch(entry, values["sketch_id"]) is not feature
                or registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None):
            raise DocumentUpdateConflict("sketch edit target or lease changed")

    scope = (context.session_id, entry.document_id, values["sketch_id"], context.expected_update_stamp)
    result = edit(context.app, entry.document, feature, scope, values, guard)
    try:
        response = _with_document(result, registry, entry, session_id=context.session_id)
        if response["ok"]:
            guard()
            if response.get("action") == "sketch.edit-segment" and (
                    response["document"]["update_stamp"] != result["final_update_stamp"]
                    or not response["document"]["modified"]):
                raise DocumentUpdateConflict("sketch changed while finalizing")
            if not response["document"]["active"]:
                raise DocumentUpdateConflict("active document changed")
        return response
    except Exception as exc:
        result["ok"] = False
        result.setdefault("error", dict(type=type(exc).__name__, message=str(exc)))
        result["cleanup_errors"].append("finalize: " + str(exc))
        result.pop("new_segment_id", None)
        return result


@_register_handler
def sketch_line_length(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_line_length import drive_line_length

    registry, entry = context.documents, context.entry
    if registry is None or entry is None:
        raise RuntimeError("document registry is unavailable")
    sketch_id = values["sketch_id"]
    binding = entry.line_length_binding
    if (binding is None or binding.sketch_id != sketch_id or binding.session_id != context.session_id
            or binding.lease_id != context.lease_id or binding.update_stamp != context.expected_update_stamp):
        raise DocumentUpdateConflict("expected the original generated sketch, session, lease and creation stamp")
    profile = registry.resolve_sketch(entry, sketch_id)

    def check_target(stamp):
        if (registry.resolve(context.document_id, session_id=context.session_id) is not entry
                or registry.resolve_sketch(entry, sketch_id) is not profile):
            raise DocumentUpdateConflict("line length target changed")
        state = registry.describe(entry, session_id=context.session_id)
        if (state["document_id"] != context.document_id or state["active"] is not True or state["type"] != 1
                or state["path"] or state["modified"] is not True
                or type(state["update_stamp"]) is not int or state["update_stamp"] != stamp):
            raise DocumentUpdateConflict("expected the active unsaved part and matching update stamp")
        if registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None:
            raise DocumentUpdateConflict("line length writer lease expired")

    check_target(binding.update_stamp)
    # Consume before entering native code, even if the adapter raises after a partial edit.
    entry.line_length_binding = None
    result = drive_line_length(context.app, entry.document, profile, binding.update_stamp, check_target)
    result["sketch_id"] = sketch_id
    return _line_result(context, result, writing=True)


@_register_handler
def sketch_line_length_inspect(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_line_length import inspect_line_length

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    profile = context.documents.resolve_sketch(context.entry, values["sketch_id"])
    result = inspect_line_length(context.app, context.entry.document, profile)
    result["sketch_id"] = values["sketch_id"]
    return _line_result(context, result, writing=False)


@_register_handler
def sketch_line_constraints_inspect(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_line_constraints import inspect_constraints

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    profile = context.documents.resolve_sketch(context.entry, values["sketch_id"])
    result = inspect_constraints(context.app, context.entry.document, profile)
    result["sketch_id"] = values["sketch_id"]
    return _line_result(context, result, writing=False)


@_register_handler
def sketch_inspect(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    sketch_id = values["sketch_id"]
    feature = context.documents.resolve_sketch(context.entry, sketch_id)
    options: Dict[str, Any] = {}
    if (values.get("references") or values.get("circle_relations")
            or values.get("material_profiles") or values.get("segment_references") or "element_id" in values):
        from ..hosts.windows import _com_value

        stamp = _com_value(context.entry.document, "GetUpdateStamp")
        if type(stamp) is not int or stamp < 0:
            raise DocumentUpdateConflict("sketch reference update stamp unavailable")
        options["reference_scope"] = (context.session_id, context.entry.document_id, sketch_id, stamp)
        options["element_id"] = values.get("element_id")
        options["circle_relations"] = values.get("circle_relations", False)
        if values.get("segment_references"):
            options["segment_references"] = True
        if values.get("material_profiles"):
            options["material_profiles"] = True
    result = inspect_sketch_windows(
        app=context.app,
        document=context.entry.document,
        sketch_feature=feature,
        max_segments=values.get("max_segments", 1000),
        **options,
    )
    if isinstance(result.get("sketch"), dict):
        result["sketch"]["sketch_id"] = sketch_id
    response = _with_document(
        result, context.documents, context.entry, session_id=context.session_id
    )
    if options and response["ok"] and response["document"]["update_stamp"] != options["reference_scope"][-1]:
        raise DocumentUpdateConflict("document changed while finalizing sketch references")
    return response


@_register_handler
def sketch_contour(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_contours import create_contour_sketch_windows_with_handle

    return _create_contours(context, values, create_contour_sketch_windows_with_handle)


@_register_handler
def sketch_loops(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_sketch_loops import create_loops_sketch_windows_with_handle

    if "support_id" not in values:
        return _create_contours(context, values, create_loops_sketch_windows_with_handle)
    from ..hosts.windows_profile_support import resolve

    parameters = dict(values)
    support_id = parameters.pop("support_id")
    parameters["support"] = resolve(context, parameters["plane"], support_id)
    try:
        result = _create_contours(context, parameters, create_loops_sketch_windows_with_handle)
        result["support_id"] = support_id
        return result
    finally:
        if context.entry is not None and context.entry.entities is not None:
            context.entry.entities.retire_scope()


def _create_contours(context, values, create):
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")

    def check_target():
        entry = context.documents.resolve(context.document_id, session_id=context.session_id)
        if entry is not context.entry:
            raise DocumentUpdateConflict("contour document changed")
        state = context.documents.describe(entry, session_id=context.session_id)
        if not state["active"] or state["update_stamp"] != context.expected_update_stamp:
            raise DocumentUpdateConflict("active document or update stamp changed before sketch creation")
        if context.documents.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None:
            raise DocumentUpdateConflict("contour writer lease expired")

    result, feature = create(
        app=context.app, document=context.entry.document, expected_stamp=context.expected_update_stamp,
        check_target=check_target, **values)
    if feature is not None:
        result.setdefault("sketch", {})["sketch_id"] = context.documents.register_sketch(
            context.entry, feature
        )
    return result


@_register_handler
def sketch_polygon(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result, feature = create_polygon_sketch_windows_with_handle(
        app=context.app, document=context.entry.document,
        plane=values["plane"], vertices_mm=values["vertices_mm"],
    )
    if feature is not None:
        # Even a partially created sketch belongs to this exact document. Return
        # its handle on failure so the caller can inspect the surviving feature.
        result.setdefault("sketch", {})["sketch_id"] = context.documents.register_sketch(
            context.entry, feature
        )
    return result


@_register_handler
def sketch_circle_on_face(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .face_circle_operations import run
    return run(context, values)


@_register_handler
def sketch_circle(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result, feature = create_circle_sketch_windows_with_handle(
        app=context.app,
        document=context.entry.document,
        plane=values["plane"],
        radius_mm=float(values["radius_mm"]),
        center_x_mm=float(values.get("center_x_mm", 0)),
        center_y_mm=float(values.get("center_y_mm", 0)),
    )
    if feature is not None and isinstance(result.get("sketch"), dict):
        result["sketch"]["sketch_id"] = context.documents.register_sketch(
            context.entry, feature
        )
    return result


def _with_dimension_ids(
    result: Dict[str, Any], dimension_id: str, sketch_id: str
) -> Dict[str, Any]:
    result["sketch_id"] = sketch_id
    if isinstance(result.get("dimension"), dict):
        result["dimension"].update(dimension_id=dimension_id, sketch_id=sketch_id)
    return result


@_register_handler
def sketch_fix_center(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    sketch_id = values["sketch_id"]
    feature = context.documents.resolve_sketch(context.entry, sketch_id)
    result, _relation = fix_rectangle_center_windows_with_handle(
        app=context.app,
        document=context.entry.document,
        sketch_feature=feature,
    )
    if result.get("ok") is True and _relation is None:
        raise OperationResultInvalid(
            "sketch.fix-center: native verification returned no fixed relation"
        )
    # The exact relation stays in the worker. Snapshot point/diagonal IDs are
    # evidence scoped to this sketch, not stable constraint handles.
    result.update(action="sketch.fix-center", sketch_id=sketch_id)
    return result


def _circle_position(context, values):
    from ..circle_position import CREATE, MOVE, verify_success
    from ..hosts.windows_positioned_hole import position_hole

    documents, entry = context.documents, context.entry
    if documents is None or entry is None:
        raise RuntimeError("document registry is unavailable")
    action, sketch_id = context.operation, values["sketch_id"]
    diameter = None
    if action == CREATE:
        item = documents.resolve_dimension(entry, values["diameter_id"])
        if (item.sketch_id, item.kind, item.profile_kind) != (sketch_id, "diameter", "circle"):
            raise UnsupportedDimensionKind("expected the exact registered circle diameter")
        diameter = item.dimension
    result, binding = position_hole(
        app=context.app, document=entry.document, feature=documents.resolve_sketch(entry, sketch_id),
        action=action, expected_stamp=context.expected_update_stamp, diameter=diameter,
        binding=entry.circle_positions.get(sketch_id), axis=values.get("axis"), value_mm=values.get("value_mm"),
    )
    result["sketch_id"] = sketch_id
    try:
        _with_document(result, documents, entry, session_id=context.session_id)
        if result["ok"]:
            verify_success(action, result)
            if action == CREATE:
                entry.circle_positions[sketch_id] = binding
    except Exception as exc:
        result["ok"] = False
        result.setdefault("error", {"type": type(exc).__name__, "message": str(exc)})
    if action == MOVE and not result["ok"] and result.get("modification_may_have_happened"):
        entry.circle_positions.pop(sketch_id, None)
    return result


@_register_handler
def sketch_dimension_circle_position(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return _circle_position(context, values)


@_register_handler
def dimension_set_circle_position(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return _circle_position(context, values)


@_register_handler
def dimension_discover_circle_position(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    return _circle_position(context, values)


@_register_handler
def sketch_dimension_diameter(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    sketch_id = values["sketch_id"]
    sketch_feature = context.documents.resolve_sketch(context.entry, sketch_id)
    result, native_dimension = create_circle_diameter_windows_with_handle(
        app=context.app,
        document=context.entry.document,
        sketch_feature=sketch_feature,
        diameter_mm=float(values["diameter_mm"]),
    )
    result["sketch_id"] = sketch_id
    if native_dimension is not None:
        dimension_id = context.documents.register_dimension(
            context.entry,
            sketch_id,
            native_dimension,
            kind="diameter",
            profile_kind="circle",
        )
        # Even a failed post-mutation verification must expose its live handle.
        result.setdefault("dimension", {})
        _with_dimension_ids(result, dimension_id, sketch_id)
    return result


@_register_handler
def dimension_discover_diameter(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    sketch_id = values["sketch_id"]
    feature = context.documents.resolve_sketch(context.entry, sketch_id)
    result, native_dimension = discover_circle_diameter_windows_with_handle(
        app=context.app,
        document=context.entry.document,
        sketch_feature=feature,
    )
    result["action"] = "dimension.discover-diameter"
    result["sketch_id"] = sketch_id
    if isinstance(result.get("dimension"), dict):
        # Only this registry can confer an ID. In particular a failed native
        # read must not expose a stale or accidentally supplied wire handle.
        result["dimension"].pop("dimension_id", None)
        result["dimension"].pop("sketch_id", None)
    result = _with_document(
        result, context.documents, context.entry, session_id=context.session_id
    )
    if result.get("ok") is True:
        if native_dimension is None:
            raise OperationResultInvalid(
                "dimension.discover-diameter: native observation returned no dimension"
            )
        validate_dimension_discovery_observation(result)
        dimension_id = context.documents.register_dimension(
            context.entry,
            sketch_id,
            native_dimension,
            kind="diameter",
            profile_kind="circle",
        )
        _with_dimension_ids(result, dimension_id, sketch_id)
    return result


@_register_handler
def dimension_discover_rectangle(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    sketch_id = values["sketch_id"]
    feature = context.documents.resolve_sketch(context.entry, sketch_id)
    width_only = values.get("width_only", False)
    result, handles = discover_rectangle_dimensions_windows_with_handles(
        app=context.app, document=context.entry.document, sketch_feature=feature,
        **({"width_only": True} if width_only else {}),
        **{key: values[key] for key in ("target_width_mm", "target_height_mm") if key in values},
    )
    result.update(action="dimension.discover-rectangle", sketch_id=sketch_id)
    for descriptor in result.get("dimensions", {}).values():
        descriptor.pop("dimension_id", None)
        descriptor.pop("sketch_id", None)
    result = _with_document(
        result, context.documents, context.entry, session_id=context.session_id
    )
    if result.get("ok") is True:
        targets = {key: values[key] for key in ("target_width_mm", "target_height_mm") if key in values}
        expected = dict(targets, solver_verified=False) if targets else None
        if result.get("preflight") != expected:
            raise OperationResultInvalid("dimension.discover-rectangle: mismatched preflight targets")
        validate_rectangle_discovery_observation(result)
        roles = ("width",) if width_only else ("width", "height")
        if set(result["dimensions"]) != set(roles) or any(handles.get(k) is None for k in roles):
            raise OperationResultInvalid("dimension.discover-rectangle: missing requested handles")
        for kind in roles:
            dimension_id = context.documents.register_dimension(
                context.entry,
                sketch_id,
                handles[kind],
                kind=kind,
                profile_kind="rectangle",
            )
            result["dimensions"][kind].update(
                dimension_id=dimension_id, sketch_id=sketch_id
            )
    return result


@_register_handler
def sketch_dimension_rectangle(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    sketch_id = values["sketch_id"]
    feature = context.documents.resolve_sketch(context.entry, sketch_id)
    result, handles = create_rectangle_dimensions_windows_with_handles(
        app=context.app,
        document=context.entry.document,
        sketch_feature=feature,
        width_mm=float(values["width_mm"]),
        height_mm=float(values["height_mm"]),
    )
    result["sketch_id"] = sketch_id
    # Failed/cleanup-failed partial creations retain native evidence, not
    # verified public bindings. Only this registry may confer live IDs.
    for descriptor in result.get("dimensions", {}).values():
        descriptor.pop("dimension_id", None)
        descriptor.pop("sketch_id", None)
    result = _with_document(
        result, context.documents, context.entry, session_id=context.session_id
    )
    if result.get("ok") is True:
        validate_rectangle_creation_observation(result)
        if any(handles.get(kind) is None for kind in ("width", "height")):
            raise OperationResultInvalid(
                "sketch.dimension-rectangle: verified pair has missing native handles"
            )
        for kind in ("width", "height"):
            dimension_id = context.documents.register_dimension(
                context.entry,
                sketch_id,
                handles[kind],
                kind=kind,
                profile_kind="rectangle",
            )
            result["dimensions"][kind].update(
                dimension_id=dimension_id, sketch_id=sketch_id
            )
    return result


@_register_handler
def dimension_inspect(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    dimension_id = values["dimension_id"]
    item = context.documents.resolve_dimension(context.entry, dimension_id)
    feature = context.documents.resolve_sketch(context.entry, item.sketch_id)
    adapter = (
        inspect_dimension_windows
        if item.kind == "diameter"
        else inspect_rectangle_dimension_windows
    )
    result = adapter(
        app=context.app,
        document=context.entry.document,
        sketch_feature=feature,
        dimension=item.dimension,
        **({"kind": item.kind} if item.kind != "diameter" else {}),
    )
    if item.kind != "diameter":
        result.setdefault("dimension", {"kind": item.kind})
    return _with_document(
        _with_dimension_ids(result, dimension_id, item.sketch_id),
        context.documents,
        context.entry,
        session_id=context.session_id,
    )


@_register_handler
def dimension_set(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    dimension_id = values["dimension_id"]
    item = context.documents.resolve_dimension(context.entry, dimension_id)
    feature = context.documents.resolve_sketch(context.entry, item.sketch_id)
    if "height_anchor" in values and item.kind != "height":
        raise ValueError("height_anchor requires a rectangle height")
    if "width_anchor" in values and item.kind != "width":
        raise ValueError("width_anchor requires a rectangle width")
    adapter = (
        set_dimension_windows
        if item.kind == "diameter"
        else set_rectangle_dimension_windows
    )
    result = adapter(
        app=context.app,
        document=context.entry.document,
        sketch_feature=feature,
        dimension=item.dimension,
        value_mm=float(values["value_mm"]),
        **{key: values[key] for key in ("width_anchor", "height_anchor") if key in values},
        **({"kind": item.kind} if item.kind != "diameter" else {}),
    )
    if item.kind != "diameter":
        result.setdefault("dimension", {"kind": item.kind})
    return _with_dimension_ids(result, dimension_id, item.sketch_id)


def _bind_created_feature(
    context: OperationContext, result: Dict[str, Any], feature: Any
) -> Dict[str, Any]:
    descriptor = result.get("feature")
    if result.get("ok") and (feature is None or not isinstance(descriptor, dict)):
        raise OperationResultInvalid(
            "feature creation succeeded without an exact object"
        )
    if feature is not None and isinstance(descriptor, dict):
        try:
            descriptor["feature_id"] = context.documents.register_feature(
                context.entry, feature
            )
        except Exception as exc:
            if result.get("ok"):
                raise
            # A registry problem must not replace the native mutation's first
            # failure, or falsely suggest the created feature was rolled back.
            result.setdefault("warnings", []).append(
                {"code": "feature-handle-unavailable", "message": str(exc)}
            )
    return result


def preserve_sweep_failure(result, exc, *, stage):
    failed = dict(result, ok=False)
    failed["cleanup_errors"] = [*result["cleanup_errors"], {"stage": stage, "error": str(exc)}]
    failed.setdefault("error", {"type": "SweepFinalizationFailed", "message": str(exc)})
    return failed


def _loft_finalization_failure(result, exc, *, stage):
    failed = dict(result, ok=False)
    failed["cleanup_errors"] = [*result["cleanup_errors"], {"stage": stage, "error": str(exc)}]
    failed.setdefault("error", {"type": "LoftFinalizationFailed", "message": str(exc)})
    return failed


def _weldment_finalization_failure(result, exc, *, stage):
    failed = dict(result, ok=False)
    failed["cleanup_errors"] = [*result["cleanup_errors"], {"stage": stage, "error": str(exc)}]
    failed.setdefault("error", {"type": "WeldmentFinalizationFailed", "message": str(exc)})
    return failed


@_register_handler
def feature_weldment(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_weldments import create_weldment_windows_with_handle

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    result, member = create_weldment_windows_with_handle(
        app=context.app, document=context.entry.document, expected_update_stamp=context.expected_update_stamp,
    )
    if context.entry.entities is not None and result["mutation"]["may_have_changed"]:
        try:
            context.entry.entities.retire_scope()
        except Exception as exc:
            result = _weldment_finalization_failure(result, exc, stage="retire-entity-scope")
    try:
        return _bind_created_feature(context, result, member)
    except Exception as exc:
        return _weldment_finalization_failure(result, exc, stage="register-created-feature")


@_register_handler
def feature_loft(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_lofts import create_loft_windows_with_handle
    from ..hosts.windows_loft_scope import same

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    registry, entry = context.documents, context.entry
    document = entry.document
    ids = values["sketch_id"], values["end_sketch_id"]
    sections = tuple(registry.resolve_sketch(entry, key) for key in ids)

    def recheck():
        if (registry.resolve(context.document_id, session_id=context.session_id) is not entry
                or not same(context.app, document, entry.document)
                or any(registry.resolve_sketch(entry, key) is not section for key, section in zip(ids, sections))
                or not context.lease_id
                or registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None):
            raise DocumentUpdateConflict("loft document, lease or registered section changed")

    result, feature = create_loft_windows_with_handle(
        app=context.app, document=document, sections=sections,
        expected_update_stamp=context.expected_update_stamp, recheck_context=recheck)
    result.update(sketch_id=values["sketch_id"], end_sketch_id=values["end_sketch_id"])
    if context.entry.entities is not None and (result["mutation"]["may_have_changed"] or result["cleanup_errors"]):
        try:
            context.entry.entities.retire_scope()
        except Exception as exc:
            result = _loft_finalization_failure(result, exc, stage="retire-entity-scope")
    if feature is not None:
        try:
            result.setdefault("feature", {})["feature_id"] = context.documents.register_feature(context.entry, feature)
        except Exception as exc:
            return _loft_finalization_failure(result, exc, stage="register-created-feature")
    return result


@_register_handler
def feature_sweep_cut(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .sweep_cut_operations import execute_sweep_cut
    return execute_sweep_cut(context, values, describe=_with_document)


@_register_handler
def feature_sweep(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_sweeps import create_sweep_windows_with_handle

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    profile = context.documents.resolve_sketch(context.entry, values["sketch_id"])
    path = context.documents.resolve_sketch(context.entry, values["path_sketch_id"])
    result, feature = create_sweep_windows_with_handle(
        app=context.app, document=context.entry.document, profile=profile, path=path,
        expected_update_stamp=context.expected_update_stamp)
    result.update(sketch_id=values["sketch_id"], path_sketch_id=values["path_sketch_id"])
    if context.entry.entities is not None and (
        result["mutation"]["may_have_changed"] or result["cleanup_errors"]
    ):
        context.entry.entities.retire_scope()
    if feature is not None:
        try:
            feature_id = context.documents.register_feature(context.entry, feature)
            result.setdefault("feature", {})["feature_id"] = feature_id
        except Exception as exc:
            return preserve_sweep_failure(result, exc, stage="register-created-feature")
    return result


def _sheet_metal_finalization_failure(result, exc, *, stage):
    result["ok"] = False
    result["cleanup_errors"].append({"stage": stage, "error": str(exc)})
    result.setdefault("error", {"type": "SheetMetalFinalizationFailed", "message": str(exc)})
    return result


@_register_handler
def feature_sheet_metal_base_flange(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_sheet_metal import create_sheet_metal_base_flange_windows

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    sketch = context.documents.resolve_sketch(context.entry, values["sketch_id"])
    result, feature = create_sheet_metal_base_flange_windows(
        app=context.app, document=context.entry.document, sketch_feature=sketch,
        expected_update_stamp=context.expected_update_stamp,
        template_verified=context.entry.calibrated_sheet_metal_template,
    )
    result["sketch_id"] = values["sketch_id"]
    if context.entry.entities is not None and (result["mutation"]["may_have_changed"] or result["cleanup_errors"]):
        try:
            context.entry.entities.retire_scope()
        except Exception as exc:
            _sheet_metal_finalization_failure(result, exc, stage="retire-entity-scope")
    if feature is not None:
        try:
            result.setdefault("feature", {})["feature_id"] = context.documents.register_feature(context.entry, feature)
        except Exception as exc:
            _sheet_metal_finalization_failure(result, exc, stage="register-created-feature")
    return result


@_register_handler
def feature_revolve_cut(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_feature_inspection import _same
    from ..hosts.windows_revcut import create_revcut_windows_with_handle

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    registry, entry = context.documents, context.entry
    sketch = registry.resolve_sketch(entry, values["sketch_id"])
    document = entry.document

    def guard():
        if (registry.resolve(context.document_id, session_id=context.session_id) is not entry
                or not _same(context.app, entry.document, document)
                or not _same(context.app, document, entry.document)
                or registry.resolve_sketch(entry, values["sketch_id"]) is not sketch
                or not context.lease_id
                or registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None):
            raise RuntimeError("revcut document, lease or registered sketch changed")

    result, feature = create_revcut_windows_with_handle(
        app=context.app, document=document, sketch_feature=sketch, guard=guard,
        expected_update_stamp=context.expected_update_stamp,
        expected_profile_mm=values["expected_profile_mm"], axis_mm=values["axis_mm"], angle_deg=values["angle_deg"])
    result["sketch_id"] = values["sketch_id"]

    def failed(stage, exc):
        result.update(ok=False, native_execution_verified=False)
        result["cleanup_errors"].append(dict(stage=stage, error=str(exc)))
        result.setdefault("error", dict(type="RevCutFinalizationFailed", message=str(exc)))

    if entry.entities is not None and (result["mutation"]["may_have_changed"] or result["cleanup_errors"]):
        try:
            entry.entities.retire_scope()
        except Exception as exc:
            failed("retire-entity-scope", exc)
    if feature is not None and result["ok"]:
        try:
            guard()
            result["feature"]["feature_id"] = registry.register_feature(entry, feature)
        except Exception as exc:
            failed("register-feature", exc)
    try:
        _with_document(result, registry, entry, session_id=context.session_id)
        if result["ok"]:
            descriptor = result["document"]
            if (descriptor["update_stamp"] != result["update_stamp"] or descriptor["active"] is not True
                    or descriptor["modified"] is not True or descriptor["document_id"] != context.document_id):
                raise RuntimeError("post-cut document changed")
            guard()
    except Exception as exc:
        failed("describe-document", exc)
    return result


@_register_handler
def feature_revolve(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_revolves import create_revolve_windows_with_handle

    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    sketch = context.documents.resolve_sketch(context.entry, values["sketch_id"])
    try:
        result, feature = create_revolve_windows_with_handle(
            app=context.app, document=context.entry.document, sketch_feature=sketch,
            expected_profile_mm=values["expected_profile_mm"], axis_mm=values["axis_mm"],
            angle_deg=values["angle_deg"], preflight_plane=context.revolve_preflight_plane,
            preflight_axis=context.revolve_preflight_axis)
    except Exception:
        # An unexpected adapter exception has no trustworthy write boundary.
        if context.entry.entities is not None:
            context.entry.entities.retire_scope()
        raise
    result["sketch_id"] = values["sketch_id"]
    if context.entry.entities is not None and (
        result["mutation"]["may_have_changed"] or result.get("cleanup_errors")
    ):
        context.entry.entities.retire_scope()
    if feature is not None:
        try:
            feature_id = context.documents.register_feature(context.entry, feature)
            result.setdefault("feature", {})["feature_id"] = feature_id
        except Exception as exc:
            result["ok"] = False
            result.setdefault("cleanup_errors", []).append(
                {"stage": "register-created-feature", "error": str(exc)}
            )
            result.setdefault("error", {
                "type": "FeatureRegistrationFailed",
                "message": "revolve returned an object but its exact handle could not be registered",
            })
    elif result.get("ok"):
        result["ok"] = False
        result["error"] = {
            "type": "FeatureCreationHandleUnavailable",
            "message": "revolve cannot succeed without retaining the exact created feature",
        }
    return result


@_register_handler
def feature_three_hole_plate(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .three_hole_operations import create
    return create(context, values)


@_register_handler
def feature_three_hole_plate_inspect(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .three_hole_operations import inspect
    return inspect(context, values)


@_register_handler
def feature_two_hole_plate(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_two_hole_plate import create_plate
    from ..hosts.windows_plate_depth import source_plate

    registry, entry = context.documents, context.entry
    if registry is None or entry is None:
        raise RuntimeError("document registry is unavailable")

    def check_target(stamp):
        if registry.resolve(context.document_id, session_id=context.session_id) is not entry:
            raise DocumentUpdateConflict("plate document changed")
        state = registry.describe(entry, session_id=context.session_id)
        if not state["active"] or type(state["update_stamp"]) is not int or state["update_stamp"] != stamp:
            raise DocumentUpdateConflict("active plate document or stamp changed")
        if registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None:
            raise DocumentUpdateConflict("plate writer lease expired")

    result, sketch, boss = create_plate(app=context.app, document=entry.document,
                                        expected_stamp=context.expected_update_stamp,
                                        check_target=check_target, values=values)
    for key, handle, register in (("sketch_id", sketch, registry.register_sketch),
                                  ("feature_id", boss, registry.register_feature)):
        if handle is not None:
            try:
                result[key] = register(entry, handle)
            except Exception as exc:
                result["ok"] = False
                result.setdefault("error", dict(type="PlateRegistrationFailed", message=str(exc)))
                result.setdefault("warnings", []).append(dict(code=key + "-unavailable", message=str(exc)))
    result = _with_document_or_observation_error(result, context)
    if result["ok"]:
        doc = result["document"]
        if (doc["document_id"] != context.document_id or not doc["active"] or doc["path"]
                or not doc["modified"] or doc["update_stamp"] != result["update_stamp"]):
            result.update(ok=False, error=dict(type="DocumentUpdateConflict", message="plate document changed"))
        elif (values == source_plate() and result.get("dimensions") == values
              and result.get("topology_verified") is True and result.get("closed_contours") == 3
              and result.get("rebuilt") is True and context.lease_id and not result.get("warnings")
              and result.get("feature_id") and result.get("sketch_id")):
            entry.plate_depth_binding = PlateDepthBinding(
                result["feature_id"], result["sketch_id"], context.session_id, context.lease_id, result["update_stamp"]
            )
    return result


@_register_handler
def feature_extrude(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    sketch_id = values["sketch_id"]
    sketch_feature = context.documents.resolve_sketch(context.entry, sketch_id)
    result, feature = extrude_sketch_windows_with_handle(
        app=context.app,
        document=context.entry.document,
        sketch_feature=sketch_feature,
        depth_mm=float(values["depth_mm"]),
        reverse=values.get("reverse", False),
        merge=values.get("merge", True),
    )
    result["sketch_id"] = sketch_id
    return _bind_created_feature(context, result, feature)


@_register_handler
def feature_extrude_profile(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from ..hosts.windows_profile_extrusion import create_profile_boss

    registry, entry = context.documents, context.entry
    if registry is None or entry is None:
        raise RuntimeError("document registry is unavailable")
    owner, stamp, sketch_id = context.session_id, context.expected_update_stamp, values["sketch_id"]
    sketch = registry.resolve_sketch(entry, sketch_id)

    def check_target():
        if (registry.resolve(context.document_id, session_id=owner) is not entry
                or registry.resolve_sketch(entry, sketch_id) is not sketch):
            raise DocumentUpdateConflict("registered sketch or part changed")
        state = registry.describe(entry, session_id=owner)
        if state["active"] is not True or state["update_stamp"] != stamp:
            raise DocumentUpdateConflict("active part or update stamp changed before profile extrusion")
        if registry.require_lease(entry, session_id=owner, lease_id=context.lease_id) is None:
            raise DocumentUpdateConflict("profile extrusion lease expired")

    result, feature = create_profile_boss(
        app=context.app, document=entry.document, sketch_feature=sketch,
        scope=(owner, entry.document_id, sketch_id, stamp), profile_id=values["profile_id"],
        depth_mm=values["depth_mm"], reverse=values.get("reverse", False), check_target=check_target,
        material=values.get("material"), support_distance_mm=values.get("support_distance_mm", 0.),
    )
    result["session_id"] = owner

    def fail(stage, exc):
        result["ok"] = False
        result.setdefault("error", {"type": "ProfileFinalizationFailed", "message": str(exc)})
        result["cleanup_errors"].append(f"{stage}: {exc}")

    if result["mutation"]["may_have_changed"] and entry.entities is not None:
        try:
            entry.entities.retire_scope()
        except Exception as exc:
            fail("retire-entities", exc)
    if feature is not None and "feature" in result:
        try:
            result["feature"]["feature_id"] = registry.register_feature(entry, feature)
        except Exception as exc:
            fail("register-feature", exc)
    try:
        state = registry.describe(entry, session_id=owner)
        if state["document_id"] != context.document_id:
            raise DocumentUpdateConflict("profile document changed during finalization")
        result["document"] = state
        if result["ok"] and (state["active"] is not True or state["modified"] is not True
                             or state["update_stamp"] != result["final_update_stamp"]):
            raise DocumentUpdateConflict("active part or update stamp changed after profile extrusion")
    except Exception as exc:
        fail("describe-document", exc)
    return result


@_register_handler
def feature_simple_hole(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .simple_hole_operations import run
    return run(context, values)


@_register_handler
def feature_simple_hole_verify_scope(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .simple_hole_operations import run
    return run(context, values)


@_register_handler
def feature_simple_hole_inspect(context: OperationContext, values: Dict[str, Any]) -> Dict[str, Any]:
    from .simple_hole_operations import run
    return run(context, values)


@_register_handler
def feature_cut_extrude(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    if context.documents is None or context.entry is None:
        raise RuntimeError("document registry is unavailable")
    sketch_id = values["sketch_id"]
    sketch_feature = context.documents.resolve_sketch(context.entry, sketch_id)
    result, feature = cut_extrude_sketch_windows_with_handle(
        app=context.app,
        document=context.entry.document,
        sketch_feature=sketch_feature,
        **({"end_condition": "through-all"}
           if values.get("end_condition") == "through-all"
           else {"depth_mm": float(values["depth_mm"])}),
        reverse=values.get("reverse", False),
    )
    result["sketch_id"] = sketch_id
    return _bind_created_feature(context, result, feature)


@_register_handler
def part_create_box(
    context: OperationContext, values: Dict[str, Any]
) -> Dict[str, Any]:
    result, created_document = create_box_part_windows_with_handle(
        str(values["output"]),
        width_mm=float(values["width_mm"]),
        height_mm=float(values["height_mm"]),
        depth_mm=float(values["depth_mm"]),
        template=(
            str(values["template"]) if values.get("template") is not None else None
        ),
        overwrite=bool(values.get("overwrite", False)),
        app=context.app,
    )
    try:
        if context.documents is not None and result.get("ok"):
            if created_document is None:
                raise RuntimeError("SOLIDWORKS returned no document after creating a part")
            context.entry = context.documents.register(created_document)
            context.documents.set_current(context.entry, session_id=context.session_id)
            return _with_document(
                result, context.documents, context.entry, session_id=context.session_id
            )
    except Exception as exc:
        return preserve_save_finalization_failure(context.operation, result, exc, session_id=context.session_id)

    return result


@_register_handler
def feature_subtract_prepare(context, values):
    from .boolean_subtract_operations import run
    return run(context, values)


@_register_handler
def feature_subtract(context, values):
    from .boolean_subtract_operations import run
    return run(context, values)


# P7 is isolated from the common modeling implementation.
from ..reference_planes import OPERATIONS as _PLANE_OPERATIONS, WRITES as _PLANE_WRITES
from .reference_plane_operations import preflight_refusal as _plane_refusal, run as _plane_operation
for _plane_name in _PLANE_OPERATIONS:
    _HANDLERS[_plane_name.replace(".", "_").replace("-", "_")] = _plane_operation

_expected_handlers = {
    spec.handler for spec in OPERATION_CATALOG.values() if spec.handler is not None
}
if set(_HANDLERS) != _expected_handlers:
    raise RuntimeError("operation catalog and worker handlers differ")


def execute_operation(
    app: Any,
    operation: str,
    parameters: Dict[str, Any],
    *,
    documents: Optional[DocumentRegistry] = None,
    session_id: str = DEFAULT_SESSION_ID,
    document_id: Optional[str] = None,
    expected_update_stamp: Optional[int] = None,
    lease_id: Optional[str] = None,
) -> Dict[str, Any]:
    values = validate_operation_request(
        operation,
        parameters,
        document_id=document_id,
        expected_update_stamp=expected_update_stamp,
        lease_id=lease_id,
    )
    if operation == "document.export" and "stl_options" in values:
        if documents is None or not document_id or document_id == "active" or expected_update_stamp is None or not lease_id:
            raise ValueError("STL options require explicit document_id, expected_update_stamp and lease_id")
        from ..hosts.windows_stl_options import require_isolation
        require_isolation(app)
    spec = OPERATION_CATALOG[operation]
    if spec.handler is None:
        raise ValueError(f"operation belongs to the supervisor: {operation}")
    context = OperationContext(
        app, operation, documents, session_id, document_id, lease_id,
        expected_update_stamp=expected_update_stamp
    )
    from ..boolean_subtract import OPERATIONS as SUBTRACT_OPERATIONS
    if operation in ("assembly.targets.list", "assembly.targets.validate", *ASSEMBLY_MATE_OPERATIONS, *assembly_pose.OPERATIONS, *SUBTRACT_OPERATIONS):
        return _HANDLERS[spec.handler](context, values)
    registered_sketch = None
    if spec.selected_document and documents is not None:
        context.entry = documents.resolve(document_id, session_id=session_id)
        # B10 preparations are an immediate two-call transaction. Any intervening
        # selected-document operation (even a read or failed write) retires it.
        if getattr(context.entry, "subtract_ticket", None) is not None:
            context.entry.subtract_ticket.consumed = True
        if expected_update_stamp is not None:
            actual = documents.describe(
                context.entry, session_id=session_id, stamp_only=True
            ).get("update_stamp")
            if actual is None:
                raise DocumentUpdateStampUnavailable(
                    "the selected document does not expose GetUpdateStamp"
                )
            if actual != expected_update_stamp:
                conflict = DocumentUpdateConflict(
                    "the selected document changed: expected update stamp "
                    f"{expected_update_stamp}, found {actual}"
                )
                # This check precedes dispatch. A later conflict cannot prove zero writes.
                if operation in _PLANE_WRITES:
                    return _plane_refusal(operation, conflict)
                raise conflict
        if spec.lease_guarded:
            from .documents import DocumentLeaseConflict, DocumentLeaseNotFound

            try:
                documents.require_lease(
                    context.entry, session_id=session_id, lease_id=lease_id
                )
            except (DocumentLeaseConflict, DocumentLeaseNotFound) as exc:
                if operation in _PLANE_OPERATIONS:
                    return _plane_refusal(operation, exc)
                raise
        # Reject unknown document-local references before temporary activation.
        # A malformed target must not touch even the foreground selection.
        from .documents import FeatureNotFound, SketchNotFound
        try:
            if "sketch_id" in values:
                registered_sketch = documents.resolve_sketch(context.entry, values["sketch_id"])
            if operation == "feature.loft":
                documents.resolve_sketch(context.entry, values["end_sketch_id"])
            if operation in ("feature.sweep", "feature.sweep-cut"):
                documents.resolve_sketch(context.entry, values["path_sketch_id"])
            if "feature_id" in values:
                documents.resolve_feature(context.entry, values["feature_id"])
        except (FeatureNotFound, SketchNotFound) as exc:
            if operation in _PLANE_OPERATIONS:
                return _plane_refusal(operation, exc)
            raise

        if operation == "feature.set-mirror-seed-depth":
            documents.resolve_feature(context.entry, values["mirror_id"])
        if operation in ("drawing.standard-views", "drawing.bom.insert", *instance.HOLE_OPERATIONS):
            from .documents import DocumentLeaseConflict

            source = documents.resolve(values["source_document_id"], session_id=session_id)
            if source is context.entry:
                raise ValueError("a drawing cannot be its own source model")
            source_lease = documents.active_lease(source)
            if source_lease is not None and source_lease["session_id"] != session_id:
                raise DocumentLeaseConflict("the source model is leased by another session")
        if operation in ("feature.fillet", "feature.chamfer", "feature.linear-pattern", "feature.circular-pattern",
                         "feature.full-circle-pattern", "feature.shell"):
            from ..hosts.windows_feature_inspection import _state

            if context.entry.entities is None:
                raise RuntimeError("document entity registry is unavailable")
            state, _, _ = _state(app, context.entry.document)
            if operation == "feature.shell":
                from .shell_results import require_supported_shell_host

                require_supported_shell_host(app)
            context.entry.entities.resolve(
                values["entity_id"], kind="face" if operation in ("feature.shell", "feature.full-circle-pattern") else "edge",
                configuration=state["configuration"], update_stamp=state["update_stamp"],
            )
        if operation == "feature.fillet" and "second_entity_id" in values:
            context.entry.entities.resolve(values["second_entity_id"], kind="edge",
                                           configuration=state["configuration"], update_stamp=state["update_stamp"])
        if "dimension_id" in values:
            binding = documents.resolve_dimension(context.entry, values["dimension_id"])
            if operation == "dimension.set" and "from_distance_mm" in values:
                from .point_distances import set_distance
                return set_distance(context, binding, values, _with_document)
            if (binding.kind, binding.profile_kind) not in (
                ("diameter", "circle"),
                ("width", "rectangle"),
                ("height", "rectangle"),
            ):
                raise UnsupportedDimensionKind(
                    "unsupported native dimension/profile binding"
                )
    if operation == "feature.set-shell-thickness":
        from .shell_edits import preflight
        preflight(context, values)
    if operation == "feature.revolve":
        from ..hosts.windows_revolves import partial_revolve_refusal, preflight_120_revolve_windows

        bounds, axis, angle = (values[key] for key in ("expected_profile_mm", "axis_mm", "angle_deg"))
        refusal = None
        if not public_revolve_intent_supported(bounds, axis, angle):
            refusal = partial_revolve_refusal(bounds, axis, angle)
        elif angle == STANDARD_PLANE_REVOLVE_ANGLE and context.entry is not None:
            offset = offset_revolve_intent(bounds, axis, angle)
            options = {"offset_centerline": True} if offset else {}
            binding, refusal = preflight_120_revolve_windows(
                app=app, document=context.entry.document, sketch_feature=registered_sketch,
                expected_profile_mm=bounds, axis_mm=axis, **options)
            if refusal is None:
                if offset:
                    context.revolve_preflight_plane, context.revolve_preflight_axis = binding
                else:
                    context.revolve_preflight_plane = binding
        if refusal is not None:
            refusal["sketch_id"] = values["sketch_id"]
            if documents is not None and context.entry is not None:
                return _with_document(refusal, documents, context.entry, session_id=session_id)
            return refusal
    if operation == "assembly.add-component" and context.entry is not None:
        context.component_preflight = _component_insertion_guard(context)
        if context.component_preflight is None:
            return _with_document(
                {"ok": False, "action": operation, "error": {"type": "UnsupportedDocumentType",
                 "message": "component insertion requires an assembly document"}},
                documents, context.entry, session_id=session_id,
            )
    activation = (
        documents.temporarily_activate(context.entry)
        if spec.temporary_activation
        and documents is not None
        and context.entry is not None
        else nullcontext()
    )
    with activation as activation_warnings:
        result = _HANDLERS[spec.handler](context, values)
    if isinstance(activation_warnings, list) and activation_warnings:
        if operation == "feature.shell" and context.entry is not None and context.entry.shell_edit_binding is not None:
            context.entry.shell_edit_binding.consumed = True
        result.setdefault("warnings", []).extend(activation_warnings)
        if result.get("ok"):
            result["ok"] = False
            if operation == "assembly.add-component" and result.get("inserted"):
                result["mutation"] = {"attempted": True, "may_have_changed": True}
            if operation == "feature.fillet":
                result.pop("references", None)
            if operation in ("drawing.detail-create", "drawing.section-create", "drawing.detail-label-set"):
                result["verified"] = False
            result["error"] = {
                "type": "DocumentActivationFailed",
                "message": "operation completed but the previous foreground document could not be restored",
            }
    if (
        spec.temporary_activation
        and documents is not None
        and context.entry is not None
    ):
        try:
            return _with_document(result, documents, context.entry, session_id=session_id)
        except Exception as exc:
            if operation == "assembly.add-component":
                result["ok"] = False
                if result.get("inserted"):
                    result["mutation"] = {"attempted": True, "may_have_changed": True}
                result.setdefault("error", {"type": "DocumentRegistrationFailed", "message": str(exc)})
                result.setdefault("warnings", []).append(
                    {"code": "component-document-descriptor-unavailable", "message": str(exc)}
                )
                return result
            if operation == "feature.fillet":
                result["ok"] = False
                result.pop("references", None)
                result.setdefault("error", {"type": "DocumentRegistrationFailed", "message": str(exc)})
                result["cleanup_errors"].append({"stage": "describe-document", "error": str(exc)})
                return result
            if operation in instance.WRITE_OPERATIONS:
                result["ok"] = False
                result.setdefault("error", {"type": type(exc).__name__, "message": str(exc)})
                return result
            if operation in ("drawing.bom.insert", "drawing.bom.edit"):
                result["ok"] = False
                result.setdefault("error", {"type": type(exc).__name__, "message": str(exc)})
                result["cleanup_errors"].append(
                    {"stage": "describe-drawing", "error": {"type": type(exc).__name__, "message": str(exc)}}
                )
                return result
            if operation == "feature.mirror":
                return _mirror_finalization_failed(result, exc, "describe-document")
            if operation == "feature.set-shell-thickness":
                from .shell_edits import finalization_failed
                return finalization_failed(result, exc, "describe-document")
            if operation == "feature.shell":
                if context.entry.shell_edit_binding is not None:
                    context.entry.shell_edit_binding.consumed = True
                result["ok"] = False
                result.setdefault("error", {"type": type(exc).__name__, "message": str(exc)})
                result["cleanup_errors"].append({"stage": "describe-document", "error": str(exc)})
                return result
            if operation == "feature.sheet-metal-base-flange":
                return _sheet_metal_finalization_failure(result, exc, stage="describe-document")
            if operation == WELDMENT_OPERATION:
                return _weldment_finalization_failure(result, exc, stage="describe-document")
            if operation == "feature.loft":
                return _loft_finalization_failure(result, exc, stage="describe-document")
            if operation in ("feature.set-revolve-angle", "feature.set-chamfer-width"):
                result["ok"] = False
                result.setdefault("error", {"type": "DocumentRegistrationFailed", "message": str(exc)})
                result.setdefault("cleanup_error", str(exc))
                return result
            if operation == "feature.sweep":
                return preserve_sweep_failure(result, exc, stage="describe-document")
            if operation in ("document.save-as", "document.export"):
                return preserve_save_finalization_failure(operation, result, exc, session_id=session_id)
            if operation in ("drawing.detail-create", "drawing.section-create", "drawing.detail-label-set"):
                result.update(ok=False, verified=False, session_id=session_id)
                result["cleanup_errors"].append({"stage": "describe-drawing", "error": str(exc)})
                result.setdefault("error", {"type": "DocumentRegistrationFailed", "message": str(exc)})
                return result
            raise
    return result
