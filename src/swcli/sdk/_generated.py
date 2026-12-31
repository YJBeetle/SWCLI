"""Generated typed operation methods; regenerate from the public catalog."""
from __future__ import annotations

from typing import Dict, List, Literal, Optional, Protocol, Union, cast, overload
from . import models
from .runtime import JSONValue, Response, UNSET, Unset


class Dispatcher(Protocol):
    def _execute(self, operation: str, parameters: Optional[Dict[str, object]] = None, *, request_id: Optional[str] = None, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None) -> Response[JSONValue]: ...


class AssemblyMatesOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def list(self, *, concentric_reference: Union[models.AssemblyMatesListParametersConcentricReference, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.AssemblyMatesListResult]:
        """assembly.mates.list; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if concentric_reference is not UNSET:
            parameters['concentric_reference'] = concentric_reference
        return cast("Response[models.AssemblyMatesListResult]", self._client._execute('assembly.mates.list', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def targets(self, *, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.AssemblyMatesTargetsResult]:
        """assembly.mates.targets; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.AssemblyMatesTargetsResult]", self._client._execute('assembly.mates.targets', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def create(self, *, snapshot_id: str, kind: Literal['coincident', 'concentric', 'distance', 'angle', 'parallel'], fixed_face_index: int, floating_face_index: int, alignment: Union[Literal['aligned', 'anti-aligned'], Unset] = UNSET, distance_mm: Union[float, Unset] = UNSET, angle_deg: Union[float, Unset] = UNSET, reference_face_index: Union[int, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.AssemblyMatesCreateResult]:
        """assembly.mates.create; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['snapshot_id'] = snapshot_id
        parameters['kind'] = kind
        parameters['fixed_face_index'] = fixed_face_index
        parameters['floating_face_index'] = floating_face_index
        if alignment is not UNSET:
            parameters['alignment'] = alignment
        if distance_mm is not UNSET:
            parameters['distance_mm'] = distance_mm
        if angle_deg is not UNSET:
            parameters['angle_deg'] = angle_deg
        if reference_face_index is not UNSET:
            parameters['reference_face_index'] = reference_face_index
        return cast("Response[models.AssemblyMatesCreateResult]", self._client._execute('assembly.mates.create', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def edit(self, *, snapshot_id: str, mate_id: str, fixed_face_index: Union[int, Unset] = UNSET, floating_face_index: Union[int, Unset] = UNSET, distance_mm: Union[float, Unset] = UNSET, expected_distance_mm: Union[float, Unset] = UNSET, guide_mate_id: Union[str, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.AssemblyMatesEditResult]:
        """assembly.mates.edit; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['snapshot_id'] = snapshot_id
        parameters['mate_id'] = mate_id
        if fixed_face_index is not UNSET:
            parameters['fixed_face_index'] = fixed_face_index
        if floating_face_index is not UNSET:
            parameters['floating_face_index'] = floating_face_index
        if distance_mm is not UNSET:
            parameters['distance_mm'] = distance_mm
        if expected_distance_mm is not UNSET:
            parameters['expected_distance_mm'] = expected_distance_mm
        if guide_mate_id is not UNSET:
            parameters['guide_mate_id'] = guide_mate_id
        return cast("Response[models.AssemblyMatesEditResult]", self._client._execute('assembly.mates.edit', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def delete(self, *, snapshot_id: str, mate_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.AssemblyMatesDeleteResult]:
        """assembly.mates.delete; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['snapshot_id'] = snapshot_id
        parameters['mate_id'] = mate_id
        return cast("Response[models.AssemblyMatesDeleteResult]", self._client._execute('assembly.mates.delete', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def configurations(self, *, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.AssemblyMatesConfigurationsResult]:
        """assembly.mates.configurations; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.AssemblyMatesConfigurationsResult]", self._client._execute('assembly.mates.configurations', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def suppression_targets(self, *, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.AssemblyMatesSuppressionTargetsResult]:
        """assembly.mates.suppression-targets; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.AssemblyMatesSuppressionTargetsResult]", self._client._execute('assembly.mates.suppression-targets', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def suppress(self, *, snapshot_id: str, mate_id: str, configuration_name: str, configuration_id: int, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.AssemblyMatesSuppressResult]:
        """assembly.mates.suppress; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['snapshot_id'] = snapshot_id
        parameters['mate_id'] = mate_id
        parameters['configuration_name'] = configuration_name
        parameters['configuration_id'] = configuration_id
        return cast("Response[models.AssemblyMatesSuppressResult]", self._client._execute('assembly.mates.suppress', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class AssemblyPoseOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def preview(self, *, target: str, profile: Union[Literal['axial-z-v1', 'eccentric-x-v1'], Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.AssemblyPosePreviewResult]:
        """assembly.pose.preview; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['target'] = target
        if profile is not UNSET:
            parameters['profile'] = profile
        return cast("Response[models.AssemblyPosePreviewResult]", self._client._execute('assembly.pose.preview', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def move(self, *, target: str, snapshot_id: str, profile: Union[Literal['axial-z-v1', 'eccentric-x-v1'], Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.AssemblyPoseMoveResult]:
        """assembly.pose.move; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['target'] = target
        parameters['snapshot_id'] = snapshot_id
        if profile is not UNSET:
            parameters['profile'] = profile
        return cast("Response[models.AssemblyPoseMoveResult]", self._client._execute('assembly.pose.move', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class AssemblyTargetsOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def list(self, *, components: List[str], document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.AssemblyTargetsListResult]:
        """assembly.targets.list; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['components'] = components
        return cast("Response[models.AssemblyTargetsListResult]", self._client._execute('assembly.targets.list', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def validate(self, *, snapshot_id: str, target_ids: List[str], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.AssemblyTargetsValidateResult]:
        """assembly.targets.validate; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['snapshot_id'] = snapshot_id
        parameters['target_ids'] = target_ids
        return cast("Response[models.AssemblyTargetsValidateResult]", self._client._execute('assembly.targets.validate', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class DocumentLeaseOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def acquire(self, *, ttl_seconds: Union[float, Unset] = UNSET, document_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentLeaseAcquireResult]:
        """document.lease.acquire; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if ttl_seconds is not UNSET:
            parameters['ttl_seconds'] = ttl_seconds
        return cast("Response[models.DocumentLeaseAcquireResult]", self._client._execute('document.lease.acquire', parameters, request_id=request_id, document_id=document_id))


    def status(self, *, document_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentLeaseStatusResult]:
        """document.lease.status; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentLeaseStatusResult]", self._client._execute('document.lease.status', parameters, request_id=request_id, document_id=document_id))


    def renew(self, *, ttl_seconds: Union[float, Unset] = UNSET, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentLeaseRenewResult]:
        """document.lease.renew; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if ttl_seconds is not UNSET:
            parameters['ttl_seconds'] = ttl_seconds
        return cast("Response[models.DocumentLeaseRenewResult]", self._client._execute('document.lease.renew', parameters, request_id=request_id, lease_id=lease_id))


    def release(self, *, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentLeaseReleaseResult]:
        """document.lease.release; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentLeaseReleaseResult]", self._client._execute('document.lease.release', parameters, request_id=request_id, lease_id=lease_id))


class DrawingBomOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def list(self, *, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DrawingBomListResult]:
        """drawing.bom.list; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DrawingBomListResult]", self._client._execute('drawing.bom.list', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def edit(self, *, table_name: str, row: int, column: int, expected_text: str, replacement: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingBomEditResult]:
        """drawing.bom.edit; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['table_name'] = table_name
        parameters['row'] = row
        parameters['column'] = column
        parameters['expected_text'] = expected_text
        parameters['replacement'] = replacement
        return cast("Response[models.DrawingBomEditResult]", self._client._execute('drawing.bom.edit', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def insert(self, *, source_document_id: str, view_name: str, configuration: str, template: str, x_mm: float, y_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingBomInsertResult]:
        """drawing.bom.insert; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['source_document_id'] = source_document_id
        parameters['view_name'] = view_name
        parameters['configuration'] = configuration
        parameters['template'] = template
        parameters['x_mm'] = x_mm
        parameters['y_mm'] = y_mm
        return cast("Response[models.DrawingBomInsertResult]", self._client._execute('drawing.bom.insert', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class DrawingDimensionOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def preflight(self, *, source_document_id: str, source_update_stamp: int, entity_id: str, configuration: str, sheet: str, view: str, x_mm: float, y_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingDimensionPreflightResult]:
        """drawing.dimension.preflight; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['source_document_id'] = source_document_id
        parameters['source_update_stamp'] = source_update_stamp
        parameters['entity_id'] = entity_id
        parameters['configuration'] = configuration
        parameters['sheet'] = sheet
        parameters['view'] = view
        parameters['x_mm'] = x_mm
        parameters['y_mm'] = y_mm
        return cast("Response[models.DrawingDimensionPreflightResult]", self._client._execute('drawing.dimension.preflight', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def create(self, *, source_document_id: str, source_update_stamp: int, entity_id: str, configuration: str, sheet: str, view: str, x_mm: float, y_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingDimensionCreateResult]:
        """drawing.dimension.create; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['source_document_id'] = source_document_id
        parameters['source_update_stamp'] = source_update_stamp
        parameters['entity_id'] = entity_id
        parameters['configuration'] = configuration
        parameters['sheet'] = sheet
        parameters['view'] = view
        parameters['x_mm'] = x_mm
        parameters['y_mm'] = y_mm
        return cast("Response[models.DrawingDimensionCreateResult]", self._client._execute('drawing.dimension.create', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class DrawingHoleTableOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def inspect(self, *, sheet: str, parent_view: str, configuration: str, source_document_id: str, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DrawingHoleTableInspectResult]:
        """drawing.hole-table.inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        parameters['parent_view'] = parent_view
        parameters['configuration'] = configuration
        parameters['source_document_id'] = source_document_id
        return cast("Response[models.DrawingHoleTableInspectResult]", self._client._execute('drawing.hole-table.inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def insert(self, *, sheet: str, parent_view: str, configuration: str, source_document_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingHoleTableInsertResult]:
        """drawing.hole-table.insert; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        parameters['parent_view'] = parent_view
        parameters['configuration'] = configuration
        parameters['source_document_id'] = source_document_id
        return cast("Response[models.DrawingHoleTableInsertResult]", self._client._execute('drawing.hole-table.insert', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class DrawingProjectedViewOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def inspect(self, *, source_document_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingProjectedViewInspectResult]:
        """drawing.projected-view.inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['source_document_id'] = source_document_id
        return cast("Response[models.DrawingProjectedViewInspectResult]", self._client._execute('drawing.projected-view.inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def create(self, *, source_document_id: str, snapshot_id: str, sheet: str, parent_view: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingProjectedViewCreateResult]:
        """drawing.projected-view.create; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['source_document_id'] = source_document_id
        parameters['snapshot_id'] = snapshot_id
        parameters['sheet'] = sheet
        parameters['parent_view'] = parent_view
        return cast("Response[models.DrawingProjectedViewCreateResult]", self._client._execute('drawing.projected-view.create', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class DrawingRevisionTableOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def inspect(self, *, sheet: str, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DrawingRevisionTableInspectResult]:
        """drawing.revision-table.inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        return cast("Response[models.DrawingRevisionTableInspectResult]", self._client._execute('drawing.revision-table.inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def insert(self, *, sheet: str, template: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingRevisionTableInsertResult]:
        """drawing.revision-table.insert; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        parameters['template'] = template
        return cast("Response[models.DrawingRevisionTableInsertResult]", self._client._execute('drawing.revision-table.insert', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def edit(self, *, sheet: str, expected_text: str, replacement: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingRevisionTableEditResult]:
        """drawing.revision-table.edit; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        parameters['expected_text'] = expected_text
        parameters['replacement'] = replacement
        return cast("Response[models.DrawingRevisionTableEditResult]", self._client._execute('drawing.revision-table.edit', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def print_pdf(self, *, sheet: str, output: str, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DrawingRevisionTablePrintPdfResult]:
        """drawing.revision-table.print-pdf; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        parameters['output'] = output
        return cast("Response[models.DrawingRevisionTablePrintPdfResult]", self._client._execute('drawing.revision-table.print-pdf', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class DrawingSheetOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def list(self, *, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.DrawingSheetListResult]:
        """drawing.sheet.list; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DrawingSheetListResult]", self._client._execute('drawing.sheet.list', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def current(self, *, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.DrawingSheetCurrentResult]:
        """drawing.sheet.current; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DrawingSheetCurrentResult]", self._client._execute('drawing.sheet.current', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def activate(self, *, sheet: str, expected_current_sheet: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingSheetActivateResult]:
        """drawing.sheet.activate; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        parameters['expected_current_sheet'] = expected_current_sheet
        return cast("Response[models.DrawingSheetActivateResult]", self._client._execute('drawing.sheet.activate', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def edit_inspect(self, *, allow_modified_read_only: Union[bool, Unset] = UNSET, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.DrawingSheetEditInspectResult]:
        """drawing.sheet.edit-inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if allow_modified_read_only is not UNSET:
            parameters['allow_modified_read_only'] = allow_modified_read_only
        return cast("Response[models.DrawingSheetEditInspectResult]", self._client._execute('drawing.sheet.edit-inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def rename(self, *, expected_sheets: List[models.DrawingSheetEditInspectResultSheetsItem], expected_current_sheet_id: int, sheet_id: int, expected_name: str, new_name: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingSheetRenameResult]:
        """drawing.sheet.rename; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['expected_sheets'] = expected_sheets
        parameters['expected_current_sheet_id'] = expected_current_sheet_id
        parameters['sheet_id'] = sheet_id
        parameters['expected_name'] = expected_name
        parameters['new_name'] = new_name
        return cast("Response[models.DrawingSheetRenameResult]", self._client._execute('drawing.sheet.rename', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def reorder(self, *, expected_sheets: List[models.DrawingSheetEditInspectResultSheetsItem], expected_current_sheet_id: int, order: List[int], source_sha256: Union[str, Unset] = UNSET, rebuild_sheets: Union[bool, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingSheetReorderResult]:
        """drawing.sheet.reorder; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['expected_sheets'] = expected_sheets
        parameters['expected_current_sheet_id'] = expected_current_sheet_id
        parameters['order'] = order
        if source_sha256 is not UNSET:
            parameters['source_sha256'] = source_sha256
        if rebuild_sheets is not UNSET:
            parameters['rebuild_sheets'] = rebuild_sheets
        return cast("Response[models.DrawingSheetReorderResult]", self._client._execute('drawing.sheet.reorder', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class DrawingViewOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def insert(self, *, source_document_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingViewInsertResult]:
        """drawing.view.insert; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['source_document_id'] = source_document_id
        return cast("Response[models.DrawingViewInsertResult]", self._client._execute('drawing.view.insert', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def position(self, *, source_document_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingViewPositionResult]:
        """drawing.view.position; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['source_document_id'] = source_document_id
        return cast("Response[models.DrawingViewPositionResult]", self._client._execute('drawing.view.position', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def move(self, *, source_document_id: str, snapshot_id: str, sheet: str, view: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingViewMoveResult]:
        """drawing.view.move; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['source_document_id'] = source_document_id
        parameters['snapshot_id'] = snapshot_id
        parameters['sheet'] = sheet
        parameters['view'] = view
        return cast("Response[models.DrawingViewMoveResult]", self._client._execute('drawing.view.move', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def scale(self, *, source_document_id: str, snapshot_id: str, sheet: str, view: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingViewScaleResult]:
        """drawing.view.scale; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['source_document_id'] = source_document_id
        parameters['snapshot_id'] = snapshot_id
        parameters['sheet'] = sheet
        parameters['view'] = view
        return cast("Response[models.DrawingViewScaleResult]", self._client._execute('drawing.view.scale', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class AssemblyOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client
        self.mates = AssemblyMatesOperations(client)
        self.pose = AssemblyPoseOperations(client)
        self.targets = AssemblyTargetsOperations(client)

    def add_component(self, *, path: str, configuration: Union[str, Unset] = UNSET, x_mm: Union[float, Unset] = UNSET, y_mm: Union[float, Unset] = UNSET, z_mm: Union[float, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.AssemblyAddComponentResult]:
        """assembly.add-component; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['path'] = path
        if configuration is not UNSET:
            parameters['configuration'] = configuration
        if x_mm is not UNSET:
            parameters['x_mm'] = x_mm
        if y_mm is not UNSET:
            parameters['y_mm'] = y_mm
        if z_mm is not UNSET:
            parameters['z_mm'] = z_mm
        return cast("Response[models.AssemblyAddComponentResult]", self._client._execute('assembly.add-component', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def reference_snapshot(self, *, nested: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.AssemblyReferenceSnapshotResult]:
        """assembly.reference-snapshot; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if nested is not UNSET:
            parameters['nested'] = nested
        return cast("Response[models.AssemblyReferenceSnapshotResult]", self._client._execute('assembly.reference-snapshot', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def reference_compare(self, *, reference: str, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.AssemblyReferenceCompareResult]:
        """assembly.reference-compare; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['reference'] = reference
        return cast("Response[models.AssemblyReferenceCompareResult]", self._client._execute('assembly.reference-compare', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def scan_preflight(self, *, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.AssemblyScanPreflightResult]:
        """assembly.scan-preflight; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.AssemblyScanPreflightResult]", self._client._execute('assembly.scan-preflight', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def scan_cylinders(self, *, part_document_id: str, part_update_stamp: int, angles_deg: List[float], transition_divisions: Union[int, Unset] = UNSET, moving_part_document_id: Union[str, Unset] = UNSET, moving_part_update_stamp: Union[int, Unset] = UNSET, rotation_axis: Union[List[float], Unset] = UNSET, pivot_mm: Union[List[float], Unset] = UNSET, phase_deg: Union[float, Unset] = UNSET, fixed_component: Union[str, Unset] = UNSET, moving_component: Union[str, Unset] = UNSET, follower_axis: Union[List[float], Unset] = UNSET, follower_pivot_mm: Union[List[float], Unset] = UNSET, follower_ratio: Union[float, Unset] = UNSET, follower_phase_deg: Union[float, Unset] = UNSET, measure_gap: Union[bool, Unset] = UNSET, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.AssemblyScanCylindersResult]:
        """assembly.scan-cylinders; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['part_document_id'] = part_document_id
        parameters['part_update_stamp'] = part_update_stamp
        parameters['angles_deg'] = angles_deg
        if transition_divisions is not UNSET:
            parameters['transition_divisions'] = transition_divisions
        if moving_part_document_id is not UNSET:
            parameters['moving_part_document_id'] = moving_part_document_id
        if moving_part_update_stamp is not UNSET:
            parameters['moving_part_update_stamp'] = moving_part_update_stamp
        if rotation_axis is not UNSET:
            parameters['rotation_axis'] = rotation_axis
        if pivot_mm is not UNSET:
            parameters['pivot_mm'] = pivot_mm
        if phase_deg is not UNSET:
            parameters['phase_deg'] = phase_deg
        if fixed_component is not UNSET:
            parameters['fixed_component'] = fixed_component
        if moving_component is not UNSET:
            parameters['moving_component'] = moving_component
        if follower_axis is not UNSET:
            parameters['follower_axis'] = follower_axis
        if follower_pivot_mm is not UNSET:
            parameters['follower_pivot_mm'] = follower_pivot_mm
        if follower_ratio is not UNSET:
            parameters['follower_ratio'] = follower_ratio
        if follower_phase_deg is not UNSET:
            parameters['follower_phase_deg'] = follower_phase_deg
        if measure_gap is not UNSET:
            parameters['measure_gap'] = measure_gap
        return cast("Response[models.AssemblyScanCylindersResult]", self._client._execute('assembly.scan-cylinders', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def scan_solids(self, *, part_document_id: str, part_update_stamp: int, angles_deg: List[float], moving_part_document_id: str, moving_part_update_stamp: int, fixed_component: str, moving_component: str, transition_divisions: Union[int, Unset] = UNSET, instance_body_info: Union[List[Literal[0, 1]], Unset] = UNSET, instance_configurations: Union[List[str], Unset] = UNSET, peer_component: Union[str, Unset] = UNSET, selected_pair_only: Union[Literal[True], Unset] = UNSET, snapshot_pose: Union[Literal[True], Unset] = UNSET, trace_interference_faces: Union[bool, Unset] = UNSET, interference_faces: Union[bool, Unset] = UNSET, interference_details: Union[bool, Unset] = UNSET, moving_translation_schedule_mm: Union[List[List[float]], Unset] = UNSET, follower_schedule_deg: Union[List[float], Unset] = UNSET, observe_distance: Union[bool, Unset] = UNSET, moving_translation_mm: Union[List[float], Unset] = UNSET, rotation_axis: Union[List[float], Unset] = UNSET, pivot_mm: Union[List[float], Unset] = UNSET, phase_deg: Union[float, Unset] = UNSET, follower_axis: Union[List[float], Unset] = UNSET, follower_pivot_mm: Union[List[float], Unset] = UNSET, follower_ratio: Union[float, Unset] = UNSET, follower_phase_deg: Union[float, Unset] = UNSET, driver_gear: Union[models.AssemblyScanSolidsParametersDriverGear, Unset] = UNSET, follower_gear: Union[models.AssemblyScanSolidsParametersDriverGear, Unset] = UNSET, adaptive_depth: Union[int, Unset] = UNSET, follower_offset_mm: Union[float, Unset] = UNSET, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.AssemblyScanSolidsResult]:
        """assembly.scan-solids; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['part_document_id'] = part_document_id
        parameters['part_update_stamp'] = part_update_stamp
        parameters['angles_deg'] = angles_deg
        parameters['moving_part_document_id'] = moving_part_document_id
        parameters['moving_part_update_stamp'] = moving_part_update_stamp
        parameters['fixed_component'] = fixed_component
        parameters['moving_component'] = moving_component
        if transition_divisions is not UNSET:
            parameters['transition_divisions'] = transition_divisions
        if instance_body_info is not UNSET:
            parameters['instance_body_info'] = instance_body_info
        if instance_configurations is not UNSET:
            parameters['instance_configurations'] = instance_configurations
        if peer_component is not UNSET:
            parameters['peer_component'] = peer_component
        if selected_pair_only is not UNSET:
            parameters['selected_pair_only'] = selected_pair_only
        if snapshot_pose is not UNSET:
            parameters['snapshot_pose'] = snapshot_pose
        if trace_interference_faces is not UNSET:
            parameters['trace_interference_faces'] = trace_interference_faces
        if interference_faces is not UNSET:
            parameters['interference_faces'] = interference_faces
        if interference_details is not UNSET:
            parameters['interference_details'] = interference_details
        if moving_translation_schedule_mm is not UNSET:
            parameters['moving_translation_schedule_mm'] = moving_translation_schedule_mm
        if follower_schedule_deg is not UNSET:
            parameters['follower_schedule_deg'] = follower_schedule_deg
        if observe_distance is not UNSET:
            parameters['observe_distance'] = observe_distance
        if moving_translation_mm is not UNSET:
            parameters['moving_translation_mm'] = moving_translation_mm
        if rotation_axis is not UNSET:
            parameters['rotation_axis'] = rotation_axis
        if pivot_mm is not UNSET:
            parameters['pivot_mm'] = pivot_mm
        if phase_deg is not UNSET:
            parameters['phase_deg'] = phase_deg
        if follower_axis is not UNSET:
            parameters['follower_axis'] = follower_axis
        if follower_pivot_mm is not UNSET:
            parameters['follower_pivot_mm'] = follower_pivot_mm
        if follower_ratio is not UNSET:
            parameters['follower_ratio'] = follower_ratio
        if follower_phase_deg is not UNSET:
            parameters['follower_phase_deg'] = follower_phase_deg
        if driver_gear is not UNSET:
            parameters['driver_gear'] = driver_gear
        if follower_gear is not UNSET:
            parameters['follower_gear'] = follower_gear
        if adaptive_depth is not UNSET:
            parameters['adaptive_depth'] = adaptive_depth
        if follower_offset_mm is not UNSET:
            parameters['follower_offset_mm'] = follower_offset_mm
        return cast("Response[models.AssemblyScanSolidsResult]", self._client._execute('assembly.scan-solids', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


class DaemonOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def health(self, *, request_id: Optional[str] = None) -> Response[models.DaemonHealthResult]:
        """daemon.health; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DaemonHealthResult]", self._client._execute('daemon.health', parameters, request_id=request_id))


    def runtime_status(self, *, request_id: Optional[str] = None) -> Response[models.DaemonRuntimeStatusResult]:
        """daemon.runtime-status; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DaemonRuntimeStatusResult]", self._client._execute('daemon.runtime-status', parameters, request_id=request_id))


    def capabilities(self, *, include_schemas: Union[bool, Unset] = UNSET, operation: Union[str, Unset] = UNSET, request_id: Optional[str] = None) -> Response[models.DaemonCapabilitiesResult]:
        """daemon.capabilities; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if include_schemas is not UNSET:
            parameters['include_schemas'] = include_schemas
        if operation is not UNSET:
            parameters['operation'] = operation
        return cast("Response[models.DaemonCapabilitiesResult]", self._client._execute('daemon.capabilities', parameters, request_id=request_id))


    def shutdown(self, *, request_id: Optional[str] = None) -> Response[models.DaemonShutdownResult]:
        """daemon.shutdown; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DaemonShutdownResult]", self._client._execute('daemon.shutdown', parameters, request_id=request_id))


class DimensionOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def set_circle_position(self, *, sketch_id: str, axis: Literal['x', 'y'], value_mm: float, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DimensionSetCirclePositionResult]:
        """dimension.set-circle-position; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['axis'] = axis
        parameters['value_mm'] = value_mm
        return cast("Response[models.DimensionSetCirclePositionResult]", self._client._execute('dimension.set-circle-position', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def discover_circle_position(self, *, sketch_id: str, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.DimensionDiscoverCirclePositionResult]:
        """dimension.discover-circle-position; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        return cast("Response[models.DimensionDiscoverCirclePositionResult]", self._client._execute('dimension.discover-circle-position', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def discover_diameter(self, *, sketch_id: str, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DimensionDiscoverDiameterResult]:
        """dimension.discover-diameter; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        return cast("Response[models.DimensionDiscoverDiameterResult]", self._client._execute('dimension.discover-diameter', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def discover_rectangle(self, *, sketch_id: str, width_only: Union[bool, Unset] = UNSET, target_width_mm: Union[float, Unset] = UNSET, target_height_mm: Union[float, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DimensionDiscoverRectangleResult]:
        """dimension.discover-rectangle; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        if width_only is not UNSET:
            parameters['width_only'] = width_only
        if target_width_mm is not UNSET:
            parameters['target_width_mm'] = target_width_mm
        if target_height_mm is not UNSET:
            parameters['target_height_mm'] = target_height_mm
        return cast("Response[models.DimensionDiscoverRectangleResult]", self._client._execute('dimension.discover-rectangle', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def inspect(self, *, dimension_id: str, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DimensionInspectResult]:
        """dimension.inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['dimension_id'] = dimension_id
        return cast("Response[models.DimensionInspectResult]", self._client._execute('dimension.inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def set(self, *, dimension_id: str, value_mm: float, from_distance_mm: Union[float, Unset] = UNSET, height_anchor: Union[Literal['bottom', 'top', 'center'], Unset] = UNSET, width_anchor: Union[Literal['left', 'right', 'center'], Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DimensionSetResult]:
        """dimension.set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['dimension_id'] = dimension_id
        parameters['value_mm'] = value_mm
        if from_distance_mm is not UNSET:
            parameters['from_distance_mm'] = from_distance_mm
        if height_anchor is not UNSET:
            parameters['height_anchor'] = height_anchor
        if width_anchor is not UNSET:
            parameters['width_anchor'] = width_anchor
        return cast("Response[models.DimensionSetResult]", self._client._execute('dimension.set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class DocumentOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client
        self.lease = DocumentLeaseOperations(client)

    def create(self, *, type: Union[Literal['part', 'assembly', 'drawing'], Unset] = UNSET, template: Union[str, Unset] = UNSET, projection: Union[Literal['first-angle', 'third-angle'], Unset] = UNSET, request_id: Optional[str] = None) -> Response[models.DocumentCreateResult]:
        """document.create; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if type is not UNSET:
            parameters['type'] = type
        if template is not UNSET:
            parameters['template'] = template
        if projection is not UNSET:
            parameters['projection'] = projection
        return cast("Response[models.DocumentCreateResult]", self._client._execute('document.create', parameters, request_id=request_id))


    def open(self, *, path: str, read_only: Union[bool, Unset] = UNSET, configuration: Union[str, Unset] = UNSET, mode: Union[Literal['resolved', 'lightweight', 'large-design-review', 'detailing', 'quick-view'], Unset] = UNSET, explain_load: Union[bool, Unset] = UNSET, load_hidden_components: Union[bool, Unset] = UNSET, use_speedpak: Union[bool, Unset] = UNSET, use_large_assembly_settings: Union[bool, Unset] = UNSET, request_id: Optional[str] = None) -> Response[models.DocumentOpenResult]:
        """document.open; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['path'] = path
        if read_only is not UNSET:
            parameters['read_only'] = read_only
        if configuration is not UNSET:
            parameters['configuration'] = configuration
        if mode is not UNSET:
            parameters['mode'] = mode
        if explain_load is not UNSET:
            parameters['explain_load'] = explain_load
        if load_hidden_components is not UNSET:
            parameters['load_hidden_components'] = load_hidden_components
        if use_speedpak is not UNSET:
            parameters['use_speedpak'] = use_speedpak
        if use_large_assembly_settings is not UNSET:
            parameters['use_large_assembly_settings'] = use_large_assembly_settings
        return cast("Response[models.DocumentOpenResult]", self._client._execute('document.open', parameters, request_id=request_id))


    def list(self, *, request_id: Optional[str] = None) -> Response[models.DocumentListResult]:
        """document.list; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentListResult]", self._client._execute('document.list', parameters, request_id=request_id))


    def use(self, *, document_id: str, request_id: Optional[str] = None) -> Response[models.DocumentUseResult]:
        """document.use; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentUseResult]", self._client._execute('document.use', parameters, request_id=request_id, document_id=document_id))


    def inspect(self, *, detail: Union[Literal['summary', 'structure'], Unset] = UNSET, max_features: Union[int, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentInspectResult]:
        """document.inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if detail is not UNSET:
            parameters['detail'] = detail
        if max_features is not UNSET:
            parameters['max_features'] = max_features
        return cast("Response[models.DocumentInspectResult]", self._client._execute('document.inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def properties(self, *, name: Union[str, Unset] = UNSET, configuration: Union[str, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentPropertiesResult]:
        """document.properties; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if name is not UNSET:
            parameters['name'] = name
        if configuration is not UNSET:
            parameters['configuration'] = configuration
        return cast("Response[models.DocumentPropertiesResult]", self._client._execute('document.properties', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def property_summary(self, *, name: Union[str, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentPropertySummaryResult]:
        """document.property-summary; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if name is not UNSET:
            parameters['name'] = name
        return cast("Response[models.DocumentPropertySummaryResult]", self._client._execute('document.property-summary', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def property_add(self, *, name: str, value: str, configuration: Union[str, Unset] = UNSET, type: Union[Literal['integer', 'double', 'yes-no', 'text', 'date'], Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentPropertyAddResult]:
        """document.property-add; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['name'] = name
        parameters['value'] = value
        if configuration is not UNSET:
            parameters['configuration'] = configuration
        if type is not UNSET:
            parameters['type'] = type
        return cast("Response[models.DocumentPropertyAddResult]", self._client._execute('document.property-add', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def property_set(self, *, name: str, value: str, configuration: Union[str, Unset] = UNSET, expected_value: Union[str, Unset] = UNSET, expected_type: Union[Literal['text'], Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentPropertySetResult]:
        """document.property-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['name'] = name
        parameters['value'] = value
        if configuration is not UNSET:
            parameters['configuration'] = configuration
        if expected_value is not UNSET:
            parameters['expected_value'] = expected_value
        if expected_type is not UNSET:
            parameters['expected_type'] = expected_type
        return cast("Response[models.DocumentPropertySetResult]", self._client._execute('document.property-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def property_delete(self, *, name: str, configuration: Union[str, Unset] = UNSET, expected_value: Union[str, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentPropertyDeleteResult]:
        """document.property-delete; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['name'] = name
        if configuration is not UNSET:
            parameters['configuration'] = configuration
        if expected_value is not UNSET:
            parameters['expected_value'] = expected_value
        return cast("Response[models.DocumentPropertyDeleteResult]", self._client._execute('document.property-delete', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def font_scopes(self, *, include_linear: Union[bool, Unset] = UNSET, include_general_table: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentFontScopesResult]:
        """document.font-scopes; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if include_linear is not UNSET:
            parameters['include_linear'] = include_linear
        if include_general_table is not UNSET:
            parameters['include_general_table'] = include_general_table
        return cast("Response[models.DocumentFontScopesResult]", self._client._execute('document.font-scopes', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def font_scope_set(self, *, scope: Literal['dimensions', 'notes', 'tables', 'general_table', 'linear'], field: Literal['typeface', 'height_mm', 'height_points', 'bold', 'italic', 'underline', 'strikeout'], value: Union[str, bool, float], expected_fonts: models.DocumentFontScopesResultFonts, expected_general_table: Union[models.DocumentFontScopesResultFontsDimensions, Unset] = UNSET, expected_linear: Union[models.DocumentFontScopesResultFontsDimensions, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentFontScopeSetResult]:
        """document.font-scope-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['scope'] = scope
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_fonts'] = expected_fonts
        if expected_general_table is not UNSET:
            parameters['expected_general_table'] = expected_general_table
        if expected_linear is not UNSET:
            parameters['expected_linear'] = expected_linear
        return cast("Response[models.DocumentFontScopeSetResult]", self._client._execute('document.font-scope-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def line_font(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentLineFontResult]:
        """document.line-font; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentLineFontResult]", self._client._execute('document.line-font', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def line_font_set(self, *, field: Literal['visible_edges.style', 'visible_edges.weight', 'hidden_edges.style', 'hidden_edges.weight'], value: int, expected_options: Dict[str, JSONValue], document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentLineFontSetResult]:
        """document.line-font-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_options'] = expected_options
        return cast("Response[models.DocumentLineFontSetResult]", self._client._execute('document.line-font-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def image_quality(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentImageQualityResult]:
        """document.image-quality; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentImageQualityResult]", self._client._execute('document.image-quality', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    @overload
    def image_quality_set(self, *, field: Literal['shaded_mode'], value: Literal['coarse', 'fine'], expected_quality: models.DocumentImageQualityResultQuality, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentImageQualitySetResult]: ...

    @overload
    def image_quality_set(self, *, field: Literal['shaded_deviation_mm'], value: float, expected_quality: models.DocumentImageQualityResultQuality, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentImageQualitySetResult]: ...

    @overload
    def image_quality_set(self, *, field: Literal['optimize_edge_length'], value: bool, expected_quality: models.DocumentImageQualityResultQuality, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentImageQualitySetResult]: ...

    def image_quality_set(self, *, field: Literal['shaded_mode', 'shaded_deviation_mm', 'optimize_edge_length'], value: Union[str, float, bool], expected_quality: models.DocumentImageQualityResultQuality, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentImageQualitySetResult]:
        """document.image-quality-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_quality'] = expected_quality
        return cast("Response[models.DocumentImageQualitySetResult]", self._client._execute('document.image-quality-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def table_options(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentTableOptionsResult]:
        """document.table-options; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentTableOptionsResult]", self._client._execute('document.table-options', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def table_option_set(self, *, field: Literal['all.use_template_settings', 'bom.box_border', 'bom.grid_border', 'general.box_border', 'general.grid_border'], value: Union[str, bool], expected_options: Dict[str, JSONValue], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentTableOptionSetResult]:
        """document.table-option-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_options'] = expected_options
        return cast("Response[models.DocumentTableOptionSetResult]", self._client._execute('document.table-option-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def hole_table_options(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentHoleTableOptionsResult]:
        """document.hole-table-options; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentHoleTableOptionsResult]", self._client._execute('document.hole-table-options', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def hole_table_option_set(self, *, field: Literal['hole.box_border', 'hole.grid_border'], value: Literal['thin', 'normal', 'thick'], expected_options: Dict[str, JSONValue], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentHoleTableOptionSetResult]:
        """document.hole-table-option-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_options'] = expected_options
        return cast("Response[models.DocumentHoleTableOptionSetResult]", self._client._execute('document.hole-table-option-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def annotation_options(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentAnnotationOptionsResult]:
        """document.annotation-options; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentAnnotationOptionsResult]", self._client._execute('document.annotation-options', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def annotation_option_set(self, *, field: Literal['arrow.edge_vertex', 'arrow.face_surface', 'arrow.unattached', 'bent_leader.enabled', 'bent_leader.length_mm', 'zero.leading', 'zero.trailing'], value: Union[str, bool, float], expected_value: Union[str, bool, float], document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentAnnotationOptionSetResult]:
        """document.annotation-option-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_value'] = expected_value
        return cast("Response[models.DocumentAnnotationOptionSetResult]", self._client._execute('document.annotation-option-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def detailing_options(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDetailingOptionsResult]:
        """document.detailing-options; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentDetailingOptionsResult]", self._client._execute('document.detailing-options', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def detailing_option_set(self, *, field: Literal['auto_center_marks.part_holes', 'auto_center_marks.part_fillets'], value: bool, expected_options: Dict[str, JSONValue], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDetailingOptionSetResult]:
        """document.detailing-option-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_options'] = expected_options
        return cast("Response[models.DocumentDetailingOptionSetResult]", self._client._execute('document.detailing-option-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def detailing_line_options(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDetailingLineOptionsResult]:
        """document.detailing-line-options; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentDetailingLineOptionsResult]", self._client._execute('document.detailing-line-options', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def detailing_line_option_set(self, *, field: Literal['auto_center_lines.enabled', 'auto_center_marks.hole_pattern_connection_lines'], value: bool, expected_options: Dict[str, JSONValue], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDetailingLineOptionSetResult]:
        """document.detailing-line-option-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_options'] = expected_options
        return cast("Response[models.DocumentDetailingLineOptionSetResult]", self._client._execute('document.detailing-line-option-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def detailing_part_slot_options(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDetailingPartSlotOptionsResult]:
        """document.detailing-part-slot-options; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentDetailingPartSlotOptionsResult]", self._client._execute('document.detailing-part-slot-options', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def detailing_part_slot_option_set(self, *, field: Literal['auto_center_marks.part_slots'], value: bool, expected_options: Dict[str, JSONValue], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDetailingPartSlotOptionSetResult]:
        """document.detailing-part-slot-option-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_options'] = expected_options
        return cast("Response[models.DocumentDetailingPartSlotOptionSetResult]", self._client._execute('document.detailing-part-slot-option-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def detailing_assembly_option_set(self, *, field: Literal['auto_center_marks.assembly_holes', 'auto_center_marks.assembly_fillets', 'auto_center_marks.assembly_slots'], value: bool, expected_options: Dict[str, JSONValue], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDetailingAssemblyOptionSetResult]:
        """document.detailing-assembly-option-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_options'] = expected_options
        return cast("Response[models.DocumentDetailingAssemblyOptionSetResult]", self._client._execute('document.detailing-assembly-option-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def tolerances(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentTolerancesResult]:
        """document.tolerances; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentTolerancesResult]", self._client._execute('document.tolerances', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def tolerance_set(self, *, field: Literal['linear.type', 'linear.precision'], value: str, expected_options: Dict[str, JSONValue], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentToleranceSetResult]:
        """document.tolerance-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_options'] = expected_options
        return cast("Response[models.DocumentToleranceSetResult]", self._client._execute('document.tolerance-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def diameter_precision(self, *, document_id: str, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDiameterPrecisionResult]:
        """document.diameter-precision; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentDiameterPrecisionResult]", self._client._execute('document.diameter-precision', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def dimension_format(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDimensionFormatResult]:
        """document.dimension-format; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentDimensionFormatResult]", self._client._execute('document.dimension-format', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def dimension_format_set(self, *, field: Literal['dual_display', 'dual_position', 'parentheses'], value: Union[str, bool], expected_format: models.DocumentDimensionFormatResultFormat, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDimensionFormatSetResult]:
        """document.dimension-format-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_format'] = expected_format
        return cast("Response[models.DocumentDimensionFormatSetResult]", self._client._execute('document.dimension-format-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def unit_profile(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentUnitProfileResult]:
        """document.unit-profile; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentUnitProfileResult]", self._client._execute('document.unit-profile', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def unit_profile_set(self, *, field: Literal['system', 'linear.unit', 'linear.precision', 'angular.unit', 'angular.precision', 'mass_properties.length_unit', 'mass_properties.mass_unit', 'mass_properties.volume_unit', 'mass_properties.precision'], value: Union[str, int], expected_snapshot: models.DocumentUnitProfileResultUnitProfile, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentUnitProfileSetResult]:
        """document.unit-profile-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_snapshot'] = expected_snapshot
        return cast("Response[models.DocumentUnitProfileSetResult]", self._client._execute('document.unit-profile-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def units(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentUnitsResult]:
        """document.units; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentUnitsResult]", self._client._execute('document.units', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def units_set(self, *, length_unit: Union[Literal['mm', 'inch'], Unset] = UNSET, decimal_places: Union[int, Unset] = UNSET, expected_length_unit: Union[Literal['mm', 'inch'], Unset] = UNSET, expected_decimal_places: Union[int, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentUnitsSetResult]:
        """document.units-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if length_unit is not UNSET:
            parameters['length_unit'] = length_unit
        if decimal_places is not UNSET:
            parameters['decimal_places'] = decimal_places
        if expected_length_unit is not UNSET:
            parameters['expected_length_unit'] = expected_length_unit
        if expected_decimal_places is not UNSET:
            parameters['expected_decimal_places'] = expected_decimal_places
        return cast("Response[models.DocumentUnitsSetResult]", self._client._execute('document.units-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def summary(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentSummaryResult]:
        """document.summary; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentSummaryResult]", self._client._execute('document.summary', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def summary_set(self, *, field: Literal['title', 'subject', 'author', 'keywords', 'comment'], value: str, expected_value: Union[str, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentSummarySetResult]:
        """document.summary-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        if expected_value is not UNSET:
            parameters['expected_value'] = expected_value
        return cast("Response[models.DocumentSummarySetResult]", self._client._execute('document.summary-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def close(self, *, discard: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentCloseResult]:
        """document.close; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if discard is not UNSET:
            parameters['discard'] = discard
        return cast("Response[models.DocumentCloseResult]", self._client._execute('document.close', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def dimxpert_flatness(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDimxpertFlatnessResult]:
        """document.dimxpert-flatness; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentDimxpertFlatnessResult]", self._client._execute('document.dimxpert-flatness', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def dimxpert_features(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDimxpertFeaturesResult]:
        """document.dimxpert-features; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentDimxpertFeaturesResult]", self._client._execute('document.dimxpert-features', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def measure(self, *, max_bodies: Union[int, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentMeasureResult]:
        """document.measure; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if max_bodies is not UNSET:
            parameters['max_bodies'] = max_bodies
        return cast("Response[models.DocumentMeasureResult]", self._client._execute('document.measure', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def save(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentSaveResult]:
        """document.save; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentSaveResult]", self._client._execute('document.save', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def save_as(self, *, output: str, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentSaveAsResult]:
        """document.save-as; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['output'] = output
        return cast("Response[models.DocumentSaveAsResult]", self._client._execute('document.save-as', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def equations(self, *, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentEquationsResult]:
        """document.equations; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentEquationsResult]", self._client._execute('document.equations', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_equation(self, *, configuration: str, name: str, expected: str, expression: str, expected_value: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentSetEquationResult]:
        """document.set-equation; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['name'] = name
        parameters['expected'] = expected
        parameters['expression'] = expression
        parameters['expected_value'] = expected_value
        return cast("Response[models.DocumentSetEquationResult]", self._client._execute('document.set-equation', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def diagnose(self, *, max_features: Union[int, Unset] = UNSET, parametric: Union[bool, Unset] = UNSET, assembly_references: Union[bool, Unset] = UNSET, reference_pair: Union[List[str], Unset] = UNSET, check_reference_files: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDiagnoseResult]:
        """document.diagnose; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if max_features is not UNSET:
            parameters['max_features'] = max_features
        if parametric is not UNSET:
            parameters['parametric'] = parametric
        if assembly_references is not UNSET:
            parameters['assembly_references'] = assembly_references
        if reference_pair is not UNSET:
            parameters['reference_pair'] = reference_pair
        if check_reference_files is not UNSET:
            parameters['check_reference_files'] = check_reference_files
        return cast("Response[models.DocumentDiagnoseResult]", self._client._execute('document.diagnose', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def set_variables(self, *, configuration: str, scope: Literal['all-configurations'], changes: List[models.DocumentSetVariablesParametersChangesItem], restore_before_feature: Union[str, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentSetVariablesResult]:
        """document.set-variables; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['scope'] = scope
        parameters['changes'] = changes
        if restore_before_feature is not UNSET:
            parameters['restore_before_feature'] = restore_before_feature
        return cast("Response[models.DocumentSetVariablesResult]", self._client._execute('document.set-variables', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_curve(self, *, configuration: str, sketch: str, segment_id: List[int], expected_xyz: List[str], xyz: List[str], restore_before_feature: Union[str, Unset] = UNSET, expected_range: Union[List[float], Unset] = UNSET, parameter_range: Union[List[float], Unset] = UNSET, expected_locked: Union[List[bool], Unset] = UNSET, locked: Union[List[bool], Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentSetCurveResult]:
        """document.set-curve; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['sketch'] = sketch
        parameters['segment_id'] = segment_id
        parameters['expected_xyz'] = expected_xyz
        parameters['xyz'] = xyz
        if restore_before_feature is not UNSET:
            parameters['restore_before_feature'] = restore_before_feature
        if expected_range is not UNSET:
            parameters['expected_range'] = expected_range
        if parameter_range is not UNSET:
            parameters['parameter_range'] = parameter_range
        if expected_locked is not UNSET:
            parameters['expected_locked'] = expected_locked
        if locked is not UNSET:
            parameters['locked'] = locked
        return cast("Response[models.DocumentSetCurveResult]", self._client._execute('document.set-curve', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def verify_loft_scope(self, *, configuration: str, feature_name: str, feature_index: int, target_reference: Union[str, Unset] = UNSET, target_body_index: Union[int, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentVerifyLoftScopeResult]:
        """document.verify-loft-scope; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['feature_name'] = feature_name
        parameters['feature_index'] = feature_index
        if target_reference is not UNSET:
            parameters['target_reference'] = target_reference
        if target_body_index is not UNSET:
            parameters['target_body_index'] = target_body_index
        return cast("Response[models.DocumentVerifyLoftScopeResult]", self._client._execute('document.verify-loft-scope', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def check_rollback(self, *, configuration: str, before_feature: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentCheckRollbackResult]:
        """document.check-rollback; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['before_feature'] = before_feature
        return cast("Response[models.DocumentCheckRollbackResult]", self._client._execute('document.check-rollback', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def edit_loft(self, *, configuration: str, feature_name: str, feature_index: int, intent: Literal['check', 'replace-profiles', 'replace-guides', 'repair-explicit', 'repair-auto'], profiles: List[str], guides: List[str], expected_scope: Literal['explicit', 'empty', 'disabled', 'automatic'], target_reference: Union[str, Unset] = UNSET, target_body_index: Union[int, Unset] = UNSET, replacement: Union[List[str], Unset] = UNSET, all_configurations: Union[List[str], Unset] = UNSET, expected_downstream_pattern: Union[models.DocumentEditLoftParametersExpectedDownstreamPattern, Unset] = UNSET, expected_downstream_through_cut: Union[models.DocumentEditLoftParametersExpectedDownstreamThroughCut, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentEditLoftResult]:
        """document.edit-loft; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['feature_name'] = feature_name
        parameters['feature_index'] = feature_index
        parameters['intent'] = intent
        parameters['profiles'] = profiles
        parameters['guides'] = guides
        parameters['expected_scope'] = expected_scope
        if target_reference is not UNSET:
            parameters['target_reference'] = target_reference
        if target_body_index is not UNSET:
            parameters['target_body_index'] = target_body_index
        if replacement is not UNSET:
            parameters['replacement'] = replacement
        if all_configurations is not UNSET:
            parameters['all_configurations'] = all_configurations
        if expected_downstream_pattern is not UNSET:
            parameters['expected_downstream_pattern'] = expected_downstream_pattern
        if expected_downstream_through_cut is not UNSET:
            parameters['expected_downstream_through_cut'] = expected_downstream_through_cut
        return cast("Response[models.DocumentEditLoftResult]", self._client._execute('document.edit-loft', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def apply_variables(self, *, configuration: str, scope: Literal['all-configurations'], changes: List[models.DocumentSetVariablesParametersChangesItem], preview_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentApplyVariablesResult]:
        """document.apply-variables; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['scope'] = scope
        parameters['changes'] = changes
        parameters['preview_id'] = preview_id
        return cast("Response[models.DocumentApplyVariablesResult]", self._client._execute('document.apply-variables', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def preview_variables(self, *, configuration: str, scope: Literal['all-configurations'], changes: List[models.DocumentSetVariablesParametersChangesItem], prepare_apply: Union[bool, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentPreviewVariablesResult]:
        """document.preview-variables; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['scope'] = scope
        parameters['changes'] = changes
        if prepare_apply is not UNSET:
            parameters['prepare_apply'] = prepare_apply
        return cast("Response[models.DocumentPreviewVariablesResult]", self._client._execute('document.preview-variables', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def rebuild(self, *, force: Union[bool, Unset] = UNSET, top_only: Union[bool, Unset] = UNSET, max_features: Union[int, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentRebuildResult]:
        """document.rebuild; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if force is not UNSET:
            parameters['force'] = force
        if top_only is not UNSET:
            parameters['top_only'] = top_only
        if max_features is not UNSET:
            parameters['max_features'] = max_features
        return cast("Response[models.DocumentRebuildResult]", self._client._execute('document.rebuild', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def render(self, *, output: str, width: Union[int, Unset] = UNSET, height: Union[int, Unset] = UNSET, view: Union[Literal['current', 'front', 'back', 'left', 'right', 'top', 'bottom', 'isometric', 'trimetric', 'dimetric'], Unset] = UNSET, fit: Union[bool, Unset] = UNSET, overwrite: Union[bool, Unset] = UNSET, include_content: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentRenderResult]:
        """document.render; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['output'] = output
        if width is not UNSET:
            parameters['width'] = width
        if height is not UNSET:
            parameters['height'] = height
        if view is not UNSET:
            parameters['view'] = view
        if fit is not UNSET:
            parameters['fit'] = fit
        if overwrite is not UNSET:
            parameters['overwrite'] = overwrite
        if include_content is not UNSET:
            parameters['include_content'] = include_content
        return cast("Response[models.DocumentRenderResult]", self._client._execute('document.render', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def export(self, *, output: str, overwrite: Union[bool, Unset] = UNSET, strict: Union[bool, Unset] = UNSET, allow_part_rebuild_1: Union[bool, Unset] = UNSET, include_content: Union[bool, Unset] = UNSET, step_protocol: Union[Literal['ap203', 'ap214'], Unset] = UNSET, step_geometry: Union[Literal['solid-surface', 'wireframe', 'wireframe-sketches'], Unset] = UNSET, step_split_periodic_faces: Union[bool, Unset] = UNSET, step_normalize_ids: Union[Literal['lossy-default-ids'], Unset] = UNSET, stl_options: Union[models.DocumentExportParametersStlOptions, Unset] = UNSET, glb_mode: Union[Literal['gltf-repack'], Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DocumentExportResult]:
        """document.export; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['output'] = output
        if overwrite is not UNSET:
            parameters['overwrite'] = overwrite
        if strict is not UNSET:
            parameters['strict'] = strict
        if allow_part_rebuild_1 is not UNSET:
            parameters['allow_part_rebuild_1'] = allow_part_rebuild_1
        if include_content is not UNSET:
            parameters['include_content'] = include_content
        if step_protocol is not UNSET:
            parameters['step_protocol'] = step_protocol
        if step_geometry is not UNSET:
            parameters['step_geometry'] = step_geometry
        if step_split_periodic_faces is not UNSET:
            parameters['step_split_periodic_faces'] = step_split_periodic_faces
        if step_normalize_ids is not UNSET:
            parameters['step_normalize_ids'] = step_normalize_ids
        if stl_options is not UNSET:
            parameters['stl_options'] = stl_options
        if glb_mode is not UNSET:
            parameters['glb_mode'] = glb_mode
        return cast("Response[models.DocumentExportResult]", self._client._execute('document.export', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def diameter_precision_profile(self, *, document_id: str, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDiameterPrecisionProfileResult]:
        """document.diameter-precision-profile; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentDiameterPrecisionProfileResult]", self._client._execute('document.diameter-precision-profile', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def diameter_precision_set(self, *, value: int, expected_profile: models.DocumentDiameterPrecisionProfileResultProfile, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDiameterPrecisionSetResult]:
        """document.diameter-precision-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['value'] = value
        parameters['expected_profile'] = expected_profile
        return cast("Response[models.DocumentDiameterPrecisionSetResult]", self._client._execute('document.diameter-precision-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def annotation_font(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentAnnotationFontResult]:
        """document.annotation-font; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentAnnotationFontResult]", self._client._execute('document.annotation-font', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    @overload
    def annotation_font_set(self, *, field: Literal['typeface'], value: str, expected_font: models.DocumentFontScopesResultFontsDimensions, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentAnnotationFontSetResult]: ...

    @overload
    def annotation_font_set(self, *, field: Literal['height_mm'], value: float, expected_font: models.DocumentFontScopesResultFontsDimensions, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentAnnotationFontSetResult]: ...

    @overload
    def annotation_font_set(self, *, field: Literal['height_points'], value: int, expected_font: models.DocumentFontScopesResultFontsDimensions, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentAnnotationFontSetResult]: ...

    @overload
    def annotation_font_set(self, *, field: Literal['bold'], value: bool, expected_font: models.DocumentFontScopesResultFontsDimensions, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentAnnotationFontSetResult]: ...

    @overload
    def annotation_font_set(self, *, field: Literal['italic'], value: bool, expected_font: models.DocumentFontScopesResultFontsDimensions, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentAnnotationFontSetResult]: ...

    @overload
    def annotation_font_set(self, *, field: Literal['underline'], value: bool, expected_font: models.DocumentFontScopesResultFontsDimensions, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentAnnotationFontSetResult]: ...

    @overload
    def annotation_font_set(self, *, field: Literal['strikeout'], value: bool, expected_font: models.DocumentFontScopesResultFontsDimensions, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentAnnotationFontSetResult]: ...

    def annotation_font_set(self, *, field: Union[Literal['typeface'], Literal['height_mm'], Literal['height_points'], Literal['bold'], Literal['italic'], Literal['underline'], Literal['strikeout']], value: Union[str, float, int, bool], expected_font: models.DocumentFontScopesResultFontsDimensions, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentAnnotationFontSetResult]:
        """document.annotation-font-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_font'] = expected_font
        return cast("Response[models.DocumentAnnotationFontSetResult]", self._client._execute('document.annotation-font-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def display_options(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionsResult]:
        """document.display-options; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentDisplayOptionsResult]", self._client._execute('document.display-options', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    @overload
    def display_option_set(self, *, field: Literal['grid.display'], value: bool, expected_value: bool, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionSetResult]: ...

    @overload
    def display_option_set(self, *, field: Literal['grid.major_spacing_mm'], value: float, expected_value: float, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionSetResult]: ...

    @overload
    def display_option_set(self, *, field: Literal['grid.minor_lines_per_major'], value: int, expected_value: int, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionSetResult]: ...

    @overload
    def display_option_set(self, *, field: Literal['grid.snap_points_per_minor'], value: int, expected_value: int, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionSetResult]: ...

    @overload
    def display_option_set(self, *, field: Literal['virtual_sharp.style'], value: Literal['none', 'plus', 'star', 'witness', 'dot'], expected_value: Literal['none', 'plus', 'star', 'witness', 'dot'], document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionSetResult]: ...

    @overload
    def display_option_set(self, *, field: Literal['plane.front_face_color'], value: int, expected_value: int, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionSetResult]: ...

    @overload
    def display_option_set(self, *, field: Literal['plane.back_face_color'], value: int, expected_value: int, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionSetResult]: ...

    @overload
    def display_option_set(self, *, field: Literal['plane.intersection_line_color'], value: int, expected_value: int, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionSetResult]: ...

    @overload
    def display_option_set(self, *, field: Literal['plane.transparency'], value: int, expected_value: int, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionSetResult]: ...

    @overload
    def display_option_set(self, *, field: Literal['plane.show_intersections'], value: bool, expected_value: bool, document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionSetResult]: ...

    def display_option_set(self, *, field: Union[Literal['grid.display'], Literal['grid.major_spacing_mm'], Literal['grid.minor_lines_per_major'], Literal['grid.snap_points_per_minor'], Literal['virtual_sharp.style'], Literal['plane.front_face_color'], Literal['plane.back_face_color'], Literal['plane.intersection_line_color'], Literal['plane.transparency'], Literal['plane.show_intersections']], value: Union[bool, float, int, Literal['none', 'plus', 'star', 'witness', 'dot']], expected_value: Union[bool, float, int, Literal['none', 'plus', 'star', 'witness', 'dot']], document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDisplayOptionSetResult]:
        """document.display-option-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['field'] = field
        parameters['value'] = value
        parameters['expected_value'] = expected_value
        return cast("Response[models.DocumentDisplayOptionSetResult]", self._client._execute('document.display-option-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def drafting_standard(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDraftingStandardResult]:
        """document.drafting-standard; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentDraftingStandardResult]", self._client._execute('document.drafting-standard', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def drafting_standard_set(self, *, value: Literal['ansi', 'iso', 'din', 'jis', 'bsi', 'gost', 'gb'], expected_snapshot: Union[models.DocumentDraftingStandardSetParametersExpectedSnapshotVariant1, models.DocumentDraftingStandardSetParametersExpectedSnapshotVariant2, models.DocumentDraftingStandardSetParametersExpectedSnapshotVariant3], document_id: Optional[str] = None, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentDraftingStandardSetResult]:
        """document.drafting-standard-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['value'] = value
        parameters['expected_snapshot'] = expected_snapshot
        return cast("Response[models.DocumentDraftingStandardSetResult]", self._client._execute('document.drafting-standard-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def drafting_standard_identity(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.DocumentDraftingStandardIdentityResult]:
        """document.drafting-standard-identity; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.DocumentDraftingStandardIdentityResult]", self._client._execute('document.drafting-standard-identity', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def preview_experiment(self, *, configuration: str, configurations: List[str], source_modified: bool, scope: Literal['active-configuration', 'all-configurations'], dimension: Union[models.DocumentPreviewExperimentParametersDimension, Unset] = UNSET, changes: Union[List[models.DocumentSetVariablesParametersChangesItem], Unset] = UNSET, feature: Union[models.DocumentPreviewExperimentParametersFeature, Unset] = UNSET, prepare_apply: Union[bool, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentPreviewExperimentResult]:
        """document.preview-experiment; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['configurations'] = configurations
        parameters['source_modified'] = source_modified
        parameters['scope'] = scope
        if dimension is not UNSET:
            parameters['dimension'] = dimension
        if changes is not UNSET:
            parameters['changes'] = changes
        if feature is not UNSET:
            parameters['feature'] = feature
        if prepare_apply is not UNSET:
            parameters['prepare_apply'] = prepare_apply
        return cast("Response[models.DocumentPreviewExperimentResult]", self._client._execute('document.preview-experiment', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def apply_experiment(self, *, configuration: str, configurations: List[str], source_modified: bool, scope: Literal['active-configuration', 'all-configurations'], preview_id: str, dimension: Union[models.DocumentPreviewExperimentParametersDimension, Unset] = UNSET, changes: Union[List[models.DocumentSetVariablesParametersChangesItem], Unset] = UNSET, feature: Union[models.DocumentPreviewExperimentParametersFeature, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DocumentApplyExperimentResult]:
        """document.apply-experiment; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['configurations'] = configurations
        parameters['source_modified'] = source_modified
        parameters['scope'] = scope
        parameters['preview_id'] = preview_id
        if dimension is not UNSET:
            parameters['dimension'] = dimension
        if changes is not UNSET:
            parameters['changes'] = changes
        if feature is not UNSET:
            parameters['feature'] = feature
        return cast("Response[models.DocumentApplyExperimentResult]", self._client._execute('document.apply-experiment', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class DrawingOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client
        self.bom = DrawingBomOperations(client)
        self.dimension = DrawingDimensionOperations(client)
        self.hole_table = DrawingHoleTableOperations(client)
        self.projected_view = DrawingProjectedViewOperations(client)
        self.revision_table = DrawingRevisionTableOperations(client)
        self.sheet = DrawingSheetOperations(client)
        self.view = DrawingViewOperations(client)

    def detail(self, *, sheet: str, parent_view: str, source_path: str, configuration: str, label: str, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.DrawingDetailResult]:
        """drawing.detail; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        parameters['parent_view'] = parent_view
        parameters['source_path'] = source_path
        parameters['configuration'] = configuration
        parameters['label'] = label
        return cast("Response[models.DrawingDetailResult]", self._client._execute('drawing.detail', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def detail_label_set(self, *, sheet: str, parent_view: str, source_path: str, configuration: str, label: str, replacement: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingDetailLabelSetResult]:
        """drawing.detail-label-set; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        parameters['parent_view'] = parent_view
        parameters['source_path'] = source_path
        parameters['configuration'] = configuration
        parameters['label'] = label
        parameters['replacement'] = replacement
        return cast("Response[models.DrawingDetailLabelSetResult]", self._client._execute('drawing.detail-label-set', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def detail_create(self, *, sheet: str, parent_view: str, source_path: str, configuration: str, label: str, parent_sketch_circle_mm: List[float], position_mm: List[float], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingDetailCreateResult]:
        """drawing.detail-create; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        parameters['parent_view'] = parent_view
        parameters['source_path'] = source_path
        parameters['configuration'] = configuration
        parameters['label'] = label
        parameters['parent_sketch_circle_mm'] = parent_sketch_circle_mm
        parameters['position_mm'] = position_mm
        return cast("Response[models.DrawingDetailCreateResult]", self._client._execute('drawing.detail-create', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def section(self, *, sheet: str, parent_view: str, source_path: str, configuration: str, label: Literal['A'], document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.DrawingSectionResult]:
        """drawing.section; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        parameters['parent_view'] = parent_view
        parameters['source_path'] = source_path
        parameters['configuration'] = configuration
        parameters['label'] = label
        return cast("Response[models.DrawingSectionResult]", self._client._execute('drawing.section', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def section_create(self, *, sheet: str, parent_view: str, source_path: str, configuration: str, label: Literal['A'], parent_sketch_line_y_mm: List[float], position_mm: List[float], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.DrawingSectionCreateResult]:
        """drawing.section-create; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sheet'] = sheet
        parameters['parent_view'] = parent_view
        parameters['source_path'] = source_path
        parameters['configuration'] = configuration
        parameters['label'] = label
        parameters['parent_sketch_line_y_mm'] = parent_sketch_line_y_mm
        parameters['position_mm'] = position_mm
        return cast("Response[models.DrawingSectionCreateResult]", self._client._execute('drawing.section-create', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def standard_views(self, *, source_document_id: str, configuration: str, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.DrawingStandardViewsResult]:
        """drawing.standard-views; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['source_document_id'] = source_document_id
        parameters['configuration'] = configuration
        return cast("Response[models.DrawingStandardViewsResult]", self._client._execute('drawing.standard-views', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class EntityOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def list(self, *, kind: Union[Literal['face', 'edge'], Unset] = UNSET, max_faces: Union[int, Unset] = UNSET, max_edges: Union[int, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.EntityListResult]:
        """entity.list; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if kind is not UNSET:
            parameters['kind'] = kind
        if max_faces is not UNSET:
            parameters['max_faces'] = max_faces
        if max_edges is not UNSET:
            parameters['max_edges'] = max_edges
        return cast("Response[models.EntityListResult]", self._client._execute('entity.list', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def inspect(self, *, entity_id: str, kind: Union[Literal['face', 'edge'], Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.EntityInspectResult]:
        """entity.inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['entity_id'] = entity_id
        if kind is not UNSET:
            parameters['kind'] = kind
        return cast("Response[models.EntityInspectResult]", self._client._execute('entity.inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def reference_create(self, *, entity_id: str, include_face_map: Union[bool, Unset] = UNSET, include_edge_map: Union[bool, Unset] = UNSET, kind: Union[Literal['face', 'edge'], Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.EntityReferenceCreateResult]:
        """entity.reference-create; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['entity_id'] = entity_id
        if include_face_map is not UNSET:
            parameters['include_face_map'] = include_face_map
        if include_edge_map is not UNSET:
            parameters['include_edge_map'] = include_edge_map
        if kind is not UNSET:
            parameters['kind'] = kind
        return cast("Response[models.EntityReferenceCreateResult]", self._client._execute('entity.reference-create', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def reference_resolve(self, *, reference: str, include_face_map: Union[bool, Unset] = UNSET, include_edge_map: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.EntityReferenceResolveResult]:
        """entity.reference-resolve; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['reference'] = reference
        if include_face_map is not UNSET:
            parameters['include_face_map'] = include_face_map
        if include_edge_map is not UNSET:
            parameters['include_edge_map'] = include_edge_map
        return cast("Response[models.EntityReferenceResolveResult]", self._client._execute('entity.reference-resolve', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def reference_snapshot(self, *, large_topology: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.EntityReferenceSnapshotResult]:
        """entity.reference-snapshot; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if large_topology is not UNSET:
            parameters['large_topology'] = large_topology
        return cast("Response[models.EntityReferenceSnapshotResult]", self._client._execute('entity.reference-snapshot', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def reference_compare(self, *, reference: str, large_topology: Union[bool, Unset] = UNSET, allow_added_members: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.EntityReferenceCompareResult]:
        """entity.reference-compare; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['reference'] = reference
        if large_topology is not UNSET:
            parameters['large_topology'] = large_topology
        if allow_added_members is not UNSET:
            parameters['allow_added_members'] = allow_added_members
        return cast("Response[models.EntityReferenceCompareResult]", self._client._execute('entity.reference-compare', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def face_trace(self, *, witness_mm: List[List[float]], projection_limit_mm: Union[float, Unset] = UNSET, allow_deformation: Union[bool, Unset] = UNSET, require_double_curvature: Union[bool, Unset] = UNSET, bridge_mm: Union[List[float], Unset] = UNSET, reference: Union[str, Unset] = UNSET, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.EntityFaceTraceResult]:
        """entity.face-trace; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['witness_mm'] = witness_mm
        if projection_limit_mm is not UNSET:
            parameters['projection_limit_mm'] = projection_limit_mm
        if allow_deformation is not UNSET:
            parameters['allow_deformation'] = allow_deformation
        if require_double_curvature is not UNSET:
            parameters['require_double_curvature'] = require_double_curvature
        if bridge_mm is not UNSET:
            parameters['bridge_mm'] = bridge_mm
        if reference is not UNSET:
            parameters['reference'] = reference
        return cast("Response[models.EntityFaceTraceResult]", self._client._execute('entity.face-trace', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def edge_page(self, *, page_size: Union[int, Unset] = UNSET, cursor: Union[str, Unset] = UNSET, face_id: Union[str, Unset] = UNSET, short_edge_mm: Union[float, Unset] = UNSET, small_face_mm2: Union[float, Unset] = UNSET, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.EntityEdgePageResult]:
        """entity.edge-page; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if page_size is not UNSET:
            parameters['page_size'] = page_size
        if cursor is not UNSET:
            parameters['cursor'] = cursor
        if face_id is not UNSET:
            parameters['face_id'] = face_id
        if short_edge_mm is not UNSET:
            parameters['short_edge_mm'] = short_edge_mm
        if small_face_mm2 is not UNSET:
            parameters['small_face_mm2'] = small_face_mm2
        return cast("Response[models.EntityEdgePageResult]", self._client._execute('entity.edge-page', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def surface_page(self, *, region_mm: Union[models.EntitySurfacePageParametersRegionMm, Unset] = UNSET, small_face_mm2: Union[float, Unset] = UNSET, page_size: Union[int, Unset] = UNSET, surface_kind: Union[Literal['all', 'plane', 'cylinder', 'cone', 'unclassified'], Unset] = UNSET, cursor: Union[str, Unset] = UNSET, points_mm: Union[List[List[float]], Unset] = UNSET, tessellation: Union[Literal[True], Unset] = UNSET, samples_only: Union[Literal[True], Unset] = UNSET, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.EntitySurfacePageResult]:
        """entity.surface-page; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if region_mm is not UNSET:
            parameters['region_mm'] = region_mm
        if small_face_mm2 is not UNSET:
            parameters['small_face_mm2'] = small_face_mm2
        if page_size is not UNSET:
            parameters['page_size'] = page_size
        if surface_kind is not UNSET:
            parameters['surface_kind'] = surface_kind
        if cursor is not UNSET:
            parameters['cursor'] = cursor
        if points_mm is not UNSET:
            parameters['points_mm'] = points_mm
        if tessellation is not UNSET:
            parameters['tessellation'] = tessellation
        if samples_only is not UNSET:
            parameters['samples_only'] = samples_only
        return cast("Response[models.EntitySurfacePageResult]", self._client._execute('entity.surface-page', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def counts(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.EntityCountsResult]:
        """entity.counts; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.EntityCountsResult]", self._client._execute('entity.counts', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def surfaces(self, *, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.EntitySurfacesResult]:
        """entity.surfaces; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.EntitySurfacesResult]", self._client._execute('entity.surfaces', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def closest_points(self, *, points_mm: List[List[float]], face_ids: Union[List[str], Unset] = UNSET, normals: Union[bool, Unset] = UNSET, tie_details: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.EntityClosestPointsResult]:
        """entity.closest-points; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['points_mm'] = points_mm
        if face_ids is not UNSET:
            parameters['face_ids'] = face_ids
        if normals is not UNSET:
            parameters['normals'] = normals
        if tie_details is not UNSET:
            parameters['tie_details'] = tie_details
        return cast("Response[models.EntityClosestPointsResult]", self._client._execute('entity.closest-points', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def volume_diff(self, *, other_document_id: str, other_update_stamp: int, translation_mm: List[float], rotation_axis: Union[List[float], Unset] = UNSET, pivot_mm: Union[List[float], Unset] = UNSET, angle_deg: Union[float, Unset] = UNSET, max_order_delta_mm3: Union[float, Unset] = UNSET, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.EntityVolumeDiffResult]:
        """entity.volume-diff; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['other_document_id'] = other_document_id
        parameters['other_update_stamp'] = other_update_stamp
        parameters['translation_mm'] = translation_mm
        if rotation_axis is not UNSET:
            parameters['rotation_axis'] = rotation_axis
        if pivot_mm is not UNSET:
            parameters['pivot_mm'] = pivot_mm
        if angle_deg is not UNSET:
            parameters['angle_deg'] = angle_deg
        if max_order_delta_mm3 is not UNSET:
            parameters['max_order_delta_mm3'] = max_order_delta_mm3
        return cast("Response[models.EntityVolumeDiffResult]", self._client._execute('entity.volume-diff', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def compare_samples(self, *, other_document_id: str, other_update_stamp: int, face_ids: List[str], other_face_ids: List[str], points_mm: List[List[float]], other_points_mm: List[List[float]], tolerance_mm: float, match_limit_mm: float, pair_by_index: Union[bool, Unset] = UNSET, report_pairs: Union[bool, Unset] = UNSET, analyze_coverage: Union[bool, Unset] = UNSET, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.EntityCompareSamplesResult]:
        """entity.compare-samples; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['other_document_id'] = other_document_id
        parameters['other_update_stamp'] = other_update_stamp
        parameters['face_ids'] = face_ids
        parameters['other_face_ids'] = other_face_ids
        parameters['points_mm'] = points_mm
        parameters['other_points_mm'] = other_points_mm
        parameters['tolerance_mm'] = tolerance_mm
        parameters['match_limit_mm'] = match_limit_mm
        if pair_by_index is not UNSET:
            parameters['pair_by_index'] = pair_by_index
        if report_pairs is not UNSET:
            parameters['report_pairs'] = report_pairs
        if analyze_coverage is not UNSET:
            parameters['analyze_coverage'] = analyze_coverage
        return cast("Response[models.EntityCompareSamplesResult]", self._client._execute('entity.compare-samples', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


class FeatureOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def list(self, *, max_features: Union[int, Unset] = UNSET, revolves: Union[bool, Unset] = UNSET, chamfers: Union[bool, Unset] = UNSET, fillets: Union[bool, Unset] = UNSET, circular_patterns: Union[bool, Unset] = UNSET, reference_axes: Union[bool, Unset] = UNSET, simple_holes: Union[bool, Unset] = UNSET, loft_cuts: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.FeatureListResult]:
        """feature.list; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if max_features is not UNSET:
            parameters['max_features'] = max_features
        if revolves is not UNSET:
            parameters['revolves'] = revolves
        if chamfers is not UNSET:
            parameters['chamfers'] = chamfers
        if fillets is not UNSET:
            parameters['fillets'] = fillets
        if circular_patterns is not UNSET:
            parameters['circular_patterns'] = circular_patterns
        if reference_axes is not UNSET:
            parameters['reference_axes'] = reference_axes
        if simple_holes is not UNSET:
            parameters['simple_holes'] = simple_holes
        if loft_cuts is not UNSET:
            parameters['loft_cuts'] = loft_cuts
        return cast("Response[models.FeatureListResult]", self._client._execute('feature.list', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def inspect(self, *, feature_id: str, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.FeatureInspectResult]:
        """feature.inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        return cast("Response[models.FeatureInspectResult]", self._client._execute('feature.inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def set_revolve_angle(self, *, feature_id: str, angle_deg: Literal[90], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSetRevolveAngleResult]:
        """feature.set-revolve-angle; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['angle_deg'] = angle_deg
        return cast("Response[models.FeatureSetRevolveAngleResult]", self._client._execute('feature.set-revolve-angle', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_chamfer_width(self, *, feature_id: str, distance_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSetChamferWidthResult]:
        """feature.set-chamfer-width; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['distance_mm'] = distance_mm
        return cast("Response[models.FeatureSetChamferWidthResult]", self._client._execute('feature.set-chamfer-width', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def fillet_edges(self, *, mode: Literal['create', 'inspect', 'edit'], feature_id: Union[str, Unset] = UNSET, expected: Union[models.FeatureFilletEdgesParametersExpected, Unset] = UNSET, add_entity_ids: Union[List[str], Unset] = UNSET, remove_references: Union[List[str], Unset] = UNSET, radius_mm: Union[float, Unset] = UNSET, tangent_propagation: Union[bool, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureFilletEdgesResult]:
        """feature.fillet-edges; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['mode'] = mode
        if feature_id is not UNSET:
            parameters['feature_id'] = feature_id
        if expected is not UNSET:
            parameters['expected'] = expected
        if add_entity_ids is not UNSET:
            parameters['add_entity_ids'] = add_entity_ids
        if remove_references is not UNSET:
            parameters['remove_references'] = remove_references
        if radius_mm is not UNSET:
            parameters['radius_mm'] = radius_mm
        if tangent_propagation is not UNSET:
            parameters['tangent_propagation'] = tangent_propagation
        return cast("Response[models.FeatureFilletEdgesResult]", self._client._execute('feature.fillet-edges', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_fillet_radius(self, *, feature_id: str, radius_mm: float, expected_radius_mm: Union[float, Unset] = UNSET, references: Union[models.FeatureSetFilletRadiusParametersReferences, Unset] = UNSET, reopen_sha256: Union[str, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSetFilletRadiusResult]:
        """feature.set-fillet-radius; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['radius_mm'] = radius_mm
        if expected_radius_mm is not UNSET:
            parameters['expected_radius_mm'] = expected_radius_mm
        if references is not UNSET:
            parameters['references'] = references
        if reopen_sha256 is not UNSET:
            parameters['reopen_sha256'] = reopen_sha256
        return cast("Response[models.FeatureSetFilletRadiusResult]", self._client._execute('feature.set-fillet-radius', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def move_face(self, *, move_type: Literal['offset', 'translate', 'rotate'], amount: float, reverse: bool, face_id: str, direction_id: Union[str, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureMoveFaceResult]:
        """feature.move-face; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['move_type'] = move_type
        parameters['amount'] = amount
        parameters['reverse'] = reverse
        parameters['face_id'] = face_id
        if direction_id is not UNSET:
            parameters['direction_id'] = direction_id
        return cast("Response[models.FeatureMoveFaceResult]", self._client._execute('feature.move-face', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_move_face(self, *, move_type: Literal['offset', 'translate', 'rotate'], amount: float, reverse: bool, references: models.FeatureMoveFaceResultReferences, expected_amount: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSetMoveFaceResult]:
        """feature.set-move-face; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['move_type'] = move_type
        parameters['amount'] = amount
        parameters['reverse'] = reverse
        parameters['references'] = references
        parameters['expected_amount'] = expected_amount
        return cast("Response[models.FeatureSetMoveFaceResult]", self._client._execute('feature.set-move-face', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def verify_move_face(self, *, move_type: Literal['offset', 'translate', 'rotate'], amount: float, reverse: bool, references: models.FeatureMoveFaceResultReferences, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureVerifyMoveFaceResult]:
        """feature.verify-move-face; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['move_type'] = move_type
        parameters['amount'] = amount
        parameters['reverse'] = reverse
        parameters['references'] = references
        return cast("Response[models.FeatureVerifyMoveFaceResult]", self._client._execute('feature.verify-move-face', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def guided_loft(self, *, configuration: str, kind: Literal['boss', 'cut'], profiles: List[str], guides: List[str], target_reference: Union[str, Unset] = UNSET, target_body_index: Union[int, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureGuidedLoftResult]:
        """feature.guided-loft; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['kind'] = kind
        parameters['profiles'] = profiles
        parameters['guides'] = guides
        if target_reference is not UNSET:
            parameters['target_reference'] = target_reference
        if target_body_index is not UNSET:
            parameters['target_body_index'] = target_body_index
        return cast("Response[models.FeatureGuidedLoftResult]", self._client._execute('feature.guided-loft', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_cut_end(self, *, feature_id: str, face_id: str, offset_mm: float, end_condition: Union[Literal['offset-from-face', 'up-to-face'], Unset] = UNSET, expected_offset_mm: Union[float, Unset] = UNSET, references: Union[models.FeatureSetCutEndParametersReferences, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSetCutEndResult]:
        """feature.set-cut-end; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['face_id'] = face_id
        parameters['offset_mm'] = offset_mm
        if end_condition is not UNSET:
            parameters['end_condition'] = end_condition
        if expected_offset_mm is not UNSET:
            parameters['expected_offset_mm'] = expected_offset_mm
        if references is not UNSET:
            parameters['references'] = references
        return cast("Response[models.FeatureSetCutEndResult]", self._client._execute('feature.set-cut-end', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def verify_cut_end(self, *, feature_id: str, face_id: str, expected_offset_mm: float, references: models.FeatureSetCutEndParametersReferences, end_condition: Union[Literal['offset-from-face', 'up-to-face'], Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureVerifyCutEndResult]:
        """feature.verify-cut-end; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['face_id'] = face_id
        parameters['expected_offset_mm'] = expected_offset_mm
        parameters['references'] = references
        if end_condition is not UNSET:
            parameters['end_condition'] = end_condition
        return cast("Response[models.FeatureVerifyCutEndResult]", self._client._execute('feature.verify-cut-end', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_depth(self, *, feature_id: str, depth_mm: float, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.FeatureSetDepthResult]:
        """feature.set-depth; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['depth_mm'] = depth_mm
        return cast("Response[models.FeatureSetDepthResult]", self._client._execute('feature.set-depth', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def sweep(self, *, sketch_id: str, path_sketch_id: str, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.FeatureSweepResult]:
        """feature.sweep; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['path_sketch_id'] = path_sketch_id
        return cast("Response[models.FeatureSweepResult]", self._client._execute('feature.sweep', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def sweep_cut(self, *, sketch_id: str, path_sketch_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSweepCutResult]:
        """feature.sweep-cut; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['path_sketch_id'] = path_sketch_id
        return cast("Response[models.FeatureSweepCutResult]", self._client._execute('feature.sweep-cut', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def weldment(self, *, configuration: Literal['Al CHANNEL C10x10.4'], length_mm: int, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureWeldmentResult]:
        """feature.weldment; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['configuration'] = configuration
        parameters['length_mm'] = length_mm
        return cast("Response[models.FeatureWeldmentResult]", self._client._execute('feature.weldment', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def loft(self, *, sketch_id: str, end_sketch_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureLoftResult]:
        """feature.loft; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['end_sketch_id'] = end_sketch_id
        return cast("Response[models.FeatureLoftResult]", self._client._execute('feature.loft', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def sheet_metal_base_flange(self, *, sketch_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSheetMetalBaseFlangeResult]:
        """feature.sheet-metal-base-flange; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        return cast("Response[models.FeatureSheetMetalBaseFlangeResult]", self._client._execute('feature.sheet-metal-base-flange', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def revolve(self, *, sketch_id: str, expected_profile_mm: List[float], axis_mm: List[float], angle_deg: float, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.FeatureRevolveResult]:
        """feature.revolve; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['expected_profile_mm'] = expected_profile_mm
        parameters['axis_mm'] = axis_mm
        parameters['angle_deg'] = angle_deg
        return cast("Response[models.FeatureRevolveResult]", self._client._execute('feature.revolve', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def fillet(self, *, entity_id: str, radius_mm: float, include_references: Union[bool, Unset] = UNSET, second_entity_id: Union[str, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.FeatureFilletResult]:
        """feature.fillet; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['entity_id'] = entity_id
        parameters['radius_mm'] = radius_mm
        if include_references is not UNSET:
            parameters['include_references'] = include_references
        if second_entity_id is not UNSET:
            parameters['second_entity_id'] = second_entity_id
        return cast("Response[models.FeatureFilletResult]", self._client._execute('feature.fillet', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def linear_pattern_set_pitch(self, *, feature_id: str, pitch_mm: Literal[6, 10, 12], expected_pitch_mm: Union[Literal[8, 6, 10, 12], Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureLinearPatternSetPitchResult]:
        """feature.linear-pattern-set-pitch; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['pitch_mm'] = pitch_mm
        if expected_pitch_mm is not UNSET:
            parameters['expected_pitch_mm'] = expected_pitch_mm
        return cast("Response[models.FeatureLinearPatternSetPitchResult]", self._client._execute('feature.linear-pattern-set-pitch', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def linear_pattern_verify_axis(self, *, references: models.FeatureLinearPatternSetPitchResultBeforeReferences, prepare_edit_sha256: Union[str, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureLinearPatternVerifyAxisResult]:
        """feature.linear-pattern-verify-axis; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['references'] = references
        if prepare_edit_sha256 is not UNSET:
            parameters['prepare_edit_sha256'] = prepare_edit_sha256
        return cast("Response[models.FeatureLinearPatternVerifyAxisResult]", self._client._execute('feature.linear-pattern-verify-axis', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def linear_pattern_inspect(self, *, feature_id: Union[str, Unset] = UNSET, references: Union[models.FeatureLinearPatternSetPitchResultBeforeReferences, Unset] = UNSET, document_id: str, request_id: Optional[str] = None) -> Response[models.FeatureLinearPatternInspectResult]:
        """feature.linear-pattern-inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if feature_id is not UNSET:
            parameters['feature_id'] = feature_id
        if references is not UNSET:
            parameters['references'] = references
        return cast("Response[models.FeatureLinearPatternInspectResult]", self._client._execute('feature.linear-pattern-inspect', parameters, request_id=request_id, document_id=document_id))


    def linear_pattern(self, *, feature_id: str, entity_id: str, pitch_mm: float, total_instances: int, include_references: Union[bool, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureLinearPatternResult]:
        """feature.linear-pattern; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['entity_id'] = entity_id
        parameters['pitch_mm'] = pitch_mm
        parameters['total_instances'] = total_instances
        if include_references is not UNSET:
            parameters['include_references'] = include_references
        return cast("Response[models.FeatureLinearPatternResult]", self._client._execute('feature.linear-pattern', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def radial_pattern(self, *, axis_id: str, seed_ids: List[str], geometry_pattern: bool, total_instances: int, combo: Union[models.FeatureRadialPatternParametersCombo, Unset] = UNSET, stationary_ids: Union[List[str], Unset] = UNSET, chamfer_id: Union[str, Unset] = UNSET, chamfer_cut_id: Union[str, Unset] = UNSET, fillet_id: Union[str, Unset] = UNSET, fillet_cut_id: Union[str, Unset] = UNSET, simple_hole_id: Union[str, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureRadialPatternResult]:
        """feature.radial-pattern; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['axis_id'] = axis_id
        parameters['seed_ids'] = seed_ids
        parameters['geometry_pattern'] = geometry_pattern
        parameters['total_instances'] = total_instances
        if combo is not UNSET:
            parameters['combo'] = combo
        if stationary_ids is not UNSET:
            parameters['stationary_ids'] = stationary_ids
        if chamfer_id is not UNSET:
            parameters['chamfer_id'] = chamfer_id
        if chamfer_cut_id is not UNSET:
            parameters['chamfer_cut_id'] = chamfer_cut_id
        if fillet_id is not UNSET:
            parameters['fillet_id'] = fillet_id
        if fillet_cut_id is not UNSET:
            parameters['fillet_cut_id'] = fillet_cut_id
        if simple_hole_id is not UNSET:
            parameters['simple_hole_id'] = simple_hole_id
        return cast("Response[models.FeatureRadialPatternResult]", self._client._execute('feature.radial-pattern', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def verify_radial_pattern(self, *, axis_id: str, seed_ids: List[str], geometry_pattern: bool, total_instances: int, feature_id: str, combo: Union[models.FeatureRadialPatternParametersCombo, Unset] = UNSET, stationary_ids: Union[List[str], Unset] = UNSET, chamfer_id: Union[str, Unset] = UNSET, chamfer_cut_id: Union[str, Unset] = UNSET, fillet_id: Union[str, Unset] = UNSET, fillet_cut_id: Union[str, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureVerifyRadialPatternResult]:
        """feature.verify-radial-pattern; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['axis_id'] = axis_id
        parameters['seed_ids'] = seed_ids
        parameters['geometry_pattern'] = geometry_pattern
        parameters['total_instances'] = total_instances
        parameters['feature_id'] = feature_id
        if combo is not UNSET:
            parameters['combo'] = combo
        if stationary_ids is not UNSET:
            parameters['stationary_ids'] = stationary_ids
        if chamfer_id is not UNSET:
            parameters['chamfer_id'] = chamfer_id
        if chamfer_cut_id is not UNSET:
            parameters['chamfer_cut_id'] = chamfer_cut_id
        if fillet_id is not UNSET:
            parameters['fillet_id'] = fillet_id
        if fillet_cut_id is not UNSET:
            parameters['fillet_cut_id'] = fillet_cut_id
        return cast("Response[models.FeatureVerifyRadialPatternResult]", self._client._execute('feature.verify-radial-pattern', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def full_circle_pattern(self, *, feature_id: str, entity_id: str, total_instances: int, principal_axis: Union[Literal['x', 'y'], Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureFullCirclePatternResult]:
        """feature.full-circle-pattern; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['entity_id'] = entity_id
        parameters['total_instances'] = total_instances
        if principal_axis is not UNSET:
            parameters['principal_axis'] = principal_axis
        return cast("Response[models.FeatureFullCirclePatternResult]", self._client._execute('feature.full-circle-pattern', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def lifecycle(self, *, feature_id: str, change: Literal['suppress', 'unsuppress', 'delete'], expected_name: str, expected_type: Literal['Boss', 'Extrusion', 'BaseBody', 'Cut', 'Revolution', 'Chamfer', 'Fillet', 'CirPattern'], confirm_delete: Union[bool, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureLifecycleResult]:
        """feature.lifecycle; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['change'] = change
        parameters['expected_name'] = expected_name
        parameters['expected_type'] = expected_type
        if confirm_delete is not UNSET:
            parameters['confirm_delete'] = confirm_delete
        return cast("Response[models.FeatureLifecycleResult]", self._client._execute('feature.lifecycle', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_circle_count(self, *, feature_id: str, expected_instances: int, total_instances: int, reopen_sha256: Union[str, Unset] = UNSET, principal_axis: Union[Literal['x', 'y'], Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSetCircleCountResult]:
        """feature.set-circle-count; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['expected_instances'] = expected_instances
        parameters['total_instances'] = total_instances
        if reopen_sha256 is not UNSET:
            parameters['reopen_sha256'] = reopen_sha256
        if principal_axis is not UNSET:
            parameters['principal_axis'] = principal_axis
        return cast("Response[models.FeatureSetCircleCountResult]", self._client._execute('feature.set-circle-count', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def circular_pattern(self, *, feature_id: str, entity_id: str, pitch_deg: float, total_instances: int, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureCircularPatternResult]:
        """feature.circular-pattern. Supported pairs are 30 degrees with 3 total instances, 45 degrees with 2 total instances, or candidate 25 degrees with 3 total instances, including the seed. Fixed pitch only; 25/3 is pending Windows native acceptance."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['entity_id'] = entity_id
        parameters['pitch_deg'] = pitch_deg
        parameters['total_instances'] = total_instances
        return cast("Response[models.FeatureCircularPatternResult]", self._client._execute('feature.circular-pattern', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_mirror_seed_depth(self, *, feature_id: str, mirror_id: str, depth_mm: Literal[4, 6], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSetMirrorSeedDepthResult]:
        """feature.set-mirror-seed-depth; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['mirror_id'] = mirror_id
        parameters['depth_mm'] = depth_mm
        return cast("Response[models.FeatureSetMirrorSeedDepthResult]", self._client._execute('feature.set-mirror-seed-depth', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def mirror(self, *, feature_id: str, plane: Literal['right'], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureMirrorResult]:
        """feature.mirror; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['plane'] = plane
        return cast("Response[models.FeatureMirrorResult]", self._client._execute('feature.mirror', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_shell_thickness(self, *, feature_id: str, thickness_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSetShellThicknessResult]:
        """feature.set-shell-thickness; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['thickness_mm'] = thickness_mm
        return cast("Response[models.FeatureSetShellThicknessResult]", self._client._execute('feature.set-shell-thickness', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def inspect_shell(self, *, readback_reference: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureInspectShellResult]:
        """feature.inspect-shell; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['readback_reference'] = readback_reference
        return cast("Response[models.FeatureInspectShellResult]", self._client._execute('feature.inspect-shell', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def verify_shell_opening(self, *, readback_reference: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureVerifyShellOpeningResult]:
        """feature.verify-shell-opening; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['readback_reference'] = readback_reference
        return cast("Response[models.FeatureVerifyShellOpeningResult]", self._client._execute('feature.verify-shell-opening', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def shell(self, *, entity_id: str, thickness_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureShellResult]:
        """feature.shell; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['entity_id'] = entity_id
        parameters['thickness_mm'] = thickness_mm
        return cast("Response[models.FeatureShellResult]", self._client._execute('feature.shell', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def chamfer(self, *, entity_id: str, distance_mm: Union[Literal[2], float], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureChamferResult]:
        """feature.chamfer; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['entity_id'] = entity_id
        parameters['distance_mm'] = distance_mm
        return cast("Response[models.FeatureChamferResult]", self._client._execute('feature.chamfer', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def three_hole_plate(self, *, plane: Literal['front'], lower_left_mm: models.FeatureThreeHolePlateParametersLowerLeftMm, upper_right_mm: models.FeatureThreeHolePlateParametersUpperRightMm, holes: List[models.FeatureThreeHolePlateParametersHolesItem], depth_mm: Literal[10], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureThreeHolePlateResult]:
        """feature.three-hole-plate; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['plane'] = plane
        parameters['lower_left_mm'] = lower_left_mm
        parameters['upper_right_mm'] = upper_right_mm
        parameters['holes'] = holes
        parameters['depth_mm'] = depth_mm
        return cast("Response[models.FeatureThreeHolePlateResult]", self._client._execute('feature.three-hole-plate', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def three_hole_plate_inspect(self, *, feature_id: str, document_id: str, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.FeatureThreeHolePlateInspectResult]:
        """feature.three-hole-plate-inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        return cast("Response[models.FeatureThreeHolePlateInspectResult]", self._client._execute('feature.three-hole-plate-inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def two_hole_plate(self, *, plane: Literal['front'], lower_left_mm: models.FeatureTwoHolePlateParametersLowerLeftMm, upper_right_mm: models.FeatureTwoHolePlateParametersUpperRightMm, holes: List[models.FeatureTwoHolePlateParametersHolesItem], depth_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureTwoHolePlateResult]:
        """feature.two-hole-plate; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['plane'] = plane
        parameters['lower_left_mm'] = lower_left_mm
        parameters['upper_right_mm'] = upper_right_mm
        parameters['holes'] = holes
        parameters['depth_mm'] = depth_mm
        return cast("Response[models.FeatureTwoHolePlateResult]", self._client._execute('feature.two-hole-plate', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def extrude(self, *, sketch_id: str, depth_mm: float, reverse: Union[bool, Unset] = UNSET, merge: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.FeatureExtrudeResult]:
        """feature.extrude; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['depth_mm'] = depth_mm
        if reverse is not UNSET:
            parameters['reverse'] = reverse
        if merge is not UNSET:
            parameters['merge'] = merge
        return cast("Response[models.FeatureExtrudeResult]", self._client._execute('feature.extrude', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def extrude_profile(self, *, sketch_id: str, profile_id: str, depth_mm: float, reverse: Union[bool, Unset] = UNSET, material: Union[Literal['add', 'cut'], Unset] = UNSET, support_distance_mm: Union[float, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureExtrudeProfileResult]:
        """feature.extrude-profile; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['profile_id'] = profile_id
        parameters['depth_mm'] = depth_mm
        if reverse is not UNSET:
            parameters['reverse'] = reverse
        if material is not UNSET:
            parameters['material'] = material
        if support_distance_mm is not UNSET:
            parameters['support_distance_mm'] = support_distance_mm
        return cast("Response[models.FeatureExtrudeProfileResult]", self._client._execute('feature.extrude-profile', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def cut_extrude(self, *, sketch_id: str, end_condition: Union[Literal['blind', 'through-all'], Unset] = UNSET, depth_mm: Union[float, Unset] = UNSET, reverse: Union[bool, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.FeatureCutExtrudeResult]:
        """feature.cut-extrude; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        if end_condition is not UNSET:
            parameters['end_condition'] = end_condition
        if depth_mm is not UNSET:
            parameters['depth_mm'] = depth_mm
        if reverse is not UNSET:
            parameters['reverse'] = reverse
        return cast("Response[models.FeatureCutExtrudeResult]", self._client._execute('feature.cut-extrude', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def simple_hole(self, *, entity_id: str, diameter_mm: float, center_mm: List[float], end_condition: Literal['through-all'], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSimpleHoleResult]:
        """feature.simple-hole; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['entity_id'] = entity_id
        parameters['diameter_mm'] = diameter_mm
        parameters['center_mm'] = center_mm
        parameters['end_condition'] = end_condition
        return cast("Response[models.FeatureSimpleHoleResult]", self._client._execute('feature.simple-hole', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def simple_hole_verify_scope(self, *, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSimpleHoleVerifyScopeResult]:
        """feature.simple-hole-verify-scope; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.FeatureSimpleHoleVerifyScopeResult]", self._client._execute('feature.simple-hole-verify-scope', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def simple_hole_inspect(self, *, feature_id: Union[str, Unset] = UNSET, document_id: str, expected_update_stamp: int, request_id: Optional[str] = None) -> Response[models.FeatureSimpleHoleInspectResult]:
        """feature.simple-hole-inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if feature_id is not UNSET:
            parameters['feature_id'] = feature_id
        return cast("Response[models.FeatureSimpleHoleInspectResult]", self._client._execute('feature.simple-hole-inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def subtract_prepare(self, *, main_feature_id: str, tool_feature_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSubtractPrepareResult]:
        """feature.subtract-prepare; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['main_feature_id'] = main_feature_id
        parameters['tool_feature_id'] = tool_feature_id
        return cast("Response[models.FeatureSubtractPrepareResult]", self._client._execute('feature.subtract-prepare', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def subtract(self, *, main_feature_id: str, tool_feature_id: str, ticket_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureSubtractResult]:
        """feature.subtract; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['main_feature_id'] = main_feature_id
        parameters['tool_feature_id'] = tool_feature_id
        parameters['ticket_id'] = ticket_id
        return cast("Response[models.FeatureSubtractResult]", self._client._execute('feature.subtract', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def revolve_cut(self, *, sketch_id: str, expected_profile_mm: List[float], axis_mm: List[float], angle_deg: Literal[90], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.FeatureRevolveCutResult]:
        """feature.revolve-cut; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['expected_profile_mm'] = expected_profile_mm
        parameters['axis_mm'] = axis_mm
        parameters['angle_deg'] = angle_deg
        return cast("Response[models.FeatureRevolveCutResult]", self._client._execute('feature.revolve-cut', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class PartOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def create_box(self, *, output: str, width_mm: float, height_mm: float, depth_mm: float, template: Union[str, Unset] = UNSET, overwrite: Union[bool, Unset] = UNSET, request_id: Optional[str] = None) -> Response[models.PartCreateBoxResult]:
        """part.create-box; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['output'] = output
        parameters['width_mm'] = width_mm
        parameters['height_mm'] = height_mm
        parameters['depth_mm'] = depth_mm
        if template is not UNSET:
            parameters['template'] = template
        if overwrite is not UNSET:
            parameters['overwrite'] = overwrite
        return cast("Response[models.PartCreateBoxResult]", self._client._execute('part.create-box', parameters, request_id=request_id))


class PlaneOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def offset(self, *, base_plane: Literal['top'], distance_mm: Literal[30], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.PlaneOffsetResult]:
        """plane.offset; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['base_plane'] = base_plane
        parameters['distance_mm'] = distance_mm
        return cast("Response[models.PlaneOffsetResult]", self._client._execute('plane.offset', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def inspect(self, *, feature_id: str, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.PlaneInspectResult]:
        """plane.inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        return cast("Response[models.PlaneInspectResult]", self._client._execute('plane.inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def reference_create(self, *, feature_id: str, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.PlaneReferenceCreateResult]:
        """plane.reference-create; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        return cast("Response[models.PlaneReferenceCreateResult]", self._client._execute('plane.reference-create', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def reference_resolve(self, *, reference: str, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.PlaneReferenceResolveResult]:
        """plane.reference-resolve; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['reference'] = reference
        return cast("Response[models.PlaneReferenceResolveResult]", self._client._execute('plane.reference-resolve', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def list(self, *, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.PlaneListResult]:
        """plane.list; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        return cast("Response[models.PlaneListResult]", self._client._execute('plane.list', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def create(self, *, base_id: str, second_id: Union[str, Unset] = UNSET, signed_offset_mm: Union[float, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.PlaneCreateResult]:
        """plane.create; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['base_id'] = base_id
        if second_id is not UNSET:
            parameters['second_id'] = second_id
        if signed_offset_mm is not UNSET:
            parameters['signed_offset_mm'] = signed_offset_mm
        return cast("Response[models.PlaneCreateResult]", self._client._execute('plane.create', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_offset(self, *, feature_id: str, base_id: str, expected_offset_mm: float, signed_offset_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.PlaneSetOffsetResult]:
        """plane.set-offset; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['base_id'] = base_id
        parameters['expected_offset_mm'] = expected_offset_mm
        parameters['signed_offset_mm'] = signed_offset_mm
        return cast("Response[models.PlaneSetOffsetResult]", self._client._execute('plane.set-offset', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class SketchOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def list(self, *, max_sketches: Union[int, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.SketchListResult]:
        """sketch.list; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        if max_sketches is not UNSET:
            parameters['max_sketches'] = max_sketches
        return cast("Response[models.SketchListResult]", self._client._execute('sketch.list', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def line_constraints(self, *, plane: Literal['front'], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchLineConstraintsResult]:
        """sketch.line-constraints; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['plane'] = plane
        return cast("Response[models.SketchLineConstraintsResult]", self._client._execute('sketch.line-constraints', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def constrain(self, *, sketch_id: str, mode: Literal['add', 'remove', 'verify'], relation: Literal['coincident', 'tangent', 'symmetric', 'pierce', 'horizontal-distance', 'vertical-distance'], element_ids: List[str], bind_driver: Union[bool, Unset] = UNSET, segment_references: Union[bool, Unset] = UNSET, guide_sketch_id: Union[str, Unset] = UNSET, distance_mm: Union[float, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchConstrainResult]:
        """sketch.constrain; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['mode'] = mode
        parameters['relation'] = relation
        parameters['element_ids'] = element_ids
        if bind_driver is not UNSET:
            parameters['bind_driver'] = bind_driver
        if segment_references is not UNSET:
            parameters['segment_references'] = segment_references
        if guide_sketch_id is not UNSET:
            parameters['guide_sketch_id'] = guide_sketch_id
        if distance_mm is not UNSET:
            parameters['distance_mm'] = distance_mm
        return cast("Response[models.SketchConstrainResult]", self._client._execute('sketch.constrain', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def dimension_pitch(self, *, sketch_id: str, anchor_id: str, pitch_x_mm: float, pitch_y_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchDimensionPitchResult]:
        """sketch.dimension-pitch; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['anchor_id'] = anchor_id
        parameters['pitch_x_mm'] = pitch_x_mm
        parameters['pitch_y_mm'] = pitch_y_mm
        return cast("Response[models.SketchDimensionPitchResult]", self._client._execute('sketch.dimension-pitch', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_grid(self, *, sketch_id: str, anchor_id: str, from_x_mm: float, from_y_mm: float, pitch_x_mm: float, pitch_y_mm: float, from_diameter_mm: float, diameter_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchSetGridResult]:
        """sketch.set-grid; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['anchor_id'] = anchor_id
        parameters['from_x_mm'] = from_x_mm
        parameters['from_y_mm'] = from_y_mm
        parameters['pitch_x_mm'] = pitch_x_mm
        parameters['pitch_y_mm'] = pitch_y_mm
        parameters['from_diameter_mm'] = from_diameter_mm
        parameters['diameter_mm'] = diameter_mm
        return cast("Response[models.SketchSetGridResult]", self._client._execute('sketch.set-grid', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def set_pitch(self, *, sketch_id: str, anchor_id: str, from_x_mm: float, from_y_mm: float, pitch_x_mm: float, pitch_y_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchSetPitchResult]:
        """sketch.set-pitch; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['anchor_id'] = anchor_id
        parameters['from_x_mm'] = from_x_mm
        parameters['from_y_mm'] = from_y_mm
        parameters['pitch_x_mm'] = pitch_x_mm
        parameters['pitch_y_mm'] = pitch_y_mm
        return cast("Response[models.SketchSetPitchResult]", self._client._execute('sketch.set-pitch', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def edit_segment(self, *, sketch_id: str, mode: Literal['add-line', 'add-arc', 'add-circle', 'delete', 'set-construction'], segment_id: Union[str, Unset] = UNSET, construction: Union[bool, Unset] = UNSET, start_mm: Union[List[float], Unset] = UNSET, end_mm: Union[List[float], Unset] = UNSET, center_mm: Union[List[float], Unset] = UNSET, radius_mm: Union[float, Unset] = UNSET, rotation: Union[Literal[-1, 1], Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchEditSegmentResult]:
        """sketch.edit-segment; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['mode'] = mode
        if segment_id is not UNSET:
            parameters['segment_id'] = segment_id
        if construction is not UNSET:
            parameters['construction'] = construction
        if start_mm is not UNSET:
            parameters['start_mm'] = start_mm
        if end_mm is not UNSET:
            parameters['end_mm'] = end_mm
        if center_mm is not UNSET:
            parameters['center_mm'] = center_mm
        if radius_mm is not UNSET:
            parameters['radius_mm'] = radius_mm
        if rotation is not UNSET:
            parameters['rotation'] = rotation
        return cast("Response[models.SketchEditSegmentResult]", self._client._execute('sketch.edit-segment', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def link_diameter(self, *, sketch_id: str, mode: Literal['create', 'set'], segment_ids: List[str], from_mm: float, diameter_mm: float, profile_id: Union[str, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchLinkDiameterResult]:
        """sketch.link-diameter; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['mode'] = mode
        parameters['segment_ids'] = segment_ids
        parameters['from_mm'] = from_mm
        parameters['diameter_mm'] = diameter_mm
        if profile_id is not UNSET:
            parameters['profile_id'] = profile_id
        return cast("Response[models.SketchLinkDiameterResult]", self._client._execute('sketch.link-diameter', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def line_length(self, *, sketch_id: str, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchLineLengthResult]:
        """sketch.line-length; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        return cast("Response[models.SketchLineLengthResult]", self._client._execute('sketch.line-length', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def line_length_inspect(self, *, sketch_id: str, document_id: str, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.SketchLineLengthInspectResult]:
        """sketch.line-length-inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        return cast("Response[models.SketchLineLengthInspectResult]", self._client._execute('sketch.line-length-inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def line_constraints_inspect(self, *, sketch_id: str, document_id: str, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.SketchLineConstraintsInspectResult]:
        """sketch.line-constraints-inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        return cast("Response[models.SketchLineConstraintsInspectResult]", self._client._execute('sketch.line-constraints-inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def perpendicular_lines(self, *, plane: Literal['front'], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchPerpendicularLinesResult]:
        """sketch.perpendicular-lines; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['plane'] = plane
        return cast("Response[models.SketchPerpendicularLinesResult]", self._client._execute('sketch.perpendicular-lines', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def perpendicular_lines_inspect(self, *, sketch_id: str, document_id: str, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.SketchPerpendicularLinesInspectResult]:
        """sketch.perpendicular-lines-inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        return cast("Response[models.SketchPerpendicularLinesInspectResult]", self._client._execute('sketch.perpendicular-lines-inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def inspect(self, *, sketch_id: str, max_segments: Union[int, Unset] = UNSET, references: Union[bool, Unset] = UNSET, circle_relations: Union[bool, Unset] = UNSET, material_profiles: Union[bool, Unset] = UNSET, segment_references: Union[bool, Unset] = UNSET, element_id: Union[str, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, request_id: Optional[str] = None) -> Response[models.SketchInspectResult]:
        """sketch.inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        if max_segments is not UNSET:
            parameters['max_segments'] = max_segments
        if references is not UNSET:
            parameters['references'] = references
        if circle_relations is not UNSET:
            parameters['circle_relations'] = circle_relations
        if material_profiles is not UNSET:
            parameters['material_profiles'] = material_profiles
        if segment_references is not UNSET:
            parameters['segment_references'] = segment_references
        if element_id is not UNSET:
            parameters['element_id'] = element_id
        return cast("Response[models.SketchInspectResult]", self._client._execute('sketch.inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp))


    def rectangle(self, *, plane: Literal['front', 'top', 'right'], width_mm: float, height_mm: float, center_x_mm: Union[float, Unset] = UNSET, center_y_mm: Union[float, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.SketchRectangleResult]:
        """sketch.rectangle; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['plane'] = plane
        parameters['width_mm'] = width_mm
        parameters['height_mm'] = height_mm
        if center_x_mm is not UNSET:
            parameters['center_x_mm'] = center_x_mm
        if center_y_mm is not UNSET:
            parameters['center_y_mm'] = center_y_mm
        return cast("Response[models.SketchRectangleResult]", self._client._execute('sketch.rectangle', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def polygon(self, *, plane: Literal['front', 'top', 'right'], vertices_mm: List[models.SketchPolygonParametersVerticesMmItem], document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.SketchPolygonResult]:
        """sketch.polygon; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['plane'] = plane
        parameters['vertices_mm'] = vertices_mm
        return cast("Response[models.SketchPolygonResult]", self._client._execute('sketch.polygon', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def contour(self, *, plane: Literal['front', 'top', 'right'], start_mm: models.SketchContourParametersStartMm, segments: List[Union[models.SketchContourParametersSegmentsItemVariant1, models.SketchContourParametersSegmentsItemVariant2, models.SketchContourParametersSegmentsItemVariant3]], profile: Union[Literal['mixed'], Unset] = UNSET, holes: Union[List[models.SketchContourParametersHolesItem], Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchContourResult]:
        """sketch.contour; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['plane'] = plane
        parameters['start_mm'] = start_mm
        parameters['segments'] = segments
        if profile is not UNSET:
            parameters['profile'] = profile
        if holes is not UNSET:
            parameters['holes'] = holes
        return cast("Response[models.SketchContourResult]", self._client._execute('sketch.contour', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def loops(self, *, plane: Literal['front', 'top', 'right', 'face', 'reference'], loops: List[models.SketchLoopsParametersLoopsItem], support_id: Union[str, Unset] = UNSET, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchLoopsResult]:
        """sketch.loops; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['plane'] = plane
        parameters['loops'] = loops
        if support_id is not UNSET:
            parameters['support_id'] = support_id
        return cast("Response[models.SketchLoopsResult]", self._client._execute('sketch.loops', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def circle(self, *, plane: Literal['front', 'top', 'right'], radius_mm: float, center_x_mm: Union[float, Unset] = UNSET, center_y_mm: Union[float, Unset] = UNSET, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.SketchCircleResult]:
        """sketch.circle; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['plane'] = plane
        parameters['radius_mm'] = radius_mm
        if center_x_mm is not UNSET:
            parameters['center_x_mm'] = center_x_mm
        if center_y_mm is not UNSET:
            parameters['center_y_mm'] = center_y_mm
        return cast("Response[models.SketchCircleResult]", self._client._execute('sketch.circle', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def fix_center(self, *, sketch_id: str, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.SketchFixCenterResult]:
        """sketch.fix-center; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        return cast("Response[models.SketchFixCenterResult]", self._client._execute('sketch.fix-center', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def dimension_diameter(self, *, sketch_id: str, diameter_mm: float, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.SketchDimensionDiameterResult]:
        """sketch.dimension-diameter; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['diameter_mm'] = diameter_mm
        return cast("Response[models.SketchDimensionDiameterResult]", self._client._execute('sketch.dimension-diameter', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def dimension_circle_position(self, *, sketch_id: str, diameter_id: str, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.SketchDimensionCirclePositionResult]:
        """sketch.dimension-circle-position; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['diameter_id'] = diameter_id
        return cast("Response[models.SketchDimensionCirclePositionResult]", self._client._execute('sketch.dimension-circle-position', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def dimension_rectangle(self, *, sketch_id: str, width_mm: float, height_mm: float, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.SketchDimensionRectangleResult]:
        """sketch.dimension-rectangle; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['sketch_id'] = sketch_id
        parameters['width_mm'] = width_mm
        parameters['height_mm'] = height_mm
        return cast("Response[models.SketchDimensionRectangleResult]", self._client._execute('sketch.dimension-rectangle', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def circle_on_face(self, *, entity_id: str, center_mm: List[float], radius_mm: float, document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchCircleOnFaceResult]:
        """sketch.circle-on-face; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['entity_id'] = entity_id
        parameters['center_mm'] = center_mm
        parameters['radius_mm'] = radius_mm
        return cast("Response[models.SketchCircleOnFaceResult]", self._client._execute('sketch.circle-on-face', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def circle_on_plane(self, *, feature_id: str, radius_mm: Literal[5], document_id: str, expected_update_stamp: int, lease_id: str, request_id: Optional[str] = None) -> Response[models.SketchCircleOnPlaneResult]:
        """sketch.circle-on-plane; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['radius_mm'] = radius_mm
        return cast("Response[models.SketchCircleOnPlaneResult]", self._client._execute('sketch.circle-on-plane', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


    def plane_inspect(self, *, feature_id: str, sketch_id: str, document_id: str, expected_update_stamp: int, lease_id: Optional[str] = None, request_id: Optional[str] = None) -> Response[models.SketchPlaneInspectResult]:
        """sketch.plane-inspect; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['feature_id'] = feature_id
        parameters['sketch_id'] = sketch_id
        return cast("Response[models.SketchPlaneInspectResult]", self._client._execute('sketch.plane-inspect', parameters, request_id=request_id, document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))


class WorkspaceOperations:
    def __init__(self, client: Dispatcher) -> None:
        self._client = client

    def upload_begin(self, *, path: str, size_bytes: int, sha256: str, overwrite: Union[bool, Unset] = UNSET, request_id: Optional[str] = None) -> Response[models.WorkspaceUploadBeginResult]:
        """workspace.upload-begin; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['path'] = path
        parameters['size_bytes'] = size_bytes
        parameters['sha256'] = sha256
        if overwrite is not UNSET:
            parameters['overwrite'] = overwrite
        return cast("Response[models.WorkspaceUploadBeginResult]", self._client._execute('workspace.upload-begin', parameters, request_id=request_id))


    def upload_chunk(self, *, transfer_id: str, offset: int, data: str, request_id: Optional[str] = None) -> Response[models.WorkspaceUploadChunkResult]:
        """workspace.upload-chunk; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['transfer_id'] = transfer_id
        parameters['offset'] = offset
        parameters['data'] = data
        return cast("Response[models.WorkspaceUploadChunkResult]", self._client._execute('workspace.upload-chunk', parameters, request_id=request_id))


    def upload_status(self, *, transfer_id: str, request_id: Optional[str] = None) -> Response[models.WorkspaceUploadStatusResult]:
        """workspace.upload-status; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['transfer_id'] = transfer_id
        return cast("Response[models.WorkspaceUploadStatusResult]", self._client._execute('workspace.upload-status', parameters, request_id=request_id))


    def upload_commit(self, *, transfer_id: str, request_id: Optional[str] = None) -> Response[models.WorkspaceUploadCommitResult]:
        """workspace.upload-commit; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['transfer_id'] = transfer_id
        return cast("Response[models.WorkspaceUploadCommitResult]", self._client._execute('workspace.upload-commit', parameters, request_id=request_id))


    def upload_abort(self, *, transfer_id: str, request_id: Optional[str] = None) -> Response[models.WorkspaceUploadAbortResult]:
        """workspace.upload-abort; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['transfer_id'] = transfer_id
        return cast("Response[models.WorkspaceUploadAbortResult]", self._client._execute('workspace.upload-abort', parameters, request_id=request_id))


    def download_begin(self, *, path: str, request_id: Optional[str] = None) -> Response[models.WorkspaceDownloadBeginResult]:
        """workspace.download-begin; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['path'] = path
        return cast("Response[models.WorkspaceDownloadBeginResult]", self._client._execute('workspace.download-begin', parameters, request_id=request_id))


    def download_chunk(self, *, transfer_id: str, offset: int, length: int, request_id: Optional[str] = None) -> Response[models.WorkspaceDownloadChunkResult]:
        """workspace.download-chunk; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['transfer_id'] = transfer_id
        parameters['offset'] = offset
        parameters['length'] = length
        return cast("Response[models.WorkspaceDownloadChunkResult]", self._client._execute('workspace.download-chunk', parameters, request_id=request_id))


    def download_end(self, *, transfer_id: str, request_id: Optional[str] = None) -> Response[models.WorkspaceDownloadEndResult]:
        """workspace.download-end; runtime validation enforces bounds, conditions and context."""
        parameters: Dict[str, object] = {}
        parameters['transfer_id'] = transfer_id
        return cast("Response[models.WorkspaceDownloadEndResult]", self._client._execute('workspace.download-end', parameters, request_id=request_id))


class GeneratedAPI:
    def __init__(self) -> None:
        self.assembly = AssemblyOperations(self)
        self.daemon = DaemonOperations(self)
        self.dimension = DimensionOperations(self)
        self.document = DocumentOperations(self)
        self.drawing = DrawingOperations(self)
        self.entity = EntityOperations(self)
        self.feature = FeatureOperations(self)
        self.part = PartOperations(self)
        self.plane = PlaneOperations(self)
        self.sketch = SketchOperations(self)
        self.workspace = WorkspaceOperations(self)

    def _execute(self, operation: str, parameters: Optional[Dict[str, object]] = None, *, request_id: Optional[str] = None, document_id: Optional[str] = None, expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None) -> Response[JSONValue]:
        raise NotImplementedError
