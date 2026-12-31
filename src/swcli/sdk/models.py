"""Generated from operation/result schemas; edit scripts/dev/generate-sdk.py instead."""

from typing import Dict, List, Literal, TypedDict, Union
from .runtime import JSONValue


class _DocumentStateRequired(TypedDict):
    title: str
    path: str
    type: int
    modified: bool
    update_stamp: Union[int, None]


class DocumentState(_DocumentStateRequired, total=False):
    document_id: str
    current: bool
    active: bool


class ArtifactContentError(TypedDict):
    code: str
    message: str


class _ArtifactContentRequired(TypedDict):
    status: Literal['ready', 'attached', 'too_large', 'unavailable', 'unsupported']
    limit_bytes: Literal[8388608]


class ArtifactContent(_ArtifactContentRequired, total=False):
    data_base64: str
    sha256: str
    media_type: str
    preview_media_type: str
    uri: str
    preview_size_bytes: int
    preview_sha256: str
    error: ArtifactContentError


class _ArtifactRequired(TypedDict):
    kind: str
    path: str
    size_bytes: int


class Artifact(_ArtifactRequired, total=False):
    format: Literal['STEP', 'STP', 'GLB', 'STL', '3MF', 'AMF', 'PDF', 'DWG']
    media_type: str
    content: ArtifactContent


class _LeaseStateRequired(TypedDict):
    document_id: str
    session_id: str
    expires_in_seconds: float


class LeaseState(_LeaseStateRequired, total=False):
    lease_id: str


class DaemonHealthParameters(TypedDict):
    pass


class DaemonHealthResultRecoveryErrorVariant1(TypedDict):
    code: str
    message: str


class DaemonHealthResultHostVariant1(TypedDict):
    revision: str
    solidworks_revision: str
    language: str
    process_id: int
    visible: bool
    startup_wait_seconds: float
    owned_by_daemon: bool
    shared_interactive: bool
    platform: Literal['windows', 'macos-wine', 'linux-wine']


class DaemonHealthResult(TypedDict):
    server_version: str
    protocol_versions: List[str]
    worker_alive: bool
    host_connected: bool
    recovery_required: bool
    recovery_error: Union[DaemonHealthResultRecoveryErrorVariant1, None]
    host: Union[DaemonHealthResultHostVariant1, None]


DaemonRuntimeStatusParameters = DaemonHealthParameters


class DaemonRuntimeStatusResultSwProcessesItem(TypedDict):
    process_id: int
    visible: Union[bool, None]


class DaemonRuntimeStatusResult(TypedDict):
    daemon_running: Union[bool, None]
    host_connected: Union[bool, None]
    sw_running: Union[bool, None]
    user_sw_running: Union[bool, None]
    daemon_sw_owned: Union[bool, None]
    daemon_sw_visible: Union[bool, None]
    other_sw_running: Union[bool, None]
    daemon_reachable: bool
    daemon_state: Literal['unknown', 'stopped', 'starting', 'ready', 'degraded']
    daemon_sw_pid: Union[int, None]
    visibility_source: Literal['startup-report', 'top-level-windows', 'unavailable']
    visibility_current: bool
    sw_processes: Union[List[DaemonRuntimeStatusResultSwProcessesItem], None]
    pid_namespace: Literal['windows', 'unavailable']
    process_scope: Literal['daemon-host', 'client-host', 'unavailable']
    health: Union[Dict[str, JSONValue], None]
    probe_errors: List[ArtifactContentError]


class DaemonCapabilitiesParameters(TypedDict, total=False):
    include_schemas: bool
    operation: str


class DaemonCapabilitiesResultTransport(TypedDict):
    tls: bool
    authenticated: bool


class DaemonCapabilitiesResultWorkspaceVariant2(TypedDict):
    root: str
    max_file_bytes: int
    chunk_bytes: int
    active_upload_limit: int
    active_download_limit: int
    expires_after_seconds: int


class DaemonCapabilitiesResultExportFormats(TypedDict):
    part: List[str]
    assembly: List[str]
    drawing: List[str]


class DaemonCapabilitiesResultRequestReplay(TypedDict):
    supported: Literal[True]
    max_entries: int
    max_bytes: int
    scope: Literal['daemon']


class _DaemonCapabilitiesResultRequired(TypedDict):
    export_formats: DaemonCapabilitiesResultExportFormats
    protocol_versions: List[str]
    server_version: str
    host: Union[DaemonHealthResultHostVariant1, None]
    operations: List[str]
    request_replay: DaemonCapabilitiesResultRequestReplay
    worker_alive: bool
    host_connected: bool
    recovery_required: bool
    recovery_error: Union[DaemonHealthResultRecoveryErrorVariant1, None]


class DaemonCapabilitiesResult(_DaemonCapabilitiesResultRequired, total=False):
    transport: DaemonCapabilitiesResultTransport
    workspace: Union[None, DaemonCapabilitiesResultWorkspaceVariant2]
    operation_schemas: Dict[str, Dict[str, JSONValue]]
    operation_result_schemas: Dict[str, Dict[str, JSONValue]]


DaemonShutdownParameters = DaemonHealthParameters


class _DaemonShutdownResultRequired(TypedDict):
    stopping: Literal[True]


class DaemonShutdownResult(_DaemonShutdownResultRequired, total=False):
    host_already_disconnected: bool


class DocumentCreateParameters(TypedDict, total=False):
    type: Literal['part', 'assembly', 'drawing']
    template: str
    projection: Literal['first-angle', 'third-angle']


class DocumentCreateResultWarningsItem(TypedDict):
    code: str
    message: str


class DocumentCreateResultError(TypedDict):
    type: str
    message: str


class _DocumentCreateResultTemplateRequired(TypedDict):
    ok: bool
    path: Union[str, None]
    source: str


class DocumentCreateResultTemplate(_DocumentCreateResultTemplateRequired, total=False):
    configured_path: Union[str, None]
    searched_roots: List[str]


class _DocumentCreateResultSheetRequired(TypedDict):
    name: str
    properties: List[Union[float, bool]]
    format_path: str
    format_available: bool
    projection: Literal['first-angle', 'third-angle']


class DocumentCreateResultSheet(_DocumentCreateResultSheetRequired, total=False):
    unit: Literal['meter']


class _DocumentCreateResultViewsItemRequired(TypedDict):
    name: str
    path: str
    configuration: str
    position: List[float]
    outline: List[float]
    scale: List[float]
    transform: List[float]


class DocumentCreateResultViewsItem(_DocumentCreateResultViewsItemRequired, total=False):
    unit: Literal['meter']
    coordinate_system: Literal['sheet']
    role: Literal['front', 'top', 'left', 'right']


class _DocumentCreateResultDiagnosticsIssuesItemRequired(TypedDict):
    index: int
    name: str
    type: str
    code: int
    severity: Literal['error', 'warning']


class DocumentCreateResultDiagnosticsIssuesItem(_DocumentCreateResultDiagnosticsIssuesItemRequired, total=False):
    code_name: Literal['swFeatureErrorUnknown', 'swFeatureErrorCutNotIntersectModel']


class DocumentCreateResultDiagnostics(TypedDict):
    healthy: bool
    issues: List[DocumentCreateResultDiagnosticsIssuesItem]
    issue_count: int
    scanned_feature_count: int
    truncated: bool
    limit: int


class DocumentCreateResultCleanupErrorsItem(TypedDict):
    stage: str
    error: str


class _DocumentCreateResultRequired(TypedDict):
    ok: bool
    action: Literal['document.create']


class DocumentCreateResult(_DocumentCreateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    created: Literal[True]
    template: DocumentCreateResultTemplate
    sheet: DocumentCreateResultSheet
    views: List[DocumentCreateResultViewsItem]
    diagnostics: DocumentCreateResultDiagnostics
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class DrawingBomListParameters(TypedDict):
    pass


class DrawingBomListResultTablesItemColumnsItem(TypedDict):
    index: int
    title: str
    native_type: int
    custom_property: str


class DrawingBomListResultTablesItemRowsItemComponentsItem(TypedDict):
    name: str
    path: str
    configuration: str


class DrawingBomListResultTablesItemRowsItem(TypedDict):
    index: int
    header: bool
    cells: List[str]
    components: List[DrawingBomListResultTablesItemRowsItemComponentsItem]


class DrawingBomListResultTablesItem(TypedDict):
    name: str
    model: str
    configuration: str
    matching_views: List[str]
    columns: List[DrawingBomListResultTablesItemColumnsItem]
    rows: List[DrawingBomListResultTablesItemRowsItem]


class _DrawingBomListResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.bom.list']


class DrawingBomListResult(_DrawingBomListResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet_name: str
    tables: List[DrawingBomListResultTablesItem]
    read_only: bool


class DrawingBomEditParameters(TypedDict):
    table_name: str
    row: int
    column: int
    expected_text: str
    replacement: str


class DrawingBomEditResultMutation(TypedDict):
    attempted: bool
    may_have_changed: bool


class DrawingBomEditResultCleanupErrorsItem(TypedDict):
    stage: str
    error: DocumentCreateResultError


class _DrawingBomEditResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.bom.edit']
    mutation: DrawingBomEditResultMutation


class DrawingBomEditResult(_DrawingBomEditResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet_name: str
    tables: List[DrawingBomListResultTablesItem]
    table_name: str
    row: int
    column: int
    changed: bool
    cleanup_errors: List[DrawingBomEditResultCleanupErrorsItem]


class DrawingBomInsertParameters(TypedDict):
    source_document_id: str
    view_name: str
    configuration: str
    template: str
    x_mm: float
    y_mm: float


class DrawingBomInsertResultMutation(TypedDict):
    attempted: bool
    may_have_changed: bool
    annotation_returned: bool


class _DrawingBomInsertResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.bom.insert']
    mutation: DrawingBomInsertResultMutation


class DrawingBomInsertResult(_DrawingBomInsertResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet_name: str
    tables: List[DrawingBomListResultTablesItem]
    view_name: str
    template_path: str
    source_unchanged: bool
    cleanup_errors: List[DrawingBomEditResultCleanupErrorsItem]


class DrawingHoleTableInspectParameters(TypedDict):
    sheet: str
    parent_view: str
    configuration: str
    source_document_id: str


class DrawingHoleTableInspectResultTableHolesItem(TypedDict):
    tag: str
    x_mm: float
    y_mm: float
    diameter_mm: float


class DrawingHoleTableInspectResultTable(TypedDict):
    feature: str
    rows: List[List[str]]
    raw_rows: List[List[str]]
    location_use_document_precision: bool
    location_precision: int
    holes: List[DrawingHoleTableInspectResultTableHolesItem]


class _DrawingHoleTableInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.hole-table.inspect']


class DrawingHoleTableInspectResult(_DrawingHoleTableInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet: str
    view_name: str
    table: DrawingHoleTableInspectResultTable


class DrawingHoleTableInsertParameters(TypedDict):
    sheet: str
    parent_view: str
    configuration: str
    source_document_id: str


class _DrawingHoleTableInsertResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.hole-table.insert']


class DrawingHoleTableInsertResult(_DrawingHoleTableInsertResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet: str
    view_name: str
    table: DrawingHoleTableInspectResultTable
    mutation: DrawingBomEditResultMutation
    cleanup_errors: List[DocumentCreateResultError]


class DrawingRevisionTableInspectParameters(TypedDict):
    sheet: str


class DrawingRevisionTableInspectResultTableRevisionsItem(TypedDict):
    id: int
    row: int
    revision: str


class DrawingRevisionTableInspectResultTable(TypedDict):
    columns: List[int]
    rows: List[List[str]]
    revisions: List[DrawingRevisionTableInspectResultTableRevisionsItem]


class _DrawingRevisionTableInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.revision-table.inspect']


class DrawingRevisionTableInspectResult(_DrawingRevisionTableInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet: str
    table: DrawingRevisionTableInspectResultTable


class DrawingRevisionTableInsertParameters(TypedDict):
    sheet: str
    template: str


class _DrawingRevisionTableInsertResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.revision-table.insert']


class DrawingRevisionTableInsertResult(_DrawingRevisionTableInsertResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet: str
    table: DrawingRevisionTableInspectResultTable
    mutation: DrawingBomEditResultMutation
    row_attempted: bool


class DrawingRevisionTableEditParameters(TypedDict):
    sheet: str
    expected_text: str
    replacement: str


class _DrawingRevisionTableEditResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.revision-table.edit']


class DrawingRevisionTableEditResult(_DrawingRevisionTableEditResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet: str
    table: DrawingRevisionTableInspectResultTable
    mutation: DrawingBomEditResultMutation
    changed: bool
    save_flag_attempted: bool


class DrawingRevisionTablePrintPdfParameters(TypedDict):
    sheet: str
    output: str


class _DrawingRevisionTablePrintPdfResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.revision-table.print-pdf']


class DrawingRevisionTablePrintPdfResult(_DrawingRevisionTablePrintPdfResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet: str
    output: str
    printer: Literal['Microsoft Print to PDF']
    print_attempted: bool
    size_bytes: int
    sha256: str
    queue_evidence: Literal['matched_exact_job', 'no_job_seen']
    queue_error: DocumentCreateResultError
    source_unchanged: bool


class DrawingSheetListParameters(TypedDict):
    pass


class _DrawingSheetListResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.sheet.list']


class DrawingSheetListResult(_DrawingSheetListResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet_names: List[str]
    current_sheet: str
    read_only: Literal[True]
    update_stamp: int


DrawingSheetCurrentParameters = DrawingSheetListParameters


class _DrawingSheetCurrentResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.sheet.current']


class DrawingSheetCurrentResult(_DrawingSheetCurrentResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet_names: List[str]
    current_sheet: str
    read_only: Literal[True]
    update_stamp: int


class DrawingSheetActivateParameters(TypedDict):
    sheet: str
    expected_current_sheet: str


class _DrawingSheetActivateResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.sheet.activate']
    mutation: DrawingBomEditResultMutation


class DrawingSheetActivateResult(_DrawingSheetActivateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sheet_names: List[str]
    current_sheet: str
    read_only: Literal[True]
    update_stamp: int
    previous_sheet: str
    requested_sheet: str
    changed: bool


class DrawingDetailParameters(TypedDict):
    sheet: str
    parent_view: str
    source_path: str
    configuration: str
    label: str


class DrawingDetailResultDetail(TypedDict):
    view: DocumentCreateResultViewsItem
    label: str
    parent_view: str
    parent_sketch_circle_m: List[float]


class _DrawingDetailResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.detail']


class DrawingDetailResult(_DrawingDetailResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    parent_native_type: int
    sheet: DocumentCreateResultSheet
    views: List[DocumentCreateResultViewsItem]
    detail: DrawingDetailResultDetail
    mutation: DrawingBomEditResultMutation
    verified: bool
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class DrawingDetailLabelSetParameters(TypedDict):
    sheet: str
    parent_view: str
    source_path: str
    configuration: str
    label: str
    replacement: str


class _DrawingDetailLabelSetResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.detail-label-set']


class DrawingDetailLabelSetResult(_DrawingDetailLabelSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    parent_native_type: int
    sheet: DocumentCreateResultSheet
    views: List[DocumentCreateResultViewsItem]
    detail: DrawingDetailResultDetail
    mutation: DrawingBomEditResultMutation
    verified: bool
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    previous_label: str


class DrawingDetailCreateParameters(TypedDict):
    sheet: str
    parent_view: str
    source_path: str
    configuration: str
    label: str
    parent_sketch_circle_mm: List[float]
    position_mm: List[float]


class _DrawingDetailCreateResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.detail-create']


class DrawingDetailCreateResult(_DrawingDetailCreateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    parent_native_type: int
    sheet: DocumentCreateResultSheet
    views: List[DocumentCreateResultViewsItem]
    detail: DrawingDetailResultDetail
    mutation: DrawingBomEditResultMutation
    verified: bool
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class DrawingSectionParameters(TypedDict):
    sheet: str
    parent_view: str
    source_path: str
    configuration: str
    label: Literal['A']


class DrawingSectionResultSection(TypedDict):
    view: DocumentCreateResultViewsItem
    label: Literal['A']
    parent_view: str
    native_line_vertices: List[float]


class DrawingSectionResultNativeSectionLineObservation(TypedDict, total=False):
    section_line_data: List[float]
    parent_view_line_data: List[float]


class _DrawingSectionResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.section']


class DrawingSectionResult(_DrawingSectionResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    parent_native_type: int
    sheet: DocumentCreateResultSheet
    views: List[DocumentCreateResultViewsItem]
    mutation: DrawingBomEditResultMutation
    verified: bool
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    section: DrawingSectionResultSection
    native_section_line_observation: DrawingSectionResultNativeSectionLineObservation


class DrawingSectionCreateParameters(TypedDict):
    sheet: str
    parent_view: str
    source_path: str
    configuration: str
    label: Literal['A']
    parent_sketch_line_y_mm: List[float]
    position_mm: List[float]


class _DrawingSectionCreateResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.section-create']


class DrawingSectionCreateResult(_DrawingSectionCreateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    parent_native_type: int
    sheet: DocumentCreateResultSheet
    views: List[DocumentCreateResultViewsItem]
    mutation: DrawingBomEditResultMutation
    verified: bool
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    section: DrawingSectionResultSection
    native_section_line_observation: DrawingSectionResultNativeSectionLineObservation


class DrawingProjectedViewInspectParameters(TypedDict):
    source_document_id: str


class DrawingProjectedViewInspectResultViewsItem(TypedDict):
    name: str
    role: Literal['front', 'top']
    type: Literal[7, 4]
    configuration: str
    position_m: List[float]
    outline_m: List[float]
    transform: List[float]
    scale_ratio: List[float]
    alignment: Literal[0, 1, 2]
    dependent_count: int
    base_same: List[Literal[1]]
    source_same: List[Literal[1]]
    use_sheet_scale: bool
    use_parent_scale: bool


class _DrawingProjectedViewInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.projected-view.inspect']


class DrawingProjectedViewInspectResult(_DrawingProjectedViewInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['existing-front-aligned-top-v1']
    native_verified: Literal[False]
    source_document_id: str
    sheet: str
    parent_view: str
    configuration: str
    projection: Literal['first-angle', 'third-angle']
    sheet_properties: List[float]
    state: Literal['front-only', 'projected']
    target_position_m: List[float]
    views: List[DrawingProjectedViewInspectResultViewsItem]
    read_only: bool
    update_stamp: int
    snapshot_id: str


class DrawingProjectedViewCreateParameters(TypedDict):
    source_document_id: str
    snapshot_id: str
    sheet: str
    parent_view: str


class DrawingProjectedViewCreateResultMutation(TypedDict):
    attempted: bool
    may_have_changed: bool
    native_succeeded: bool


class DrawingProjectedViewCreateResultCleanupErrorsItem(TypedDict):
    type: str
    message: str


class _DrawingProjectedViewCreateResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.projected-view.create']
    mutation: DrawingProjectedViewCreateResultMutation
    selection_attempted: bool
    cleanup_errors: List[DrawingProjectedViewCreateResultCleanupErrorsItem]


class DrawingProjectedViewCreateResult(_DrawingProjectedViewCreateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['existing-front-aligned-top-v1']
    native_verified: Literal[False]
    source_document_id: str
    sheet: str
    parent_view: str
    configuration: str
    projection: Literal['first-angle', 'third-angle']
    sheet_properties: List[float]
    state: Literal['front-only', 'projected']
    target_position_m: List[float]
    views: List[DrawingProjectedViewInspectResultViewsItem]
    read_only: bool
    update_stamp: int
    snapshot_id: str


class DrawingDimensionPreflightParameters(TypedDict):
    source_document_id: str
    source_update_stamp: int
    entity_id: str
    configuration: str
    sheet: str
    view: str
    x_mm: float
    y_mm: float


class DrawingDimensionPreflightResultMutation(TypedDict):
    attempted: Literal[False]
    may_have_changed: Literal[False]
    native_succeeded: Literal[False]


class DrawingDimensionPreflightResultObservation(TypedDict):
    source_document_id: str
    source_update_stamp: int
    entity_id: str
    configuration: str
    sheet: str
    view: str
    update_stamp: int
    drawing_read_only: bool
    source_read_only: Literal[True]
    source_sha256: str
    drawing_sha256: str
    insertion_point_sheet_m: List[float]
    view_position_m: List[float]
    view_scale_ratio: List[float]
    sheet_scale_ratio: List[float]
    raw_model_to_view_transform: List[float]
    transform_interpretation: Literal['uninterpreted-native-array']
    target_parameter_points_m: List[List[float]]
    target_coordinate_system: Literal['part-model']
    target_view_points_m: List[List[float]]
    dimension_input_prompt_enabled: bool
    visibility_verified: Literal[True]
    state_unchanged: Literal[True]


class _DrawingDimensionPreflightResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.dimension.preflight']
    scope: Literal['front-horizontal-model-edge-candidate-v1']
    ready: Literal[False]
    native_verified: Literal[False]
    association_verified: Literal[False]
    blockers: List[str]
    mutation: DrawingDimensionPreflightResultMutation
    cleanup_errors: List[str]


class DrawingDimensionPreflightResult(_DrawingDimensionPreflightResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    observation: DrawingDimensionPreflightResultObservation


DrawingDimensionCreateParameters = DrawingDimensionPreflightParameters


class _DrawingDimensionCreateResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.dimension.create']
    scope: Literal['front-horizontal-model-edge-candidate-v1']
    ready: Literal[False]
    native_verified: Literal[False]
    association_verified: Literal[False]
    blockers: List[str]
    mutation: DrawingProjectedViewCreateResultMutation
    cleanup_errors: List[str]


class DrawingDimensionCreateResult(_DrawingDimensionCreateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    observation: DrawingDimensionPreflightResultObservation
    value_m: float
    annotation_origin_m: List[float]
    attached: Literal[True]
    override: Literal[False]
    dimension_input_prompt_after: bool
    prompt_restored: Literal[True]


DrawingViewInsertParameters = DrawingProjectedViewInspectParameters


class DrawingViewInsertResultCleanupErrorsItem(TypedDict):
    type: str
    message: str


class _DrawingViewInsertResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.view.insert']
    mutation: DrawingProjectedViewCreateResultMutation
    cleanup_errors: List[DrawingViewInsertResultCleanupErrorsItem]


class DrawingViewInsertResult(_DrawingViewInsertResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['single-right-drilled-plate-v1']
    source_document_id: str
    sheet: str
    view: str
    configuration: str
    position_m: List[float]
    outline_m: List[float]
    transform: List[float]
    scale_ratio: List[float]
    use_sheet_scale: Literal[True]
    use_parent_scale: Literal[False]
    read_only: bool
    update_stamp: int


DrawingViewPositionParameters = DrawingProjectedViewInspectParameters


class _DrawingViewPositionResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.view.position']


class DrawingViewPositionResult(_DrawingViewPositionResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['single-right-drilled-plate-v1']
    source_document_id: str
    sheet: str
    view: str
    configuration: str
    position_m: List[float]
    outline_m: List[float]
    transform: List[float]
    scale_ratio: List[float]
    use_sheet_scale: bool
    use_parent_scale: Literal[False]
    read_only: bool
    update_stamp: int
    snapshot_id: str


class DrawingViewMoveParameters(TypedDict):
    source_document_id: str
    snapshot_id: str
    sheet: str
    view: str


class _DrawingViewMoveResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.view.move']
    mutation: DrawingProjectedViewCreateResultMutation
    cleanup_errors: List[DrawingViewInsertResultCleanupErrorsItem]


class DrawingViewMoveResult(_DrawingViewMoveResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['single-right-drilled-plate-v1']
    source_document_id: str
    sheet: str
    view: str
    configuration: str
    position_m: List[float]
    outline_m: List[float]
    transform: List[float]
    scale_ratio: List[float]
    use_sheet_scale: Literal[True]
    use_parent_scale: Literal[False]
    read_only: bool
    update_stamp: int
    snapshot_id: str


DrawingViewScaleParameters = DrawingViewMoveParameters


class _DrawingViewScaleResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.view.scale']
    mutation: DrawingProjectedViewCreateResultMutation
    cleanup_errors: List[DrawingViewInsertResultCleanupErrorsItem]


class DrawingViewScaleResult(_DrawingViewScaleResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['single-right-drilled-plate-v1']
    source_document_id: str
    sheet: str
    view: str
    configuration: str
    position_m: List[float]
    outline_m: List[float]
    transform: List[float]
    scale_ratio: List[float]
    use_sheet_scale: Literal[False]
    use_parent_scale: Literal[False]
    read_only: bool
    update_stamp: int
    snapshot_id: str


class DrawingStandardViewsParameters(TypedDict):
    source_document_id: str
    configuration: str


class DrawingStandardViewsResultSource(TypedDict, total=False):
    path: str
    configuration: str
    type: int
    modified: bool
    update_stamp: Union[int, None]
    needs_rebuild: int


class DrawingStandardViewsResultVerification(TypedDict, total=False):
    passed: bool
    source_unchanged: bool
    layout_verified: bool


class _DrawingStandardViewsResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.standard-views']


class DrawingStandardViewsResult(_DrawingStandardViewsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    coordinate_system: Literal['sheet']
    source_document_id: str
    source: DrawingStandardViewsResultSource
    sheet: DocumentCreateResultSheet
    views: List[DocumentCreateResultViewsItem]
    mutation: DrawingBomEditResultMutation
    rebuilt: bool
    verification: DrawingStandardViewsResultVerification
    diagnostics: DocumentCreateResultDiagnostics
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class _AssemblyAddComponentParametersRequired(TypedDict):
    path: str


class AssemblyAddComponentParameters(_AssemblyAddComponentParametersRequired, total=False):
    configuration: str
    x_mm: float
    y_mm: float
    z_mm: float


class AssemblyAddComponentResultPlacementRequestedCenter(TypedDict):
    x: float
    y: float
    z: float


class AssemblyAddComponentResultPlacement(TypedDict):
    unit: Literal['millimeter']
    method: Literal['native-approximate-component-center']
    requested_center: AssemblyAddComponentResultPlacementRequestedCenter


class _AssemblyAddComponentResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.add-component']


class AssemblyAddComponentResult(_AssemblyAddComponentResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    inserted: Literal[True]
    mutation: DrawingBomEditResultMutation
    component: DrawingBomListResultTablesItemRowsItemComponentsItem
    component_count_before: int
    component_count_after: int
    placement: AssemblyAddComponentResultPlacement


class _DocumentOpenParametersRequired(TypedDict):
    path: str


class DocumentOpenParameters(_DocumentOpenParametersRequired, total=False):
    read_only: bool
    configuration: str
    mode: Literal['resolved', 'lightweight', 'large-design-review', 'detailing', 'quick-view']
    explain_load: bool
    load_hidden_components: bool
    use_speedpak: bool
    use_large_assembly_settings: bool


class DocumentOpenResultLoadDiagnostics(TypedDict):
    errors: List[Literal['swGenericError', 'swFileNotFoundError', 'swIdMatchError', 'swReadOnlyWarn', 'swSharingViolationWarn', 'swDrawingANSIUpdateWarn', 'swSheetScaleUpdateWarn', 'swNeedsRegenWarn', 'swBasePartNotLoadedWarn', 'swFileAlreadyOpenWarn', 'swInvalidFileTypeError', 'swDrawingsOnlyRapidDraftWarn', 'swViewOnlyRestrictions', 'swFutureVersion', 'swViewMissingReferencedConfig', 'swDrawingSFSymbolConvertWarn', 'swFileWithSameTitleAlreadyOpen', 'swLiquidMachineDoc', 'swLowResourcesError', 'swNoDisplayData', 'swAddinInteruptError', 'swFileRequiresRepairError', 'swFileCriticalDataRepairError', 'swApplicationBusy', 'swConnectedIsOffline']]
    warnings: List[Literal['swFileLoadWarning_IdMismatch', 'swFileLoadWarning_ReadOnly', 'swFileLoadWarning_SharingViolation', 'swFileLoadWarning_DrawingANSIUpdate', 'swFileLoadWarning_SheetScaleUpdate', 'swFileLoadWarning_NeedsRegen', 'swFileLoadWarning_BasePartNotLoaded', 'swFileLoadWarning_AlreadyOpen', 'swFileLoadWarning_DrawingsOnlyRapidDraft', 'swFileLoadWarning_ViewOnlyRestrictions', 'swFileLoadWarning_ViewMissingReferencedConfig', 'swFileLoadWarning_DrawingSFSymbolConvert', 'swFileLoadWarning_RevolveDimTolerance', 'swFileLoadWarning_ModelOutOfDate', 'swFileLoadWarning_DimensionsReferencedIncorrectlyToModels', 'swFileLoadWarning_ComponentMissingReferencedConfig', 'swFileLoadWarning_InvisibleDoc_LinkedDesignTableUpdateFail', 'swFileLoadWarning_MissingDesignTable', 'swFileLoadWarning_AutomaticRepair', 'swFileLoadWarning_CriticalDataRepair', 'swFileLoadWarning_MissingExternalReferences']]
    unknown_error_bits: int
    unknown_warning_bits: int
    references_checked: Literal[False]


class DocumentOpenResultOpenModeOptions(TypedDict, total=False):
    load_hidden_components: bool
    use_speedpak: bool
    use_large_assembly_settings: bool


class _DocumentOpenResultOpenModeLargeAssemblySettingsRequired(TypedDict):
    before: bool
    restored: bool


class DocumentOpenResultOpenModeLargeAssemblySettings(_DocumentOpenResultOpenModeLargeAssemblySettingsRequired, total=False):
    during_open: bool
    after_open: bool


class _DocumentOpenResultOpenModeRequired(TypedDict):
    requested: Literal['resolved', 'lightweight', 'large-design-review', 'detailing', 'quick-view']
    actual: Literal['resolved', 'lightweight', 'large-design-review', 'detailing', 'quick-view', 'mixed', 'unknown']
    matches_request: Union[bool, None]
    options: DocumentOpenResultOpenModeOptions


class DocumentOpenResultOpenMode(_DocumentOpenResultOpenModeRequired, total=False):
    view_only: bool
    actual_read_only: bool
    large_design_review_state: int
    detailing_mode: bool
    lightweight_count: int
    resolved_count: int
    suppressed_count: int
    unloaded_count: int
    speedpak_count: int
    has_unloaded_components: bool
    observation_error: DocumentCreateResultError
    large_assembly_settings: DocumentOpenResultOpenModeLargeAssemblySettings


class _DocumentOpenResultRequired(TypedDict):
    ok: bool
    action: Literal['document.open']


class DocumentOpenResult(_DocumentOpenResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    path: str
    read_only: bool
    configuration: Union[str, None]
    api_errors: int
    api_warnings: int
    load_diagnostics: DocumentOpenResultLoadDiagnostics
    preference_restore_errors: List[DocumentCreateResultError]
    open_mode: DocumentOpenResultOpenMode


DocumentListParameters = DaemonHealthParameters


class _DocumentListResultRequired(TypedDict):
    ok: bool
    action: Literal['document.list']


class DocumentListResult(_DocumentListResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    current_document_id: Union[str, None]
    documents: List[DocumentState]
    count: int


class DocumentUseParameters(TypedDict):
    pass


class _DocumentUseResultRequired(TypedDict):
    ok: bool
    action: Literal['document.use']


class DocumentUseResult(_DocumentUseResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError


class DocumentLeaseAcquireParameters(TypedDict, total=False):
    ttl_seconds: float


class _DocumentLeaseAcquireResultRequired(TypedDict):
    ok: bool
    action: Literal['document.lease.acquire']


class DocumentLeaseAcquireResult(_DocumentLeaseAcquireResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    lease: LeaseState


class DocumentLeaseStatusParameters(TypedDict):
    pass


class _DocumentLeaseStatusResultRequired(TypedDict):
    ok: bool
    action: Literal['document.lease.status']


class DocumentLeaseStatusResult(_DocumentLeaseStatusResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    lease: Union[LeaseState, None]
    leased: bool
    owned_by_session: bool


class DocumentLeaseRenewParameters(TypedDict, total=False):
    ttl_seconds: float


class _DocumentLeaseRenewResultRequired(TypedDict):
    ok: bool
    action: Literal['document.lease.renew']


class DocumentLeaseRenewResult(_DocumentLeaseRenewResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    lease: LeaseState


class DocumentLeaseReleaseParameters(TypedDict):
    pass


class _DocumentLeaseReleaseResultRequired(TypedDict):
    ok: bool
    action: Literal['document.lease.release']


class DocumentLeaseReleaseResult(_DocumentLeaseReleaseResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    lease: LeaseState
    released: bool


class DocumentInspectParameters(TypedDict, total=False):
    detail: Literal['summary', 'structure']
    max_features: int


class DocumentInspectResultStructureConfigurations(TypedDict):
    active: Union[str, None]
    names: List[str]
    count: int


class DocumentInspectResultStructureUnitsVariant1(TypedDict):
    raw: List[float]


class DocumentInspectResultStructureUnitsVariant2Length(TypedDict):
    code: int
    name: str


class DocumentInspectResultStructureUnitsVariant2(TypedDict):
    length: DocumentInspectResultStructureUnitsVariant2Length
    fraction_base: int
    fraction_value: int
    significant_digits: int
    round_to_fraction: bool


class DocumentInspectResultStructureFeaturesItemsItem(TypedDict):
    index: int
    name: str
    type: str
    visibility: int


class DocumentInspectResultStructureFeatures(TypedDict):
    order: Literal['model-definition']
    count: int
    truncated: bool
    limit: int
    items: List[DocumentInspectResultStructureFeaturesItemsItem]


class DocumentInspectResultStructureBodiesItemsItemApproximateBoundingBoxVariant1(TypedDict):
    coordinate_system: Literal['model']
    unit: Literal['meter']
    minimum: AssemblyAddComponentResultPlacementRequestedCenter
    maximum: AssemblyAddComponentResultPlacementRequestedCenter
    size_mm: AssemblyAddComponentResultPlacementRequestedCenter
    accuracy: Literal['approximate']


class DocumentInspectResultStructureBodiesItemsItem(TypedDict):
    name: str
    type: DocumentInspectResultStructureUnitsVariant2Length
    visible: bool
    face_count: int
    edge_count: int
    approximate_bounding_box: Union[DocumentInspectResultStructureBodiesItemsItemApproximateBoundingBoxVariant1, None]


class DocumentInspectResultStructureBodies(TypedDict):
    applicable: bool
    count: int
    items: List[DocumentInspectResultStructureBodiesItemsItem]


class DocumentInspectResultStructure(TypedDict):
    configurations: DocumentInspectResultStructureConfigurations
    units: Union[DocumentInspectResultStructureUnitsVariant1, DocumentInspectResultStructureUnitsVariant2]
    features: DocumentInspectResultStructureFeatures
    bodies: DocumentInspectResultStructureBodies


class _DocumentInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['document.inspect']


class DocumentInspectResult(_DocumentInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    needs_rebuild: int
    structure: DocumentInspectResultStructure


class DocumentPropertiesParameters(TypedDict, total=False):
    name: str
    configuration: str


class DocumentPropertiesResultPropertiesItem(TypedDict):
    name: str
    type: str
    type_code: int
    raw_value: str
    evaluated_value: str
    resolution: Literal['cached', 'resolved']
    was_resolved: bool
    linked: bool


class _DocumentPropertiesResultRequired(TypedDict):
    ok: bool
    action: Literal['document.properties']


class DocumentPropertiesResult(_DocumentPropertiesResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['document', 'configuration']
    configuration: str
    requested_name: Union[str, None]
    properties: List[DocumentPropertiesResultPropertiesItem]


class DocumentPropertySummaryParameters(TypedDict, total=False):
    name: str


class DocumentPropertySummaryResultConfigurationsItem(TypedDict):
    configuration: str
    properties: List[DocumentPropertiesResultPropertiesItem]


class _DocumentPropertySummaryResultRequired(TypedDict):
    ok: bool
    action: Literal['document.property-summary']


class DocumentPropertySummaryResult(_DocumentPropertySummaryResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    requested_name: Union[str, None]
    configurations: List[DocumentPropertySummaryResultConfigurationsItem]


class _DocumentPropertyAddParametersRequired(TypedDict):
    name: str
    value: str


class DocumentPropertyAddParameters(_DocumentPropertyAddParametersRequired, total=False):
    configuration: str
    type: Literal['integer', 'double', 'yes-no', 'text', 'date']


class _DocumentPropertyAddResultRequired(TypedDict):
    ok: bool
    action: Literal['document.property-add']


class DocumentPropertyAddResult(_DocumentPropertyAddResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['document', 'configuration']
    configuration: str
    name: str
    before: Union[DocumentPropertiesResultPropertiesItem, None]
    property: Union[DocumentPropertiesResultPropertiesItem, None]
    changed: bool
    mutation: DrawingBomEditResultMutation


class _DocumentPropertySetParametersRequired(TypedDict):
    name: str
    value: str


class DocumentPropertySetParameters(_DocumentPropertySetParametersRequired, total=False):
    configuration: str
    expected_value: str
    expected_type: Literal['text']


class _DocumentPropertySetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.property-set']


class DocumentPropertySetResult(_DocumentPropertySetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['document', 'configuration']
    configuration: str
    name: str
    before: Union[DocumentPropertiesResultPropertiesItem, None]
    property: Union[DocumentPropertiesResultPropertiesItem, None]
    changed: bool
    mutation: DrawingBomEditResultMutation


class _DocumentPropertyDeleteParametersRequired(TypedDict):
    name: str


class DocumentPropertyDeleteParameters(_DocumentPropertyDeleteParametersRequired, total=False):
    configuration: str
    expected_value: str


class _DocumentPropertyDeleteResultRequired(TypedDict):
    ok: bool
    action: Literal['document.property-delete']


class DocumentPropertyDeleteResult(_DocumentPropertyDeleteResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['document', 'configuration']
    configuration: str
    name: str
    before: Union[DocumentPropertiesResultPropertiesItem, None]
    property: Union[DocumentPropertiesResultPropertiesItem, None]
    changed: bool
    mutation: DrawingBomEditResultMutation


class DocumentFontScopesParameters(TypedDict, total=False):
    include_linear: bool
    include_general_table: bool


class DocumentFontScopesResultFontsDimensions(TypedDict):
    typeface: str
    height_mm: float
    height_points: int
    height_mode: Literal['millimeters', 'points']
    bold: bool
    italic: bool
    underline: bool
    strikeout: bool
    backwards: bool
    upside_down: bool
    vertical: bool
    width_factor: float
    char_spacing_factor: float
    escapement: float
    line_spacing: float
    line_length: float
    oblique_angle: float


class DocumentFontScopesResultFonts(TypedDict):
    dimensions: DocumentFontScopesResultFontsDimensions
    notes: DocumentFontScopesResultFontsDimensions
    tables: DocumentFontScopesResultFontsDimensions
    annotations: DocumentFontScopesResultFontsDimensions


class _DocumentFontScopesResultRequired(TypedDict):
    ok: bool
    action: Literal['document.font-scopes']


class DocumentFontScopesResult(_DocumentFontScopesResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    fonts: DocumentFontScopesResultFonts
    linear: DocumentFontScopesResultFontsDimensions
    general_table: DocumentFontScopesResultFontsDimensions


class _DocumentFontScopeSetParametersRequired(TypedDict):
    scope: Literal['dimensions', 'notes', 'tables', 'general_table', 'linear']
    field: Literal['typeface', 'height_mm', 'height_points', 'bold', 'italic', 'underline', 'strikeout']
    value: Union[str, bool, float]
    expected_fonts: DocumentFontScopesResultFonts


class DocumentFontScopeSetParameters(_DocumentFontScopeSetParametersRequired, total=False):
    expected_general_table: DocumentFontScopesResultFontsDimensions
    expected_linear: DocumentFontScopesResultFontsDimensions


class _DocumentFontScopeSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.font-scope-set']


class DocumentFontScopeSetResult(_DocumentFontScopeSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['dimensions', 'notes', 'tables', 'general_table', 'linear']
    field: Literal['typeface', 'height_mm', 'height_points', 'bold', 'italic', 'underline', 'strikeout']
    before: DocumentFontScopesResultFonts
    fonts: DocumentFontScopesResultFonts
    observed_fonts: DocumentFontScopesResultFonts
    before_general_table: DocumentFontScopesResultFontsDimensions
    general_table: DocumentFontScopesResultFontsDimensions
    observed_general_table: DocumentFontScopesResultFontsDimensions
    before_linear: DocumentFontScopesResultFontsDimensions
    linear: DocumentFontScopesResultFontsDimensions
    observed_linear: DocumentFontScopesResultFontsDimensions
    changed: bool
    mutation: DrawingBomEditResultMutation


class DocumentLineFontParameters(TypedDict):
    pass


class _DocumentLineFontResultRequired(TypedDict):
    ok: bool
    action: Literal['document.line-font']


class DocumentLineFontResult(_DocumentLineFontResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    options: Dict[str, JSONValue]


class DocumentLineFontSetParameters(TypedDict):
    field: Literal['visible_edges.style', 'visible_edges.weight', 'hidden_edges.style', 'hidden_edges.weight']
    value: int
    expected_options: Dict[str, JSONValue]


class _DocumentLineFontSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.line-font-set']


class DocumentLineFontSetResult(_DocumentLineFontSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['visible_edges.style', 'visible_edges.weight', 'hidden_edges.style', 'hidden_edges.weight']
    before: Dict[str, JSONValue]
    options: Dict[str, JSONValue]
    changed: bool
    mutation: DrawingBomEditResultMutation
    finalization_error: DocumentCreateResultError


DocumentImageQualityParameters = DocumentLineFontParameters


class DocumentImageQualityResultQualityNative(TypedDict):
    shaded_mode: int
    shaded_deviation_m: float
    optimize_edge_length: bool
    save_tessellation: bool
    apply_to_referenced_parts: bool


class DocumentImageQualityResultQualityDeviationRange(TypedDict):
    status: int
    bounds_m: List[float]


class DocumentImageQualityResultQuality(TypedDict):
    shaded_mode: Literal['coarse', 'fine', 'custom', 'other']
    shaded_deviation_mm: float
    optimize_edge_length: bool
    save_tessellation: bool
    apply_to_referenced_parts: bool
    native: DocumentImageQualityResultQualityNative
    deviation_range: DocumentImageQualityResultQualityDeviationRange


class _DocumentImageQualityResultRequired(TypedDict):
    ok: bool
    action: Literal['document.image-quality']


class DocumentImageQualityResult(_DocumentImageQualityResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    quality: DocumentImageQualityResultQuality
    finalization_error: DocumentCreateResultError


class DocumentImageQualitySetParametersVariant1(TypedDict):
    field: Literal['shaded_mode']
    value: Literal['coarse', 'fine']
    expected_quality: DocumentImageQualityResultQuality


class DocumentImageQualitySetParametersVariant2(TypedDict):
    field: Literal['shaded_deviation_mm']
    value: float
    expected_quality: DocumentImageQualityResultQuality


class DocumentImageQualitySetParametersVariant3(TypedDict):
    field: Literal['optimize_edge_length']
    value: bool
    expected_quality: DocumentImageQualityResultQuality


DocumentImageQualitySetParameters = Union[DocumentImageQualitySetParametersVariant1, DocumentImageQualitySetParametersVariant2, DocumentImageQualitySetParametersVariant3]


class DocumentImageQualitySetResultLinkedChangesItemVariant1(TypedDict):
    field: Literal['shaded_deviation_mm']
    before: float
    after: float
    reason: Literal['shaded-mode-coupling']


class DocumentImageQualitySetResultLinkedChangesItemVariant2(TypedDict):
    field: Literal['shaded_mode']
    before: Literal['coarse', 'fine', 'custom']
    after: Literal['custom']
    reason: Literal['shaded-deviation-coupling']


class _DocumentImageQualitySetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.image-quality-set']


class DocumentImageQualitySetResult(_DocumentImageQualitySetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['shaded_mode', 'shaded_deviation_mm', 'optimize_edge_length']
    before: DocumentImageQualityResultQuality
    quality: DocumentImageQualityResultQuality
    observed_quality: DocumentImageQualityResultQuality
    changed: bool
    mutation: DrawingBomEditResultMutation
    native_return: JSONValue
    finalization_error: DocumentCreateResultError
    linked_changes: List[Union[DocumentImageQualitySetResultLinkedChangesItemVariant1, DocumentImageQualitySetResultLinkedChangesItemVariant2]]


DocumentTableOptionsParameters = DocumentLineFontParameters


class _DocumentTableOptionsResultRequired(TypedDict):
    ok: bool
    action: Literal['document.table-options']


class DocumentTableOptionsResult(_DocumentTableOptionsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    options: Dict[str, JSONValue]


class DocumentTableOptionSetParameters(TypedDict):
    field: Literal['all.use_template_settings', 'bom.box_border', 'bom.grid_border', 'general.box_border', 'general.grid_border']
    value: Union[str, bool]
    expected_options: Dict[str, JSONValue]


class _DocumentTableOptionSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.table-option-set']


class DocumentTableOptionSetResult(_DocumentTableOptionSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['all.use_template_settings', 'bom.box_border', 'bom.grid_border', 'general.box_border', 'general.grid_border']
    before: Dict[str, JSONValue]
    options: Dict[str, JSONValue]
    changed: bool
    mutation: DrawingBomEditResultMutation
    native_returned: bool


DocumentHoleTableOptionsParameters = DocumentLineFontParameters


class _DocumentHoleTableOptionsResultRequired(TypedDict):
    ok: bool
    action: Literal['document.hole-table-options']


class DocumentHoleTableOptionsResult(_DocumentHoleTableOptionsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    options: Dict[str, JSONValue]


class DocumentHoleTableOptionSetParameters(TypedDict):
    field: Literal['hole.box_border', 'hole.grid_border']
    value: Literal['thin', 'normal', 'thick']
    expected_options: Dict[str, JSONValue]


class _DocumentHoleTableOptionSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.hole-table-option-set']


class DocumentHoleTableOptionSetResult(_DocumentHoleTableOptionSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['hole.box_border', 'hole.grid_border']
    before: Dict[str, JSONValue]
    options: Dict[str, JSONValue]
    changed: bool
    mutation: DrawingBomEditResultMutation
    native_returned: bool


DocumentAnnotationOptionsParameters = DocumentLineFontParameters


class _DocumentAnnotationOptionsResultRequired(TypedDict):
    ok: bool
    action: Literal['document.annotation-options']


class DocumentAnnotationOptionsResult(_DocumentAnnotationOptionsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    options: Dict[str, JSONValue]


class DocumentAnnotationOptionSetParameters(TypedDict):
    field: Literal['arrow.edge_vertex', 'arrow.face_surface', 'arrow.unattached', 'bent_leader.enabled', 'bent_leader.length_mm', 'zero.leading', 'zero.trailing']
    value: Union[str, bool, float]
    expected_value: Union[str, bool, float]


class _DocumentAnnotationOptionSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.annotation-option-set']


class DocumentAnnotationOptionSetResult(_DocumentAnnotationOptionSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['arrow.edge_vertex', 'arrow.face_surface', 'arrow.unattached', 'bent_leader.enabled', 'bent_leader.length_mm', 'zero.leading', 'zero.trailing']
    before: Dict[str, JSONValue]
    options: Dict[str, JSONValue]
    changed: bool
    mutation: DrawingBomEditResultMutation


DocumentDetailingOptionsParameters = DocumentLineFontParameters


class _DocumentDetailingOptionsResultRequired(TypedDict):
    ok: bool
    action: Literal['document.detailing-options']


class DocumentDetailingOptionsResult(_DocumentDetailingOptionsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    options: Dict[str, JSONValue]


class DocumentDetailingOptionSetParameters(TypedDict):
    field: Literal['auto_center_marks.part_holes', 'auto_center_marks.part_fillets']
    value: bool
    expected_options: Dict[str, JSONValue]


class _DocumentDetailingOptionSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.detailing-option-set']


class DocumentDetailingOptionSetResult(_DocumentDetailingOptionSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['auto_center_marks.part_holes', 'auto_center_marks.part_fillets']
    before: Dict[str, JSONValue]
    options: Dict[str, JSONValue]
    changed: bool
    mutation: DrawingBomEditResultMutation
    native_return: Union[bool, None]


DocumentDetailingLineOptionsParameters = DocumentLineFontParameters


class _DocumentDetailingLineOptionsResultRequired(TypedDict):
    ok: bool
    action: Literal['document.detailing-line-options']


class DocumentDetailingLineOptionsResult(_DocumentDetailingLineOptionsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    options: Dict[str, JSONValue]
    write_enabled: bool


class DocumentDetailingLineOptionSetParameters(TypedDict):
    field: Literal['auto_center_lines.enabled', 'auto_center_marks.hole_pattern_connection_lines']
    value: bool
    expected_options: Dict[str, JSONValue]


class _DocumentDetailingLineOptionSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.detailing-line-option-set']


class DocumentDetailingLineOptionSetResult(_DocumentDetailingLineOptionSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['auto_center_lines.enabled', 'auto_center_marks.hole_pattern_connection_lines']
    before: Dict[str, JSONValue]
    options: Dict[str, JSONValue]
    changed: bool
    mutation: DrawingBomEditResultMutation
    write_enabled: bool
    native_return: Union[bool, None]


DocumentDetailingPartSlotOptionsParameters = DocumentLineFontParameters


class _DocumentDetailingPartSlotOptionsResultRequired(TypedDict):
    ok: bool
    action: Literal['document.detailing-part-slot-options']


class DocumentDetailingPartSlotOptionsResult(_DocumentDetailingPartSlotOptionsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    options: Dict[str, JSONValue]
    write_enabled: bool


class DocumentDetailingPartSlotOptionSetParameters(TypedDict):
    field: Literal['auto_center_marks.part_slots']
    value: bool
    expected_options: Dict[str, JSONValue]


class _DocumentDetailingPartSlotOptionSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.detailing-part-slot-option-set']


class DocumentDetailingPartSlotOptionSetResult(_DocumentDetailingPartSlotOptionSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['auto_center_marks.part_slots']
    before: Dict[str, JSONValue]
    options: Dict[str, JSONValue]
    after_set: Dict[str, JSONValue]
    after_dirty: Dict[str, JSONValue]
    changed: bool
    mutation: DrawingBomEditResultMutation
    write_enabled: bool
    native_return: Union[bool, None]


class DocumentDetailingAssemblyOptionSetParameters(TypedDict):
    field: Literal['auto_center_marks.assembly_holes', 'auto_center_marks.assembly_fillets', 'auto_center_marks.assembly_slots']
    value: bool
    expected_options: Dict[str, JSONValue]


class _DocumentDetailingAssemblyOptionSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.detailing-assembly-option-set']


class DocumentDetailingAssemblyOptionSetResult(_DocumentDetailingAssemblyOptionSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['auto_center_marks.assembly_holes', 'auto_center_marks.assembly_fillets', 'auto_center_marks.assembly_slots']
    before: Dict[str, JSONValue]
    options: Dict[str, JSONValue]
    after_set: Dict[str, JSONValue]
    after_dirty: Dict[str, JSONValue]
    changed: bool
    mutation: DrawingBomEditResultMutation
    write_enabled: bool
    native_return: Union[bool, None]


DocumentTolerancesParameters = DocumentLineFontParameters


class _DocumentTolerancesResultRequired(TypedDict):
    ok: bool
    action: Literal['document.tolerances']


class DocumentTolerancesResult(_DocumentTolerancesResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['document_defaults_linear']
    options: Dict[str, JSONValue]
    write_enabled: bool


class DocumentToleranceSetParameters(TypedDict):
    field: Literal['linear.type', 'linear.precision']
    value: str
    expected_options: Dict[str, JSONValue]


class _DocumentToleranceSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.tolerance-set']


class DocumentToleranceSetResult(_DocumentToleranceSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['document_defaults_linear']
    field: Literal['linear.type', 'linear.precision']
    before: Dict[str, JSONValue]
    options: Dict[str, JSONValue]
    changed: bool
    mutation: DrawingBomEditResultMutation


class DocumentDiameterPrecisionParameters(TypedDict):
    pass


class _DocumentDiameterPrecisionResultRequired(TypedDict):
    ok: bool
    action: Literal['document.diameter-precision']


class DocumentDiameterPrecisionResult(_DocumentDiameterPrecisionResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    primary_precision: int


DocumentDimensionFormatParameters = DocumentLineFontParameters


class DocumentDimensionFormatResultFormat(TypedDict):
    dual_display: bool
    dual_position: int
    parentheses: bool


class _DocumentDimensionFormatResultRequired(TypedDict):
    ok: bool
    action: Literal['document.dimension-format']


class DocumentDimensionFormatResult(_DocumentDimensionFormatResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    format: DocumentDimensionFormatResultFormat


class DocumentDimensionFormatSetParameters(TypedDict):
    field: Literal['dual_display', 'dual_position', 'parentheses']
    value: Union[str, bool]
    expected_format: DocumentDimensionFormatResultFormat


class _DocumentDimensionFormatSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.dimension-format-set']


class DocumentDimensionFormatSetResult(_DocumentDimensionFormatSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['dual_display', 'dual_position', 'parentheses']
    before: DocumentDimensionFormatResultFormat
    format: DocumentDimensionFormatResultFormat
    changed: bool
    mutation: DrawingBomEditResultMutation
    native_return: bool


DocumentUnitProfileParameters = DocumentLineFontParameters


class DocumentUnitProfileResultUnitProfileNativeUnits(TypedDict):
    length_unit: int
    fraction_base: int
    fraction_value: int
    significant_digits: int
    round_to_fraction: int


class DocumentUnitProfileResultUnitProfileLinkage(TypedDict):
    swUnitsLinearDecimalDisplay: int
    swUnitsLinearFractionDenominator: int
    swUnitsLinearRoundToNearestFraction: bool
    swUnitsLinearFeetAndInchesFormat: bool
    swUnitsDualLinear: int
    swUnitsDualLinearDecimalDisplay: int
    swUnitsDualLinearDecimalPlaces: int
    swUnitsDualLinearFractionDenominator: int
    swUnitsDualLinearRoundToNearestFraction: bool
    swUnitsDualLinearFeetAndInchesFormat: bool
    swUnitsForce: int
    swUnitsForceDecimalPlaces: int
    swUnitsEnergyUnits: int
    swUnitsEnergyDecimalPlaces: int
    swUnitsPowerUnits: int
    swUnitsPowerDecimalPlaces: int
    swUnitsTimeUnits: int
    swUnitsTimeDecimalPlaces: int
    swUnitsDecimalRounding: int


class DocumentUnitProfileResultUnitProfile(TypedDict):
    profile: Literal['document-units-v1']
    document_type: int
    values: Dict[str, JSONValue]
    native_units: DocumentUnitProfileResultUnitProfileNativeUnits
    linkage: DocumentUnitProfileResultUnitProfileLinkage


class _DocumentUnitProfileResultRequired(TypedDict):
    ok: bool
    action: Literal['document.unit-profile']


class DocumentUnitProfileResult(_DocumentUnitProfileResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    unit_profile: DocumentUnitProfileResultUnitProfile


class DocumentUnitProfileSetParameters(TypedDict):
    field: Literal['system', 'linear.unit', 'linear.precision', 'angular.unit', 'angular.precision', 'mass_properties.length_unit', 'mass_properties.mass_unit', 'mass_properties.volume_unit', 'mass_properties.precision']
    value: Union[str, int]
    expected_snapshot: DocumentUnitProfileResultUnitProfile


class _DocumentUnitProfileSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.unit-profile-set']


class DocumentUnitProfileSetResult(_DocumentUnitProfileSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['system', 'linear.unit', 'linear.precision', 'angular.unit', 'angular.precision', 'mass_properties.length_unit', 'mass_properties.mass_unit', 'mass_properties.volume_unit', 'mass_properties.precision']
    before: DocumentUnitProfileResultUnitProfile
    unit_profile: DocumentUnitProfileResultUnitProfile
    observed: DocumentUnitProfileResultUnitProfile
    native_return_value: Union[bool, int, None]
    changed: bool
    mutation: DrawingBomEditResultMutation


DocumentUnitsParameters = DocumentLineFontParameters


class DocumentUnitsResultUnitsNativeUnits(TypedDict):
    length_unit: int
    fraction_base: int
    fraction_value: int
    significant_digits: int
    round_to_fraction: int


class DocumentUnitsResultUnits(TypedDict):
    length_unit: Literal['mm', 'inch', 'other']
    decimal_places: int
    native_units: DocumentUnitsResultUnitsNativeUnits


class _DocumentUnitsResultRequired(TypedDict):
    ok: bool
    action: Literal['document.units']


class DocumentUnitsResult(_DocumentUnitsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    units: DocumentUnitsResultUnits


class DocumentUnitsSetParameters(TypedDict, total=False):
    length_unit: Literal['mm', 'inch']
    decimal_places: int
    expected_length_unit: Literal['mm', 'inch']
    expected_decimal_places: int


class _DocumentUnitsSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.units-set']


class DocumentUnitsSetResult(_DocumentUnitsSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    before: DocumentUnitsResultUnits
    units: DocumentUnitsResultUnits
    changed: bool
    mutation: DrawingBomEditResultMutation


DocumentSummaryParameters = DocumentLineFontParameters


class DocumentSummaryResultFields(TypedDict):
    title: str
    subject: str
    author: str
    keywords: str
    comment: str
    saved_by: str
    created_at: str
    saved_at: str


class _DocumentSummaryResultRequired(TypedDict):
    ok: bool
    action: Literal['document.summary']


class DocumentSummaryResult(_DocumentSummaryResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    fields: DocumentSummaryResultFields
    saved_version_history: List[str]


class _DocumentSummarySetParametersRequired(TypedDict):
    field: Literal['title', 'subject', 'author', 'keywords', 'comment']
    value: str


class DocumentSummarySetParameters(_DocumentSummarySetParametersRequired, total=False):
    expected_value: str


class _DocumentSummarySetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.summary-set']


class DocumentSummarySetResult(_DocumentSummarySetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    field: Literal['title', 'subject', 'author', 'keywords', 'comment']
    value: str
    before_value: str
    changed: bool
    mutation: DrawingBomEditResultMutation


class DocumentCloseParameters(TypedDict, total=False):
    discard: bool


class _DocumentCloseResultRequired(TypedDict):
    ok: bool
    action: Literal['document.close']


class DocumentCloseResult(_DocumentCloseResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    discard: bool
    closed: bool


DocumentDimxpertFlatnessParameters = DocumentLineFontParameters


class DocumentDimxpertFlatnessResultFlatness(TypedDict):
    annotation_name: str
    annotation_type: Literal[215]
    feature_name: str
    feature_type: Literal[1]
    tolerance_mm: float


class _DocumentDimxpertFlatnessResultRequired(TypedDict):
    ok: bool
    action: Literal['document.dimxpert-flatness']


class DocumentDimxpertFlatnessResult(_DocumentDimxpertFlatnessResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    configuration: str
    flatness: DocumentDimxpertFlatnessResultFlatness


DocumentDimxpertFeaturesParameters = DocumentLineFontParameters


class _DocumentDimxpertFeaturesResultRequired(TypedDict):
    ok: bool
    action: Literal['document.dimxpert-features']


class DocumentDimxpertFeaturesResult(_DocumentDimxpertFeaturesResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    configuration: str
    dimxpert_part_present: bool
    feature_types: List[int]


class DocumentMeasureParameters(TypedDict, total=False):
    max_bodies: int


class DocumentMeasureResultMetrics(TypedDict):
    solid_body_count: int
    volume_mm3: float
    surface_area_mm2: float
    centroid_mm: AssemblyAddComponentResultPlacementRequestedCenter


class DocumentMeasureResultBodiesItem(TypedDict):
    index: int
    volume_mm3: float
    surface_area_mm2: float
    centroid_mm: AssemblyAddComponentResultPlacementRequestedCenter


class _DocumentMeasureResultRequired(TypedDict):
    ok: bool
    action: Literal['document.measure']


class DocumentMeasureResult(_DocumentMeasureResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['sum-of-solid-bodies']
    coordinate_system: Literal['part-model']
    method: Literal['native-body-mass-properties']
    metrics: DocumentMeasureResultMetrics
    bodies: List[DocumentMeasureResultBodiesItem]


class DocumentSaveParameters(TypedDict):
    pass


class _DocumentSaveResultRequired(TypedDict):
    ok: bool
    action: Literal['document.save']


class DocumentSaveResult(_DocumentSaveResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    api_saved: bool
    save_errors: int
    save_error_names: List[str]
    save_warnings: int
    save_warning_names: List[str]
    document_after: DocumentState


class DocumentSaveAsParameters(TypedDict):
    output: str


class DocumentSaveAsResultFileVerification(TypedDict):
    non_empty: bool
    minimum_size_valid: bool


class DocumentSaveAsResultArtifact(TypedDict):
    kind: Literal['native-document']
    format: Literal['SLDPRT', 'SLDASM', 'SLDDRW']
    path: str
    size_bytes: int


class _DocumentSaveAsResultRequired(TypedDict):
    ok: bool
    action: Literal['document.save-as']


class DocumentSaveAsResult(_DocumentSaveAsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    output: str
    document_before: DocumentState
    api_saved: bool
    save_attempted: bool
    finalization_error: DocumentCreateResultError
    save_errors: int
    save_error_names: List[str]
    save_warnings: int
    file_verification: DocumentSaveAsResultFileVerification
    artifact: DocumentSaveAsResultArtifact


class DocumentEquationsParameters(TypedDict):
    pass


class DocumentEquationsResultEquationsItem(TypedDict):
    index: int
    expression: str
    value: float
    global_variable: bool
    configuration_option: int


class _DocumentEquationsResultRequired(TypedDict):
    ok: bool
    action: Literal['document.equations']


class DocumentEquationsResult(_DocumentEquationsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    configuration: str
    equations: List[DocumentEquationsResultEquationsItem]


class DocumentSetEquationParameters(TypedDict):
    configuration: str
    name: str
    expected: str
    expression: str
    expected_value: float


class _DocumentSetEquationResultRequired(TypedDict):
    ok: bool
    action: Literal['document.set-equation']
    attempted: bool
    may_have_changed: bool


class DocumentSetEquationResult(_DocumentSetEquationResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    configuration: str
    equations: List[DocumentEquationsResultEquationsItem]
    before_equations: List[DocumentEquationsResultEquationsItem]
    rebuilt: bool
    needs_rebuild: int


class DocumentDiagnoseParameters(TypedDict, total=False):
    max_features: int
    parametric: bool
    assembly_references: bool
    reference_pair: List[str]
    check_reference_files: bool


class _DocumentDiagnoseResultParametricFeaturesItemEquationCurvesItemRequired(TypedDict):
    segment_id: List[int]
    xyz: List[str]
    parameter_range: List[float]
    angle_range: bool
    rotation_and_offsets: List[float]
    locked: List[bool]
    endpoints_m: List[List[float]]
    length_m: float


class DocumentDiagnoseResultParametricFeaturesItemEquationCurvesItem(_DocumentDiagnoseResultParametricFeaturesItemEquationCurvesItemRequired, total=False):
    domain_quartiles_m: List[List[float]]


class _DocumentDiagnoseResultParametricFeaturesItemRequired(TypedDict):
    index: int
    name: str
    kind: str
    rolled_back: bool
    suppressed: bool


class DocumentDiagnoseResultParametricFeaturesItem(_DocumentDiagnoseResultParametricFeaturesItemRequired, total=False):
    equation_curves: List[DocumentDiagnoseResultParametricFeaturesItemEquationCurvesItem]


class DocumentDiagnoseResultParametric(TypedDict):
    configuration: str
    update_stamp: int
    equations: List[DocumentEquationsResultEquationsItem]
    features: List[DocumentDiagnoseResultParametricFeaturesItem]
    first_rolled_back_index: Union[int, None]
    scope: Literal['truncated', 'rolled_back', 'tree_end']


class DocumentDiagnoseResultAssemblyReferencesComponentsItemSiblingCandidateVariant2(TypedDict):
    path: str
    observation: Literal['out_of_scope', 'missing', 'unreadable', 'lfs_pointer', 'empty', 'present', 'conflict_marker']


class DocumentDiagnoseResultAssemblyReferencesComponentsItem(TypedDict):
    name: str
    suppression: Union[int, None]
    referenced_configuration: Union[str, None]
    reported_path: Union[str, None]
    loaded_path: Union[str, None]
    loaded_configuration: Union[str, None]
    virtual: Union[bool, None]
    model_observation: Literal['not_requested', 'unavailable', 'null', 'loaded']
    source_stamp: Union[int, None]
    source_modified: Union[bool, None]
    file_observation: Literal['not_checked', 'out_of_scope', 'missing', 'unreadable', 'lfs_pointer', 'empty', 'present', 'conflict_marker']
    sibling_candidate: Union[None, DocumentDiagnoseResultAssemblyReferencesComponentsItemSiblingCandidateVariant2]
    status: Literal['loaded', 'suppressed', 'lightweight', 'unloaded', 'id_mismatch', 'virtual', 'configuration_difference', 'path_difference', 'unknown']


class DocumentDiagnoseResultAssemblyReferencesCounts(TypedDict):
    loaded: int
    suppressed: int
    lightweight: int
    unloaded: int
    id_mismatch: int
    virtual: int
    configuration_difference: int
    path_difference: int
    unknown: int


class DocumentDiagnoseResultAssemblyReferencesPairVariant2(TypedDict):
    names: List[str]
    coverage: Literal['loaded', 'incomplete', 'unknown']
    not_found: List[str]


class DocumentDiagnoseResultAssemblyReferences(TypedDict):
    configuration: str
    update_stamp: int
    modified: bool
    needs_rebuild: int
    selection_count: int
    read_only: bool
    has_unloaded_components: Union[bool, None]
    scope: Literal['active_configuration_occurrences']
    files_requested: bool
    interference_checked: Literal[False]
    count: int
    components: List[DocumentDiagnoseResultAssemblyReferencesComponentsItem]
    counts: DocumentDiagnoseResultAssemblyReferencesCounts
    coverage: Literal['loaded', 'incomplete', 'unknown']
    pair: Union[None, DocumentDiagnoseResultAssemblyReferencesPairVariant2]


class _DocumentDiagnoseResultRequired(TypedDict):
    ok: bool
    action: Literal['document.diagnose']


class DocumentDiagnoseResult(_DocumentDiagnoseResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    needs_rebuild: int
    diagnostics: DocumentCreateResultDiagnostics
    parametric: DocumentDiagnoseResultParametric
    assembly_references: DocumentDiagnoseResultAssemblyReferences


class _DocumentSetVariablesParametersChangesItemRequired(TypedDict):
    name: str
    expected: str
    value: float


class DocumentSetVariablesParametersChangesItem(_DocumentSetVariablesParametersChangesItemRequired, total=False):
    expected_coefficient: float


class _DocumentSetVariablesParametersRequired(TypedDict):
    configuration: str
    scope: Literal['all-configurations']
    changes: List[DocumentSetVariablesParametersChangesItem]


class DocumentSetVariablesParameters(_DocumentSetVariablesParametersRequired, total=False):
    restore_before_feature: str


class _DocumentSetVariablesResultRequired(TypedDict):
    ok: bool
    action: Literal['document.set-variables']
    attempted: bool
    may_have_changed: bool
    completed: List[str]
    cleanup_errors: List[str]


class DocumentSetVariablesResult(_DocumentSetVariablesResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    parametric: DocumentDiagnoseResultParametric
    diagnostics: DocumentCreateResultDiagnostics
    restored: bool
    needs_rebuild: int


class _DocumentSetCurveParametersRequired(TypedDict):
    configuration: str
    sketch: str
    segment_id: List[int]
    expected_xyz: List[str]
    xyz: List[str]


class DocumentSetCurveParameters(_DocumentSetCurveParametersRequired, total=False):
    restore_before_feature: str
    expected_range: List[float]
    parameter_range: List[float]
    expected_locked: List[bool]
    locked: List[bool]


class _DocumentSetCurveResultRequired(TypedDict):
    ok: bool
    action: Literal['document.set-curve']
    attempted: bool
    may_have_changed: bool
    completed: List[str]
    cleanup_errors: List[str]


class DocumentSetCurveResult(_DocumentSetCurveResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    parametric: DocumentDiagnoseResultParametric
    diagnostics: DocumentCreateResultDiagnostics
    restored: bool
    needs_rebuild: int


class _DocumentVerifyLoftScopeParametersRequired(TypedDict):
    configuration: str
    feature_name: str
    feature_index: int


class DocumentVerifyLoftScopeParameters(_DocumentVerifyLoftScopeParametersRequired, total=False):
    target_reference: str
    target_body_index: int


class DocumentVerifyLoftScopeResultLoftScopeGuideIntersectionsItem(TypedDict):
    profile: str
    parameter: float
    point_mm: List[float]
    center_mm: List[float]
    radius_mm: float


class DocumentVerifyLoftScopeResultLoftScopeGuidesItem(TypedDict):
    name: str
    intersections: List[DocumentVerifyLoftScopeResultLoftScopeGuideIntersectionsItem]


class _DocumentVerifyLoftScopeResultLoftScopeRequired(TypedDict):
    feature_name: str
    feature_index: int
    stamp_before: int
    identity_verified: bool
    released: bool


class DocumentVerifyLoftScopeResultLoftScope(_DocumentVerifyLoftScopeResultLoftScopeRequired, total=False):
    stamp_after: int
    stamp_during: int
    diagnostics_before: DocumentCreateResultDiagnostics
    needs_rebuild_before: int
    solid_count: int
    target_body_index: int
    target_reference_sha256: str
    passive_explicit: bool
    passive_auto_select: bool
    passive_body_count: int
    explicit: bool
    auto_select: bool
    body_count: int
    profiles: List[str]
    guide: str
    guide_intersections: List[DocumentVerifyLoftScopeResultLoftScopeGuideIntersectionsItem]
    guides: List[DocumentVerifyLoftScopeResultLoftScopeGuidesItem]
    empty_scope_rollback_order: List[int]
    matches_rollback_body: bool
    matches_tree_end_body: bool
    scope_reference_status: Literal['capture_failed', 'resolution_failed', 'matches_tree_end', 'different_tree_end']


class _DocumentVerifyLoftScopeResultRequired(TypedDict):
    ok: bool
    action: Literal['document.verify-loft-scope']
    attempted: bool
    may_have_changed: bool
    completed: List[str]
    cleanup_errors: List[str]


class DocumentVerifyLoftScopeResult(_DocumentVerifyLoftScopeResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    parametric: DocumentDiagnoseResultParametric
    diagnostics: DocumentCreateResultDiagnostics
    restored: bool
    needs_rebuild: int
    loft_scope: DocumentVerifyLoftScopeResultLoftScope


class DocumentCheckRollbackParameters(TypedDict):
    configuration: str
    before_feature: str


class _DocumentCheckRollbackResultRequired(TypedDict):
    ok: bool
    action: Literal['document.check-rollback']
    attempted: bool
    may_have_changed: bool
    completed: List[str]
    cleanup_errors: List[str]


class DocumentCheckRollbackResult(_DocumentCheckRollbackResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    parametric: DocumentDiagnoseResultParametric
    diagnostics: DocumentCreateResultDiagnostics
    restored: bool
    needs_rebuild: int


class _DocumentEditLoftParametersExpectedDownstreamPatternRequired(TypedDict):
    feature_name: str
    feature_index: int
    total_instances: int
    seed_wall_points_mm: List[List[float]]
    seed_opening_point_mm: List[float]
    wall_tolerance_mm: float
    minimum_opening_clearance_mm: float


class DocumentEditLoftParametersExpectedDownstreamPattern(_DocumentEditLoftParametersExpectedDownstreamPatternRequired, total=False):
    after_seed_wall_points_mm: List[List[float]]
    after_seed_opening_point_mm: List[float]


class DocumentEditLoftParametersExpectedDownstreamThroughCutMouth(TypedDict):
    feature_name: str
    feature_index: int
    kind: Literal['chamfer', 'fillet']
    opening_index: Literal[0, 1]
    size_mm: float


class _DocumentEditLoftParametersExpectedDownstreamThroughCutRequired(TypedDict):
    feature_name: str
    feature_index: int
    diameter_mm: float
    opening_centers_mm: List[List[float]]


class DocumentEditLoftParametersExpectedDownstreamThroughCut(_DocumentEditLoftParametersExpectedDownstreamThroughCutRequired, total=False):
    mouth: DocumentEditLoftParametersExpectedDownstreamThroughCutMouth


class _DocumentEditLoftParametersRequired(TypedDict):
    configuration: str
    feature_name: str
    feature_index: int
    intent: Literal['check', 'replace-profiles', 'replace-guides', 'repair-explicit', 'repair-auto']
    profiles: List[str]
    guides: List[str]
    expected_scope: Literal['explicit', 'empty', 'disabled', 'automatic']


class DocumentEditLoftParameters(_DocumentEditLoftParametersRequired, total=False):
    target_reference: str
    target_body_index: int
    replacement: List[str]
    all_configurations: List[str]
    expected_downstream_pattern: DocumentEditLoftParametersExpectedDownstreamPattern
    expected_downstream_through_cut: DocumentEditLoftParametersExpectedDownstreamThroughCut


class _DocumentEditLoftResultLoftEditConfigurationChecksItemRequired(TypedDict):
    phase: Literal['peer-before', 'peer-after', 'primary-restored']
    configuration: str


class DocumentEditLoftResultLoftEditConfigurationChecksItem(_DocumentEditLoftResultLoftEditConfigurationChecksItemRequired, total=False):
    profiles: List[str]
    guides: List[str]
    target_verified: bool
    released: bool
    rebuilt: bool
    stamp_after: int


class _DocumentEditLoftResultLoftEditSelectionHistoryItemRequired(TypedDict):
    phase: str
    active_sketch: bool
    count: int


class DocumentEditLoftResultLoftEditSelectionHistoryItem(_DocumentEditLoftResultLoftEditSelectionHistoryItemRequired, total=False):
    kind: int
    mark: int
    matches_cut: bool
    deselected: int


class DocumentEditLoftResultLoftEditBeforePassive(TypedDict):
    explicit: bool
    auto_select: bool
    body_count: int


class DocumentEditLoftResultLoftEditBefore(TypedDict, total=False):
    passive: DocumentEditLoftResultLoftEditBeforePassive
    accessed: DocumentEditLoftResultLoftEditBeforePassive
    stamp_before: int
    stamp_during: int
    rollback_order: List[int]
    profiles: List[str]
    guides: List[str]
    scope: Literal['explicit', 'empty', 'disabled', 'automatic']
    target_verified: bool


class DocumentEditLoftResultLoftEditDownstreamPatternChecksItemInstancesItemWallsItem(TypedDict):
    face_index: int
    expected_mm: List[float]
    nearest_mm: List[float]
    error_mm: float


class _DocumentEditLoftResultLoftEditDownstreamPatternChecksItemInstancesItemRequired(TypedDict):
    instance: int
    opening_distance_mm: float
    walls: List[DocumentEditLoftResultLoftEditDownstreamPatternChecksItemInstancesItemWallsItem]


class DocumentEditLoftResultLoftEditDownstreamPatternChecksItemInstancesItem(_DocumentEditLoftResultLoftEditDownstreamPatternChecksItemInstancesItemRequired, total=False):
    opening_expected_mm: List[float]
    after_wall_distances_mm: List[float]


class DocumentEditLoftResultLoftEditDownstreamPatternChecksItem(TypedDict):
    phase: Literal['peer-before', 'primary-before', 'peer-after', 'primary-restored']
    configuration: str
    feature_name: str
    feature_index: int
    total_instances: int
    axis_origin_mm: List[float]
    axis_direction: List[float]
    axis_radius_mm: float
    stamp_before: int
    stamp_after: int
    instances: List[DocumentEditLoftResultLoftEditDownstreamPatternChecksItemInstancesItem]


class DocumentEditLoftResultLoftEditDownstreamThroughCutChecksItemMouth(TypedDict):
    feature_name: str
    feature_index: int
    kind: Literal['chamfer', 'fillet']
    opening_index: Literal[0, 1]
    size_mm: float
    raw_type: Literal['ICE', 'Chamfer', 'Fillet']
    native_type: Literal['Chamfer', 'Fillet']
    inner_center_mm: List[float]
    outer_center_mm: List[float]
    outer_radius_mm: float
    area_mm2: float


class _DocumentEditLoftResultLoftEditDownstreamThroughCutChecksItemRequired(TypedDict):
    feature_name: str
    feature_index: int
    diameter_mm: float
    opening_centers_mm: List[List[float]]
    phase: Literal['peer-before', 'primary-before', 'peer-after', 'primary-restored']
    configuration: str
    raw_type: Literal['Cut', 'ICE']
    native_type: Literal['Cut']
    wall_area_mm2: float
    stamp: int


class DocumentEditLoftResultLoftEditDownstreamThroughCutChecksItem(_DocumentEditLoftResultLoftEditDownstreamThroughCutChecksItemRequired, total=False):
    mouth: DocumentEditLoftResultLoftEditDownstreamThroughCutChecksItemMouth


class DocumentEditLoftResultLoftEditTargetIdentityItem(TypedDict):
    phase: Literal['rebuilt', 'released']
    direct: List[int]
    order: List[int]
    cut_faces: int
    control_faces: List[int]
    control_edges: List[int]


class _DocumentEditLoftResultLoftEditRequired(TypedDict):
    plan_sha256: str
    intent: Literal['check', 'replace-profiles', 'replace-guides', 'repair-explicit', 'repair-auto']
    setter_attempted: bool
    commit_attempted: bool
    committed: bool


class DocumentEditLoftResultLoftEdit(_DocumentEditLoftResultLoftEditRequired, total=False):
    configuration_checks: List[DocumentEditLoftResultLoftEditConfigurationChecksItem]
    configuration_restored: bool
    configuration_stamp_before: int
    selection_history: List[DocumentEditLoftResultLoftEditSelectionHistoryItem]
    before: DocumentEditLoftResultLoftEditBefore
    after: DocumentEditLoftResultLoftEditBefore
    target_body_index: int
    downstream_pattern_checks: List[DocumentEditLoftResultLoftEditDownstreamPatternChecksItem]
    downstream_through_cut_checks: List[DocumentEditLoftResultLoftEditDownstreamThroughCutChecksItem]
    solid_count: int
    released: bool
    stamp_after: int
    cut_face_count: int
    target_identity: List[DocumentEditLoftResultLoftEditTargetIdentityItem]
    sole_reference_phases: List[Literal['initial', 'rebuilt', 'released']]
    intersections_before_mm: List[List[List[float]]]
    intersections_after_mm: List[List[List[float]]]
    target_volume_before_mm3: float
    target_volume_after_mm3: float
    needs_rebuild_before: int
    controls_verified: bool


class _DocumentEditLoftResultRequired(TypedDict):
    ok: bool
    action: Literal['document.edit-loft']
    attempted: bool
    may_have_changed: bool
    completed: List[str]
    cleanup_errors: List[str]
    loft_edit: DocumentEditLoftResultLoftEdit


class DocumentEditLoftResult(_DocumentEditLoftResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    parametric: DocumentDiagnoseResultParametric
    diagnostics: DocumentCreateResultDiagnostics
    restored: bool
    needs_rebuild: int
    diagnostics_before: DocumentCreateResultDiagnostics


class DocumentApplyVariablesParameters(TypedDict):
    configuration: str
    scope: Literal['all-configurations']
    changes: List[DocumentSetVariablesParametersChangesItem]
    preview_id: str


class _DocumentApplyVariablesResultRequired(TypedDict):
    ok: bool
    action: Literal['document.apply-variables']
    attempted: bool
    may_have_changed: bool
    completed: List[str]
    cleanup_errors: List[str]


class DocumentApplyVariablesResult(_DocumentApplyVariablesResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    parametric: DocumentDiagnoseResultParametric
    diagnostics: DocumentCreateResultDiagnostics
    restored: bool
    needs_rebuild: int


class _DocumentPreviewVariablesParametersRequired(TypedDict):
    configuration: str
    scope: Literal['all-configurations']
    changes: List[DocumentSetVariablesParametersChangesItem]


class DocumentPreviewVariablesParameters(_DocumentPreviewVariablesParametersRequired, total=False):
    prepare_apply: bool


class _DocumentPreviewVariablesResultRequired(TypedDict):
    ok: bool
    action: Literal['document.preview-variables']


class DocumentPreviewVariablesResult(_DocumentPreviewVariablesResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    source_sha256: str
    completed: List[str]
    cleanup_errors: List[str]
    copy_attempted: bool
    discarded: bool
    source_unchanged: bool
    added_mm3: float
    removed_mm3: float
    net_mm3: float
    intersection_mm3: float
    preview_id: str


class DocumentRebuildParameters(TypedDict, total=False):
    force: bool
    top_only: bool
    max_features: int


class _DocumentRebuildResultRequired(TypedDict):
    ok: bool
    action: Literal['document.rebuild']


class DocumentRebuildResult(_DocumentRebuildResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    force: bool
    top_only: bool
    rebuilt: bool
    needs_rebuild_before: int
    needs_rebuild_after: int
    diagnostics: DocumentCreateResultDiagnostics


class _DocumentRenderParametersRequired(TypedDict):
    output: str


class DocumentRenderParameters(_DocumentRenderParametersRequired, total=False):
    width: int
    height: int
    view: Literal['current', 'front', 'back', 'left', 'right', 'top', 'bottom', 'isometric', 'trimetric', 'dimetric']
    fit: bool
    overwrite: bool
    include_content: bool


class DocumentRenderResultRequestedSize(TypedDict):
    width: int
    height: int
    unit: Literal['pixel']


class DocumentRenderResultView(TypedDict):
    name: str
    standard_id: Union[int, None]


class _DocumentRenderResultArtifactRequired(TypedDict):
    kind: Literal['image']
    path: str
    size_bytes: int
    media_type: Literal['image/bmp']


class DocumentRenderResultArtifact(_DocumentRenderResultArtifactRequired, total=False):
    format: Literal['STEP', 'STP', 'GLB', 'STL', '3MF', 'AMF', 'PDF', 'DWG']
    content: ArtifactContent


class _DocumentRenderResultRequired(TypedDict):
    ok: bool
    action: Literal['document.render']


class DocumentRenderResult(_DocumentRenderResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    output: str
    requested_size: DocumentRenderResultRequestedSize
    view: DocumentRenderResultView
    fit: bool
    api_saved: bool
    actual_size: Union[DocumentRenderResultRequestedSize, None]
    artifact: DocumentRenderResultArtifact


class DocumentExportParametersStlOptions(TypedDict):
    encoding: Literal['binary', 'ascii']
    unit: Literal['mm', 'cm', 'm', 'inch', 'foot']
    deviation_mm: float
    angle_degrees: float


class _DocumentExportParametersRequired(TypedDict):
    output: str


class DocumentExportParameters(_DocumentExportParametersRequired, total=False):
    overwrite: bool
    strict: bool
    allow_part_rebuild_1: bool
    include_content: bool
    step_protocol: Literal['ap203', 'ap214']
    step_geometry: Literal['solid-surface', 'wireframe', 'wireframe-sketches']
    step_split_periodic_faces: bool
    step_normalize_ids: Literal['lossy-default-ids']
    stl_options: DocumentExportParametersStlOptions
    glb_mode: Literal['gltf-repack']


class _DocumentExportResultArtifactRequired(TypedDict):
    kind: Literal['cad-export']
    path: str
    size_bytes: int
    format: Literal['STEP', 'STP', 'GLB', 'STL', '3MF', 'AMF', 'PDF', 'DWG']


class DocumentExportResultArtifact(_DocumentExportResultArtifactRequired, total=False):
    media_type: str
    content: ArtifactContent


class _DocumentExportResultStlSourceStateRequired(TypedDict):
    before: Dict[str, JSONValue]
    unchanged: bool


class DocumentExportResultStlSourceState(_DocumentExportResultStlSourceStateRequired, total=False):
    after: Dict[str, JSONValue]
    observation_error: DocumentCreateResultError


class DocumentExportResultStlPreferencesSetterSnapshotsItem(TypedDict):
    after_preference: str
    values: Dict[str, JSONValue]


class DocumentExportResultStlPreferencesSetterReturnsItem(TypedDict):
    phase: Literal['set', 'restore']
    preference: str
    return_type: Literal['bool', 'NoneType']
    value: Union[bool, None]


class DocumentExportResultStlPreferences(TypedDict, total=False):
    execution_mode: Literal['internal-calibration', 'public-isolated']
    calibrated_profile: str
    before: Dict[str, JSONValue]
    requested: Dict[str, JSONValue]
    readback: Dict[str, JSONValue]
    after: Dict[str, JSONValue]
    constants: Dict[str, JSONValue]
    mutation_attempted: bool
    restored: bool
    cleanup_errors: List[Dict[str, JSONValue]]
    setter_snapshots: List[DocumentExportResultStlPreferencesSetterSnapshotsItem]
    setter_returns: List[DocumentExportResultStlPreferencesSetterReturnsItem]


class _DocumentExportResultStepPreferencesSetterReturnsItemRequired(TypedDict):
    phase: str
    preference: str
    return_type: str


class DocumentExportResultStepPreferencesSetterReturnsItem(_DocumentExportResultStepPreferencesSetterReturnsItemRequired, total=False):
    value: Union[bool, None]


class DocumentExportResultStepPreferencesStagesItemValues(TypedDict):
    swStepAP: int
    swStepExportPreference: int
    swStepExportSplitPeriodic: bool


class DocumentExportResultStepPreferencesStagesItem(TypedDict):
    phase: str
    values: DocumentExportResultStepPreferencesStagesItemValues


class _DocumentExportResultStepPreferencesBeforeRequired(TypedDict):
    swStepAP: int
    swStepExportPreference: int


class DocumentExportResultStepPreferencesBefore(_DocumentExportResultStepPreferencesBeforeRequired, total=False):
    swStepExportSplitPeriodic: bool


class _DocumentExportResultStepPreferencesRequired(TypedDict):
    before: DocumentExportResultStepPreferencesBefore
    requested: DocumentExportResultStepPreferencesBefore
    restored: bool


class DocumentExportResultStepPreferences(_DocumentExportResultStepPreferencesRequired, total=False):
    setter_returns: List[DocumentExportResultStepPreferencesSetterReturnsItem]
    stages: List[DocumentExportResultStepPreferencesStagesItem]
    after: DocumentExportResultStepPreferencesBefore


class _DocumentExportResultPreferenceRestoreErrorsItemRequired(TypedDict):
    type: str
    message: str


class DocumentExportResultPreferenceRestoreErrorsItem(_DocumentExportResultPreferenceRestoreErrorsItemRequired, total=False):
    preference: str


class DocumentExportResultStepNormalizationEditsItem(TypedDict):
    entity: Literal['PRODUCT_DEFINITION', 'PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE']
    entity_id: int
    argument: Literal[1]
    original_range: List[int]
    original_hex: Literal['e4bb', 'e69c']
    normalized_range: List[int]
    replacement: Literal['ANY', 'UNKNOWN']


class _DocumentExportResultStepNormalizationRequired(TypedDict):
    mode: Literal['lossy-default-ids']
    evidence_directory: str
    original_path: str


class DocumentExportResultStepNormalization(_DocumentExportResultStepNormalizationRequired, total=False):
    manifest_path: str
    lossy: Literal[True]
    original_ids_recovered: Literal[False]
    original_sha256: str
    normalized_sha256: str
    face_count: Literal[3, 4]
    edits: List[DocumentExportResultStepNormalizationEditsItem]


class DocumentExportResultStepOutput(TypedDict):
    protocol: Literal['ap203', 'ap214']
    geometry: Literal['solid-surface', 'wireframe', 'wireframe-sketches']
    file_schema: str
    entity_types: List[str]


class _DocumentExportResultRequired(TypedDict):
    ok: bool
    action: Literal['document.export']


class DocumentExportResult(_DocumentExportResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    needs_rebuild: int
    output: str
    artifact: DocumentExportResultArtifact
    api_saved: bool
    save_attempted: bool
    finalization_error: DocumentCreateResultError
    save_errors: int
    save_warnings: int
    stl_source_state: DocumentExportResultStlSourceState
    stl_preferences: DocumentExportResultStlPreferences
    mutation: DrawingBomEditResultMutation
    step_preferences: DocumentExportResultStepPreferences
    preference_restore_errors: List[DocumentExportResultPreferenceRestoreErrorsItem]
    step_normalization: DocumentExportResultStepNormalization
    step_output: DocumentExportResultStepOutput


class SketchListParameters(TypedDict, total=False):
    max_sketches: int


class SketchListResultSketchesItemOwnerVariant2(TypedDict):
    name: str
    type: str


class SketchListResultSketchesItem(TypedDict):
    sketch_id: str
    name: str
    type: Literal['ProfileFeature']
    constraint_status: int
    absorbed: bool
    owner: Union[None, SketchListResultSketchesItemOwnerVariant2]


class _SketchListResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.list']


class SketchListResult(_SketchListResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketches: List[SketchListResultSketchesItem]
    count: int


class FeatureListParameters(TypedDict, total=False):
    max_features: int
    revolves: bool
    chamfers: bool
    fillets: bool
    circular_patterns: bool
    reference_axes: bool
    simple_holes: bool
    loft_cuts: bool


class FeatureListResultFeaturesItem(TypedDict):
    feature_id: str
    name: str
    type: str
    native_type: Literal['Boss', 'Extrusion', 'BaseBody', 'Cut', 'Revolution', 'Chamfer', 'Fillet', 'CirPattern', 'RefAxis', 'SketchHole', 'BlendCut']
    kind: Literal['boss-extrude', 'cut-extrude', 'revolve', 'chamfer', 'fillet', 'circular-pattern', 'reference-axis', 'simple-hole', 'loft-cut']


class FeatureListResultObservationBefore(TypedDict):
    configuration: str
    update_stamp: int
    modified: bool
    editing: bool
    foreground_present: bool


class _FeatureListResultObservationRequired(TypedDict):
    before: FeatureListResultObservationBefore
    unchanged: bool


class FeatureListResultObservation(_FeatureListResultObservationRequired, total=False):
    after: FeatureListResultObservationBefore


class _FeatureListResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.list']


class FeatureListResult(_FeatureListResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['part-extrusions', 'part-revolves', 'part-chamfers', 'part-fillets', 'part-circular-patterns', 'part-reference-axes', 'part-simple-holes', 'part-loft-cuts']
    features: List[FeatureListResultFeaturesItem]
    count: int
    observation: FeatureListResultObservation


class EntityListParameters(TypedDict, total=False):
    kind: Literal['face', 'edge']
    max_faces: int
    max_edges: int


class EntityListResultEntitiesItemVariant1SurfaceGeometryPlane(TypedDict):
    point_mm: List[float]
    surface_normal: List[float]
    outward_normal: List[float]


class EntityListResultEntitiesItemVariant1SurfaceGeometry(TypedDict):
    available: Literal[True]
    coordinate_system: Literal['part-model']
    boundary: Literal['untrimmed-surface']
    face_normal_opposes_surface: bool
    plane: EntityListResultEntitiesItemVariant1SurfaceGeometryPlane


class EntityListResultEntitiesItemVariant1(TypedDict):
    entity_id: str
    kind: Literal['face']
    surface_kind: Literal['plane']
    area_mm2: float
    area_accuracy: Literal['approximate']
    surface_geometry: EntityListResultEntitiesItemVariant1SurfaceGeometry


class EntityListResultEntitiesItemVariant2SurfaceGeometryCylinder(TypedDict):
    axis_point_mm: List[float]
    axis_direction: List[float]
    radius_mm: float


class EntityListResultEntitiesItemVariant2SurfaceGeometry(TypedDict):
    available: Literal[True]
    coordinate_system: Literal['part-model']
    boundary: Literal['untrimmed-surface']
    face_normal_opposes_surface: bool
    cylinder: EntityListResultEntitiesItemVariant2SurfaceGeometryCylinder


class EntityListResultEntitiesItemVariant2(TypedDict):
    entity_id: str
    kind: Literal['face']
    surface_kind: Literal['cylinder']
    area_mm2: float
    area_accuracy: Literal['approximate']
    surface_geometry: EntityListResultEntitiesItemVariant2SurfaceGeometry


class EntityListResultEntitiesItemVariant3SurfaceGeometry(TypedDict):
    available: Literal[False]
    reason: Literal['unsupported-surface-kind']


class EntityListResultEntitiesItemVariant3(TypedDict):
    entity_id: str
    kind: Literal['face']
    surface_kind: Literal['unclassified']
    area_mm2: float
    area_accuracy: Literal['approximate']
    surface_geometry: EntityListResultEntitiesItemVariant3SurfaceGeometry


class EntityListResultEntitiesItemVariant4ParameterData(TypedDict):
    coordinate_system: Literal['part-model']
    interpretation: Literal['native-edge-parameter-data']
    start_point_mm: List[float]
    end_point_mm: List[float]
    u_min_native: float
    u_max_native: float
    curve_and_edge_same_direction: bool
    curve_type: Literal[3001]


class EntityListResultEntitiesItemVariant4CurveGeometryLine(TypedDict):
    root_point_mm: List[float]
    direction: List[float]


class EntityListResultEntitiesItemVariant4CurveGeometry(TypedDict):
    available: Literal[True]
    coordinate_system: Literal['part-model']
    boundary: Literal['untrimmed-curve']
    line: EntityListResultEntitiesItemVariant4CurveGeometryLine


class EntityListResultEntitiesItemVariant4(TypedDict):
    entity_id: str
    kind: Literal['edge']
    curve_kind: Literal['line']
    parameter_data: EntityListResultEntitiesItemVariant4ParameterData
    curve_geometry: EntityListResultEntitiesItemVariant4CurveGeometry


class EntityListResultEntitiesItemVariant5ParameterData(TypedDict):
    coordinate_system: Literal['part-model']
    interpretation: Literal['native-edge-parameter-data']
    start_point_mm: List[float]
    end_point_mm: List[float]
    u_min_native: float
    u_max_native: float
    curve_and_edge_same_direction: bool
    curve_type: Literal[3002]


class EntityListResultEntitiesItemVariant5CurveGeometryCircle(TypedDict):
    center_mm: List[float]
    axis_direction: List[float]
    radius_mm: float


class EntityListResultEntitiesItemVariant5CurveGeometry(TypedDict):
    available: Literal[True]
    coordinate_system: Literal['part-model']
    boundary: Literal['untrimmed-curve']
    circle: EntityListResultEntitiesItemVariant5CurveGeometryCircle


class EntityListResultEntitiesItemVariant5(TypedDict):
    entity_id: str
    kind: Literal['edge']
    curve_kind: Literal['circle']
    parameter_data: EntityListResultEntitiesItemVariant5ParameterData
    curve_geometry: EntityListResultEntitiesItemVariant5CurveGeometry


class EntityListResultEntitiesItemVariant6ParameterData(TypedDict):
    coordinate_system: Literal['part-model']
    interpretation: Literal['native-edge-parameter-data']
    start_point_mm: List[float]
    end_point_mm: List[float]
    u_min_native: float
    u_max_native: float
    curve_and_edge_same_direction: bool
    curve_type: int


class EntityListResultEntitiesItemVariant6CurveGeometry(TypedDict):
    available: Literal[False]
    reason: Literal['unsupported-curve-kind']


class EntityListResultEntitiesItemVariant6(TypedDict):
    entity_id: str
    kind: Literal['edge']
    curve_kind: Literal['unclassified']
    parameter_data: EntityListResultEntitiesItemVariant6ParameterData
    curve_geometry: EntityListResultEntitiesItemVariant6CurveGeometry


class EntityListResultEntitiesItemVariant7SurfaceGeometryCone(TypedDict):
    axis_point_mm: List[float]
    axis_direction: List[float]
    radius_mm: float
    half_angle_rad: float


class EntityListResultEntitiesItemVariant7SurfaceGeometry(TypedDict):
    available: Literal[True]
    coordinate_system: Literal['part-model']
    boundary: Literal['untrimmed-surface']
    face_normal_opposes_surface: bool
    cone: EntityListResultEntitiesItemVariant7SurfaceGeometryCone


class EntityListResultEntitiesItemVariant7(TypedDict):
    entity_id: str
    kind: Literal['face']
    surface_kind: Literal['cone']
    area_mm2: float
    area_accuracy: Literal['approximate']
    surface_geometry: EntityListResultEntitiesItemVariant7SurfaceGeometry


class _EntityListResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.list']


class EntityListResult(_EntityListResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['single-solid-part-faces', 'single-solid-part-edges']
    body_count: Literal[1]
    face_count: int
    edge_count: int
    observation: FeatureListResultObservation
    entities: List[Union[EntityListResultEntitiesItemVariant1, EntityListResultEntitiesItemVariant2, EntityListResultEntitiesItemVariant3, EntityListResultEntitiesItemVariant4, EntityListResultEntitiesItemVariant5, EntityListResultEntitiesItemVariant6, EntityListResultEntitiesItemVariant7]]


class _EntityInspectParametersRequired(TypedDict):
    entity_id: str


class EntityInspectParameters(_EntityInspectParametersRequired, total=False):
    kind: Literal['face', 'edge']


class _EntityInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.inspect']


class EntityInspectResult(_EntityInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['single-solid-part-faces', 'single-solid-part-edges']
    body_count: Literal[1]
    face_count: int
    edge_count: int
    observation: FeatureListResultObservation
    entity: Union[EntityListResultEntitiesItemVariant1, EntityListResultEntitiesItemVariant2, EntityListResultEntitiesItemVariant3, EntityListResultEntitiesItemVariant4, EntityListResultEntitiesItemVariant5, EntityListResultEntitiesItemVariant6, EntityListResultEntitiesItemVariant7]


class _EntityReferenceCreateParametersRequired(TypedDict):
    entity_id: str


class EntityReferenceCreateParameters(_EntityReferenceCreateParametersRequired, total=False):
    include_face_map: bool
    include_edge_map: bool
    kind: Literal['face', 'edge']


class EntityReferenceCreateResultFaceMap(TypedDict):
    target_index: int
    face_ids: List[str]


class EntityReferenceCreateResultEdgeMap(TypedDict):
    target_index: int
    edge_ids: List[str]


class EntityReferenceCreateResultReferenceScope(TypedDict):
    document_path: str
    configuration: str


class _EntityReferenceCreateResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.reference-create']


class EntityReferenceCreateResult(_EntityReferenceCreateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    face_map: EntityReferenceCreateResultFaceMap
    edge_map: EntityReferenceCreateResultEdgeMap
    reference_scope: EntityReferenceCreateResultReferenceScope
    topology_policy: Literal['complete-face-edge-bijection']
    kind: Literal['face', 'edge']
    captured_update_stamp: int
    face_count: int
    edge_count: int
    observation: FeatureListResultObservation
    native_status: int
    reference: str
    entity_id: str


class _EntityReferenceResolveParametersRequired(TypedDict):
    reference: str


class EntityReferenceResolveParameters(_EntityReferenceResolveParametersRequired, total=False):
    include_face_map: bool
    include_edge_map: bool


class _EntityReferenceResolveResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.reference-resolve']


class EntityReferenceResolveResult(_EntityReferenceResolveResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    face_map: EntityReferenceCreateResultFaceMap
    edge_map: EntityReferenceCreateResultEdgeMap
    reference_scope: EntityReferenceCreateResultReferenceScope
    topology_policy: Literal['complete-face-edge-bijection']
    kind: Literal['face', 'edge']
    captured_update_stamp: int
    face_count: int
    edge_count: int
    observation: FeatureListResultObservation
    native_status: int
    entity: Union[EntityListResultEntitiesItemVariant1, EntityListResultEntitiesItemVariant2, EntityListResultEntitiesItemVariant3, EntityListResultEntitiesItemVariant4, EntityListResultEntitiesItemVariant5, EntityListResultEntitiesItemVariant6, EntityListResultEntitiesItemVariant7]
    resolution: Literal['resolved']
    topology_verified: Literal[True]


class FeatureInspectParameters(TypedDict):
    feature_id: str


class FeatureInspectResultFeature(TypedDict):
    feature_id: str
    name: str
    type: str
    native_type: Literal['Boss', 'Extrusion', 'BaseBody', 'Cut']
    kind: Literal['boss-extrude', 'cut-extrude']


class FeatureInspectResultDefinitionVariant1(TypedDict):
    depth_mm: float
    end_condition: int
    reverse_direction: bool
    both_directions: bool
    thin: bool
    from_type: int
    forward_draft: bool
    reverse_draft: bool
    merge: bool


class FeatureInspectResultDefinitionVariant2(TypedDict):
    depth_mm: float
    end_condition: int
    reverse_direction: bool
    both_directions: bool
    thin: bool
    from_type: int
    forward_draft: bool
    reverse_draft: bool
    feature_scope: bool


class _FeatureInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.inspect']


class FeatureInspectResult(_FeatureInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature: FeatureInspectResultFeature
    definition: Union[FeatureInspectResultDefinitionVariant1, FeatureInspectResultDefinitionVariant2]
    observation: FeatureListResultObservation


class FeatureSetRevolveAngleParameters(TypedDict):
    feature_id: str
    angle_deg: Literal[90]


class FeatureSetRevolveAngleResultMutation(TypedDict):
    setter_attempted: bool
    commit_attempted: bool
    committed: bool


class FeatureSetRevolveAngleResultBeforeDefinition(TypedDict):
    cleanup_errors: List[JSONValue]
    angle_rad: float
    reverse: Literal[False]
    kind: Literal[0]
    boss: Literal[True]
    thin: Literal[False]
    merge: Literal[True]
    axis_type: Literal[10]
    contour_count: Literal[0]
    axis_matches: Literal[True]
    axis_points_mm: List[List[float]]


class FeatureSetRevolveAngleResultBeforeMetrics(TypedDict):
    solid_body_count: Literal[1]
    volume_mm3: float
    surface_area_mm2: float
    centroid_mm: AssemblyAddComponentResultPlacementRequestedCenter


class FeatureSetRevolveAngleResultBefore(TypedDict):
    definition: FeatureSetRevolveAngleResultBeforeDefinition
    metrics: FeatureSetRevolveAngleResultBeforeMetrics
    diagnostics: DocumentCreateResultDiagnostics


class _FeatureSetRevolveAngleResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.set-revolve-angle']
    feature_id: str
    mutation: FeatureSetRevolveAngleResultMutation


class FeatureSetRevolveAngleResult(_FeatureSetRevolveAngleResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    before: FeatureSetRevolveAngleResultBefore
    after: FeatureSetRevolveAngleResultBefore
    cleanup_error: str


class FeatureSetChamferWidthParameters(TypedDict):
    feature_id: str
    distance_mm: float


class FeatureSetChamferWidthResultBeforeDefinition(TypedDict):
    native_type: Literal[2]
    equal_distance: Literal[False]
    edge_count: Literal[1]
    tangent_propagation: Literal[False]
    distance_mm: float
    second_distance_mm: float


class FeatureSetChamferWidthResultBefore(TypedDict):
    definition: FeatureSetChamferWidthResultBeforeDefinition
    volume_mm3: float


class _FeatureSetChamferWidthResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.set-chamfer-width']
    feature_id: str
    mutation: FeatureSetRevolveAngleResultMutation


class FeatureSetChamferWidthResult(_FeatureSetChamferWidthResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    before: FeatureSetChamferWidthResultBefore
    after: FeatureSetChamferWidthResultBefore
    cleanup_error: str


class FeatureFilletEdgesParametersExpected(TypedDict):
    fillet: str
    edges: List[str]
    radius_mm: float
    tangent_propagation: bool


class _FeatureFilletEdgesParametersRequired(TypedDict):
    mode: Literal['create', 'inspect', 'edit']


class FeatureFilletEdgesParameters(_FeatureFilletEdgesParametersRequired, total=False):
    feature_id: str
    expected: FeatureFilletEdgesParametersExpected
    add_entity_ids: List[str]
    remove_references: List[str]
    radius_mm: float
    tangent_propagation: bool


class _FeatureFilletEdgesResultRequestedRequired(TypedDict):
    mode: Literal['create', 'inspect', 'edit']


class FeatureFilletEdgesResultRequested(_FeatureFilletEdgesResultRequestedRequired, total=False):
    feature_id: str
    expected: FeatureFilletEdgesParametersExpected
    add_entity_ids: List[str]
    remove_references: List[str]
    radius_mm: float
    tangent_propagation: bool


class FeatureFilletEdgesResultMutation(TypedDict):
    selection_attempted: bool
    creation_attempted: bool
    creation_returned: bool
    selection_access_attempted: bool
    setter_attempted: bool
    commit_attempted: bool
    committed: bool
    may_have_changed: bool


class _FeatureFilletEdgesResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.fillet-edges']
    requested: FeatureFilletEdgesResultRequested
    mutation: FeatureFilletEdgesResultMutation
    rollback_restored: Union[bool, None]
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    native_acceptance: Literal[False]


class FeatureFilletEdgesResult(_FeatureFilletEdgesResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature_id: str
    before: FeatureFilletEdgesParametersExpected
    after: FeatureFilletEdgesParametersExpected
    rebuilt: bool
    before_volume_mm3: float
    after_volume_mm3: float


class _FeatureSetFilletRadiusParametersReferencesRequired(TypedDict):
    fillet: str
    edge: str
    support_x: str
    support_y: str


class FeatureSetFilletRadiusParametersReferences(_FeatureSetFilletRadiusParametersReferencesRequired, total=False):
    second_edge: str
    second_support_x: str
    second_support_y: str


class _FeatureSetFilletRadiusParametersRequired(TypedDict):
    feature_id: str
    radius_mm: float


class FeatureSetFilletRadiusParameters(_FeatureSetFilletRadiusParametersRequired, total=False):
    expected_radius_mm: float
    references: FeatureSetFilletRadiusParametersReferences
    reopen_sha256: str


class FeatureSetFilletRadiusResultMutation(TypedDict):
    selection_access_attempted: bool
    setter_attempted: bool
    commit_attempted: bool
    committed: bool
    may_have_changed: bool


class FeatureSetFilletRadiusResultBeforeDefinition(TypedDict):
    radius_mm: float
    type: Literal[0]
    profile: Literal['circular']
    edge_count: Literal[1, 2]
    asymmetric: Literal[False]
    multiple_radius: Literal[False]
    constant_width: Literal[False]
    curvature_continuous: Literal[False]
    partial_edge: Literal[False]
    tangent_propagation: Literal[False]


class FeatureSetFilletRadiusResultBeforeGeometry(TypedDict):
    radius_mm: float
    volume_mm3: float
    area_mm2: float
    face_count: Literal[7, 8]
    edge_count: Literal[15, 18]
    vertex_count: Literal[10, 12]
    tangent_sample_count: Literal[6, 12]
    complete: Literal[True]
    adjacency_verified: Literal[True]
    tangency_verified: Literal[True]


class FeatureSetFilletRadiusResultBefore(TypedDict):
    definition: FeatureSetFilletRadiusResultBeforeDefinition
    geometry: FeatureSetFilletRadiusResultBeforeGeometry


class _FeatureSetFilletRadiusResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.set-fillet-radius']
    feature_id: str
    radius_mm: float
    native_acceptance: Literal[False]
    mutation: FeatureSetFilletRadiusResultMutation
    ticket_consumed: bool
    rollback_restored: Union[bool, None]
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureSetFilletRadiusResult(_FeatureSetFilletRadiusResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    expected_radius_mm: float
    before: FeatureSetFilletRadiusResultBefore
    after: FeatureSetFilletRadiusResultBefore


class _FeatureMoveFaceParametersRequired(TypedDict):
    move_type: Literal['offset', 'translate', 'rotate']
    amount: float
    reverse: bool
    face_id: str


class FeatureMoveFaceParameters(_FeatureMoveFaceParametersRequired, total=False):
    direction_id: str


class _FeatureMoveFaceResultInputsRequired(TypedDict):
    move_type: Literal['offset', 'translate', 'rotate']
    amount: float
    reverse: bool
    face_id: str


class FeatureMoveFaceResultInputs(_FeatureMoveFaceResultInputsRequired, total=False):
    direction_id: str


class _FeatureMoveFaceResultReferencesRequired(TypedDict):
    feature: str
    face: str


class FeatureMoveFaceResultReferences(_FeatureMoveFaceResultReferencesRequired, total=False):
    direction: str


class FeatureMoveFaceResultMutation(TypedDict):
    selection_attempted: bool
    creation_attempted: bool
    creation_returned: bool
    access_attempted: bool
    setter_attempted: bool
    commit_attempted: bool
    committed: bool
    may_have_changed: bool


class _FeatureMoveFaceResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.move-face']
    session_id: str
    inputs: FeatureMoveFaceResultInputs
    initial_update_stamp: int
    mutation: FeatureMoveFaceResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureMoveFaceResult(_FeatureMoveFaceResultRequired, total=False):
    document: DocumentState
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    references: FeatureMoveFaceResultReferences
    feature_name: str
    final_update_stamp: int
    measured_amount: float
    unit: Literal['mm', 'deg']
    volume_mm3: float
    face_count: int
    identity_verified: bool
    selection_released: bool
    rebuilt: bool


class FeatureSetMoveFaceParameters(TypedDict):
    move_type: Literal['offset', 'translate', 'rotate']
    amount: float
    reverse: bool
    references: FeatureMoveFaceResultReferences
    expected_amount: float


class FeatureSetMoveFaceResultInputs(TypedDict):
    move_type: Literal['offset', 'translate', 'rotate']
    amount: float
    reverse: bool
    references: FeatureMoveFaceResultReferences
    expected_amount: float


class _FeatureSetMoveFaceResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.set-move-face']
    session_id: str
    inputs: FeatureSetMoveFaceResultInputs
    initial_update_stamp: int
    mutation: FeatureMoveFaceResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureSetMoveFaceResult(_FeatureSetMoveFaceResultRequired, total=False):
    document: DocumentState
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    references: FeatureMoveFaceResultReferences
    feature_name: str
    final_update_stamp: int
    measured_amount: float
    unit: Literal['mm', 'deg']
    volume_mm3: float
    face_count: int
    identity_verified: bool
    selection_released: bool
    rebuilt: bool


class FeatureVerifyMoveFaceParameters(TypedDict):
    move_type: Literal['offset', 'translate', 'rotate']
    amount: float
    reverse: bool
    references: FeatureMoveFaceResultReferences


class FeatureVerifyMoveFaceResultInputs(TypedDict):
    move_type: Literal['offset', 'translate', 'rotate']
    amount: float
    reverse: bool
    references: FeatureMoveFaceResultReferences


class _FeatureVerifyMoveFaceResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.verify-move-face']
    session_id: str
    inputs: FeatureVerifyMoveFaceResultInputs
    initial_update_stamp: int
    mutation: FeatureMoveFaceResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureVerifyMoveFaceResult(_FeatureVerifyMoveFaceResultRequired, total=False):
    document: DocumentState
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    references: FeatureMoveFaceResultReferences
    feature_name: str
    final_update_stamp: int
    measured_amount: float
    unit: Literal['mm', 'deg']
    volume_mm3: float
    face_count: int
    identity_verified: bool
    selection_released: bool


class _FeatureGuidedLoftParametersRequired(TypedDict):
    configuration: str
    kind: Literal['boss', 'cut']
    profiles: List[str]
    guides: List[str]


class FeatureGuidedLoftParameters(_FeatureGuidedLoftParametersRequired, total=False):
    target_reference: str
    target_body_index: int


class _FeatureGuidedLoftResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.guided-loft']
    configuration: str
    kind: Literal['boss', 'cut']
    profiles: List[str]
    guides: List[str]
    stamp_before: int
    stage: str
    attempted: bool
    creation_returned: bool
    may_have_changed: bool
    released: bool
    definition_verified: bool
    rebuilt: bool
    cleanup_errors: List[str]


class FeatureGuidedLoftResult(_FeatureGuidedLoftResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    target_body_index: int
    target_identity: List[DocumentEditLoftResultLoftEditTargetIdentityItem]
    target_reference_sha256: str
    stamp_after: int
    feature_name: str
    feature_type: Literal['Blend', 'BlendCut']
    volume_before_mm3: float
    volume_after_mm3: float
    controls_verified: int


class FeatureSetCutEndParametersReferences(TypedDict):
    cut: str
    face: str


class _FeatureSetCutEndParametersRequired(TypedDict):
    feature_id: str
    face_id: str
    offset_mm: float


class FeatureSetCutEndParameters(_FeatureSetCutEndParametersRequired, total=False):
    end_condition: Literal['offset-from-face', 'up-to-face']
    expected_offset_mm: float
    references: FeatureSetCutEndParametersReferences


class FeatureSetCutEndResultGeometry(TypedDict):
    width_mm: float
    height_mm: float
    thickness_mm: float
    radius_mm: float
    depth_mm: float
    volume_mm3: float
    surface_area_mm2: float
    center_mm: List[float]
    face_count: Literal[7, 8]


class _FeatureSetCutEndResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.set-cut-end']
    mutation: FeatureSetFilletRadiusResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureSetCutEndResult(_FeatureSetCutEndResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature_id: str
    face_id: str
    offset_mm: float
    references: FeatureSetCutEndParametersReferences
    end_condition: Literal['offset-from-face', 'up-to-face']
    native_end_condition: Literal[5, 4]
    reference_type: Literal[3]
    geometry: FeatureSetCutEndResultGeometry
    initial_update_stamp: int
    final_update_stamp: int
    identity_verified: bool
    selection_released: bool
    before_geometry: FeatureSetCutEndResultGeometry
    rebuilt: bool
    previous_end_condition: Literal['through-all', 'offset-from-face']
    previous_offset_mm: float


class _FeatureVerifyCutEndParametersRequired(TypedDict):
    feature_id: str
    face_id: str
    expected_offset_mm: float
    references: FeatureSetCutEndParametersReferences


class FeatureVerifyCutEndParameters(_FeatureVerifyCutEndParametersRequired, total=False):
    end_condition: Literal['offset-from-face', 'up-to-face']


class _FeatureVerifyCutEndResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.verify-cut-end']
    mutation: FeatureSetFilletRadiusResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureVerifyCutEndResult(_FeatureVerifyCutEndResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature_id: str
    face_id: str
    offset_mm: float
    references: FeatureSetCutEndParametersReferences
    end_condition: Literal['offset-from-face', 'up-to-face']
    native_end_condition: Literal[5, 4]
    reference_type: Literal[3]
    geometry: FeatureSetCutEndResultGeometry
    initial_update_stamp: int
    final_update_stamp: int
    identity_verified: bool
    selection_released: bool


class FeatureSetDepthParameters(TypedDict):
    feature_id: str
    depth_mm: float


class FeatureSetDepthResultMutation(TypedDict):
    staging_attempted: bool
    configuration_scope_applied: bool
    commit_attempted: bool
    committed: bool


class FeatureSetDepthResultVerification(TypedDict):
    passed: bool
    method: Literal['guarded-equal-depth', 'native-blind-depth-preserved-profile-and-scope']
    absolute_tolerance_mm: float


class FeatureSetDepthResultSelectionChecksPreflightSelectionAccess(TypedDict):
    attempted: bool
    acquired: bool
    release_attempted: bool
    released: bool
    state_restored: bool


class _FeatureSetDepthResultSelectionChecksPreflightObservationRequired(TypedDict):
    before: FeatureListResultObservationBefore


class FeatureSetDepthResultSelectionChecksPreflightObservation(_FeatureSetDepthResultSelectionChecksPreflightObservationRequired, total=False):
    after: FeatureListResultObservationBefore
    update_stamp_changed: bool


class _FeatureSetDepthResultSelectionChecksPreflightRequired(TypedDict):
    ok: bool
    selection_access: FeatureSetDepthResultSelectionChecksPreflightSelectionAccess


class FeatureSetDepthResultSelectionChecksPreflight(_FeatureSetDepthResultSelectionChecksPreflightRequired, total=False):
    observation: FeatureSetDepthResultSelectionChecksPreflightObservation
    error: DocumentCreateResultError
    warnings: List[DocumentCreateResultWarningsItem]


class FeatureSetDepthResultSelectionChecks(TypedDict, total=False):
    preflight: FeatureSetDepthResultSelectionChecksPreflight
    postflight: FeatureSetDepthResultSelectionChecksPreflight


class _FeatureSetDepthResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.set-depth']
    feature_id: str
    mutation: FeatureSetDepthResultMutation


class FeatureSetDepthResult(_FeatureSetDepthResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature: FeatureInspectResultFeature
    requested_depth_mm: float
    before_depth_mm: float
    depth_changed: Union[bool, None]
    modification_may_have_happened: bool
    definition_after: Union[FeatureInspectResultDefinitionVariant1, FeatureInspectResultDefinitionVariant2]
    measurement_before: FeatureSetRevolveAngleResultBeforeMetrics
    measurement_after: FeatureSetRevolveAngleResultBeforeMetrics
    final_state: FeatureListResultObservationBefore
    rebuilt: bool
    verification: FeatureSetDepthResultVerification
    selection_checks: FeatureSetDepthResultSelectionChecks


class SketchLineConstraintsParameters(TypedDict):
    plane: Literal['front']


class SketchLineConstraintsResultHorizontal(TypedDict):
    start_mm: AssemblyAddComponentResultPlacementRequestedCenter
    end_mm: AssemblyAddComponentResultPlacementRequestedCenter


class _SketchLineConstraintsResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.line-constraints']


class SketchLineConstraintsResult(_SketchLineConstraintsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    plane: Literal['front']
    constraint_status: Literal[2]
    relation_count: Literal[2]
    horizontal: SketchLineConstraintsResultHorizontal
    vertical: SketchLineConstraintsResultHorizontal
    update_stamp: int
    modification_may_have_happened: bool


class _SketchConstrainParametersRequired(TypedDict):
    sketch_id: str
    mode: Literal['add', 'remove', 'verify']
    relation: Literal['coincident', 'tangent', 'symmetric', 'pierce', 'horizontal-distance', 'vertical-distance']
    element_ids: List[str]


class SketchConstrainParameters(_SketchConstrainParametersRequired, total=False):
    bind_driver: bool
    segment_references: bool
    guide_sketch_id: str
    distance_mm: float


class _SketchConstrainResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.constrain']
    sketch_id: str
    mode: Literal['add', 'remove', 'verify']
    relation: Literal['coincident', 'tangent', 'symmetric', 'pierce', 'horizontal-distance', 'vertical-distance']
    element_ids: List[str]
    attempted: bool
    may_have_changed: bool
    cleanup_errors: List[str]
    before_update_stamp: int


class SketchConstrainResult(_SketchConstrainResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    bind_driver: bool
    segment_references: bool
    guide_sketch_id: str
    distance_mm: float
    dimension_id: str
    geometry_unchanged: bool
    rebuilt: bool
    native_type: int
    constraint_status: int
    relations_before: int
    relations_after: int
    selection_counts: List[int]
    selection_marks: List[int]
    selection_types: List[int]
    deselect_status: List[int]
    driver_name: str
    actual_mm: float
    force_rebuild_attempted: Literal[True]
    force_rebuilt: bool
    ordinary_update_stamp: int


class SketchDimensionPitchParameters(TypedDict):
    sketch_id: str
    anchor_id: str
    pitch_x_mm: float
    pitch_y_mm: float


class _SketchDimensionPitchResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.dimension-pitch']
    may_have_changed: bool
    cleanup_errors: List[str]
    added_alignments: int
    added_dimensions: int


class SketchDimensionPitchResult(_SketchDimensionPitchResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    anchor_id: str
    pitch_x_mm: float
    pitch_y_mm: float
    configuration: str
    drivers: List[str]
    diameter_mm: float
    centers_mm: List[List[float]]


class SketchSetGridParameters(TypedDict):
    sketch_id: str
    anchor_id: str
    from_x_mm: float
    from_y_mm: float
    pitch_x_mm: float
    pitch_y_mm: float
    from_diameter_mm: float
    diameter_mm: float


class _SketchSetGridResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.set-grid']
    from_x_mm: float
    from_y_mm: float
    pitch_x_mm: float
    pitch_y_mm: float
    may_have_changed: bool
    cleanup_errors: List[str]
    diameter_mm: float
    attempted_steps: List[Literal['width', 'center_x', 'height', 'center_y', 'diameter']]
    completed_steps: List[Literal['width', 'center_x', 'height', 'center_y', 'diameter']]
    from_diameter_mm: float


class SketchSetGridResult(_SketchSetGridResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    anchor_id: str
    configuration: str
    drivers: List[str]
    centers_mm: List[List[float]]
    measured_diameter_mm: float
    original_center_mm: List[float]


class SketchSetPitchParameters(TypedDict):
    sketch_id: str
    anchor_id: str
    from_x_mm: float
    from_y_mm: float
    pitch_x_mm: float
    pitch_y_mm: float


class _SketchSetPitchResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.set-pitch']
    may_have_changed: bool
    cleanup_errors: List[str]
    attempted_axes: List[Literal['x', 'y']]
    completed_axes: List[Literal['x', 'y']]


class SketchSetPitchResult(_SketchSetPitchResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    anchor_id: str
    from_x_mm: float
    from_y_mm: float
    pitch_x_mm: float
    pitch_y_mm: float
    configuration: str
    drivers: List[str]
    diameter_mm: float
    centers_mm: List[List[float]]


class _SketchEditSegmentParametersRequired(TypedDict):
    sketch_id: str
    mode: Literal['add-line', 'add-arc', 'add-circle', 'delete', 'set-construction']


class SketchEditSegmentParameters(_SketchEditSegmentParametersRequired, total=False):
    segment_id: str
    construction: bool
    start_mm: List[float]
    end_mm: List[float]
    center_mm: List[float]
    radius_mm: float
    rotation: Literal[-1, 1]


class _SketchEditSegmentResultInputRequired(TypedDict):
    sketch_id: str
    mode: Literal['add-line', 'add-arc', 'add-circle', 'delete', 'set-construction']


class SketchEditSegmentResultInput(_SketchEditSegmentResultInputRequired, total=False):
    segment_id: str
    construction: bool
    start_mm: List[float]
    end_mm: List[float]
    center_mm: List[float]
    radius_mm: float
    rotation: Literal[-1, 1]


class _SketchEditSegmentResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.edit-segment']
    input: SketchEditSegmentResultInput
    attempted: bool
    write_attempted: bool
    write_returned: bool
    may_have_changed: bool
    rebuilt: bool
    cleanup_errors: List[str]
    before_update_stamp: int


class SketchEditSegmentResult(_SketchEditSegmentResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    final_update_stamp: int
    ordinary_update_stamp: int
    force_rebuild_attempted: Literal[True]
    force_rebuilt: bool
    before_count: int
    after_count: int
    verified_others: int
    constraint_status: Literal[2, 3]
    new_segment_id: str
    construction: bool


class _SketchLinkDiameterParametersRequired(TypedDict):
    sketch_id: str
    mode: Literal['create', 'set']
    segment_ids: List[str]
    from_mm: float
    diameter_mm: float


class SketchLinkDiameterParameters(_SketchLinkDiameterParametersRequired, total=False):
    profile_id: str


class _SketchLinkDiameterResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.link-diameter']
    attempted: bool
    may_have_changed: bool
    added_pairs: int
    setter_attempted: bool
    cleanup_errors: List[str]


class SketchLinkDiameterResult(_SketchLinkDiameterResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    segment_ids: List[str]
    mode: Literal['create', 'set']
    from_mm: float
    diameter_mm: float
    native_name: str
    configuration: str
    rebuilt: bool
    centers_mm: List[List[float]]
    diameters_mm: List[float]
    profile_id: str
    before_update_stamp: int
    final_update_stamp: int
    verified_profile_count: int
    other_circle_count: int


class SketchLineLengthParameters(TypedDict):
    sketch_id: str


class _SketchLineLengthResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.line-length']


class SketchLineLengthResult(_SketchLineLengthResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    plane: Literal['front']
    constraint_status: Literal[2]
    relation_count: Literal[3]
    horizontal: SketchLineConstraintsResultHorizontal
    vertical: SketchLineConstraintsResultHorizontal
    update_stamp: int
    modification_may_have_happened: bool
    length_mm: float
    driving: Literal[True]
    initial_length_mm: float
    setter_status: Literal[0]
    rebuilt: Literal[True]


class SketchLineLengthInspectParameters(TypedDict):
    sketch_id: str


class _SketchLineLengthInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.line-length-inspect']


class SketchLineLengthInspectResult(_SketchLineLengthInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    plane: Literal['front']
    constraint_status: Literal[2]
    relation_count: Literal[3]
    horizontal: SketchLineConstraintsResultHorizontal
    vertical: SketchLineConstraintsResultHorizontal
    update_stamp: int
    modification_may_have_happened: bool
    length_mm: float
    driving: Literal[True]


SketchLineConstraintsInspectParameters = SketchLineLengthInspectParameters


class _SketchLineConstraintsInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.line-constraints-inspect']


class SketchLineConstraintsInspectResult(_SketchLineConstraintsInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    plane: Literal['front']
    constraint_status: Literal[2]
    relation_count: Literal[2]
    horizontal: SketchLineConstraintsResultHorizontal
    vertical: SketchLineConstraintsResultHorizontal
    update_stamp: int
    modification_may_have_happened: bool


SketchPerpendicularLinesParameters = SketchLineConstraintsParameters


class _SketchPerpendicularLinesResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.perpendicular-lines']


class SketchPerpendicularLinesResult(_SketchPerpendicularLinesResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    plane: Literal['front']
    constraint_status: Literal[2]
    relation_count: Literal[1]
    relation_type: Literal[8]
    relation_entity_count: Literal[2]
    dimension_count: Literal[0]
    point_count: Literal[4]
    line_a: SketchLineConstraintsResultHorizontal
    line_b: SketchLineConstraintsResultHorizontal
    perpendicular_residual: float
    update_stamp: int
    modification_may_have_happened: bool
    native_verified: Literal[False]
    full_acceptance_eligible: Literal[False]
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    rebuilt: Literal[True]


SketchPerpendicularLinesInspectParameters = SketchLineLengthInspectParameters


class _SketchPerpendicularLinesInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.perpendicular-lines-inspect']


class SketchPerpendicularLinesInspectResult(_SketchPerpendicularLinesInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    plane: Literal['front']
    constraint_status: Literal[2]
    relation_count: Literal[1]
    relation_type: Literal[8]
    relation_entity_count: Literal[2]
    dimension_count: Literal[0]
    point_count: Literal[4]
    line_a: SketchLineConstraintsResultHorizontal
    line_b: SketchLineConstraintsResultHorizontal
    perpendicular_residual: float
    update_stamp: int
    modification_may_have_happened: bool
    native_verified: Literal[False]
    full_acceptance_eligible: Literal[False]
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class _SketchInspectParametersRequired(TypedDict):
    sketch_id: str


class SketchInspectParameters(_SketchInspectParametersRequired, total=False):
    max_segments: int
    references: bool
    circle_relations: bool
    material_profiles: bool
    segment_references: bool
    element_id: str


class SketchInspectResultSegmentsItemGeometryVariant2(TypedDict):
    kind: Literal['line']
    start_mm: AssemblyAddComponentResultPlacementRequestedCenter
    end_mm: AssemblyAddComponentResultPlacementRequestedCenter


class _SketchInspectResultSegmentsItemGeometryVariant3Required(TypedDict):
    kind: Literal['arc']
    complete_circle: bool
    radius_mm: float
    center_mm: AssemblyAddComponentResultPlacementRequestedCenter


class SketchInspectResultSegmentsItemGeometryVariant3(_SketchInspectResultSegmentsItemGeometryVariant3Required, total=False):
    start_mm: AssemblyAddComponentResultPlacementRequestedCenter
    end_mm: AssemblyAddComponentResultPlacementRequestedCenter


class _SketchInspectResultSegmentsItemReferencesRequired(TypedDict):
    segment: str


class SketchInspectResultSegmentsItemReferences(_SketchInspectResultSegmentsItemReferencesRequired, total=False):
    start: str
    end: str
    center: str
    contour: str


class _SketchInspectResultSegmentsItemRequired(TypedDict):
    index: int
    type_code: int
    construction: bool
    geometry: Union[None, SketchInspectResultSegmentsItemGeometryVariant2, SketchInspectResultSegmentsItemGeometryVariant3]


class SketchInspectResultSegmentsItem(_SketchInspectResultSegmentsItemRequired, total=False):
    length_mm: float
    rotation: Literal[-1, 1]
    references: SketchInspectResultSegmentsItemReferences


class SketchInspectResultMaterialProfilesItem(TypedDict):
    profile_id: str
    outer_contour_id: str
    hole_contour_ids: List[str]
    net_area_mm2: float
    perimeter_mm: float


class SketchInspectResultCircleRelationsItemVariant1(TypedDict):
    kind: Literal['equal_radius']
    first: str
    second: str


class SketchInspectResultCircleRelationsItemVariant2(TypedDict):
    kind: Literal['diameter']
    segment: str
    diameter_mm: float
    driven_state: Literal[1, 2]
    read_only: bool
    configuration: str
    native_name: str


class _SketchInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.inspect']


class SketchInspectResult(_SketchInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch: SketchListResultSketchesItem
    editing: bool
    coordinate_system: Literal['sketch-local']
    unit: Literal['millimeter']
    model_to_sketch_transform: List[float]
    segments: List[SketchInspectResultSegmentsItem]
    segment_count: int
    profile_segment_count: int
    geometry_complete: bool
    segment_references: Literal[True]
    matched_element_id: str
    material_profiles: List[SketchInspectResultMaterialProfilesItem]
    circle_relations: List[Union[SketchInspectResultCircleRelationsItemVariant1, SketchInspectResultCircleRelationsItemVariant2]]


class _SketchRectangleParametersRequired(TypedDict):
    plane: Literal['front', 'top', 'right']
    width_mm: float
    height_mm: float


class SketchRectangleParameters(_SketchRectangleParametersRequired, total=False):
    center_x_mm: float
    center_y_mm: float


class SketchRectangleResultDimensions(TypedDict):
    unit: Literal['millimeter']
    width: float
    height: float
    center_x: float
    center_y: float


class _SketchRectangleResultSketchRequired(TypedDict):
    name: str
    type: Literal['ProfileFeature']
    constraint_status: int
    dimensions_created: Literal[False]


class SketchRectangleResultSketch(_SketchRectangleResultSketchRequired, total=False):
    sketch_id: str


class SketchRectangleResultGeometryVerificationActualBoundsMmVariant1(TypedDict):
    min_x: float
    max_x: float
    min_y: float
    max_y: float


class SketchRectangleResultGeometryVerification(TypedDict):
    passed: bool
    method: Literal['sketch-local-line-bounds']
    segment_count: int
    profile_segment_count: int
    actual_bounds_mm: Union[SketchRectangleResultGeometryVerificationActualBoundsMmVariant1, None]
    absolute_tolerance_mm: float


class _SketchRectangleResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.rectangle']


class SketchRectangleResult(_SketchRectangleResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    plane: Literal['front', 'top', 'right']
    coordinate_system: Literal['sketch-local']
    model_to_sketch_transform: List[float]
    dimensions: SketchRectangleResultDimensions
    sketch: SketchRectangleResultSketch
    geometry_verification: SketchRectangleResultGeometryVerification
    editing: bool


class SketchPolygonParametersVerticesMmItem(TypedDict):
    x: float
    y: float


class SketchPolygonParameters(TypedDict):
    plane: Literal['front', 'top', 'right']
    vertices_mm: List[SketchPolygonParametersVerticesMmItem]


class SketchPolygonResultDimensions(TypedDict):
    unit: Literal['millimeter']
    vertices_mm: List[SketchPolygonParametersVerticesMmItem]


class _SketchPolygonResultSketchRequired(TypedDict):
    sketch_id: str


class SketchPolygonResultSketch(_SketchPolygonResultSketchRequired, total=False):
    name: str
    type: Literal['ProfileFeature']
    constraint_status: int
    dimensions_created: Literal[False]


class SketchPolygonResultGeometryVerification(TypedDict):
    passed: bool
    method: Literal['sketch-local-polygon-edge-cycle']
    segment_count: int
    vertex_count: int
    contour_count: Literal[1]
    native_closed: Literal[True]
    actual_vertices_mm: List[SketchPolygonParametersVerticesMmItem]
    signed_area_mm2: float
    perimeter_mm: float
    centroid_mm: SketchPolygonParametersVerticesMmItem
    absolute_tolerance_mm: float


class _SketchPolygonResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.polygon']


class SketchPolygonResult(_SketchPolygonResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    plane: Literal['front', 'top', 'right']
    coordinate_system: Literal['sketch-local']
    model_to_sketch_transform: List[float]
    dimensions: SketchPolygonResultDimensions
    sketch: SketchPolygonResultSketch
    geometry_verification: SketchPolygonResultGeometryVerification
    editing: bool


class SketchContourParametersStartMm(TypedDict):
    x: float
    y: float


class SketchContourParametersSegmentsItemVariant1(TypedDict):
    kind: Literal['line']
    end_mm: SketchContourParametersStartMm


class SketchContourParametersSegmentsItemVariant2(TypedDict):
    kind: Literal['arc']
    end_mm: SketchContourParametersStartMm
    center_mm: SketchContourParametersStartMm
    direction: Literal['ccw', 'cw']


class SketchContourParametersSegmentsItemVariant3(TypedDict):
    kind: Literal['arc3']
    through_mm: SketchContourParametersStartMm
    end_mm: SketchContourParametersStartMm


class SketchContourParametersHolesItem(TypedDict):
    center_mm: SketchContourParametersStartMm
    radius_mm: float


class _SketchContourParametersRequired(TypedDict):
    plane: Literal['front', 'top', 'right']
    start_mm: SketchContourParametersStartMm
    segments: List[Union[SketchContourParametersSegmentsItemVariant1, SketchContourParametersSegmentsItemVariant2, SketchContourParametersSegmentsItemVariant3]]


class SketchContourParameters(_SketchContourParametersRequired, total=False):
    profile: Literal['mixed']
    holes: List[SketchContourParametersHolesItem]


class _SketchContourResultDimensionsRequired(TypedDict):
    unit: Literal['millimeter']
    start_mm: SketchContourParametersStartMm
    segments: List[Union[SketchContourParametersSegmentsItemVariant1, SketchContourParametersSegmentsItemVariant2, SketchContourParametersSegmentsItemVariant3]]
    signed_area_mm2: float
    perimeter_mm: float


class SketchContourResultDimensions(_SketchContourResultDimensionsRequired, total=False):
    profile: Literal['mixed']
    holes: List[SketchContourParametersHolesItem]


class SketchContourResultGeometryVerificationSegmentsItemVariant1(TypedDict):
    kind: Literal[0]
    start_mm: List[float]
    end_mm: List[float]
    length_mm: float


class SketchContourResultGeometryVerificationSegmentsItemVariant2(TypedDict):
    kind: Literal[1]
    start_mm: List[float]
    end_mm: List[float]
    length_mm: float
    center_mm: List[float]
    radius_mm: float
    rotation: Literal[-1, 1]


class SketchContourResultGeometryVerificationHolesItem(TypedDict):
    center_mm: List[float]
    radius_mm: float


class _SketchContourResultGeometryVerificationRequired(TypedDict):
    passed: Literal[True]
    native_closed: Literal[True]
    absolute_tolerance_mm: float
    segments: List[Union[SketchContourResultGeometryVerificationSegmentsItemVariant1, SketchContourResultGeometryVerificationSegmentsItemVariant2]]


class SketchContourResultGeometryVerification(_SketchContourResultGeometryVerificationRequired, total=False):
    holes: List[SketchContourResultGeometryVerificationHolesItem]


class _SketchContourResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.contour']


class SketchContourResult(_SketchContourResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    plane: Literal['front', 'top', 'right']
    coordinate_system: Literal['sketch-local']
    model_to_sketch_transform: List[float]
    dimensions: SketchContourResultDimensions
    sketch: SketchPolygonResultSketch
    geometry_verification: SketchContourResultGeometryVerification
    editing: bool


class _SketchLoopsParametersLoopsItemRequired(TypedDict):
    start_mm: SketchContourParametersStartMm
    segments: List[Union[SketchContourParametersSegmentsItemVariant1, SketchContourParametersSegmentsItemVariant2, SketchContourParametersSegmentsItemVariant3]]


class SketchLoopsParametersLoopsItem(_SketchLoopsParametersLoopsItemRequired, total=False):
    holes: List[SketchContourParametersHolesItem]


class _SketchLoopsParametersRequired(TypedDict):
    plane: Literal['front', 'top', 'right', 'face', 'reference']
    loops: List[SketchLoopsParametersLoopsItem]


class SketchLoopsParameters(_SketchLoopsParametersRequired, total=False):
    support_id: str


class SketchLoopsResultDimensions(TypedDict):
    unit: Literal['millimeter']
    loops: List[SketchLoopsParametersLoopsItem]
    area_mm2: float
    perimeter_mm: float


class SketchLoopsResultGeometryVerificationLoopsItem(TypedDict):
    segment_indices: List[int]
    hole_indices: List[int]


class SketchLoopsResultGeometryVerification(TypedDict):
    passed: Literal[True]
    native_closed: Literal[True]
    absolute_tolerance_mm: float
    segments: List[Union[SketchContourResultGeometryVerificationSegmentsItemVariant1, SketchContourResultGeometryVerificationSegmentsItemVariant2]]
    holes: List[SketchContourResultGeometryVerificationHolesItem]
    loops: List[SketchLoopsResultGeometryVerificationLoopsItem]


class _SketchLoopsResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.loops']


class SketchLoopsResult(_SketchLoopsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    plane: Literal['front', 'top', 'right', 'face', 'reference']
    coordinate_system: Literal['sketch-local']
    model_to_sketch_transform: List[float]
    dimensions: SketchLoopsResultDimensions
    sketch: SketchPolygonResultSketch
    geometry_verification: SketchLoopsResultGeometryVerification
    editing: bool
    support_id: str
    support_verified: bool


class _SketchCircleParametersRequired(TypedDict):
    plane: Literal['front', 'top', 'right']
    radius_mm: float


class SketchCircleParameters(_SketchCircleParametersRequired, total=False):
    center_x_mm: float
    center_y_mm: float


class SketchCircleResultDimensions(TypedDict):
    unit: Literal['millimeter']
    radius: float
    center_x: float
    center_y: float


class SketchCircleResultGeometryVerification(TypedDict):
    passed: bool
    method: Literal['sketch-local-circle']
    segment_count: int
    profile_segment_count: int
    complete_circle: bool
    actual_radius_mm: Union[float, None]
    actual_center_mm: Union[AssemblyAddComponentResultPlacementRequestedCenter, None]
    absolute_tolerance_mm: float


class _SketchCircleResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.circle']


class SketchCircleResult(_SketchCircleResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    plane: Literal['front', 'top', 'right']
    coordinate_system: Literal['sketch-local']
    model_to_sketch_transform: List[float]
    dimensions: SketchCircleResultDimensions
    sketch: SketchRectangleResultSketch
    geometry_verification: SketchCircleResultGeometryVerification
    editing: bool


class SketchFixCenterParameters(TypedDict):
    sketch_id: str


class SketchFixCenterResultCenterBeforeGeometry(TypedDict):
    width_mm: float
    height_mm: float
    center_mm: AssemblyAddComponentResultPlacementRequestedCenter
    bounds_mm: List[float]
    profile_segment_count: Literal[4]
    construction_segment_count: Literal[2]
    max_abs_z_mm: float


class SketchFixCenterResultCenterBefore(TypedDict):
    method: Literal['sketch-local-center-relations']
    attached_to_both_diagonals: Literal[True]
    fixed: bool
    native_point_id: List[int]
    native_diagonal_ids: List[List[int]]
    identity_scope: Literal['exact-sketch-and-entity-kind-snapshot']
    geometry: SketchFixCenterResultCenterBeforeGeometry


class SketchFixCenterResultGeometryVerification(TypedDict):
    method: Literal['sketch-local-rectangle']
    passed: bool
    size_matched: bool
    center_preserved: bool
    expected_width_mm: float
    expected_height_mm: float
    expected_center_mm: AssemblyAddComponentResultPlacementRequestedCenter
    actual: SketchFixCenterResultCenterBeforeGeometry
    absolute_tolerance_mm: float


class _SketchFixCenterResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.fix-center']


class SketchFixCenterResult(_SketchFixCenterResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    created: bool
    center_before: SketchFixCenterResultCenterBefore
    center_in_edit: SketchFixCenterResultCenterBefore
    center: SketchFixCenterResultCenterBefore
    constraint_status_before: Literal[2, 3]
    constraint_status: Literal[2, 3]
    editing: bool
    modification_may_have_happened: Literal[True]
    geometry_verification: SketchFixCenterResultGeometryVerification


class SketchDimensionDiameterParameters(TypedDict):
    sketch_id: str
    diameter_mm: float


class SketchDimensionDiameterResultDimension(TypedDict, total=False):
    dimension_id: str
    sketch_id: str
    kind: Literal['diameter']
    unit: Literal['millimeter']
    value: Union[float, None]
    driven_state: int
    read_only: bool
    configuration: str
    native_name: str


class _SketchDimensionDiameterResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.dimension-diameter']


class SketchDimensionDiameterResult(_SketchDimensionDiameterResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    diameter_mm: float
    dimension: SketchDimensionDiameterResultDimension
    native_status: int
    geometry_verification: SketchCircleResultGeometryVerification
    constraint_status: int
    editing: bool


class SketchDimensionCirclePositionParameters(TypedDict):
    sketch_id: str
    diameter_id: str


class SketchDimensionCirclePositionResultDimensionsDiameter(TypedDict):
    kind: Literal['diameter']
    value: float
    unit: Literal['millimeter']
    native_name: str
    read_only: bool
    driven_state: Literal[2]
    configuration: str


class SketchDimensionCirclePositionResultDimensionsCenterX(TypedDict):
    kind: Literal['center_x']
    value: float
    unit: Literal['millimeter']
    native_name: str
    read_only: bool
    driven_state: Literal[2]
    configuration: str


class SketchDimensionCirclePositionResultDimensionsCenterY(TypedDict):
    kind: Literal['center_y']
    value: float
    unit: Literal['millimeter']
    native_name: str
    read_only: bool
    driven_state: Literal[2]
    configuration: str


class SketchDimensionCirclePositionResultDimensions(TypedDict):
    diameter: SketchDimensionCirclePositionResultDimensionsDiameter
    center_x: SketchDimensionCirclePositionResultDimensionsCenterX
    center_y: SketchDimensionCirclePositionResultDimensionsCenterY


class SketchDimensionCirclePositionResultGeometryMm(TypedDict):
    diameter: float
    center_x: float
    center_y: float


class SketchDimensionCirclePositionResultCreated(TypedDict, total=False):
    center_x: SketchDimensionCirclePositionResultDimensionsCenterX
    center_y: SketchDimensionCirclePositionResultDimensionsCenterY


class SketchDimensionCirclePositionResultCleanupErrorsItem(TypedDict):
    stage: str
    message: str


class _SketchDimensionCirclePositionResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.dimension-circle-position']


class SketchDimensionCirclePositionResult(_SketchDimensionCirclePositionResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    dimensions: SketchDimensionCirclePositionResultDimensions
    geometry_mm: SketchDimensionCirclePositionResultGeometryMm
    configuration: str
    update_stamp: int
    metrics: FeatureSetRevolveAngleResultBeforeMetrics
    before_mm: SketchDimensionCirclePositionResultGeometryMm
    modification_may_have_happened: Literal[True]
    created: SketchDimensionCirclePositionResultCreated
    cleanup_errors: List[SketchDimensionCirclePositionResultCleanupErrorsItem]


class DimensionSetCirclePositionParameters(TypedDict):
    sketch_id: str
    axis: Literal['x', 'y']
    value_mm: float


class _DimensionSetCirclePositionResultRequired(TypedDict):
    ok: bool
    action: Literal['dimension.set-circle-position']


class DimensionSetCirclePositionResult(_DimensionSetCirclePositionResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    dimensions: SketchDimensionCirclePositionResultDimensions
    geometry_mm: SketchDimensionCirclePositionResultGeometryMm
    configuration: str
    update_stamp: int
    metrics: FeatureSetRevolveAngleResultBeforeMetrics
    before_mm: SketchDimensionCirclePositionResultGeometryMm
    modification_may_have_happened: Literal[True]
    axis: Literal['x', 'y']
    value_mm: float
    native_status: Union[int, bool, None]
    rebuilt: bool
    needs_rebuild: int
    diagnostics: DocumentCreateResultDiagnostics


class DimensionDiscoverCirclePositionParameters(TypedDict):
    sketch_id: str


class _DimensionDiscoverCirclePositionResultRequired(TypedDict):
    ok: bool
    action: Literal['dimension.discover-circle-position']


class DimensionDiscoverCirclePositionResult(_DimensionDiscoverCirclePositionResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    dimensions: SketchDimensionCirclePositionResultDimensions
    geometry_mm: SketchDimensionCirclePositionResultGeometryMm
    configuration: str
    update_stamp: int
    metrics: FeatureSetRevolveAngleResultBeforeMetrics


class SketchDimensionRectangleParameters(TypedDict):
    sketch_id: str
    width_mm: float
    height_mm: float


class SketchDimensionRectangleResultDimensionsWidth(TypedDict, total=False):
    dimension_id: str
    sketch_id: str
    kind: Literal['width']
    unit: Literal['millimeter']
    value: Union[float, None]
    driven_state: int
    read_only: bool
    configuration: str
    native_name: str


class SketchDimensionRectangleResultDimensionsHeight(TypedDict, total=False):
    dimension_id: str
    sketch_id: str
    kind: Literal['height']
    unit: Literal['millimeter']
    value: Union[float, None]
    driven_state: int
    read_only: bool
    configuration: str
    native_name: str


class SketchDimensionRectangleResultDimensions(TypedDict, total=False):
    width: SketchDimensionRectangleResultDimensionsWidth
    height: SketchDimensionRectangleResultDimensionsHeight


class SketchDimensionRectangleResultNativeStatus(TypedDict, total=False):
    width: int
    height: int


class SketchDimensionRectangleResultGeometryBefore(TypedDict):
    width_mm: float
    height_mm: float
    center_mm: AssemblyAddComponentResultPlacementRequestedCenter
    bounds_mm: List[float]
    profile_segment_count: Literal[4]
    construction_segment_count: int
    max_abs_z_mm: float


class SketchDimensionRectangleResultStepsWidth(TypedDict):
    method: Literal['sketch-local-rectangle']
    passed: bool
    size_matched: bool
    center_preserved: bool
    expected_width_mm: float
    expected_height_mm: float
    expected_center_mm: AssemblyAddComponentResultPlacementRequestedCenter
    actual: SketchDimensionRectangleResultGeometryBefore
    absolute_tolerance_mm: float


class SketchDimensionRectangleResultSteps(TypedDict, total=False):
    width: SketchDimensionRectangleResultStepsWidth
    height: SketchDimensionRectangleResultStepsWidth


class _SketchDimensionRectangleResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.dimension-rectangle']


class SketchDimensionRectangleResult(_SketchDimensionRectangleResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    dimensions: SketchDimensionRectangleResultDimensions
    native_status: SketchDimensionRectangleResultNativeStatus
    geometry_before: SketchDimensionRectangleResultGeometryBefore
    steps: SketchDimensionRectangleResultSteps
    geometry_verification: SketchDimensionRectangleResultStepsWidth
    constraint_status: int
    editing: bool
    modification_may_have_happened: Literal[True]


class DimensionDiscoverDiameterParameters(TypedDict):
    sketch_id: str


class DimensionDiscoverDiameterResultEquationControl(TypedDict):
    controlled: bool
    equation_indices: List[int]


class DimensionDiscoverDiameterResultObservationBefore(TypedDict):
    update_stamp: int
    configuration: str
    editing: bool


class DimensionDiscoverDiameterResultObservation(TypedDict, total=False):
    before: DimensionDiscoverDiameterResultObservationBefore
    after: DimensionDiscoverDiameterResultObservationBefore
    configuration_matched: bool
    unchanged: bool


class _DimensionDiscoverDiameterResultRequired(TypedDict):
    ok: bool
    action: Literal['dimension.discover-diameter']


class DimensionDiscoverDiameterResult(_DimensionDiscoverDiameterResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    dimension: SketchDimensionDiameterResultDimension
    geometry_verification: SketchCircleResultGeometryVerification
    constraint_status: int
    editing: bool
    equation_control: DimensionDiscoverDiameterResultEquationControl
    design_table_controlled: bool
    observation: DimensionDiscoverDiameterResultObservation


class _DimensionDiscoverRectangleParametersRequired(TypedDict):
    sketch_id: str


class DimensionDiscoverRectangleParameters(_DimensionDiscoverRectangleParametersRequired, total=False):
    width_only: bool
    target_width_mm: float
    target_height_mm: float


class DimensionDiscoverRectangleResultPreflight(TypedDict):
    target_width_mm: float
    target_height_mm: float
    solver_verified: Literal[False]


class DimensionDiscoverRectangleResultInspectionsWidthDimension(TypedDict, total=False):
    kind: Literal['width']
    unit: Literal['millimeter']
    value: Union[float, None]
    driven_state: int
    read_only: bool
    configuration: str
    native_name: str


class DimensionDiscoverRectangleResultInspectionsWidthGeometryVerification(TypedDict):
    method: Literal['sketch-local-rectangle']
    passed: bool
    dimension_kind: Literal['width', 'height']
    expected_value_mm: float
    actual_width_mm: float
    actual_height_mm: float
    actual_center_mm: AssemblyAddComponentResultPlacementRequestedCenter
    bounds_mm: List[float]
    profile_segment_count: Literal[4]
    construction_segment_count: int
    max_abs_z_mm: float
    absolute_tolerance_mm: float


class _DimensionDiscoverRectangleResultInspectionsWidthRequired(TypedDict):
    ok: bool
    action: Literal['dimension.inspect']


class DimensionDiscoverRectangleResultInspectionsWidth(_DimensionDiscoverRectangleResultInspectionsWidthRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    dimension: DimensionDiscoverRectangleResultInspectionsWidthDimension
    geometry_verification: DimensionDiscoverRectangleResultInspectionsWidthGeometryVerification
    constraint_status: int
    editing: bool
    equation_control: DimensionDiscoverDiameterResultEquationControl
    design_table_controlled: bool
    modification_may_have_happened: Literal[True]
    observation: DimensionDiscoverDiameterResultObservation


class DimensionDiscoverRectangleResultInspectionsHeightDimension(TypedDict, total=False):
    kind: Literal['height']
    unit: Literal['millimeter']
    value: Union[float, None]
    driven_state: int
    read_only: bool
    configuration: str
    native_name: str


class _DimensionDiscoverRectangleResultInspectionsHeightRequired(TypedDict):
    ok: bool
    action: Literal['dimension.inspect']


class DimensionDiscoverRectangleResultInspectionsHeight(_DimensionDiscoverRectangleResultInspectionsHeightRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    dimension: DimensionDiscoverRectangleResultInspectionsHeightDimension
    geometry_verification: DimensionDiscoverRectangleResultInspectionsWidthGeometryVerification
    constraint_status: int
    editing: bool
    equation_control: DimensionDiscoverDiameterResultEquationControl
    design_table_controlled: bool
    modification_may_have_happened: Literal[True]
    observation: DimensionDiscoverDiameterResultObservation


class DimensionDiscoverRectangleResultInspections(TypedDict, total=False):
    width: DimensionDiscoverRectangleResultInspectionsWidth
    height: DimensionDiscoverRectangleResultInspectionsHeight


class _DimensionDiscoverRectangleResultRequired(TypedDict):
    ok: bool
    action: Literal['dimension.discover-rectangle']


class DimensionDiscoverRectangleResult(_DimensionDiscoverRectangleResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    preflight: DimensionDiscoverRectangleResultPreflight
    width_only: Literal[True]
    sketch_id: str
    dimensions: SketchDimensionRectangleResultDimensions
    geometry_verification: SketchDimensionRectangleResultStepsWidth
    constraint_status: int
    editing: bool
    observation: DimensionDiscoverDiameterResultObservation
    inspections: DimensionDiscoverRectangleResultInspections


class DimensionInspectParameters(TypedDict):
    dimension_id: str


class DimensionInspectResultDimension(TypedDict, total=False):
    dimension_id: str
    sketch_id: str
    kind: Literal['diameter', 'width', 'height']
    unit: Literal['millimeter']
    value: Union[float, None]
    driven_state: int
    read_only: bool
    configuration: str
    native_name: str


class _DimensionInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['dimension.inspect']


class DimensionInspectResult(_DimensionInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    dimension: DimensionInspectResultDimension
    geometry_verification: Union[SketchCircleResultGeometryVerification, DimensionDiscoverRectangleResultInspectionsWidthGeometryVerification]
    constraint_status: int
    editing: bool
    equation_control: DimensionDiscoverDiameterResultEquationControl
    design_table_controlled: bool
    modification_may_have_happened: Literal[True]
    observation: DimensionDiscoverDiameterResultObservation


class _DimensionSetParametersRequired(TypedDict):
    dimension_id: str
    value_mm: float


class DimensionSetParameters(_DimensionSetParametersRequired, total=False):
    from_distance_mm: float
    height_anchor: Literal['bottom', 'top', 'center']
    width_anchor: Literal['left', 'right', 'center']


class DimensionSetResultDownstream(TypedDict):
    applicable: bool
    measurement_before: Union[DocumentMeasureResultMetrics, None]
    measurement_after: Union[DocumentMeasureResultMetrics, None]


class DimensionSetResultBeforeDimension(TypedDict, total=False):
    dimension_id: str
    sketch_id: str
    kind: Literal['width', 'height']
    unit: Literal['millimeter']
    value: Union[float, None]
    driven_state: int
    read_only: bool
    configuration: str
    native_name: str


class _DimensionSetResultBeforeRequired(TypedDict):
    ok: bool
    action: Literal['dimension.inspect']


class DimensionSetResultBefore(_DimensionSetResultBeforeRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    dimension: DimensionSetResultBeforeDimension
    geometry_verification: DimensionDiscoverRectangleResultInspectionsWidthGeometryVerification
    constraint_status: int
    editing: bool
    equation_control: DimensionDiscoverDiameterResultEquationControl
    design_table_controlled: bool
    modification_may_have_happened: Literal[True]
    observation: DimensionDiscoverDiameterResultObservation


class _DimensionSetResultPointDistanceRequired(TypedDict):
    dimension_id: str
    from_distance_mm: float
    before_update_stamp: int
    attempted: bool
    may_have_changed: bool


class DimensionSetResultPointDistance(_DimensionSetResultPointDistanceRequired, total=False):
    axis: Literal['x', 'y']
    driver_name: str
    before_mm: List[List[float]]
    after_mm: List[List[float]]
    actual_mm: float
    verified_others: int
    radii_mm: List[float]
    after_radii_mm: List[float]
    force_rebuild_attempted: Literal[True]
    force_rebuilt: bool
    ordinary_update_stamp: int


class _DimensionSetResultRequired(TypedDict):
    ok: bool
    action: Literal['dimension.set']


class DimensionSetResult(_DimensionSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    dimension: DimensionInspectResultDimension
    value_mm: float
    before_value_mm: Union[float, None]
    native_status: int
    geometry_verification: Union[SketchCircleResultGeometryVerification, SketchDimensionRectangleResultStepsWidth]
    constraint_status: int
    editing: bool
    rebuilt: bool
    needs_rebuild: int
    diagnostics: DocumentCreateResultDiagnostics
    downstream: DimensionSetResultDownstream
    equation_control: DimensionDiscoverDiameterResultEquationControl
    design_table_controlled: bool
    modification_may_have_happened: Literal[True]
    height_anchor: Literal['center', 'bottom', 'top']
    width_anchor: Literal['center', 'left', 'right']
    before: DimensionSetResultBefore
    after: DimensionSetResultBefore
    final_state: DimensionDiscoverDiameterResultObservationBefore
    point_distance: DimensionSetResultPointDistance


class FeatureSweepParameters(TypedDict):
    sketch_id: str
    path_sketch_id: str


class FeatureSweepResultMutation(TypedDict):
    attempted: bool
    creation_returned: bool
    may_have_changed: bool


class FeatureSweepResultFeature(TypedDict, total=False):
    name: str
    type: str
    feature_id: str


class FeatureSweepResultDefinition(TypedDict, total=False):
    profile_matches: bool
    path_matches: bool
    CircularProfile: Literal[False]
    ThinFeature: Literal[False]
    Direction: Literal[-1, 0]
    guide_count: Literal[0]


class _FeatureSweepResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.sweep']
    sketch_id: str
    path_sketch_id: str
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureSweepResult(_FeatureSweepResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature: FeatureSweepResultFeature
    definition: FeatureSweepResultDefinition
    metrics: FeatureSetRevolveAngleResultBeforeMetrics
    diagnostics: DocumentCreateResultDiagnostics


class FeatureSweepCutParameters(TypedDict):
    sketch_id: str
    path_sketch_id: str


class FeatureSweepCutResultEngineering(TypedDict):
    volume_mm3: float
    volume_delta_mm3: float
    design_peak_mm: float
    residual_peak_mm: float
    fitted_radius_mm: float


class FeatureSweepCutResultFeature(TypedDict, total=False):
    name: str
    type: str
    feature_id: str


class FeatureSweepCutResultDefinition(TypedDict):
    profile_matches: Literal[True]
    path_matches: Literal[True]
    IsBossFeature: Literal[False]
    CircularProfile: Literal[False]
    ThinFeature: Literal[False]
    GetCutSweepOption: Literal[1]
    guide_count: Literal[0]
    Direction: Literal[-1]
    TwistControlType: Literal[0]
    PathAlignmentType: Literal[0]
    FeatureScope: Literal[True]
    AutoSelect: Literal[False]
    AdvancedSmoothing: Literal[True]
    MaintainTangency: Literal[False]


class _FeatureSweepCutResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.sweep-cut']
    sketch_id: str
    path_sketch_id: str
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureSweepCutResult(_FeatureSweepCutResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    engineering: FeatureSweepCutResultEngineering
    fixture: Literal['circle-r3-line20-tangent-arc-r30-q90-box40x60x20']
    feature: FeatureSweepCutResultFeature
    definition: FeatureSweepCutResultDefinition
    before_volume_mm3: float
    after_volume_mm3: float
    removed_volume_mm3: float
    path_length_mm: float
    solid_body_count: Literal[1]
    rebuilt: Literal[True]


class FeatureWeldmentParameters(TypedDict):
    configuration: Literal['Al CHANNEL C10x10.4']
    length_mm: int


class FeatureWeldmentResultProfile(TypedDict):
    file: Literal['al cs.sldlfp']
    configuration: Literal['Al CHANNEL C10x10.4']
    sha256: Literal['501b6ff01661d3dceeda3607b5c5ff2983f082349926711399c9a15b188bdde0']


class FeatureWeldmentResultConfigurations(TypedDict):
    original: str
    as_machined: str
    as_welded: str


class FeatureWeldmentResultCutList(TypedDict):
    populated_folders: Literal[1]
    body_count: Literal[1]
    update_returned: bool


class _FeatureWeldmentResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.weldment']
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureWeldmentResult(_FeatureWeldmentResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature: FeatureSweepResultFeature
    profile: FeatureWeldmentResultProfile
    path_length_mm: Literal[200]
    solid_bodies: Literal[1]
    configurations: FeatureWeldmentResultConfigurations
    cut_list: FeatureWeldmentResultCutList


class FeatureLoftParameters(TypedDict):
    sketch_id: str
    end_sketch_id: str


class FeatureLoftResultDefinition(TypedDict):
    ordered_profiles_match: Literal[True]
    profile_count: Literal[2]
    thin: Literal[False]
    guide_count: Literal[0]


class FeatureLoftResultBoundingBox(TypedDict):
    method: Literal['IBody2.GetBodyBox']
    accuracy: Literal['approximate']
    coordinate_system: Literal['model']
    maximum_component_error_mm: float
    minimum_mm: List[float]
    maximum_mm: List[float]


class _FeatureLoftResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.loft']
    sketch_id: str
    end_sketch_id: str
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureLoftResult(_FeatureLoftResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature: FeatureSweepResultFeature
    definition: FeatureLoftResultDefinition
    metrics: FeatureSetRevolveAngleResultBeforeMetrics
    bounding_box: FeatureLoftResultBoundingBox
    diagnostics: DocumentCreateResultDiagnostics


FeatureSheetMetalBaseFlangeParameters = SketchLineLengthParameters


class FeatureSheetMetalBaseFlangeResultDefinition(TypedDict):
    thickness_mm: float
    bend_radius_mm: float
    k_factor: float
    sheet_metal: Literal[True]
    flat_pattern_suppressed: Literal[True]


class _FeatureSheetMetalBaseFlangeResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.sheet-metal-base-flange']
    sketch_id: str
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureSheetMetalBaseFlangeResult(_FeatureSheetMetalBaseFlangeResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature: FeatureSweepResultFeature
    definition: FeatureSheetMetalBaseFlangeResultDefinition
    metrics: FeatureSetRevolveAngleResultBeforeMetrics
    diagnostics: DocumentCreateResultDiagnostics


class FeatureRevolveParameters(TypedDict):
    sketch_id: str
    expected_profile_mm: List[float]
    axis_mm: List[float]
    angle_deg: float


class FeatureRevolveResultDefinition(TypedDict, total=False):
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    axis_points_mm: List[List[float]]
    angle_rad: Union[float, None]
    reverse: Union[bool, None]
    kind: Union[int, None]
    boss: Union[bool, None]
    thin: Union[bool, None]
    merge: Union[bool, None]
    axis_type: Union[int, None]
    contour_count: Union[int, None]
    axis_matches: Union[bool, None]


class _FeatureRevolveResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.revolve']
    sketch_id: str
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureRevolveResult(_FeatureRevolveResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    expected_profile_mm: List[float]
    axis_mm: List[float]
    angle_deg: float
    feature: FeatureSweepResultFeature
    standard_front_plane_verified: bool
    construction_axis_verified: bool
    standard_origin_plane: Literal['top', 'right']
    definition: FeatureRevolveResultDefinition
    model_to_sketch_transform: List[float]
    expected_metrics: FeatureSetRevolveAngleResultBeforeMetrics
    metrics: FeatureSetRevolveAngleResultBeforeMetrics
    diagnostics: DocumentCreateResultDiagnostics
    verified: bool


class _FeatureFilletParametersRequired(TypedDict):
    entity_id: str
    radius_mm: float


class FeatureFilletParameters(_FeatureFilletParametersRequired, total=False):
    include_references: bool
    second_entity_id: str


class FeatureFilletResultVerification(TypedDict, total=False):
    passed: bool
    radius_mm: float
    edge_count: int
    profile: Literal['circular']
    tangent_propagation: bool


class _FeatureFilletResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.fillet']
    entity_id: str


class FeatureFilletResult(_FeatureFilletResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    radius_mm: float
    mutation: FeatureSweepResultMutation
    feature: FeatureSweepResultFeature
    verification: FeatureFilletResultVerification
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    bodies: int
    before_volume_mm3: float
    after_volume_mm3: float
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    references: FeatureSetFilletRadiusParametersReferences
    second_entity_id: str


class _FeatureLinearPatternSetPitchParametersRequired(TypedDict):
    feature_id: str
    pitch_mm: Literal[6, 10, 12]


class FeatureLinearPatternSetPitchParameters(_FeatureLinearPatternSetPitchParametersRequired, total=False):
    expected_pitch_mm: Literal[8, 6, 10, 12]


class FeatureLinearPatternSetPitchResultCleanupErrorsItem(TypedDict):
    stage: str
    error: str


class FeatureLinearPatternSetPitchResultBeforeDefinition(TypedDict):
    D1Spacing: float
    D1EndCondition: Literal[0]
    D1TotalInstances: Literal[3]
    D1ReverseDirection: bool
    BodyPattern: Literal[False]
    GeometryPattern: Literal[False]
    VarySketch: Literal[False]
    InstancesToVary: Literal[False]
    IsDirection2Specified: Literal[False]
    GetSkippedItemCount: Literal[0]
    GetPatternFeatureCount: Literal[1]


class FeatureLinearPatternSetPitchResultBeforeReferences(TypedDict):
    pattern: str
    seed: str
    direction: str


class FeatureLinearPatternSetPitchResultBeforeIdentity(TypedDict):
    pattern: List[Literal[1]]
    seed: List[Literal[1]]
    direction: List[Literal[1]]


class FeatureLinearPatternSetPitchResultBeforeGeometry(TypedDict):
    hole_centers_x_mm: List[float]
    floor_centers_mm: List[List[float]]
    volume_mm3: float
    surface_area_mm2: float
    centroid_mm: List[float]
    body_count: Literal[1]
    face_count: Literal[12]


class FeatureLinearPatternSetPitchResultBeforeTreeItem(TypedDict):
    name: str
    native_type: str


class FeatureLinearPatternSetPitchResultBefore(TypedDict):
    configuration: str
    update_stamp: int
    modified: bool
    pitch_mm: float
    definition: FeatureLinearPatternSetPitchResultBeforeDefinition
    references: FeatureLinearPatternSetPitchResultBeforeReferences
    identity: FeatureLinearPatternSetPitchResultBeforeIdentity
    geometry: FeatureLinearPatternSetPitchResultBeforeGeometry
    tree: List[FeatureLinearPatternSetPitchResultBeforeTreeItem]


class FeatureLinearPatternSetPitchResultMutation(TypedDict):
    setter_attempted: bool
    commit_attempted: bool
    committed: bool
    may_have_changed: bool
    setter_calls: int
    modify_calls: int


class _FeatureLinearPatternSetPitchResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.linear-pattern-set-pitch']
    feature_id: str
    cleanup_errors: List[FeatureLinearPatternSetPitchResultCleanupErrorsItem]
    pitch_mm: Literal[6, 10, 12]
    mutation: FeatureLinearPatternSetPitchResultMutation


class FeatureLinearPatternSetPitchResult(_FeatureLinearPatternSetPitchResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    before: FeatureLinearPatternSetPitchResultBefore
    after: FeatureLinearPatternSetPitchResultBefore
    rebuilt: bool
    identity_preserved: bool
    expected_pitch_mm: Literal[8, 6, 10, 12]


class _FeatureLinearPatternVerifyAxisParametersRequired(TypedDict):
    references: FeatureLinearPatternSetPitchResultBeforeReferences


class FeatureLinearPatternVerifyAxisParameters(_FeatureLinearPatternVerifyAxisParametersRequired, total=False):
    prepare_edit_sha256: str


class FeatureLinearPatternVerifyAxisResultAxisAccess(TypedDict):
    stamp_before: int
    stamp_during: int
    stamp_after: int
    released: Literal[True]


class _FeatureLinearPatternVerifyAxisResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.linear-pattern-verify-axis']
    cleanup_errors: List[FeatureLinearPatternSetPitchResultCleanupErrorsItem]
    modification_may_have_happened: bool


class FeatureLinearPatternVerifyAxisResult(_FeatureLinearPatternVerifyAxisResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature_id: str
    snapshot: FeatureLinearPatternSetPitchResultBefore
    axis_access: FeatureLinearPatternVerifyAxisResultAxisAccess
    prepared_edit_sha256: str


class FeatureLinearPatternInspectParameters(TypedDict, total=False):
    feature_id: str
    references: FeatureLinearPatternSetPitchResultBeforeReferences


class _FeatureLinearPatternInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.linear-pattern-inspect']
    cleanup_errors: List[FeatureLinearPatternSetPitchResultCleanupErrorsItem]
    modification_may_have_happened: bool


class FeatureLinearPatternInspectResult(_FeatureLinearPatternInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature_id: str
    snapshot: FeatureLinearPatternSetPitchResultBefore


class _FeatureLinearPatternParametersRequired(TypedDict):
    feature_id: str
    entity_id: str
    pitch_mm: float
    total_instances: int


class FeatureLinearPatternParameters(_FeatureLinearPatternParametersRequired, total=False):
    include_references: bool


class FeatureLinearPatternResultVerification(TypedDict):
    passed: Literal[True]
    seed_matches: Literal[True]
    direction_matches: Literal[True]
    pitch_mm: Literal[6, 8, 10, 12]
    total_instances: Literal[3]
    hole_centers_x_mm: List[float]


class _FeatureLinearPatternResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.linear-pattern']


class FeatureLinearPatternResult(_FeatureLinearPatternResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    entity_id: str
    feature_id: str
    pitch_mm: Literal[6, 8, 10, 12]
    total_instances: Literal[3]
    mutation: FeatureSweepResultMutation
    feature: FeatureSweepResultFeature
    verification: FeatureLinearPatternResultVerification
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    before_volume_mm3: float
    after_volume_mm3: float
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    references: FeatureLinearPatternSetPitchResultBeforeReferences


class FeatureRadialPatternParametersCombo(TypedDict):
    axis_origin_mm: List[float]
    axis_direction: List[float]
    axis_radius_mm: float
    seed_wall_points_mm: List[List[List[List[float]]]]
    opening_points_mm: List[List[float]]
    wall_tolerance_mm: float
    expected_after_volume_mm3: float


class _FeatureRadialPatternParametersRequired(TypedDict):
    axis_id: str
    seed_ids: List[str]
    geometry_pattern: bool
    total_instances: int


class FeatureRadialPatternParameters(_FeatureRadialPatternParametersRequired, total=False):
    combo: FeatureRadialPatternParametersCombo
    stationary_ids: List[str]
    chamfer_id: str
    chamfer_cut_id: str
    fillet_id: str
    fillet_cut_id: str
    simple_hole_id: str


class FeatureRadialPatternResultMutation(TypedDict):
    attempted: bool
    creation_returned: bool
    selection_access_attempted: bool
    may_have_changed: bool


class FeatureRadialPatternResultVerificationSeedsItem(TypedDict):
    center_mm: List[float]
    radius_mm: float


class FeatureRadialPatternResultVerificationSimpleHole(TypedDict):
    feature_id: str
    diameter_mm: float
    scope_body_count: Literal[1]
    released: Literal[True]


class FeatureRadialPatternResultVerificationChamferConesItem(TypedDict):
    center_mm: List[float]
    area_mm2: float


class FeatureRadialPatternResultVerificationChamfer(TypedDict):
    feature_id: str
    cut_id: str
    distance_mm: float
    released: Literal[True]
    cones: List[FeatureRadialPatternResultVerificationChamferConesItem]


class FeatureRadialPatternResultVerificationFillet(TypedDict):
    feature_id: str
    cut_id: str
    radius_mm: float
    released: Literal[True]
    rounds: List[FeatureRadialPatternResultVerificationChamferConesItem]


class _FeatureRadialPatternResultVerificationRequired(TypedDict):
    axis_mm: List[float]
    normal: List[float]
    disk_mm: List[float]
    depth_mm: float
    radius_mm: float
    seeds: List[FeatureRadialPatternResultVerificationSeedsItem]
    holes: List[FeatureRadialPatternResultVerificationSeedsItem]
    geometry_pattern: bool
    total_instances: int
    seed_ids: List[str]
    axis_id: str
    released: Literal[True]
    equal_spacing: Literal[True]


class FeatureRadialPatternResultVerification(_FeatureRadialPatternResultVerificationRequired, total=False):
    stationary_ids: List[str]
    stationary_holes: List[FeatureRadialPatternResultVerificationSeedsItem]
    simple_hole: FeatureRadialPatternResultVerificationSimpleHole
    chamfer: FeatureRadialPatternResultVerificationChamfer
    fillet: FeatureRadialPatternResultVerificationFillet


class FeatureRadialPatternResultVerificationComboInstancesItemWallsItemSamplesItem(TypedDict):
    input_mm: List[float]
    point_mm: List[float]
    uv_native: List[float]
    distance_mm: float
    face_index: int
    body_index: Literal[0]
    tied_faces: Literal[1]
    outward_normal: List[float]
    normal_projection_mm: float


class FeatureRadialPatternResultVerificationComboInstancesItemWallsItem(TypedDict):
    face_index: int
    area_mm2: float
    samples: List[FeatureRadialPatternResultVerificationComboInstancesItemWallsItemSamplesItem]


class FeatureRadialPatternResultVerificationComboInstancesItemOpeningsItem(TypedDict):
    input_mm: List[float]
    distance_mm: float


class FeatureRadialPatternResultVerificationComboInstancesItem(TypedDict):
    instance: int
    walls: List[FeatureRadialPatternResultVerificationComboInstancesItemWallsItem]
    openings: List[FeatureRadialPatternResultVerificationComboInstancesItemOpeningsItem]


class FeatureRadialPatternResultVerificationComboControlBodiesItem(TypedDict):
    volume_mm3: float
    area_mm2: float
    centroid_mm: List[float]
    face_count: int


class FeatureRadialPatternResultVerificationComboScope(TypedDict):
    loft_explicit: Literal[True]
    loft_released: Literal[True]
    cut_through_all: Literal[True]


class FeatureRadialPatternResultVerificationComboClearance(TypedDict):
    method: Literal['native-trimmed-face-extrema']
    checked_pairs: int
    minimum_gap_mm: float


class FeatureRadialPatternResultVerificationCombo(TypedDict):
    axis_origin_mm: List[float]
    axis_direction: List[float]
    axis_radius_mm: float
    seed_kinds: List[Literal['BlendCut', 'Cut']]
    unwitnessed_pattern_face_indices: List[int]
    target_face_count: int
    seed_face_indices: List[List[int]]
    pattern_face_indices: List[int]
    copied_face_indices: List[int]
    update_stamp: int
    instances: List[FeatureRadialPatternResultVerificationComboInstancesItem]
    control_bodies: List[FeatureRadialPatternResultVerificationComboControlBodiesItem]
    scope: FeatureRadialPatternResultVerificationComboScope
    clearance: FeatureRadialPatternResultVerificationComboClearance


class _FeatureRadialPatternResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.radial-pattern']
    session_id: str
    axis_id: str
    seed_ids: List[str]
    geometry_pattern: bool
    total_instances: int
    mutation: FeatureRadialPatternResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureRadialPatternResult(_FeatureRadialPatternResultRequired, total=False):
    document: DocumentState
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature_id: str
    verification: Union[FeatureRadialPatternResultVerification, FeatureRadialPatternResultVerificationCombo]
    before_volume_mm3: float
    after_volume_mm3: float
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    combo: FeatureRadialPatternParametersCombo
    stationary_ids: List[str]
    chamfer_id: str
    chamfer_cut_id: str
    fillet_id: str
    fillet_cut_id: str
    simple_hole_id: str


class _FeatureVerifyRadialPatternParametersRequired(TypedDict):
    axis_id: str
    seed_ids: List[str]
    geometry_pattern: bool
    total_instances: int
    feature_id: str


class FeatureVerifyRadialPatternParameters(_FeatureVerifyRadialPatternParametersRequired, total=False):
    combo: FeatureRadialPatternParametersCombo
    stationary_ids: List[str]
    chamfer_id: str
    chamfer_cut_id: str
    fillet_id: str
    fillet_cut_id: str


class _FeatureVerifyRadialPatternResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.verify-radial-pattern']
    session_id: str
    axis_id: str
    seed_ids: List[str]
    geometry_pattern: bool
    total_instances: int
    feature_id: str
    mutation: FeatureRadialPatternResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureVerifyRadialPatternResult(_FeatureVerifyRadialPatternResultRequired, total=False):
    document: DocumentState
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    verification: Union[FeatureRadialPatternResultVerification, FeatureRadialPatternResultVerificationCombo]
    before_volume_mm3: float
    after_volume_mm3: float
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    combo: FeatureRadialPatternParametersCombo
    stationary_ids: List[str]
    chamfer_id: str
    chamfer_cut_id: str
    fillet_id: str
    fillet_cut_id: str


class _FeatureFullCirclePatternParametersRequired(TypedDict):
    feature_id: str
    entity_id: str
    total_instances: int


class FeatureFullCirclePatternParameters(_FeatureFullCirclePatternParametersRequired, total=False):
    principal_axis: Literal['x', 'y']


class FeatureFullCirclePatternResultVerification(TypedDict):
    passed: Literal[True]
    axis_matches: Literal[True]
    seed_matches: Literal[True]
    equal_spacing: Literal[True]
    total_instances: int
    outer_radius_mm: float
    hole_radius_mm: float
    depth_mm: float
    axis_xy_mm: List[float]
    seed_xy_mm: List[float]
    hole_centers_xy_mm: List[List[float]]


class FeatureFullCirclePatternResultVerificationUV(TypedDict):
    passed: Literal[True]
    axis_matches: Literal[True]
    seed_matches: Literal[True]
    equal_spacing: Literal[True]
    total_instances: int
    outer_radius_mm: float
    hole_radius_mm: float
    depth_mm: float
    principal_axis: Literal['x', 'y']
    axis_uv_mm: List[float]
    seed_uv_mm: List[float]
    hole_centers_uv_mm: List[List[float]]


class _FeatureFullCirclePatternResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.full-circle-pattern']
    entity_id: str
    feature_id: str
    total_instances: int
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureFullCirclePatternResult(_FeatureFullCirclePatternResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature: FeatureSweepResultFeature
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    before_volume_mm3: float
    after_volume_mm3: float
    verification: Union[FeatureFullCirclePatternResultVerification, FeatureFullCirclePatternResultVerificationUV]
    principal_axis: Literal['x', 'y']


class _FeatureLifecycleParametersRequired(TypedDict):
    feature_id: str
    change: Literal['suppress', 'unsuppress', 'delete']
    expected_name: str
    expected_type: Literal['Boss', 'Extrusion', 'BaseBody', 'Cut', 'Revolution', 'Chamfer', 'Fillet', 'CirPattern']


class FeatureLifecycleParameters(_FeatureLifecycleParametersRequired, total=False):
    confirm_delete: bool


class FeatureLifecycleResultMutation(TypedDict):
    attempted: bool
    native_succeeded: bool
    rebuilt: bool
    may_have_changed: bool
    ids_retired: bool


class _FeatureLifecycleResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.lifecycle']
    feature_id: str
    change: Literal['suppress', 'unsuppress', 'delete']
    expected_name: str
    expected_type: Literal['Boss', 'Extrusion', 'BaseBody', 'Cut', 'Revolution', 'Chamfer', 'Fillet', 'CirPattern']
    mutation: FeatureLifecycleResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureLifecycleResult(_FeatureLifecycleResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    before_state: Literal['active', 'suppressed']
    after_state: Literal['active', 'suppressed', 'deleted']
    dependent_names: List[str]
    parent_names: List[str]
    confirm_delete: bool


class _FeatureSetCircleCountParametersRequired(TypedDict):
    feature_id: str
    expected_instances: int
    total_instances: int


class FeatureSetCircleCountParameters(_FeatureSetCircleCountParametersRequired, total=False):
    reopen_sha256: str
    principal_axis: Literal['x', 'y']


class _FeatureSetCircleCountResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.set-circle-count']
    feature_id: str
    total_instances: int
    mutation: FeatureSetFilletRadiusResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    expected_instances: int


class FeatureSetCircleCountResult(_FeatureSetCircleCountResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    before_volume_mm3: float
    after_volume_mm3: float
    verification: Union[FeatureFullCirclePatternResultVerification, FeatureFullCirclePatternResultVerificationUV]
    reopen_sha256: str
    principal_axis: Literal['x', 'y']


class FeatureCircularPatternParameters(TypedDict):
    feature_id: str
    entity_id: str
    pitch_deg: float
    total_instances: int


class FeatureCircularPatternResultVerification(TypedDict):
    passed: Literal[True]
    seed_matches: Literal[True]
    axis_matches: Literal[True]
    pitch_deg: Literal[30, 45, 25]
    total_instances: Literal[2, 3]
    hole_centers_xy_mm: List[List[float]]


class _FeatureCircularPatternResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.circular-pattern']


class FeatureCircularPatternResult(_FeatureCircularPatternResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    entity_id: str
    feature_id: str
    total_instances: Literal[2, 3]
    mutation: FeatureSweepResultMutation
    feature: FeatureSweepResultFeature
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    before_volume_mm3: float
    after_volume_mm3: float
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    pitch_deg: Literal[30, 45, 25]
    verification: FeatureCircularPatternResultVerification


class FeatureSetMirrorSeedDepthParameters(TypedDict):
    feature_id: str
    mirror_id: str
    depth_mm: Literal[4, 6]


class FeatureSetMirrorSeedDepthResultMirrorChecksBeforeDefinition(TypedDict):
    plane_type: Literal[1]
    plane_matches: Literal[True]
    seed_matches: Literal[True]
    seed_count: Literal[1]
    face_count: Literal[0]
    geometry_pattern: Literal[False]


class _FeatureSetMirrorSeedDepthResultMirrorChecksBeforeRequired(TypedDict):
    ok: bool
    selection_access: FeatureSetDepthResultSelectionChecksPreflightSelectionAccess
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureSetMirrorSeedDepthResultMirrorChecksBefore(_FeatureSetMirrorSeedDepthResultMirrorChecksBeforeRequired, total=False):
    before: FeatureListResultObservationBefore
    after: FeatureListResultObservationBefore
    definition: FeatureSetMirrorSeedDepthResultMirrorChecksBeforeDefinition
    depth_mm: Literal[4, 6]
    metrics: FeatureSetRevolveAngleResultBeforeMetrics
    tree_preserved: Literal[True]
    error: DrawingViewInsertResultCleanupErrorsItem


class _FeatureSetMirrorSeedDepthResultMirrorChecksRequired(TypedDict):
    before: FeatureSetMirrorSeedDepthResultMirrorChecksBefore


class FeatureSetMirrorSeedDepthResultMirrorChecks(_FeatureSetMirrorSeedDepthResultMirrorChecksRequired, total=False):
    after: FeatureSetMirrorSeedDepthResultMirrorChecksBefore


class _FeatureSetMirrorSeedDepthResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.set-mirror-seed-depth']
    feature_id: str
    mutation: FeatureSetDepthResultMutation


class FeatureSetMirrorSeedDepthResult(_FeatureSetMirrorSeedDepthResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature: FeatureInspectResultFeature
    requested_depth_mm: float
    before_depth_mm: float
    depth_changed: Union[bool, None]
    modification_may_have_happened: bool
    definition_after: Union[FeatureInspectResultDefinitionVariant1, FeatureInspectResultDefinitionVariant2]
    measurement_before: FeatureSetRevolveAngleResultBeforeMetrics
    measurement_after: FeatureSetRevolveAngleResultBeforeMetrics
    final_state: FeatureListResultObservationBefore
    rebuilt: bool
    verification: FeatureSetDepthResultVerification
    selection_checks: FeatureSetDepthResultSelectionChecks
    mirror_id: str
    mirror_checks: FeatureSetMirrorSeedDepthResultMirrorChecks
    observation_may_have_changed: bool


class FeatureMirrorParameters(TypedDict):
    feature_id: str
    plane: Literal['right']


class FeatureMirrorResultDefinition(TypedDict, total=False):
    plane_type: int
    plane_matches: bool
    seed_count: int
    seed_matches: bool
    geometry_pattern: bool


class FeatureMirrorResultVerification(TypedDict):
    passed: Literal[True]
    seed_matches: Literal[True]
    plane_matches: Literal[True]
    neighbors_preserved: Literal[True]
    geometry_pattern: Literal[False]
    body_count: Literal[1]
    hole_centers_x_mm: List[float]


class _FeatureMirrorResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.mirror']
    feature_id: str
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    plane: Literal['right']


class FeatureMirrorResult(_FeatureMirrorResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature: FeatureSweepResultFeature
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    before_volume_mm3: float
    after_volume_mm3: float
    definition: FeatureMirrorResultDefinition
    verification: FeatureMirrorResultVerification


class FeatureSetShellThicknessParameters(TypedDict):
    feature_id: str
    thickness_mm: float


class FeatureSetShellThicknessResultMutation(TypedDict):
    scope_attempted: bool
    staging_attempted: bool
    commit_attempted: bool
    committed: bool
    may_have_changed: bool


class FeatureSetShellThicknessResultDefinition(TypedDict):
    thickness_mm: Literal[3]
    direction: Literal['inward']
    removed_faces: Literal[1]
    multiple_thickness_faces: Literal[0]
    opening_identity_verified: Literal[True]
    feature_identity_verified: Literal[True]


class FeatureSetShellThicknessResultGeometry(TypedDict):
    volume_mm3: float
    face_count: Literal[11]
    rim_loop_count: Literal[2]
    wall_distances_mm: List[float]
    body_check_faults: Literal[0]


class _FeatureSetShellThicknessResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.set-shell-thickness']
    mutation: FeatureSetShellThicknessResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    native_acceptance: Literal['pending']


class FeatureSetShellThicknessResult(_FeatureSetShellThicknessResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature_id: str
    thickness_mm: Literal[3]
    definition: FeatureSetShellThicknessResultDefinition
    geometry: FeatureSetShellThicknessResultGeometry
    readback_reference: str
    before_volume_mm3: float


class FeatureInspectShellParameters(TypedDict):
    readback_reference: str


class _FeatureInspectShellResultRequired(TypedDict):
    ok: Literal[False]
    action: Literal['feature.inspect-shell']
    mutation: FeatureSetShellThicknessResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    native_acceptance: Literal['pending']


class FeatureInspectShellResult(_FeatureInspectShellResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    definition: FeatureSetShellThicknessResultDefinition
    geometry: FeatureSetShellThicknessResultGeometry
    readback_reference: str


FeatureVerifyShellOpeningParameters = FeatureInspectShellParameters


class _FeatureVerifyShellOpeningResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.verify-shell-opening']
    mutation: FeatureSetShellThicknessResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    native_acceptance: Literal['pending']


class FeatureVerifyShellOpeningResult(_FeatureVerifyShellOpeningResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    definition: FeatureSetShellThicknessResultDefinition
    geometry: FeatureSetShellThicknessResultGeometry
    readback_reference: str
    initial_stamp: int
    access_stamp: int
    final_stamp: int
    release_completed: Literal[True]
    read_only: Literal[True]
    model_sha256: str


class FeatureShellParameters(TypedDict):
    entity_id: str
    thickness_mm: float


class FeatureShellResultMutation(TypedDict):
    attempted: bool
    may_have_changed: bool
    feature_identified: bool


class FeatureShellResultVerification(TypedDict):
    thickness_mm: float
    direction: Literal['inward']
    removed_faces: Literal[1]
    multiple_thickness_faces: Literal[0]
    opening_face_verified: Literal[True]
    rim_loop_count: Literal[2]
    solid_body_count: Literal[1]


class _FeatureShellResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.shell']


class FeatureShellResult(_FeatureShellResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    entity_id: str
    thickness_mm: float
    mutation: FeatureShellResultMutation
    feature: FeatureSweepResultFeature
    verification: FeatureShellResultVerification
    diagnostics: DocumentCreateResultDiagnostics
    before_volume_mm3: float
    after_volume_mm3: float
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureChamferParameters(TypedDict):
    entity_id: str
    distance_mm: Union[Literal[2], float]


class FeatureChamferResultVerification(TypedDict, total=False):
    passed: bool
    distance_mm: float
    edge_count: int
    target: Literal['cross-drilled-hub-outer-rim', 'flanged-hub-outer-rim', 'cylinder-outer-rim', 'cylinder-second-outer-rim']
    outer_radius_mm: float
    bore_radius_mm: float
    length_mm: float
    angle_deg: float
    second_distance_mm: float
    tangent_propagation: bool


class _FeatureChamferResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.chamfer']
    entity_id: str


class FeatureChamferResult(_FeatureChamferResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    distance_mm: float
    mutation: FeatureSweepResultMutation
    feature: FeatureSweepResultFeature
    verification: FeatureChamferResultVerification
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    bodies: int
    before_volume_mm3: float
    after_volume_mm3: float
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class FeatureThreeHolePlateParametersLowerLeftMm(TypedDict):
    x: Literal[-20]
    y: Literal[-15]


class FeatureThreeHolePlateParametersUpperRightMm(TypedDict):
    x: Literal[20]
    y: Literal[15]


class FeatureThreeHolePlateParametersHolesItem(TypedDict):
    center_mm: SketchContourParametersStartMm
    radius_mm: float


class FeatureThreeHolePlateParameters(TypedDict):
    plane: Literal['front']
    lower_left_mm: FeatureThreeHolePlateParametersLowerLeftMm
    upper_right_mm: FeatureThreeHolePlateParametersUpperRightMm
    holes: List[FeatureThreeHolePlateParametersHolesItem]
    depth_mm: Literal[10]


class FeatureThreeHolePlateResultDimensions(TypedDict):
    plane: Literal['front']
    lower_left_mm: FeatureThreeHolePlateParametersLowerLeftMm
    upper_right_mm: FeatureThreeHolePlateParametersUpperRightMm
    holes: List[FeatureThreeHolePlateParametersHolesItem]
    depth_mm: Literal[10]


class _FeatureThreeHolePlateResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.three-hole-plate']


class FeatureThreeHolePlateResult(_FeatureThreeHolePlateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    feature_id: str
    dimensions: FeatureThreeHolePlateResultDimensions
    metrics: FeatureSetRevolveAngleResultBeforeMetrics
    closed_contours: Literal[4]
    rebuilt: Literal[True]
    topology_verified: Literal[True]
    update_stamp: int
    modification_may_have_happened: bool
    qualification: Literal['candidate-unqualified']
    segment_count: Literal[7]
    material_region_count: Literal[1]
    observed_region_count: int
    face_count: Literal[9]
    through_hole_count: Literal[3]
    end_face_inner_loops: Literal[3]


class FeatureThreeHolePlateInspectParameters(TypedDict):
    feature_id: str


class _FeatureThreeHolePlateInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.three-hole-plate-inspect']


class FeatureThreeHolePlateInspectResult(_FeatureThreeHolePlateInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    feature_id: str
    dimensions: FeatureThreeHolePlateResultDimensions
    metrics: FeatureSetRevolveAngleResultBeforeMetrics
    closed_contours: Literal[4]
    topology_verified: Literal[True]
    update_stamp: int
    qualification: Literal['candidate-unqualified']
    segment_count: Literal[7]
    material_region_count: Literal[1]
    observed_region_count: int
    face_count: Literal[9]
    through_hole_count: Literal[3]
    end_face_inner_loops: Literal[3]
    observation: FeatureListResultObservation


class FeatureTwoHolePlateParametersLowerLeftMm(TypedDict):
    x: float
    y: float


class FeatureTwoHolePlateParametersUpperRightMm(TypedDict):
    x: float
    y: float


class FeatureTwoHolePlateParametersHolesItem(TypedDict):
    center_mm: SketchContourParametersStartMm
    radius_mm: float


class FeatureTwoHolePlateParameters(TypedDict):
    plane: Literal['front']
    lower_left_mm: FeatureTwoHolePlateParametersLowerLeftMm
    upper_right_mm: FeatureTwoHolePlateParametersUpperRightMm
    holes: List[FeatureTwoHolePlateParametersHolesItem]
    depth_mm: float


class FeatureTwoHolePlateResultDimensions(TypedDict):
    plane: Literal['front']
    lower_left_mm: FeatureTwoHolePlateParametersLowerLeftMm
    upper_right_mm: FeatureTwoHolePlateParametersUpperRightMm
    holes: List[FeatureTwoHolePlateParametersHolesItem]
    depth_mm: float


class _FeatureTwoHolePlateResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.two-hole-plate']


class FeatureTwoHolePlateResult(_FeatureTwoHolePlateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    feature_id: str
    dimensions: FeatureTwoHolePlateResultDimensions
    metrics: FeatureSetRevolveAngleResultBeforeMetrics
    closed_contours: Literal[3]
    rebuilt: Literal[True]
    topology_verified: Literal[True]
    update_stamp: int
    modification_may_have_happened: bool


class _FeatureExtrudeParametersRequired(TypedDict):
    sketch_id: str
    depth_mm: float


class FeatureExtrudeParameters(_FeatureExtrudeParametersRequired, total=False):
    reverse: bool
    merge: bool


class _FeatureExtrudeResultFeatureRequired(TypedDict):
    name: str
    type: str


class FeatureExtrudeResultFeature(_FeatureExtrudeResultFeatureRequired, total=False):
    feature_id: str


class FeatureExtrudeResultGeometryVerification(TypedDict):
    passed: bool
    method: Literal['native-extrusion-definition']
    actual_depth_mm: float
    actual_reverse: bool
    actual_merge: bool
    end_condition: int
    both_directions: bool
    solid_body_count: int
    absolute_tolerance_mm: float


class _FeatureExtrudeResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.extrude']


class FeatureExtrudeResult(_FeatureExtrudeResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    depth_mm: float
    reverse: bool
    merge: bool
    feature: FeatureExtrudeResultFeature
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    bodies: DocumentInspectResultStructureBodies
    geometry_verification: FeatureExtrudeResultGeometryVerification


class _FeatureExtrudeProfileParametersRequired(TypedDict):
    sketch_id: str
    profile_id: str
    depth_mm: float


class FeatureExtrudeProfileParameters(_FeatureExtrudeProfileParametersRequired, total=False):
    reverse: bool
    material: Literal['add', 'cut']
    support_distance_mm: float


class _FeatureExtrudeProfileResultFeatureRequired(TypedDict):
    name: str
    type: str
    native_type: Literal['Boss', 'Extrusion', 'BaseBody', 'Cut']
    kind: Literal['boss-extrude', 'cut-extrude']


class FeatureExtrudeProfileResultFeature(_FeatureExtrudeProfileResultFeatureRequired, total=False):
    feature_id: str


class _FeatureExtrudeProfileResultDefinitionRequired(TypedDict):
    depth_mm: float
    end_condition: int
    reverse_direction: bool
    both_directions: bool
    thin: bool
    from_type: int
    forward_draft: bool
    reverse_draft: bool


class FeatureExtrudeProfileResultDefinition(_FeatureExtrudeProfileResultDefinitionRequired, total=False):
    merge: bool
    feature_scope: bool


class _FeatureExtrudeProfileResultGeometryVerificationRequired(TypedDict):
    passed: bool
    method: Literal['native-profile-solid']
    actual_depth_mm: float
    actual_reverse: bool
    outer_segment_count: int
    solid_body_count: Literal[1]
    hole_count: int
    face_count: int
    volume_mm3: float
    area_mm2: float


class FeatureExtrudeProfileResultGeometryVerification(_FeatureExtrudeProfileResultGeometryVerificationRequired, total=False):
    before_face_count: int
    before_volume_mm3: float
    before_area_mm2: float


class _FeatureExtrudeProfileResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.extrude-profile']
    session_id: str
    sketch_id: str
    profile_id: str
    depth_mm: float
    reverse: bool
    before_update_stamp: int
    stage: Literal['preflight', 'selection', 'create', 'verification', 'complete']
    selection_attempted: bool
    selection_verified: bool
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[str]


class FeatureExtrudeProfileResult(_FeatureExtrudeProfileResultRequired, total=False):
    document: DocumentState
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    profile: SketchInspectResultMaterialProfilesItem
    plane: Literal['front', 'top', 'right', 'sketch']
    material: Literal['add', 'cut']
    support_distance_mm: float
    final_update_stamp: int
    selected_contour_count: int
    feature: FeatureExtrudeProfileResultFeature
    definition: FeatureExtrudeProfileResultDefinition
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    geometry_verification: FeatureExtrudeProfileResultGeometryVerification


class _FeatureCutExtrudeParametersRequired(TypedDict):
    sketch_id: str


class FeatureCutExtrudeParameters(_FeatureCutExtrudeParametersRequired, total=False):
    end_condition: Literal['blind', 'through-all']
    depth_mm: float
    reverse: bool


class FeatureCutExtrudeResultGeometryVerification(TypedDict):
    passed: bool
    method: Literal['native-cut-definition-and-volume']
    actual_depth_mm: Union[float, None]
    actual_reverse: bool
    native_reverse_direction: bool
    end_condition: int
    both_directions: bool
    volume_removed_mm3: float
    minimum_volume_change_mm3: float
    absolute_depth_tolerance_mm: Union[float, None]


class FeatureCutExtrudeResultThroughAllSettings(TypedDict, total=False):
    thin: bool
    feature_scope: bool
    from_type: int
    forward_draft: bool
    needs_rebuild: int


class _FeatureCutExtrudeResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.cut-extrude']


class FeatureCutExtrudeResult(_FeatureCutExtrudeResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    sketch_id: str
    depth_mm: Union[float, None]
    reverse: bool
    feature: FeatureExtrudeResultFeature
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    bodies: DocumentInspectResultStructureBodies
    geometry_verification: FeatureCutExtrudeResultGeometryVerification
    end_condition: Literal['blind', 'through-all']
    through_all_settings: FeatureCutExtrudeResultThroughAllSettings
    affected_scope: Literal['all-solid-bodies']
    measurement_before: DocumentMeasureResultMetrics
    measurement_after: DocumentMeasureResultMetrics


class _PartCreateBoxParametersRequired(TypedDict):
    output: str
    width_mm: float
    height_mm: float
    depth_mm: float


class PartCreateBoxParameters(_PartCreateBoxParametersRequired, total=False):
    template: str
    overwrite: bool


class PartCreateBoxResultDimensions(TypedDict):
    unit: Literal['millimeter']
    width: float
    height: float
    depth: float


class PartCreateBoxResultGeometryVerification(TypedDict):
    passed: bool
    method: str
    expected_size_mm: AssemblyAddComponentResultPlacementRequestedCenter
    actual_size_mm: Union[AssemblyAddComponentResultPlacementRequestedCenter, None]
    absolute_tolerance_mm: float
    note: str


class _PartCreateBoxResultRequired(TypedDict):
    ok: bool
    action: Literal['part.create-box']


class PartCreateBoxResult(_PartCreateBoxResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    output: str
    dimensions: PartCreateBoxResultDimensions
    template: DocumentCreateResultTemplate
    rebuilt: bool
    diagnostics: DocumentCreateResultDiagnostics
    bodies: DocumentInspectResultStructureBodies
    geometry_verification: PartCreateBoxResultGeometryVerification
    save_errors: int
    save_warnings: int
    saved: bool
    api_saved: bool
    save_attempted: bool
    finalization_error: DocumentCreateResultError
    feature: SketchListResultSketchesItemOwnerVariant2


DocumentDiameterPrecisionProfileParameters = DocumentDiameterPrecisionParameters


class DocumentDiameterPrecisionProfileResultProfileValues(TypedDict):
    diameter: int
    general: int
    linear: int
    radius: int
    hole_callout: int
    diameter_alternate: int
    diameter_tolerance: int


class DocumentDiameterPrecisionProfileResultProfileUnits(TypedDict):
    length_unit: Literal['mm', 'inch', 'other']
    decimal_places: int
    native_units: DocumentUnitsResultUnitsNativeUnits


class DocumentDiameterPrecisionProfileResultProfile(TypedDict):
    values: DocumentDiameterPrecisionProfileResultProfileValues
    units: DocumentDiameterPrecisionProfileResultProfileUnits
    annotations: Dict[str, JSONValue]
    general_format: DocumentDimensionFormatResultFormat


class _DocumentDiameterPrecisionProfileResultRequired(TypedDict):
    ok: bool
    action: Literal['document.diameter-precision-profile']


class DocumentDiameterPrecisionProfileResult(_DocumentDiameterPrecisionProfileResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    profile: DocumentDiameterPrecisionProfileResultProfile


class DocumentDiameterPrecisionSetParameters(TypedDict):
    value: int
    expected_profile: DocumentDiameterPrecisionProfileResultProfile


class _DocumentDiameterPrecisionSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.diameter-precision-set']


class DocumentDiameterPrecisionSetResult(_DocumentDiameterPrecisionSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    before: DocumentDiameterPrecisionProfileResultProfile
    profile: DocumentDiameterPrecisionProfileResultProfile
    changed: bool
    mutation: DrawingBomEditResultMutation
    native_return: bool


DocumentAnnotationFontParameters = DocumentLineFontParameters


class DocumentAnnotationFontResultNativeFont(TypedDict):
    TypeFaceName: str
    CharHeight: float
    CharHeightInPts: int
    IsHeightSpecifiedInPts: bool
    Bold: bool
    Italic: bool
    Underline: bool
    Strikeout: bool
    BackWards: bool
    UpsideDown: bool
    Vertical: bool
    WidthFactor: float
    CharSpacingFactor: float
    Escapement: float
    LineSpacing: float
    LineLength: float
    ObliqueAngle: float


class _DocumentAnnotationFontResultRequired(TypedDict):
    ok: bool
    action: Literal['document.annotation-font']


class DocumentAnnotationFontResult(_DocumentAnnotationFontResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    font: DocumentFontScopesResultFontsDimensions
    native_font: DocumentAnnotationFontResultNativeFont


class DocumentAnnotationFontSetParametersVariant1(TypedDict):
    field: Literal['typeface']
    value: str
    expected_font: DocumentFontScopesResultFontsDimensions


class DocumentAnnotationFontSetParametersVariant2(TypedDict):
    field: Literal['height_mm']
    value: float
    expected_font: DocumentFontScopesResultFontsDimensions


class DocumentAnnotationFontSetParametersVariant3(TypedDict):
    field: Literal['height_points']
    value: int
    expected_font: DocumentFontScopesResultFontsDimensions


class DocumentAnnotationFontSetParametersVariant4(TypedDict):
    field: Literal['bold']
    value: bool
    expected_font: DocumentFontScopesResultFontsDimensions


class DocumentAnnotationFontSetParametersVariant5(TypedDict):
    field: Literal['italic']
    value: bool
    expected_font: DocumentFontScopesResultFontsDimensions


class DocumentAnnotationFontSetParametersVariant6(TypedDict):
    field: Literal['underline']
    value: bool
    expected_font: DocumentFontScopesResultFontsDimensions


class DocumentAnnotationFontSetParametersVariant7(TypedDict):
    field: Literal['strikeout']
    value: bool
    expected_font: DocumentFontScopesResultFontsDimensions


DocumentAnnotationFontSetParameters = Union[DocumentAnnotationFontSetParametersVariant1, DocumentAnnotationFontSetParametersVariant2, DocumentAnnotationFontSetParametersVariant3, DocumentAnnotationFontSetParametersVariant4, DocumentAnnotationFontSetParametersVariant5, DocumentAnnotationFontSetParametersVariant6, DocumentAnnotationFontSetParametersVariant7]


class DocumentAnnotationFontSetResultNativeNormalizationsItemVariant1(TypedDict):
    member: Literal['CharHeight']
    before: float
    after: float
    reason: Literal['inactive-height-representation']


class DocumentAnnotationFontSetResultNativeNormalizationsItemVariant2(TypedDict):
    member: Literal['CharHeightInPts']
    before: int
    after: int
    reason: Literal['inactive-height-representation']


class _DocumentAnnotationFontSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.annotation-font-set']
    mutation: DrawingBomEditResultMutation


class DocumentAnnotationFontSetResult(_DocumentAnnotationFontSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    font: DocumentFontScopesResultFontsDimensions
    native_font: DocumentAnnotationFontResultNativeFont
    field: Literal['typeface', 'height_mm', 'height_points', 'bold', 'italic', 'underline', 'strikeout']
    before: DocumentFontScopesResultFontsDimensions
    native_before: DocumentAnnotationFontResultNativeFont
    observed_font: DocumentFontScopesResultFontsDimensions
    observed_native_font: DocumentAnnotationFontResultNativeFont
    changed: bool
    native_normalizations: List[Union[DocumentAnnotationFontSetResultNativeNormalizationsItemVariant1, DocumentAnnotationFontSetResultNativeNormalizationsItemVariant2]]


DocumentDisplayOptionsParameters = DocumentLineFontParameters


class DocumentDisplayOptionsResultOptionsVariant1GridDisplay(TypedDict):
    value: bool
    native_value: bool


class DocumentDisplayOptionsResultOptionsVariant1GridMajorSpacingMm(TypedDict):
    value: float
    native_value: float


class DocumentDisplayOptionsResultOptionsVariant1GridMinorLinesPerMajor(TypedDict):
    value: int
    native_value: int


class DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant1(TypedDict):
    value: Literal['none']
    native_value: Literal[0]


class DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant2(TypedDict):
    value: Literal['plus']
    native_value: Literal[1]


class DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant3(TypedDict):
    value: Literal['star']
    native_value: Literal[2]


class DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant4(TypedDict):
    value: Literal['witness']
    native_value: Literal[3]


class DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant5(TypedDict):
    value: Literal['dot']
    native_value: Literal[4]


class DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant6(TypedDict):
    value: Literal['other']
    native_value: int


DocumentDisplayOptionsResultOptionsVariant1 = TypedDict('DocumentDisplayOptionsResultOptionsVariant1', {
    'grid.display': DocumentDisplayOptionsResultOptionsVariant1GridDisplay,
    'grid.major_spacing_mm': DocumentDisplayOptionsResultOptionsVariant1GridMajorSpacingMm,
    'grid.minor_lines_per_major': DocumentDisplayOptionsResultOptionsVariant1GridMinorLinesPerMajor,
    'grid.snap_points_per_minor': DocumentDisplayOptionsResultOptionsVariant1GridMinorLinesPerMajor,
    'virtual_sharp.style': Union[DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant1, DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant2, DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant3, DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant4, DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant5, DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant6],
    'plane.front_face_color': DocumentDisplayOptionsResultOptionsVariant1GridMinorLinesPerMajor,
    'plane.back_face_color': DocumentDisplayOptionsResultOptionsVariant1GridMinorLinesPerMajor,
    'plane.intersection_line_color': DocumentDisplayOptionsResultOptionsVariant1GridMinorLinesPerMajor,
    'plane.transparency': DocumentDisplayOptionsResultOptionsVariant1GridMinorLinesPerMajor,
    'plane.show_intersections': DocumentDisplayOptionsResultOptionsVariant1GridDisplay,
})


DocumentDisplayOptionsResultOptionsVariant2 = TypedDict('DocumentDisplayOptionsResultOptionsVariant2', {
    'grid.display': DocumentDisplayOptionsResultOptionsVariant1GridDisplay,
    'grid.major_spacing_mm': DocumentDisplayOptionsResultOptionsVariant1GridMajorSpacingMm,
    'grid.minor_lines_per_major': DocumentDisplayOptionsResultOptionsVariant1GridMinorLinesPerMajor,
    'grid.snap_points_per_minor': DocumentDisplayOptionsResultOptionsVariant1GridMinorLinesPerMajor,
    'virtual_sharp.style': Union[DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant1, DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant2, DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant3, DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant4, DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant5, DocumentDisplayOptionsResultOptionsVariant1VirtualSharpStyleVariant6],
})


class _DocumentDisplayOptionsResultRequired(TypedDict):
    ok: bool
    action: Literal['document.display-options']


class DocumentDisplayOptionsResult(_DocumentDisplayOptionsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    options: Union[DocumentDisplayOptionsResultOptionsVariant1, DocumentDisplayOptionsResultOptionsVariant2]


class DocumentDisplayOptionSetParametersVariant1(TypedDict):
    field: Literal['grid.display']
    value: bool
    expected_value: bool


class DocumentDisplayOptionSetParametersVariant2(TypedDict):
    field: Literal['grid.major_spacing_mm']
    value: float
    expected_value: float


class DocumentDisplayOptionSetParametersVariant3(TypedDict):
    field: Literal['grid.minor_lines_per_major']
    value: int
    expected_value: int


class DocumentDisplayOptionSetParametersVariant4(TypedDict):
    field: Literal['grid.snap_points_per_minor']
    value: int
    expected_value: int


class DocumentDisplayOptionSetParametersVariant5(TypedDict):
    field: Literal['virtual_sharp.style']
    value: Literal['none', 'plus', 'star', 'witness', 'dot']
    expected_value: Literal['none', 'plus', 'star', 'witness', 'dot']


class DocumentDisplayOptionSetParametersVariant6(TypedDict):
    field: Literal['plane.front_face_color']
    value: int
    expected_value: int


class DocumentDisplayOptionSetParametersVariant7(TypedDict):
    field: Literal['plane.back_face_color']
    value: int
    expected_value: int


class DocumentDisplayOptionSetParametersVariant8(TypedDict):
    field: Literal['plane.intersection_line_color']
    value: int
    expected_value: int


class DocumentDisplayOptionSetParametersVariant9(TypedDict):
    field: Literal['plane.transparency']
    value: int
    expected_value: int


class DocumentDisplayOptionSetParametersVariant10(TypedDict):
    field: Literal['plane.show_intersections']
    value: bool
    expected_value: bool


DocumentDisplayOptionSetParameters = Union[DocumentDisplayOptionSetParametersVariant1, DocumentDisplayOptionSetParametersVariant2, DocumentDisplayOptionSetParametersVariant3, DocumentDisplayOptionSetParametersVariant4, DocumentDisplayOptionSetParametersVariant5, DocumentDisplayOptionSetParametersVariant6, DocumentDisplayOptionSetParametersVariant7, DocumentDisplayOptionSetParametersVariant8, DocumentDisplayOptionSetParametersVariant9, DocumentDisplayOptionSetParametersVariant10]


class _DocumentDisplayOptionSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.display-option-set']
    mutation: DrawingBomEditResultMutation


class DocumentDisplayOptionSetResult(_DocumentDisplayOptionSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    options: Union[DocumentDisplayOptionsResultOptionsVariant1, DocumentDisplayOptionsResultOptionsVariant2]
    field: Literal['grid.display', 'grid.major_spacing_mm', 'grid.minor_lines_per_major', 'grid.snap_points_per_minor', 'virtual_sharp.style', 'plane.front_face_color', 'plane.back_face_color', 'plane.intersection_line_color', 'plane.transparency', 'plane.show_intersections']
    before: Union[DocumentDisplayOptionsResultOptionsVariant1, DocumentDisplayOptionsResultOptionsVariant2]
    observed_options: Union[DocumentDisplayOptionsResultOptionsVariant1, DocumentDisplayOptionsResultOptionsVariant2]
    changed: bool


DocumentDraftingStandardParameters = DocumentLineFontParameters


class DocumentDraftingStandardResultStandardVariant1(TypedDict):
    value: Literal['ansi']
    native_value: Literal[1]


class DocumentDraftingStandardResultStandardVariant2(TypedDict):
    value: Literal['iso']
    native_value: Literal[2]


class DocumentDraftingStandardResultStandardVariant3(TypedDict):
    value: Literal['din']
    native_value: Literal[3]


class DocumentDraftingStandardResultStandardVariant4(TypedDict):
    value: Literal['jis']
    native_value: Literal[4]


class DocumentDraftingStandardResultStandardVariant5(TypedDict):
    value: Literal['bsi']
    native_value: Literal[5]


class DocumentDraftingStandardResultStandardVariant6(TypedDict):
    value: Literal['gost']
    native_value: Literal[6]


class DocumentDraftingStandardResultStandardVariant7(TypedDict):
    value: Literal['gb']
    native_value: Literal[7]


class DocumentDraftingStandardResultStandardVariant8(TypedDict):
    value: Literal['custom']
    native_value: Literal[8]


class DocumentDraftingStandardResultStandardVariant9(TypedDict):
    value: Literal['other']
    native_value: int


class DocumentDraftingStandardResultObservedDefaultsVariant1CoverageBaseStandardsGeometricTolerance(TypedDict):
    preference: Literal[13]
    option: Literal[103]


class DocumentDraftingStandardResultObservedDefaultsVariant1CoverageBaseStandardsDetailView(TypedDict):
    preference: Literal[13]
    option: Literal[301]


class DocumentDraftingStandardResultObservedDefaultsVariant1CoverageBaseStandardsAuxiliaryView(TypedDict):
    preference: Literal[13]
    option: Literal[303]


class DocumentDraftingStandardResultObservedDefaultsVariant1CoverageBaseStandardsSectionView(TypedDict):
    preference: Literal[13]
    option: Literal[302]


class DocumentDraftingStandardResultObservedDefaultsVariant1CoverageBaseStandards(TypedDict):
    geometric_tolerance: DocumentDraftingStandardResultObservedDefaultsVariant1CoverageBaseStandardsGeometricTolerance
    detail_view: DocumentDraftingStandardResultObservedDefaultsVariant1CoverageBaseStandardsDetailView
    auxiliary_view: DocumentDraftingStandardResultObservedDefaultsVariant1CoverageBaseStandardsAuxiliaryView
    section_view: DocumentDraftingStandardResultObservedDefaultsVariant1CoverageBaseStandardsSectionView


class DocumentDraftingStandardResultObservedDefaultsVariant1Coverage(TypedDict):
    annotations: List[Union[Literal['arrow.edge_vertex'], Literal['arrow.face_surface'], Literal['arrow.unattached'], Literal['bent_leader.enabled'], Literal['bent_leader.length_mm'], Literal['zero.leading'], Literal['zero.trailing']]]
    annotation_font_preference: Literal[19]
    annotation_font_option: Literal[0]
    annotation_font_members: List[Union[Literal['TypeFaceName'], Literal['CharHeight'], Literal['CharHeightInPts'], Literal['IsHeightSpecifiedInPts'], Literal['Bold'], Literal['Italic'], Literal['Underline'], Literal['Strikeout'], Literal['BackWards'], Literal['UpsideDown'], Literal['Vertical'], Literal['WidthFactor'], Literal['CharSpacingFactor'], Literal['Escapement'], Literal['LineSpacing'], Literal['LineLength'], Literal['ObliqueAngle']]]
    length_units_native_fields: List[Union[Literal['length_unit'], Literal['fraction_base'], Literal['fraction_value'], Literal['significant_digits'], Literal['round_to_fraction']]]
    display: List[Union[Literal['grid.display'], Literal['grid.major_spacing_mm'], Literal['grid.minor_lines_per_major'], Literal['grid.snap_points_per_minor'], Literal['virtual_sharp.style'], Literal['plane.front_face_color'], Literal['plane.back_face_color'], Literal['plane.intersection_line_color'], Literal['plane.transparency'], Literal['plane.show_intersections']]]
    base_standards: DocumentDraftingStandardResultObservedDefaultsVariant1CoverageBaseStandards


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant1(TypedDict):
    value: Literal['open']
    native_value: Literal[0]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant2(TypedDict):
    value: Literal['closed']
    native_value: Literal[1]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant3(TypedDict):
    value: Literal['slash']
    native_value: Literal[2]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant4(TypedDict):
    value: Literal['dot']
    native_value: Literal[3]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant5(TypedDict):
    value: Literal['origin']
    native_value: Literal[4]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant6(TypedDict):
    value: Literal['wide']
    native_value: Literal[5]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant7(TypedDict):
    value: Literal['iso_wide']
    native_value: Literal[6]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant8(TypedDict):
    value: Literal['gost']
    native_value: Literal[7]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant9(TypedDict):
    value: Literal['closed_top']
    native_value: Literal[8]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant10(TypedDict):
    value: Literal['closed_bottom']
    native_value: Literal[9]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant11(TypedDict):
    value: Literal['none']
    native_value: Literal[10]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant12(TypedDict):
    value: Literal['shoulder']
    native_value: Literal[11]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant13(TypedDict):
    value: Literal['smart']
    native_value: Literal[12]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant14(TypedDict):
    value: Literal['other']
    native_value: int


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroLeadingVariant1(TypedDict):
    value: Literal['standard']
    native_value: Literal[1]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroLeadingVariant2(TypedDict):
    value: Literal['show']
    native_value: Literal[2]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroLeadingVariant3(TypedDict):
    value: Literal['remove']
    native_value: Literal[3]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroLeadingVariant4(TypedDict):
    value: Literal['other']
    native_value: int


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroTrailingVariant1(TypedDict):
    value: Literal['show']
    native_value: Literal[1]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroTrailingVariant2(TypedDict):
    value: Literal['remove']
    native_value: Literal[2]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroTrailingVariant3(TypedDict):
    value: Literal['remove_only_on_zero']
    native_value: Literal[4]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroTrailingVariant4(TypedDict):
    value: Literal['same_as_source']
    native_value: Literal[5]


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroTrailingVariant5(TypedDict):
    value: Literal['other']
    native_value: int


DocumentDraftingStandardResultObservedDefaultsVariant1Annotations = TypedDict('DocumentDraftingStandardResultObservedDefaultsVariant1Annotations', {
    'arrow.edge_vertex': Union[DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant1, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant2, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant3, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant4, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant5, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant6, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant7, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant8, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant9, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant10, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant11, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant12, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant13, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant14],
    'arrow.face_surface': Union[DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant1, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant2, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant3, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant4, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant5, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant6, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant7, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant8, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant9, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant10, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant11, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant12, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant13, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant14],
    'arrow.unattached': Union[DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant1, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant2, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant3, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant4, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant5, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant6, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant7, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant8, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant9, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant10, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant11, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant12, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant13, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsArrowEdgeVertexVariant14],
    'bent_leader.enabled': DocumentDisplayOptionsResultOptionsVariant1GridDisplay,
    'bent_leader.length_mm': DocumentDisplayOptionsResultOptionsVariant1GridMajorSpacingMm,
    'zero.leading': Union[DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroLeadingVariant1, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroLeadingVariant2, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroLeadingVariant3, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroLeadingVariant4],
    'zero.trailing': Union[DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroTrailingVariant1, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroTrailingVariant2, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroTrailingVariant3, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroTrailingVariant4, DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationsZeroTrailingVariant5],
})


class DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationFont(TypedDict):
    font: DocumentFontScopesResultFontsDimensions
    native_font: DocumentAnnotationFontResultNativeFont


class DocumentDraftingStandardResultObservedDefaultsVariant1LengthUnits(TypedDict):
    length_unit: Literal['mm', 'inch', 'other']
    decimal_places: int
    native_units: DocumentUnitProfileResultUnitProfileNativeUnits


class DocumentDraftingStandardResultObservedDefaultsVariant1BaseStandards(TypedDict):
    geometric_tolerance: Union[DocumentDraftingStandardResultStandardVariant1, DocumentDraftingStandardResultStandardVariant2, DocumentDraftingStandardResultStandardVariant3, DocumentDraftingStandardResultStandardVariant4, DocumentDraftingStandardResultStandardVariant5, DocumentDraftingStandardResultStandardVariant6, DocumentDraftingStandardResultStandardVariant7, DocumentDraftingStandardResultStandardVariant8, DocumentDraftingStandardResultStandardVariant9]
    detail_view: Union[DocumentDraftingStandardResultStandardVariant1, DocumentDraftingStandardResultStandardVariant2, DocumentDraftingStandardResultStandardVariant3, DocumentDraftingStandardResultStandardVariant4, DocumentDraftingStandardResultStandardVariant5, DocumentDraftingStandardResultStandardVariant6, DocumentDraftingStandardResultStandardVariant7, DocumentDraftingStandardResultStandardVariant8, DocumentDraftingStandardResultStandardVariant9]
    auxiliary_view: Union[DocumentDraftingStandardResultStandardVariant1, DocumentDraftingStandardResultStandardVariant2, DocumentDraftingStandardResultStandardVariant3, DocumentDraftingStandardResultStandardVariant4, DocumentDraftingStandardResultStandardVariant5, DocumentDraftingStandardResultStandardVariant6, DocumentDraftingStandardResultStandardVariant7, DocumentDraftingStandardResultStandardVariant8, DocumentDraftingStandardResultStandardVariant9]
    section_view: Union[DocumentDraftingStandardResultStandardVariant1, DocumentDraftingStandardResultStandardVariant2, DocumentDraftingStandardResultStandardVariant3, DocumentDraftingStandardResultStandardVariant4, DocumentDraftingStandardResultStandardVariant5, DocumentDraftingStandardResultStandardVariant6, DocumentDraftingStandardResultStandardVariant7, DocumentDraftingStandardResultStandardVariant8, DocumentDraftingStandardResultStandardVariant9]


class DocumentDraftingStandardResultObservedDefaultsVariant1(TypedDict):
    profile: Literal['drafting-defaults-v1']
    document_type: Literal[1]
    coverage: DocumentDraftingStandardResultObservedDefaultsVariant1Coverage
    annotations: DocumentDraftingStandardResultObservedDefaultsVariant1Annotations
    annotation_font: DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationFont
    length_units: DocumentDraftingStandardResultObservedDefaultsVariant1LengthUnits
    display: DocumentDisplayOptionsResultOptionsVariant1
    base_standards: DocumentDraftingStandardResultObservedDefaultsVariant1BaseStandards


class DocumentDraftingStandardResultObservedDefaultsVariant2(TypedDict):
    profile: Literal['drafting-defaults-v1']
    document_type: Literal[2]
    coverage: DocumentDraftingStandardResultObservedDefaultsVariant1Coverage
    annotations: DocumentDraftingStandardResultObservedDefaultsVariant1Annotations
    annotation_font: DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationFont
    length_units: DocumentDraftingStandardResultObservedDefaultsVariant1LengthUnits
    display: DocumentDisplayOptionsResultOptionsVariant1
    base_standards: DocumentDraftingStandardResultObservedDefaultsVariant1BaseStandards


class DocumentDraftingStandardResultObservedDefaultsVariant3Coverage(TypedDict):
    annotations: List[Union[Literal['arrow.edge_vertex'], Literal['arrow.face_surface'], Literal['arrow.unattached'], Literal['bent_leader.enabled'], Literal['bent_leader.length_mm'], Literal['zero.leading'], Literal['zero.trailing']]]
    annotation_font_preference: Literal[19]
    annotation_font_option: Literal[0]
    annotation_font_members: List[Union[Literal['TypeFaceName'], Literal['CharHeight'], Literal['CharHeightInPts'], Literal['IsHeightSpecifiedInPts'], Literal['Bold'], Literal['Italic'], Literal['Underline'], Literal['Strikeout'], Literal['BackWards'], Literal['UpsideDown'], Literal['Vertical'], Literal['WidthFactor'], Literal['CharSpacingFactor'], Literal['Escapement'], Literal['LineSpacing'], Literal['LineLength'], Literal['ObliqueAngle']]]
    length_units_native_fields: List[Union[Literal['length_unit'], Literal['fraction_base'], Literal['fraction_value'], Literal['significant_digits'], Literal['round_to_fraction']]]
    display: List[Union[Literal['grid.display'], Literal['grid.major_spacing_mm'], Literal['grid.minor_lines_per_major'], Literal['grid.snap_points_per_minor'], Literal['virtual_sharp.style']]]
    base_standards: DocumentDraftingStandardResultObservedDefaultsVariant1CoverageBaseStandards


class DocumentDraftingStandardResultObservedDefaultsVariant3(TypedDict):
    profile: Literal['drafting-defaults-v1']
    document_type: Literal[3]
    coverage: DocumentDraftingStandardResultObservedDefaultsVariant3Coverage
    annotations: DocumentDraftingStandardResultObservedDefaultsVariant1Annotations
    annotation_font: DocumentDraftingStandardResultObservedDefaultsVariant1AnnotationFont
    length_units: DocumentDraftingStandardResultObservedDefaultsVariant1LengthUnits
    display: DocumentDisplayOptionsResultOptionsVariant2
    base_standards: DocumentDraftingStandardResultObservedDefaultsVariant1BaseStandards


class _DocumentDraftingStandardResultRequired(TypedDict):
    ok: bool
    action: Literal['document.drafting-standard']


class DocumentDraftingStandardResult(_DocumentDraftingStandardResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    standard: Union[DocumentDraftingStandardResultStandardVariant1, DocumentDraftingStandardResultStandardVariant2, DocumentDraftingStandardResultStandardVariant3, DocumentDraftingStandardResultStandardVariant4, DocumentDraftingStandardResultStandardVariant5, DocumentDraftingStandardResultStandardVariant6, DocumentDraftingStandardResultStandardVariant7, DocumentDraftingStandardResultStandardVariant8, DocumentDraftingStandardResultStandardVariant9]
    observed_defaults: Union[DocumentDraftingStandardResultObservedDefaultsVariant1, DocumentDraftingStandardResultObservedDefaultsVariant2, DocumentDraftingStandardResultObservedDefaultsVariant3]


class DocumentDraftingStandardSetParametersExpectedSnapshotVariant1(TypedDict):
    standard: Union[DocumentDraftingStandardResultStandardVariant1, DocumentDraftingStandardResultStandardVariant2, DocumentDraftingStandardResultStandardVariant3, DocumentDraftingStandardResultStandardVariant4, DocumentDraftingStandardResultStandardVariant5, DocumentDraftingStandardResultStandardVariant6, DocumentDraftingStandardResultStandardVariant7, DocumentDraftingStandardResultStandardVariant8, DocumentDraftingStandardResultStandardVariant9]
    observed_defaults: DocumentDraftingStandardResultObservedDefaultsVariant1


class DocumentDraftingStandardSetParametersExpectedSnapshotVariant2(TypedDict):
    standard: Union[DocumentDraftingStandardResultStandardVariant1, DocumentDraftingStandardResultStandardVariant2, DocumentDraftingStandardResultStandardVariant3, DocumentDraftingStandardResultStandardVariant4, DocumentDraftingStandardResultStandardVariant5, DocumentDraftingStandardResultStandardVariant6, DocumentDraftingStandardResultStandardVariant7, DocumentDraftingStandardResultStandardVariant8, DocumentDraftingStandardResultStandardVariant9]
    observed_defaults: DocumentDraftingStandardResultObservedDefaultsVariant2


class DocumentDraftingStandardSetParametersExpectedSnapshotVariant3(TypedDict):
    standard: Union[DocumentDraftingStandardResultStandardVariant1, DocumentDraftingStandardResultStandardVariant2, DocumentDraftingStandardResultStandardVariant3, DocumentDraftingStandardResultStandardVariant4, DocumentDraftingStandardResultStandardVariant5, DocumentDraftingStandardResultStandardVariant6, DocumentDraftingStandardResultStandardVariant7, DocumentDraftingStandardResultStandardVariant8, DocumentDraftingStandardResultStandardVariant9]
    observed_defaults: DocumentDraftingStandardResultObservedDefaultsVariant3


class DocumentDraftingStandardSetParameters(TypedDict):
    value: Literal['ansi', 'iso', 'din', 'jis', 'bsi', 'gost', 'gb']
    expected_snapshot: Union[DocumentDraftingStandardSetParametersExpectedSnapshotVariant1, DocumentDraftingStandardSetParametersExpectedSnapshotVariant2, DocumentDraftingStandardSetParametersExpectedSnapshotVariant3]


class _DocumentDraftingStandardSetResultRequired(TypedDict):
    ok: bool
    action: Literal['document.drafting-standard-set']
    mutation: DrawingBomEditResultMutation


class DocumentDraftingStandardSetResult(_DocumentDraftingStandardSetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    standard: Union[DocumentDraftingStandardResultStandardVariant1, DocumentDraftingStandardResultStandardVariant2, DocumentDraftingStandardResultStandardVariant3, DocumentDraftingStandardResultStandardVariant4, DocumentDraftingStandardResultStandardVariant5, DocumentDraftingStandardResultStandardVariant6, DocumentDraftingStandardResultStandardVariant7, DocumentDraftingStandardResultStandardVariant8, DocumentDraftingStandardResultStandardVariant9]
    observed_defaults: Union[DocumentDraftingStandardResultObservedDefaultsVariant1, DocumentDraftingStandardResultObservedDefaultsVariant2, DocumentDraftingStandardResultObservedDefaultsVariant3]
    before: Union[DocumentDraftingStandardSetParametersExpectedSnapshotVariant1, DocumentDraftingStandardSetParametersExpectedSnapshotVariant2, DocumentDraftingStandardSetParametersExpectedSnapshotVariant3]
    after: Union[DocumentDraftingStandardSetParametersExpectedSnapshotVariant1, DocumentDraftingStandardSetParametersExpectedSnapshotVariant2, DocumentDraftingStandardSetParametersExpectedSnapshotVariant3]
    final: Union[DocumentDraftingStandardSetParametersExpectedSnapshotVariant1, DocumentDraftingStandardSetParametersExpectedSnapshotVariant2, DocumentDraftingStandardSetParametersExpectedSnapshotVariant3]
    observed_defaults_changed: bool
    changed: bool


DocumentDraftingStandardIdentityParameters = DocumentLineFontParameters


class _DocumentDraftingStandardIdentityResultRequired(TypedDict):
    ok: bool
    action: Literal['document.drafting-standard-identity']


class DocumentDraftingStandardIdentityResult(_DocumentDraftingStandardIdentityResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    native_value: int
    native_name: str


class FeatureSimpleHoleParameters(TypedDict):
    entity_id: str
    diameter_mm: float
    center_mm: List[float]
    end_condition: Literal['through-all']


class FeatureSimpleHoleResultDefinition(TypedDict):
    diameter_mm: float
    end_condition: int
    reverse_direction: bool
    draft_while_extruding: bool
    draft_angle_rad: float
    feature_scope: bool
    auto_select: Union[bool, None]
    scope_mode: Literal['all-bodies', 'auto-all-bodies', 'explicit-single-body']
    scope_body_count: Union[int, None]


class FeatureSimpleHoleResultGeometryMetrics(TypedDict):
    solid_body_count: Literal[1]
    volume_mm3: float
    surface_area_mm2: float
    centroid_mm: List[float]


class FeatureSimpleHoleResultGeometry(TypedDict):
    thickness_mm: Literal[10, 25]
    entry_center_mm: List[float]
    exit_center_mm: List[float]
    radius_mm: float
    native_axis_direction: List[float]
    face_count: Literal[7]
    circular_openings: Literal[2]
    outer_line_count: Literal[12]
    seam_count: Literal[0, 1]
    wall_owned_by_feature: Literal[True]
    metrics: FeatureSimpleHoleResultGeometryMetrics


class FeatureSimpleHoleResultNativeEvidenceScopeAccess(TypedDict):
    passive_count: Literal[-1]
    count: Literal[1]
    stamp_before: int
    stamp_after: int
    identity_verified: Literal[True]
    released: Literal[True]


class FeatureSimpleHoleResultNativeEvidenceDefinitionReadbackValue(TypedDict):
    python_type: str
    value: Union[float, bool, str, None]


class FeatureSimpleHoleResultNativeEvidence(TypedDict, total=False):
    scope_access: FeatureSimpleHoleResultNativeEvidenceScopeAccess
    face_query_interface: bool
    closest_point_method_dispatch: bool
    closest_point_xyz_m_uv_native: List[float]
    simple_hole2_arguments: List[Union[float, bool]]
    feature_tree_types: List[str]
    enumerated_hole_count: int
    returned_feature_matches_tree: bool
    definition_interface_verified: bool
    definition_readback: Dict[str, FeatureSimpleHoleResultNativeEvidenceDefinitionReadbackValue]


class _FeatureSimpleHoleResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.simple-hole']


class FeatureSimpleHoleResult(_FeatureSimpleHoleResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature_id: str
    feature_type: Literal['SketchHole']
    definition_interface: Literal['ISimpleHoleFeatureData2']
    definition: FeatureSimpleHoleResultDefinition
    geometry: FeatureSimpleHoleResultGeometry
    update_stamp: int
    observation_unchanged: Literal[True]
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    native_acceptance: Literal['pending']
    native_evidence: FeatureSimpleHoleResultNativeEvidence
    rebuilt: bool
    selection_verified: bool


FeatureSimpleHoleVerifyScopeParameters = DocumentEquationsParameters


class _FeatureSimpleHoleVerifyScopeResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.simple-hole-verify-scope']


class FeatureSimpleHoleVerifyScopeResult(_FeatureSimpleHoleVerifyScopeResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature_id: str
    feature_type: Literal['SketchHole']
    definition_interface: Literal['ISimpleHoleFeatureData2']
    definition: FeatureSimpleHoleResultDefinition
    geometry: FeatureSimpleHoleResultGeometry
    update_stamp: int
    observation_unchanged: Literal[False]
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    native_acceptance: Literal['pending']
    native_evidence: FeatureSimpleHoleResultNativeEvidence
    rebuilt: bool
    selection_verified: bool


class FeatureSimpleHoleInspectParameters(TypedDict, total=False):
    feature_id: str


class _FeatureSimpleHoleInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.simple-hole-inspect']


class FeatureSimpleHoleInspectResult(_FeatureSimpleHoleInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    feature_id: str
    feature_type: Literal['SketchHole']
    definition_interface: Literal['ISimpleHoleFeatureData2']
    definition: FeatureSimpleHoleResultDefinition
    geometry: FeatureSimpleHoleResultGeometry
    update_stamp: int
    observation_unchanged: Literal[True]
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    native_acceptance: Literal['pending']
    native_evidence: FeatureSimpleHoleResultNativeEvidence
    rebuilt: bool
    selection_verified: bool


class _WorkspaceUploadBeginParametersRequired(TypedDict):
    path: str
    size_bytes: int
    sha256: str


class WorkspaceUploadBeginParameters(_WorkspaceUploadBeginParametersRequired, total=False):
    overwrite: bool


class _WorkspaceUploadBeginResultRequired(TypedDict):
    transfer_id: str
    path: str
    size_bytes: int
    sha256: str
    offset: int
    chunk_bytes: int
    state: Literal['uploading', 'committed', 'aborted', 'failed', 'downloading', 'closed']


class WorkspaceUploadBeginResult(_WorkspaceUploadBeginResultRequired, total=False):
    cleanup_error: str


class WorkspaceUploadChunkParameters(TypedDict):
    transfer_id: str
    offset: int
    data: str


WorkspaceUploadChunkResult = WorkspaceUploadBeginResult


class WorkspaceUploadStatusParameters(TypedDict):
    transfer_id: str


WorkspaceUploadStatusResult = WorkspaceUploadBeginResult


WorkspaceUploadCommitParameters = WorkspaceUploadStatusParameters


WorkspaceUploadCommitResult = WorkspaceUploadBeginResult


WorkspaceUploadAbortParameters = WorkspaceUploadStatusParameters


WorkspaceUploadAbortResult = WorkspaceUploadBeginResult


class WorkspaceDownloadBeginParameters(TypedDict):
    path: str


class WorkspaceDownloadBeginResult(TypedDict):
    transfer_id: str
    path: str
    size_bytes: int
    sha256: str
    offset: int
    chunk_bytes: int
    state: Literal['uploading', 'committed', 'aborted', 'failed', 'downloading', 'closed']


class WorkspaceDownloadChunkParameters(TypedDict):
    transfer_id: str
    offset: int
    length: int


class WorkspaceDownloadChunkResult(TypedDict):
    transfer_id: str
    path: str
    size_bytes: int
    sha256: str
    offset: int
    chunk_bytes: int
    state: Literal['uploading', 'committed', 'aborted', 'failed', 'downloading', 'closed']
    data: str


WorkspaceDownloadEndParameters = WorkspaceUploadStatusParameters


WorkspaceDownloadEndResult = WorkspaceDownloadBeginResult


class AssemblyTargetsListParameters(TypedDict):
    components: List[str]


class AssemblyTargetsListResultCensusAssembly(TypedDict):
    configuration: str
    update_stamp: int
    path: str
    modified: Literal[False]
    readonly: Literal[True]
    view_only: Literal[False]


class AssemblyTargetsListResultCensusComponentsItemFacesItemGeometryVariant1(TypedDict):
    kind: Literal['face']
    surface_kind: Literal['plane']
    area_mm2: float
    area_accuracy: Literal['approximate']
    surface_geometry: EntityListResultEntitiesItemVariant1SurfaceGeometry


class AssemblyTargetsListResultCensusComponentsItemFacesItemGeometryVariant2(TypedDict):
    kind: Literal['face']
    surface_kind: Literal['cylinder']
    area_mm2: float
    area_accuracy: Literal['approximate']
    surface_geometry: EntityListResultEntitiesItemVariant2SurfaceGeometry


class AssemblyTargetsListResultCensusComponentsItemFacesItem(TypedDict):
    index: int
    geometry: Union[AssemblyTargetsListResultCensusComponentsItemFacesItemGeometryVariant1, AssemblyTargetsListResultCensusComponentsItemFacesItemGeometryVariant2]
    reference_sha256: str
    exact_native_owner: Literal[True]


class AssemblyTargetsListResultCensusComponentsItem(TypedDict):
    name: str
    path: str
    source_state: AssemblyTargetsListResultCensusAssembly
    transform: List[float]
    fixed: bool
    suppression: Literal[2, 3]
    source_face_count: int
    component_face_count: int
    faces: List[AssemblyTargetsListResultCensusComponentsItemFacesItem]


class AssemblyTargetsListResultCensus(TypedDict):
    assembly: AssemblyTargetsListResultCensusAssembly
    components: List[AssemblyTargetsListResultCensusComponentsItem]
    face_count: int
    all_faces_observed: Literal[True]


class AssemblyTargetsListResultReadGate(TypedDict):
    scope: Literal['complete-readonly-target-census']
    mate_tree_compared: Literal[False]
    write_authorized: Literal[False]


class AssemblyTargetsListResultTargetsItem(TypedDict):
    target_id: str
    kind: Literal['assembly-face']
    component_name: str
    face_index: int


class _AssemblyTargetsListResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.targets.list']


class AssemblyTargetsListResult(_AssemblyTargetsListResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['active-assembly-readonly-targets-v1']
    snapshot_id: str
    census: AssemblyTargetsListResultCensus
    read_gate: AssemblyTargetsListResultReadGate
    targets: List[AssemblyTargetsListResultTargetsItem]


class AssemblyTargetsValidateParameters(TypedDict):
    snapshot_id: str
    target_ids: List[str]


class _AssemblyTargetsValidateResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.targets.validate']


class AssemblyTargetsValidateResult(_AssemblyTargetsValidateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['active-assembly-readonly-targets-v1']
    snapshot_id: str
    census: AssemblyTargetsListResultCensus
    read_gate: AssemblyTargetsListResultReadGate
    target_ids: List[str]
    unchanged: Literal[True]


class _AssemblyPosePreviewParametersRequired(TypedDict):
    target: str


class AssemblyPosePreviewParameters(_AssemblyPosePreviewParametersRequired, total=False):
    profile: Literal['axial-z-v1', 'eccentric-x-v1']


class AssemblyPosePreviewResultMotion(TypedDict):
    profile: Literal['eccentric-x-v1']
    frame: Literal['root']
    order: Literal['rotate_then_translate']
    axis_root: List[float]
    pivot_root_mm: List[float]
    angle_deg: Literal[90]
    translation_root_mm: List[float]


class _AssemblyPosePreviewResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.pose.preview']


class AssemblyPosePreviewResult(_AssemblyPosePreviewResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['generated-cylinder-pair-v1', 'generated-cylinder-pair-eccentric-x-v1']
    motion: AssemblyPosePreviewResultMotion
    target: str
    snapshot_id: str
    update_stamp: int
    root_translation_mm: List[float]
    root_z_deg_about_instance_origin: Literal[90]
    transform: List[float]


class _AssemblyPoseMoveParametersRequired(TypedDict):
    target: str
    snapshot_id: str


class AssemblyPoseMoveParameters(_AssemblyPoseMoveParametersRequired, total=False):
    profile: Literal['axial-z-v1', 'eccentric-x-v1']


class _AssemblyPoseMoveResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.pose.move']
    mutation: DrawingProjectedViewCreateResultMutation
    cleanup_errors: List[DrawingViewInsertResultCleanupErrorsItem]


class AssemblyPoseMoveResult(_AssemblyPoseMoveResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['generated-cylinder-pair-v1', 'generated-cylinder-pair-eccentric-x-v1']
    motion: AssemblyPosePreviewResultMotion
    target: str
    snapshot_id: str
    update_stamp: int
    root_translation_mm: List[float]
    root_z_deg_about_instance_origin: Literal[90]
    transform: List[float]


class AssemblyMatesListParametersConcentricReferenceReferences(TypedDict):
    feature: str
    fixed_face: str
    floating_face: str


class AssemblyMatesListParametersConcentricReference(TypedDict):
    assembly_path: str
    configuration: str
    source_path: str
    source_configuration: str
    mate_name: str
    components: List[str]
    transforms: List[List[float]]
    references: AssemblyMatesListParametersConcentricReferenceReferences


class AssemblyMatesListParameters(TypedDict, total=False):
    concentric_reference: AssemblyMatesListParametersConcentricReference


class AssemblyMatesListResultMatesItemEndpointsItem(TypedDict):
    component_name: str
    face_index: int
    surface_kind: Literal['plane', 'cylinder']


class _AssemblyMatesListResultMatesItemRequired(TypedDict):
    mate_id: str
    name: str
    kind: Literal['coincident', 'concentric', 'distance', 'angle', 'parallel']
    alignment: Literal['aligned', 'anti-aligned']
    endpoints: List[AssemblyMatesListResultMatesItemEndpointsItem]


class AssemblyMatesListResultMatesItem(_AssemblyMatesListResultMatesItemRequired, total=False):
    distance_mm: float
    solved_distance_mm: float
    angle_deg: float
    solved_angle_deg: float
    direction_reference: AssemblyMatesListResultMatesItemEndpointsItem


class AssemblyMatesListResultReadGateAssembly(TypedDict):
    path: str
    configuration: str
    update_stamp: int
    readonly: Literal[True]
    modified: Literal[False]
    view_only: Literal[False]


class AssemblyMatesListResultReadGateSourcesItem(TypedDict):
    component_name: str
    document: AssemblyMatesListResultReadGateAssembly


class AssemblyMatesListResultReadGate(TypedDict):
    identity: Literal['assembly-mate-group']
    component_relationships_verified: Literal[True]
    write_authorized: Literal[False]
    assembly: AssemblyMatesListResultReadGateAssembly
    sources: List[AssemblyMatesListResultReadGateSourcesItem]


class _AssemblyMatesListResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.mates.list']


class AssemblyMatesListResult(_AssemblyMatesListResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['active-assembly-readonly-mates-v1']
    configuration: str
    update_stamp: int
    mates: List[AssemblyMatesListResultMatesItem]
    read_gate: AssemblyMatesListResultReadGate
    concentric_reference: AssemblyMatesListParametersConcentricReference


AssemblyMatesTargetsParameters = DocumentEquationsParameters


class AssemblyMatesTargetsResultCensusAssembly(TypedDict):
    configuration: str
    update_stamp: int
    path: str
    modified: Literal[False]
    readonly: Literal[False]
    view_only: Literal[False]


class AssemblyMatesTargetsResultCensus(TypedDict):
    assembly: AssemblyMatesTargetsResultCensusAssembly
    components: List[AssemblyTargetsListResultCensusComponentsItem]
    face_count: int
    all_faces_observed: Literal[True]


class _AssemblyMatesTargetsResultMatesItemRequired(TypedDict):
    mate_id: str
    name: str
    kind: Literal['coincident', 'concentric', 'distance', 'angle', 'parallel']
    alignment: Literal['aligned']
    endpoints: List[AssemblyMatesListResultMatesItemEndpointsItem]


class AssemblyMatesTargetsResultMatesItem(_AssemblyMatesTargetsResultMatesItemRequired, total=False):
    distance_mm: float
    solved_distance_mm: float
    angle_deg: float
    solved_angle_deg: float
    direction_reference: AssemblyMatesListResultMatesItemEndpointsItem


class _AssemblyMatesTargetsResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.mates.targets']


class AssemblyMatesTargetsResult(_AssemblyMatesTargetsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['active-assembly-standard-mate-create-v1']
    census: AssemblyMatesTargetsResultCensus
    snapshot_id: str
    mates: List[AssemblyMatesTargetsResultMatesItem]


class _AssemblyMatesCreateParametersRequired(TypedDict):
    snapshot_id: str
    kind: Literal['coincident', 'concentric', 'distance', 'angle', 'parallel']
    fixed_face_index: int
    floating_face_index: int


class AssemblyMatesCreateParameters(_AssemblyMatesCreateParametersRequired, total=False):
    alignment: Literal['aligned', 'anti-aligned']
    distance_mm: float
    angle_deg: float
    reference_face_index: int


class _AssemblyMatesCreateResultMateRequired(TypedDict):
    mate_id: str
    name: str
    kind: Literal['coincident', 'concentric', 'distance', 'angle', 'parallel']
    alignment: Literal['aligned', 'anti-aligned']
    endpoints: List[AssemblyMatesListResultMatesItemEndpointsItem]


class AssemblyMatesCreateResultMate(_AssemblyMatesCreateResultMateRequired, total=False):
    distance_mm: float
    solved_distance_mm: float
    angle_deg: float
    solved_angle_deg: float
    direction_reference: AssemblyMatesListResultMatesItemEndpointsItem


class _AssemblyMatesCreateResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.mates.create']
    mutation: FeatureSweepResultMutation


class AssemblyMatesCreateResult(_AssemblyMatesCreateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['active-assembly-standard-mate-create-v1']
    update_stamp: int
    mate: AssemblyMatesCreateResultMate
    concentric_reference: AssemblyMatesListParametersConcentricReference


class _AssemblyMatesEditParametersRequired(TypedDict):
    snapshot_id: str
    mate_id: str


class AssemblyMatesEditParameters(_AssemblyMatesEditParametersRequired, total=False):
    fixed_face_index: int
    floating_face_index: int
    distance_mm: float
    expected_distance_mm: float
    guide_mate_id: str


class AssemblyMatesEditResultMutation(TypedDict):
    attempted: bool
    native_succeeded: bool
    may_have_changed: bool


class AssemblyMatesEditResultCleanupErrorsItem(TypedDict):
    type: str
    message: str


class AssemblyMatesEditResultDistanceEdit(TypedDict):
    before_signed_gap_mm: float
    after_signed_gap_mm: float
    native_acceptance_proven: Literal[False]
    dof_verified: Literal[False]
    persistence_verified: Literal[False]


class _AssemblyMatesEditResultDriveRequired(TypedDict):
    snapshot_id: str
    expected_distance_mm: float
    distance_mm: float
    root_normal: List[float]
    translation_mm: List[float]


class AssemblyMatesEditResultDrive(_AssemblyMatesEditResultDriveRequired, total=False):
    previous_guide: AssemblyMatesTargetsResultMatesItem
    guide: AssemblyMatesTargetsResultMatesItem


class _AssemblyMatesEditResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.mates.edit']
    mutation: AssemblyMatesEditResultMutation
    cleanup_errors: List[AssemblyMatesEditResultCleanupErrorsItem]


class AssemblyMatesEditResult(_AssemblyMatesEditResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['active-assembly-standard-mate-edit-delete-v1', 'active-assembly-distance-7.5-to-10-candidate-v1', 'active-assembly-axial-distance-drive-v1']
    update_stamp: int
    previous_mate: AssemblyMatesTargetsResultMatesItem
    mate: AssemblyMatesTargetsResultMatesItem
    distance_edit: AssemblyMatesEditResultDistanceEdit
    drive: AssemblyMatesEditResultDrive


class AssemblyMatesDeleteParameters(TypedDict):
    snapshot_id: str
    mate_id: str


class _AssemblyMatesDeleteResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.mates.delete']
    mutation: AssemblyMatesEditResultMutation
    cleanup_errors: List[AssemblyMatesEditResultCleanupErrorsItem]


class AssemblyMatesDeleteResult(_AssemblyMatesDeleteResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['active-assembly-standard-mate-edit-delete-v1']
    update_stamp: int
    previous_mate: AssemblyMatesTargetsResultMatesItem
    deleted: Literal[True]


AssemblyMatesConfigurationsParameters = DrawingBomListParameters


class AssemblyMatesConfigurationsResultConfigurationsItem(TypedDict):
    name: str
    configuration_id: int
    suppressed: bool


class _AssemblyMatesConfigurationsResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.mates.configurations']


class AssemblyMatesConfigurationsResult(_AssemblyMatesConfigurationsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['active-assembly-readonly-parallel-mate-configurations-v1']
    configuration: str
    update_stamp: int
    mates: List[AssemblyMatesTargetsResultMatesItem]
    read_gate: AssemblyMatesListResultReadGate
    configurations: List[AssemblyMatesConfigurationsResultConfigurationsItem]


AssemblyMatesSuppressionTargetsParameters = DocumentEquationsParameters


class _AssemblyMatesSuppressionTargetsResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.mates.suppression-targets']


class AssemblyMatesSuppressionTargetsResult(_AssemblyMatesSuppressionTargetsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['active-assembly-parallel-mate-peer-suppression-v1']
    configuration: str
    update_stamp: int
    configurations: List[AssemblyMatesConfigurationsResultConfigurationsItem]
    mate: AssemblyMatesTargetsResultMatesItem
    snapshot_id: str


class AssemblyMatesSuppressParameters(TypedDict):
    snapshot_id: str
    mate_id: str
    configuration_name: str
    configuration_id: int


class AssemblyMatesSuppressResultTarget(TypedDict):
    name: str
    configuration_id: int


class _AssemblyMatesSuppressResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.mates.suppress']
    mutation: AssemblyMatesEditResultMutation
    cleanup_errors: List[Dict[str, JSONValue]]


class AssemblyMatesSuppressResult(_AssemblyMatesSuppressResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['active-assembly-parallel-mate-peer-suppression-v1']
    configuration: str
    update_stamp: int
    configurations: List[AssemblyMatesConfigurationsResultConfigurationsItem]
    mate: AssemblyMatesTargetsResultMatesItem
    changed: bool
    target: AssemblyMatesSuppressResultTarget


class EntityReferenceSnapshotParameters(TypedDict, total=False):
    large_topology: bool


class EntityReferenceSnapshotResultBodiesItemFacesItemVariant3(TypedDict):
    kind: Literal['face']
    surface_kind: Literal['unclassified']
    area_mm2: float
    area_accuracy: Literal['approximate']
    surface_geometry: EntityListResultEntitiesItemVariant3SurfaceGeometry


class EntityReferenceSnapshotResultBodiesItemFacesItemVariant4(TypedDict):
    kind: Literal['face']
    surface_kind: Literal['cone']
    area_mm2: float
    area_accuracy: Literal['approximate']
    surface_geometry: EntityListResultEntitiesItemVariant7SurfaceGeometry


class EntityReferenceSnapshotResultBodiesItemEdgesItemVariant1(TypedDict):
    kind: Literal['edge']
    curve_kind: Literal['line']
    parameter_data: EntityListResultEntitiesItemVariant4ParameterData
    curve_geometry: EntityListResultEntitiesItemVariant4CurveGeometry


class EntityReferenceSnapshotResultBodiesItemEdgesItemVariant2(TypedDict):
    kind: Literal['edge']
    curve_kind: Literal['circle']
    parameter_data: EntityListResultEntitiesItemVariant5ParameterData
    curve_geometry: EntityListResultEntitiesItemVariant5CurveGeometry


class EntityReferenceSnapshotResultBodiesItemEdgesItemVariant3(TypedDict):
    kind: Literal['edge']
    curve_kind: Literal['unclassified']
    parameter_data: EntityListResultEntitiesItemVariant6ParameterData
    curve_geometry: EntityListResultEntitiesItemVariant6CurveGeometry


class EntityReferenceSnapshotResultBodiesItem(TypedDict):
    faces: List[Union[AssemblyTargetsListResultCensusComponentsItemFacesItemGeometryVariant1, AssemblyTargetsListResultCensusComponentsItemFacesItemGeometryVariant2, EntityReferenceSnapshotResultBodiesItemFacesItemVariant3, EntityReferenceSnapshotResultBodiesItemFacesItemVariant4]]
    edges: List[Union[EntityReferenceSnapshotResultBodiesItemEdgesItemVariant1, EntityReferenceSnapshotResultBodiesItemEdgesItemVariant2, EntityReferenceSnapshotResultBodiesItemEdgesItemVariant3]]


class _EntityReferenceSnapshotResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.reference-snapshot']


class EntityReferenceSnapshotResult(_EntityReferenceSnapshotResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    large_topology: Literal[True]
    reference_scope: EntityReferenceCreateResultReferenceScope
    topology_policy: Literal['complete-body-face-edge-bijection']
    captured_update_stamp: int
    bodies: List[EntityReferenceSnapshotResultBodiesItem]
    observation: FeatureListResultObservation
    native_status: int
    reference: str


class _EntityReferenceCompareParametersRequired(TypedDict):
    reference: str


class EntityReferenceCompareParameters(_EntityReferenceCompareParametersRequired, total=False):
    large_topology: bool
    allow_added_members: bool


class EntityReferenceCompareResultTopologyDiagnostic(TypedDict):
    body_index: int
    kind: Literal['faces', 'edges']
    reason: Literal['count_increased', 'count_decreased', 'unresolved', 'identity_unverified', 'many_to_one']
    stored_count: int
    current_count: int
    stored_indices: List[int]


class EntityReferenceCompareResultAddedMembersItem(TypedDict):
    body: int
    faces: List[int]
    edges: List[int]


class EntityReferenceCompareResultCorrespondenceItem(TypedDict):
    body: int
    faces: List[int]
    edges: List[int]


class _EntityReferenceCompareResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.reference-compare']


class EntityReferenceCompareResult(_EntityReferenceCompareResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    large_topology: Literal[True]
    reference_scope: EntityReferenceCreateResultReferenceScope
    topology_policy: Literal['complete-body-face-edge-bijection', 'original-members-plus-additions']
    captured_update_stamp: int
    bodies: List[EntityReferenceSnapshotResultBodiesItem]
    observation: FeatureListResultObservation
    native_status: int
    topology_diagnostic: EntityReferenceCompareResultTopologyDiagnostic
    added_members: List[EntityReferenceCompareResultAddedMembersItem]
    correspondence: List[EntityReferenceCompareResultCorrespondenceItem]


class AssemblyReferenceSnapshotParameters(TypedDict, total=False):
    nested: bool


class _AssemblyReferenceSnapshotResultReferenceScopeRequired(TypedDict):
    assembly_path: str
    assembly_configuration: str
    source_path: str
    source_configuration: str


class AssemblyReferenceSnapshotResultReferenceScope(_AssemblyReferenceSnapshotResultReferenceScopeRequired, total=False):
    subassembly_path: str
    subassembly_configuration: str


class AssemblyReferenceSnapshotResultInstancesItem(TypedDict):
    name: str
    face_count: int
    edge_count: int
    transform: List[float]


class _AssemblyReferenceSnapshotResultObservationRequired(TypedDict):
    assembly_update_stamp: int
    source_update_stamp: int
    actual_read_only: Literal[True]
    unchanged: Literal[True]


class AssemblyReferenceSnapshotResultObservation(_AssemblyReferenceSnapshotResultObservationRequired, total=False):
    subassembly_update_stamp: int


class _AssemblyReferenceSnapshotResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.reference-snapshot']


class AssemblyReferenceSnapshotResult(_AssemblyReferenceSnapshotResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    reference_scope: AssemblyReferenceSnapshotResultReferenceScope
    instances: List[AssemblyReferenceSnapshotResultInstancesItem]
    captured_update_stamp: int
    observation: AssemblyReferenceSnapshotResultObservation
    reference: str


class AssemblyReferenceCompareParameters(TypedDict):
    reference: str


class AssemblyReferenceCompareResultCorrespondenceItem(TypedDict):
    instance: int
    faces: List[int]
    edges: List[int]


class _AssemblyReferenceCompareResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.reference-compare']


class AssemblyReferenceCompareResult(_AssemblyReferenceCompareResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    reference_scope: AssemblyReferenceSnapshotResultReferenceScope
    instances: List[AssemblyReferenceSnapshotResultInstancesItem]
    captured_update_stamp: int
    observation: AssemblyReferenceSnapshotResultObservation
    correspondence: List[AssemblyReferenceCompareResultCorrespondenceItem]


class DrawingSheetEditInspectParameters(TypedDict, total=False):
    allow_modified_read_only: bool


class DrawingSheetEditInspectResultSheetsItem(TypedDict):
    id: int
    name: str


class _DrawingSheetEditInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.sheet.edit-inspect']


class DrawingSheetEditInspectResult(_DrawingSheetEditInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['sheet-metadata-candidate-v1']
    sheets: List[DrawingSheetEditInspectResultSheetsItem]
    current_sheet_id: int
    update_stamp: int
    read_only: bool
    native_write_available: Literal[False]
    persistence_verified: Literal[False]


class DrawingSheetRenameParameters(TypedDict):
    expected_sheets: List[DrawingSheetEditInspectResultSheetsItem]
    expected_current_sheet_id: int
    sheet_id: int
    expected_name: str
    new_name: str


class _DrawingSheetRenameResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.sheet.rename']
    mutation: DrawingBomEditResultMutation
    cleanup_errors: List[DrawingViewInsertResultCleanupErrorsItem]


class DrawingSheetRenameResult(_DrawingSheetRenameResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['sheet-metadata-candidate-v1', 'active-blank-template-copy-v1']
    sheets: List[DrawingSheetEditInspectResultSheetsItem]
    current_sheet_id: int
    update_stamp: int
    read_only: bool
    native_write_available: bool
    persistence_verified: Literal[False]
    previous_sheets: List[DrawingSheetEditInspectResultSheetsItem]
    changed: bool
    source_template_sha256: str


class _DrawingSheetReorderParametersRequired(TypedDict):
    expected_sheets: List[DrawingSheetEditInspectResultSheetsItem]
    expected_current_sheet_id: int
    order: List[int]


class DrawingSheetReorderParameters(_DrawingSheetReorderParametersRequired, total=False):
    source_sha256: str
    rebuild_sheets: bool


class _DrawingSheetReorderResultRequired(TypedDict):
    ok: bool
    action: Literal['drawing.sheet.reorder']
    mutation: DrawingBomEditResultMutation
    cleanup_errors: List[DrawingViewInsertResultCleanupErrorsItem]


class DrawingSheetReorderResult(_DrawingSheetReorderResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['sheet-metadata-candidate-v1', 'blank-sheet-reorder-copy-v1']
    sheets: List[DrawingSheetEditInspectResultSheetsItem]
    current_sheet_id: int
    update_stamp: int
    read_only: bool
    native_write_available: bool
    persistence_verified: Literal[False]
    previous_sheets: List[DrawingSheetEditInspectResultSheetsItem]
    changed: bool
    source_sha256: str
    rebuilt_sheet_ids: List[int]
    api_reordered: bool


class FeatureSubtractPrepareParameters(TypedDict):
    main_feature_id: str
    tool_feature_id: str


class _FeatureSubtractPrepareResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.subtract-prepare']


class FeatureSubtractPrepareResult(_FeatureSubtractPrepareResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['b10-two-box-subtract-v1']
    main_feature_id: str
    tool_feature_id: str
    native_verified: Literal[False]
    full_acceptance_eligible: Literal[False]
    ticket_id: str
    expires_in_seconds: Literal[60]
    native_write_enabled: bool
    update_stamp: int


class FeatureSubtractParameters(TypedDict):
    main_feature_id: str
    tool_feature_id: str
    ticket_id: str


class FeatureSubtractResultMutation(TypedDict):
    attempted: bool
    may_have_changed: bool
    creation_returned: bool


class FeatureSubtractResultFeature(TypedDict):
    feature_id: str
    name: str
    type: Literal['CombineBodies']


class FeatureSubtractResultVolumeAccounting(TypedDict):
    main_before_mm3: float
    tool_before_mm3: float
    main_removed_mm3: float
    result_mm3: float
    all_solids_drop_mm3: float


class _FeatureSubtractResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.subtract']
    mutation: FeatureSubtractResultMutation
    cleanup_errors: List[DrawingViewInsertResultCleanupErrorsItem]


class FeatureSubtractResult(_FeatureSubtractResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['b10-two-box-subtract-v1']
    main_feature_id: str
    tool_feature_id: str
    native_verified: Literal[False]
    full_acceptance_eligible: Literal[False]
    feature: FeatureSubtractResultFeature
    update_stamp: int
    volume_accounting: FeatureSubtractResultVolumeAccounting


class SketchCircleOnFaceParameters(TypedDict):
    entity_id: str
    center_mm: List[float]
    radius_mm: float


class _SketchCircleOnFaceResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.circle-on-face']
    mutation: DrawingBomEditResultMutation
    cleanup_errors: List[str]


class SketchCircleOnFaceResult(_SketchCircleOnFaceResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    entity_id: str
    center_mm: List[float]
    radius_mm: float
    center_sketch_mm: List[float]
    sketch_id: str
    support_verified: bool
    update_stamp: int


class _EntityFaceTraceParametersRequired(TypedDict):
    witness_mm: List[List[float]]


class EntityFaceTraceParameters(_EntityFaceTraceParametersRequired, total=False):
    projection_limit_mm: float
    allow_deformation: bool
    require_double_curvature: bool
    bridge_mm: List[float]
    reference: str


class _EntityFaceTraceResultSurfaceEvidenceRequired(TypedDict):
    normals: List[List[float]]
    areas_mm2: List[float]
    bridge_distance_mm: float


class EntityFaceTraceResultSurfaceEvidence(_EntityFaceTraceResultSurfaceEvidenceRequired, total=False):
    principal_curvatures_per_mm: List[List[float]]
    native_surface_types: List[Literal[4004, 4005, 4006, 4007, 4008, 4009, 4010]]


class _EntityFaceTraceResultDeformationRequired(TypedDict):
    distances_mm: List[float]
    normal_deltas: List[float]
    relative_curvature_deltas: List[List[float]]


class EntityFaceTraceResultDeformation(_EntityFaceTraceResultDeformationRequired, total=False):
    projected_mm: List[List[float]]


class _EntityFaceTraceResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.face-trace']


class EntityFaceTraceResult(_EntityFaceTraceResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    observation: FeatureListResultObservation
    reference: str
    relation: Literal['capture', 'split', 'merge', 'sampled-split', 'sampled-merge', 'sampled-rebind']
    face_indices: List[int]
    native_status: List[int]
    native_matches: List[int]
    surface_evidence: EntityFaceTraceResultSurfaceEvidence
    deformation: EntityFaceTraceResultDeformation


class EntityEdgePageParameters(TypedDict, total=False):
    page_size: int
    cursor: str
    face_id: str
    short_edge_mm: float
    small_face_mm2: float


class EntityEdgePageResultEdgesItem(TypedDict):
    body_index: int
    edge_index: int
    edge: Union[EntityReferenceSnapshotResultBodiesItemEdgesItemVariant1, EntityReferenceSnapshotResultBodiesItemEdgesItemVariant2, EntityReferenceSnapshotResultBodiesItemEdgesItemVariant3]
    length_mm: float
    adjacent_areas_mm2: List[float]


class _EntityEdgePageResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.edge-page']


class EntityEdgePageResult(_EntityEdgePageResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['solids', 'face-boundary']
    edge_counts: List[int]
    total_edge_count: int
    offset: int
    page_size: int
    visited_count: int
    has_more: bool
    area_accuracy: Literal['approximate']
    edges: List[EntityEdgePageResultEdgesItem]
    observation: FeatureListResultObservation
    face_id: str
    short_edge_mm: float
    small_face_mm2: float
    cursor: str
    next_cursor: str
    face_area_mm2: float
    short_edge_offsets: List[int]
    small_face_offsets: List[int]


class PlaneOffsetParameters(TypedDict):
    base_plane: Literal['top']
    distance_mm: Literal[30]


class PlaneOffsetResultPlaneDefinition(TypedDict):
    constraints: float
    angle_or_distance_m: float
    reversed_reference_direction: Literal[False]


class PlaneOffsetResultPlane(TypedDict):
    type: Literal['RefPlane']
    name: str
    feature_id: str
    plane_to_model: List[float]
    definition: PlaneOffsetResultPlaneDefinition
    base_identity_verified: Literal[True]
    document_membership_verified: Literal[True]
    signed_offset_mm: Literal[30]
    normal: float


class _PlaneOffsetResultRequired(TypedDict):
    ok: bool
    action: Literal['plane.offset']
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class PlaneOffsetResult(_PlaneOffsetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['top-positive-y-30mm-v1']
    plane: PlaneOffsetResultPlane
    configuration: str
    update_stamp: int
    read_only: bool
    partial_feature_id: str


class PlaneInspectParameters(TypedDict):
    feature_id: str


class _PlaneInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['plane.inspect']
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class PlaneInspectResult(_PlaneInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['top-positive-y-30mm-v1']
    plane: PlaneOffsetResultPlane
    configuration: str
    update_stamp: int
    read_only: bool
    partial_feature_id: str


PlaneReferenceCreateParameters = PlaneInspectParameters


class _PlaneReferenceCreateResultRequired(TypedDict):
    ok: bool
    action: Literal['plane.reference-create']
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class PlaneReferenceCreateResult(_PlaneReferenceCreateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['top-positive-y-30mm-v1']
    plane: PlaneOffsetResultPlane
    configuration: str
    update_stamp: int
    read_only: bool
    partial_feature_id: str
    reference: str
    file_sha256: str
    native_status: Literal[0]
    identity_policy: Literal['saved-file-feature-roundtrip-bidirectional']


class PlaneReferenceResolveParameters(TypedDict):
    reference: str


class _PlaneReferenceResolveResultRequired(TypedDict):
    ok: bool
    action: Literal['plane.reference-resolve']
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class PlaneReferenceResolveResult(_PlaneReferenceResolveResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['top-positive-y-30mm-v1']
    plane: PlaneOffsetResultPlane
    configuration: str
    update_stamp: int
    read_only: bool
    partial_feature_id: str
    reference: str
    file_sha256: str
    native_status: Literal[0]
    identity_policy: Literal['saved-file-feature-roundtrip-bidirectional']


class SketchCircleOnPlaneParameters(TypedDict):
    feature_id: str
    radius_mm: Literal[5]


class _SketchCircleOnPlaneResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.circle-on-plane']
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class SketchCircleOnPlaneResult(_SketchCircleOnPlaneResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['top-positive-y-30mm-v1']
    plane: PlaneOffsetResultPlane
    configuration: str
    update_stamp: int
    read_only: bool
    partial_feature_id: str
    sketch_id: str
    support_verified: Literal[True]
    model_to_sketch: List[float]
    radius_mm: Literal[5]


class SketchPlaneInspectParameters(TypedDict):
    feature_id: str
    sketch_id: str


class _SketchPlaneInspectResultRequired(TypedDict):
    ok: bool
    action: Literal['sketch.plane-inspect']
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]


class SketchPlaneInspectResult(_SketchPlaneInspectResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    scope: Literal['top-positive-y-30mm-v1']
    plane: PlaneOffsetResultPlane
    configuration: str
    update_stamp: int
    read_only: bool
    partial_feature_id: str
    sketch_id: str
    support_verified: Literal[True]
    model_to_sketch: List[float]
    radius_mm: Literal[5]


PlaneListParameters = DrawingBomListParameters


class PlaneListResultCleanupErrorsItem(TypedDict):
    stage: str
    error: str


class PlaneListResultPlanesItem(TypedDict):
    feature_id: str
    name: str
    plane_to_model: List[float]
    primary: Literal['front', 'top', 'right', 'custom']


class _PlaneListResultRequired(TypedDict):
    ok: bool
    action: Literal['plane.list']
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[PlaneListResultCleanupErrorsItem]


class PlaneListResult(_PlaneListResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    read_only: bool
    configuration: str
    update_stamp: int
    planes: List[PlaneListResultPlanesItem]


class _PlaneCreateParametersRequired(TypedDict):
    base_id: str


class PlaneCreateParameters(_PlaneCreateParametersRequired, total=False):
    second_id: str
    signed_offset_mm: float


class _PlaneCreateResultRequired(TypedDict):
    ok: bool
    action: Literal['plane.create']
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[PlaneListResultCleanupErrorsItem]


class PlaneCreateResult(_PlaneCreateResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    read_only: bool
    configuration: str
    update_stamp: int
    base: PlaneListResultPlanesItem
    plane: PlaneListResultPlanesItem
    signed_offset_mm: float
    constraints: List[int]
    references_verified: Literal[True]
    rebuilt: Literal[True]
    second: PlaneListResultPlanesItem
    partial_feature_id: str


class PlaneSetOffsetParameters(TypedDict):
    feature_id: str
    base_id: str
    expected_offset_mm: float
    signed_offset_mm: float


class _PlaneSetOffsetResultRequired(TypedDict):
    ok: bool
    action: Literal['plane.set-offset']
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[PlaneListResultCleanupErrorsItem]


class PlaneSetOffsetResult(_PlaneSetOffsetResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    read_only: bool
    configuration: str
    update_stamp: int
    base: PlaneListResultPlanesItem
    plane: PlaneListResultPlanesItem
    signed_offset_mm: float
    constraints: List[int]
    references_verified: Literal[True]
    rebuilt: Literal[True]
    previous_offset_mm: float


class EntitySurfacePageParametersRegionMm(TypedDict):
    center_mm: List[float]
    radius_mm: float


class EntitySurfacePageParameters(TypedDict, total=False):
    region_mm: EntitySurfacePageParametersRegionMm
    small_face_mm2: float
    page_size: int
    surface_kind: Literal['all', 'plane', 'cylinder', 'cone', 'unclassified']
    cursor: str
    points_mm: List[List[float]]
    tessellation: Literal[True]
    samples_only: Literal[True]


class EntitySurfacePageResultFacesItem(TypedDict):
    body_index: int
    face_index: int
    face: Union[AssemblyTargetsListResultCensusComponentsItemFacesItemGeometryVariant1, AssemblyTargetsListResultCensusComponentsItemFacesItemGeometryVariant2, EntityReferenceSnapshotResultBodiesItemFacesItemVariant3, EntityReferenceSnapshotResultBodiesItemFacesItemVariant4]


class EntitySurfacePageResultPageSamplesItem(TypedDict):
    input_mm: List[float]
    point_mm: List[float]
    distance_mm: float
    uv_native: List[float]
    body_index: int
    face_index: int
    tied_faces: int


class EntitySurfacePageResultRegionChecksItem(TypedDict):
    offset: int
    point_mm: List[float]
    distance_mm: float


class _EntitySurfacePageResultTessellationFacesItemRequired(TypedDict):
    body_index: int
    face_index: int
    status: Literal['complete', 'empty', 'page-limit', 'count-unavailable', 'triangles-unavailable', 'count-mismatch', 'invalid-coordinate', 'degenerate']
    triangles_mm: List[List[List[float]]]


class EntitySurfacePageResultTessellationFacesItem(_EntitySurfacePageResultTessellationFacesItemRequired, total=False):
    native_triangle_count: int
    native_value_count: int
    detail: str
    mesh_area_mm2: float
    area_delta_mm2: float


class EntitySurfacePageResultTessellation(TypedDict):
    source: Literal['IFace2.GetTessTriangles']
    coordinate_system: Literal['part-model']
    unit: Literal['mm']
    accuracy: Literal['display-no-error-bound']
    triangle_limit: Literal[8192]
    triangle_count: int
    page_complete: bool
    omitted_face_count: int
    faces: List[EntitySurfacePageResultTessellationFacesItem]


class _EntitySurfacePageResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.surface-page']


class EntitySurfacePageResult(_EntitySurfacePageResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    body_face_counts: List[int]
    total_face_count: int
    offset: int
    visited_count: int
    page_size: int
    surface_kind: Literal['all', 'plane', 'cylinder', 'cone', 'unclassified']
    faces: List[EntitySurfacePageResultFacesItem]
    has_more: bool
    observation: FeatureListResultObservation
    next_cursor: str
    page_samples: List[EntitySurfacePageResultPageSamplesItem]
    region_mm: EntitySurfacePageParametersRegionMm
    region_checks: List[EntitySurfacePageResultRegionChecksItem]
    matched_offsets: List[int]
    small_face_mm2: float
    small_face_offsets: List[int]
    tessellation: EntitySurfacePageResultTessellation


EntityCountsParameters = DocumentLineFontParameters


class EntityCountsResultBodiesItem(TypedDict):
    face_count: int
    edge_count: int


class EntityCountsResultCountChecks(TypedDict):
    limit: Literal[64]
    list_faces: bool
    list_edges: bool
    surfaces: bool


class _EntityCountsResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.counts']


class EntityCountsResult(_EntityCountsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    bodies: List[EntityCountsResultBodiesItem]
    body_count: int
    face_count: int
    edge_count: int
    count_checks: EntityCountsResultCountChecks
    observation: FeatureListResultObservation


EntitySurfacesParameters = DocumentLineFontParameters


class EntitySurfacesResultBodiesItem(TypedDict):
    faces: List[Union[AssemblyTargetsListResultCensusComponentsItemFacesItemGeometryVariant1, AssemblyTargetsListResultCensusComponentsItemFacesItemGeometryVariant2, EntityReferenceSnapshotResultBodiesItemFacesItemVariant3, EntityReferenceSnapshotResultBodiesItemFacesItemVariant4]]


class _EntitySurfacesResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.surfaces']


class EntitySurfacesResult(_EntitySurfacesResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    bodies: List[EntitySurfacesResultBodiesItem]
    body_count: int
    face_count: int
    observation: FeatureListResultObservation


class _EntityClosestPointsParametersRequired(TypedDict):
    points_mm: List[List[float]]


class EntityClosestPointsParameters(_EntityClosestPointsParametersRequired, total=False):
    face_ids: List[str]
    normals: bool
    tie_details: bool


class EntityClosestPointsResultSamplesItemTiesItem(TypedDict):
    body_index: int
    face_index: int
    point_mm: List[float]
    distance_mm: float
    uv_native: List[float]


class _EntityClosestPointsResultSamplesItemRequired(TypedDict):
    input_mm: List[float]
    point_mm: List[float]
    distance_mm: float
    uv_native: List[float]
    body_index: int
    face_index: int
    tied_faces: int


class EntityClosestPointsResultSamplesItem(_EntityClosestPointsResultSamplesItemRequired, total=False):
    ties: List[EntityClosestPointsResultSamplesItemTiesItem]
    outward_normal: List[float]
    normal_projection_mm: float


class EntityClosestPointsResultCandidatesItem(TypedDict):
    face_index: int
    face_id: str


class _EntityClosestPointsResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.closest-points']


class EntityClosestPointsResult(_EntityClosestPointsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    bodies: List[EntitySurfacesResultBodiesItem]
    body_count: int
    face_count: int
    observation: FeatureListResultObservation
    samples: List[EntityClosestPointsResultSamplesItem]
    coordinate_system: Literal['part-model']
    distance_kind: Literal['unsigned']
    candidates: List[EntityClosestPointsResultCandidatesItem]


AssemblyScanPreflightParameters = DrawingSheetListParameters


class AssemblyScanPreflightResultAssembly(TypedDict):
    configuration: str
    update_stamp: int
    modified: bool
    readonly: bool
    view_only: bool


class _AssemblyScanPreflightResultComponentsItemRequired(TypedDict):
    name: str
    suppression: int
    status: Literal['unresolved', 'unloaded', 'not_part', 'configuration_mismatch', 'unsupported_bodies', 'within_limit', 'over_limit']


class AssemblyScanPreflightResultComponentsItem(_AssemblyScanPreflightResultComponentsItemRequired, total=False):
    referenced_configuration: str
    source: AssemblyScanPreflightResultAssembly
    solid_count: int
    sheet_count: int
    component_solid_count: int
    component_body_info: int
    component_status: Literal['unsupported_bodies', 'within_limit', 'over_limit']
    component_face_count: int
    source_face_count: int


class _AssemblyScanPreflightResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.scan-preflight']


class AssemblyScanPreflightResult(_AssemblyScanPreflightResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    assembly: AssemblyScanPreflightResultAssembly
    selection_count: int
    needs_rebuild: int
    face_limit: Literal[2048]
    component_count: int
    components: List[AssemblyScanPreflightResultComponentsItem]


class _AssemblyScanCylindersParametersRequired(TypedDict):
    part_document_id: str
    part_update_stamp: int
    angles_deg: List[float]


class AssemblyScanCylindersParameters(_AssemblyScanCylindersParametersRequired, total=False):
    transition_divisions: int
    moving_part_document_id: str
    moving_part_update_stamp: int
    rotation_axis: List[float]
    pivot_mm: List[float]
    phase_deg: float
    fixed_component: str
    moving_component: str
    follower_axis: List[float]
    follower_pivot_mm: List[float]
    follower_ratio: float
    follower_phase_deg: float
    measure_gap: bool


class AssemblyScanCylindersResultSamplesItem(TypedDict):
    angle_deg: float
    overlap_mm3: float
    piece_count: int


class AssemblyScanCylindersResultHitRunsItem(TypedDict):
    first_index: int
    last_index: int
    peak_index: int
    entry_deg: Union[List[float], None]
    exit_deg: Union[List[float], None]


class AssemblyScanCylindersResultGapsItem(TypedDict):
    angle_deg: float
    gap_mm: float
    points_mm: List[List[float]]


class AssemblyScanCylindersResultPlacementsItem(TypedDict):
    name: str
    transform: List[float]
    configuration: str
    reference_sha256: str


class _AssemblyScanCylindersResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.scan-cylinders']


class AssemblyScanCylindersResult(_AssemblyScanCylindersResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    part_document_id: str
    part_update_stamp: int
    angles_deg: List[float]
    transition_divisions: int
    profile: Literal['x24-virtual-x-pivot-0-2-17-mm', 'x24-virtual-assembly-axis', 'x24-named-cylinder-pair']
    assembly_update_stamp: int
    samples: List[AssemblyScanCylindersResultSamplesItem]
    hit_runs: List[AssemblyScanCylindersResultHitRunsItem]
    first_hit_index: Union[int, None]
    peak_index: Union[int, None]
    added_sample_count: int
    moving_part_document_id: str
    moving_part_update_stamp: int
    rotation_axis: List[float]
    pivot_mm: List[float]
    phase_deg: float
    fixed_component: str
    moving_component: str
    follower_axis: List[float]
    follower_pivot_mm: List[float]
    follower_ratio: float
    follower_phase_deg: float
    measure_gap: bool
    gaps: List[AssemblyScanCylindersResultGapsItem]
    min_gap_index: int
    placements: List[AssemblyScanCylindersResultPlacementsItem]
    follower_angles_deg: List[float]


class AssemblyScanSolidsParametersDriverGear(TypedDict):
    teeth: int
    axis: List[float]
    pivot_mm: List[float]
    phase_deg: float


class _AssemblyScanSolidsParametersRequired(TypedDict):
    part_document_id: str
    part_update_stamp: int
    angles_deg: List[float]
    moving_part_document_id: str
    moving_part_update_stamp: int
    fixed_component: str
    moving_component: str


class AssemblyScanSolidsParameters(_AssemblyScanSolidsParametersRequired, total=False):
    transition_divisions: int
    instance_body_info: List[Literal[0, 1]]
    instance_configurations: List[str]
    peer_component: str
    selected_pair_only: Literal[True]
    snapshot_pose: Literal[True]
    trace_interference_faces: bool
    interference_faces: bool
    interference_details: bool
    moving_translation_schedule_mm: List[List[float]]
    follower_schedule_deg: List[float]
    observe_distance: bool
    moving_translation_mm: List[float]
    rotation_axis: List[float]
    pivot_mm: List[float]
    phase_deg: float
    follower_axis: List[float]
    follower_pivot_mm: List[float]
    follower_ratio: float
    follower_phase_deg: float
    driver_gear: AssemblyScanSolidsParametersDriverGear
    follower_gear: AssemblyScanSolidsParametersDriverGear
    adaptive_depth: int
    follower_offset_mm: float


class AssemblyScanSolidsResultSamplesItemInterferencePiecesItem(TypedDict):
    volume_mm3: float
    centroid_mm: List[float]


class AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItemSourceTraceError(TypedDict):
    type: str
    message: str


class _AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItemSourceTraceRequired(TypedDict):
    component: str
    configuration: str
    source_configuration: str
    component_reference_sha256: str
    source_update_stamp: int
    status: Literal['source_witness', 'untraceable', 'unknown']
    reason: Literal['unique_point_and_area', 'inactive_configuration', 'assembly_modified_body', 'off_surface', 'ambiguous', 'area_mismatch', 'no_owner', 'projection_limit', 'projection', 'source_face', 'source_feature']


class AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItemSourceTrace(_AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItemSourceTraceRequired, total=False):
    face_index: int
    face_reference_sha256: str
    feature_reference_sha256: str
    feature_name: str
    feature_type: str
    underlying_type: str
    source_point_mm: List[float]
    distance_mm: float
    source_area_mm2: float
    error: AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItemSourceTraceError


class _AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItemRequired(TypedDict):
    area_mm2: float
    assembly_point_mm: List[float]
    part_point_mm: List[float]


class AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItem(_AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItemRequired, total=False):
    source_trace: AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItemSourceTrace


class _AssemblyScanSolidsResultSamplesItemInterferenceRequired(TypedDict):
    fixed_face_count: int
    moving_face_count: int
    pieces: List[AssemblyScanSolidsResultSamplesItemInterferencePiecesItem]


class AssemblyScanSolidsResultSamplesItemInterference(_AssemblyScanSolidsResultSamplesItemInterferenceRequired, total=False):
    fixed_faces: List[AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItem]
    moving_faces: List[AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItem]


class _AssemblyScanSolidsResultSamplesItemRequired(TypedDict):
    angle_deg: float
    overlap_mm3: float
    piece_count: int


class AssemblyScanSolidsResultSamplesItem(_AssemblyScanSolidsResultSamplesItemRequired, total=False):
    sample_index: int
    interference: AssemblyScanSolidsResultSamplesItemInterference


class _AssemblyScanSolidsResultDistanceObservationsItemRequired(TypedDict):
    angle_deg: float
    state: Literal['overlap', 'unknown', 'zero_witness', 'positive_witness']
    distance_mm: Union[float, None]
    points_mm: List[List[float]]


class AssemblyScanSolidsResultDistanceObservationsItem(_AssemblyScanSolidsResultDistanceObservationsItemRequired, total=False):
    sample_index: int
    stage: Literal['ClosestDistance', 'fixed', 'moving']
    error: AssemblyScanSolidsResultSamplesItemInterferenceFixedFacesItemSourceTraceError


class _AssemblyScanSolidsResultRequired(TypedDict):
    ok: bool
    action: Literal['assembly.scan-solids']


class AssemblyScanSolidsResult(_AssemblyScanSolidsResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    part_document_id: str
    part_update_stamp: int
    angles_deg: List[float]
    transition_divisions: int
    profile: Literal['named-solid-pair']
    assembly_update_stamp: int
    samples: List[AssemblyScanSolidsResultSamplesItem]
    hit_runs: List[AssemblyScanCylindersResultHitRunsItem]
    first_hit_index: Union[int, None]
    peak_index: Union[int, None]
    added_sample_count: int
    instance_body_info: List[Literal[0, 1]]
    instance_configurations: List[str]
    peer_component: str
    selected_pair_only: Literal[True]
    snapshot_pose: Literal[True]
    trace_interference_faces: bool
    interference_faces: bool
    interference_details: bool
    moving_translation_schedule_mm: List[List[float]]
    follower_schedule_deg: List[float]
    observe_distance: bool
    moving_translation_mm: List[float]
    moving_part_document_id: str
    moving_part_update_stamp: int
    rotation_axis: List[float]
    pivot_mm: List[float]
    phase_deg: float
    fixed_component: str
    moving_component: str
    follower_axis: List[float]
    follower_pivot_mm: List[float]
    follower_ratio: float
    follower_phase_deg: float
    driver_gear: AssemblyScanSolidsParametersDriverGear
    follower_gear: AssemblyScanSolidsParametersDriverGear
    adaptive_depth: int
    follower_offset_mm: float
    placements: List[AssemblyScanCylindersResultPlacementsItem]
    peer_placement: AssemblyScanCylindersResultPlacementsItem
    follower_angles_deg: List[float]
    driver_angles_deg: List[float]
    source_volumes_mm3: List[float]
    midpoint_probe_count: int
    continuous_clearance_verified: Literal[False]
    distance_observations: List[AssemblyScanSolidsResultDistanceObservationsItem]


class DocumentPreviewExperimentParametersDimension(TypedDict):
    name: str
    kind: Literal['Fillet', 'Chamfer', 'Cut', 'Boss', 'Extrusion', 'BlendCut', 'CirPattern', 'LPattern', 'MoveFace', 'ProfileFeature']
    parameter: str
    expected_mm: float
    value_mm: float


class DocumentPreviewExperimentParametersFeature(TypedDict):
    name: str
    kind: Literal['Fillet', 'Chamfer', 'Cut', 'Boss', 'Extrusion', 'BlendCut', 'CirPattern', 'LPattern', 'MoveFace']
    expected_suppressed: bool
    suppress: bool


class _DocumentPreviewExperimentParametersRequired(TypedDict):
    configuration: str
    configurations: List[str]
    source_modified: bool
    scope: Literal['active-configuration', 'all-configurations']


class DocumentPreviewExperimentParameters(_DocumentPreviewExperimentParametersRequired, total=False):
    dimension: DocumentPreviewExperimentParametersDimension
    changes: List[DocumentSetVariablesParametersChangesItem]
    feature: DocumentPreviewExperimentParametersFeature
    prepare_apply: bool


class DocumentPreviewExperimentResultActivationPostconditions(TypedDict):
    revision: Literal['33.5.0']
    configuration: str
    source_stamp: int
    copy_stamp: int
    source_modified: bool
    copy_modified: Literal[False]
    identities_verified: Literal[True]
    files_unchanged: Literal[True]
    configurations_unchanged: Literal[True]
    stamps_unchanged: Literal[True]
    both_hidden: Literal[True]
    both_healthy: Literal[True]
    selection_empty: Literal[True]
    neither_requires_rebuild: Literal[True]
    policy_restored: Literal[True]


class _DocumentPreviewExperimentResultActivationRequired(TypedDict):
    attempted: bool
    status: Union[int, None]
    status_returned: bool
    verified_by: Literal['already-active', 'native-status', 'hidden-pair-postconditions', 'unverified']


class DocumentPreviewExperimentResultActivation(_DocumentPreviewExperimentResultActivationRequired, total=False):
    postconditions: DocumentPreviewExperimentResultActivationPostconditions


class _DocumentPreviewExperimentResultRequired(TypedDict):
    ok: bool
    action: Literal['document.preview-experiment']


class DocumentPreviewExperimentResult(_DocumentPreviewExperimentResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    activation: DocumentPreviewExperimentResultActivation
    request_sha256: str
    completed: List[str]
    cleanup_errors: List[str]
    snapshot_sha256: str
    save_attempted: bool
    api_saved: bool
    save_errors: int
    save_warnings: int
    copy_attempted: bool
    discarded: bool
    source_unchanged: bool
    added_mm3: float
    removed_mm3: float
    net_mm3: float
    intersection_mm3: float
    native_status: int
    before_mm: List[float]
    after_mm: List[float]
    preview_id: str


class _DocumentApplyExperimentParametersRequired(TypedDict):
    configuration: str
    configurations: List[str]
    source_modified: bool
    scope: Literal['active-configuration', 'all-configurations']
    preview_id: str


class DocumentApplyExperimentParameters(_DocumentApplyExperimentParametersRequired, total=False):
    dimension: DocumentPreviewExperimentParametersDimension
    changes: List[DocumentSetVariablesParametersChangesItem]
    feature: DocumentPreviewExperimentParametersFeature


class _DocumentApplyExperimentResultRequired(TypedDict):
    ok: bool
    action: Literal['document.apply-experiment']


class DocumentApplyExperimentResult(_DocumentApplyExperimentResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    request_sha256: str
    completed: List[str]
    cleanup_errors: List[str]
    ticket_consumed: bool
    attempted: bool
    may_have_changed: bool
    volume_mm3: float
    native_status: int
    before_mm: List[float]
    after_mm: List[float]
    trial_difference_mm3: float


class _EntityVolumeDiffParametersRequired(TypedDict):
    other_document_id: str
    other_update_stamp: int
    translation_mm: List[float]


class EntityVolumeDiffParameters(_EntityVolumeDiffParametersRequired, total=False):
    rotation_axis: List[float]
    pivot_mm: List[float]
    angle_deg: float
    max_order_delta_mm3: float


class EntityVolumeDiffResultBodiesItem(TypedDict):
    centroid_mm: List[float]
    volume_mm3: float


class EntityVolumeDiffResultIntersectionsItem(TypedDict):
    centroid_mm: List[float]
    volume_mm3: float
    body_index: int
    other_body_index: int


class _EntityVolumeDiffResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.volume-diff']


class EntityVolumeDiffResult(_EntityVolumeDiffResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    other_document_id: str
    other_update_stamp: int
    translation_mm: List[float]
    coordinate_system: Literal['part-model']
    configuration: str
    other_configuration: str
    bodies: List[EntityVolumeDiffResultBodiesItem]
    translated_bodies: List[EntityVolumeDiffResultBodiesItem]
    intersections: List[EntityVolumeDiffResultIntersectionsItem]
    intersection_mm3: float
    added_mm3: float
    removed_mm3: float
    net_mm3: float
    rotation_axis: List[float]
    pivot_mm: List[float]
    angle_deg: float
    max_order_delta_mm3: float
    reverse_intersections: List[EntityVolumeDiffResultIntersectionsItem]


class _EntityCompareSamplesParametersRequired(TypedDict):
    other_document_id: str
    other_update_stamp: int
    face_ids: List[str]
    other_face_ids: List[str]
    points_mm: List[List[float]]
    other_points_mm: List[List[float]]
    tolerance_mm: float
    match_limit_mm: float


class EntityCompareSamplesParameters(_EntityCompareSamplesParametersRequired, total=False):
    pair_by_index: bool
    report_pairs: bool
    analyze_coverage: bool


class EntityCompareSamplesResultForwardSamplesItem(TypedDict):
    input_mm: List[float]
    source_mm: List[float]
    target_mm: List[float]
    source_face_id: str
    target_face_id: str
    source_ties: int
    target_ties: int
    distance_mm: float
    status: Literal['off-source', 'ambiguous', 'outside-limit', 'exceeded', 'within']


class _EntityCompareSamplesResultForwardRequired(TypedDict):
    samples: List[EntityCompareSamplesResultForwardSamplesItem]
    uncovered_face_ids: List[str]
    status: Literal['unknown', 'exceeded', 'within']


class EntityCompareSamplesResultForward(_EntityCompareSamplesResultForwardRequired, total=False):
    max_mm: float
    rms_mm: float
    peak_index: int


class EntityCompareSamplesResultCoverageForwardItem(TypedDict):
    face_id: str
    matched_face_ids: List[str]
    status: Literal['one-to-one', 'one-to-many', 'many-to-one', 'unmatched', 'unknown']


class EntityCompareSamplesResultCoverage(TypedDict):
    forward: List[EntityCompareSamplesResultCoverageForwardItem]
    reverse: List[EntityCompareSamplesResultCoverageForwardItem]


class _EntityCompareSamplesResultPairsItemForwardRequired(TypedDict):
    sample_count: int
    status: Literal['unknown', 'exceeded', 'within']


class EntityCompareSamplesResultPairsItemForward(_EntityCompareSamplesResultPairsItemForwardRequired, total=False):
    max_mm: float
    rms_mm: float
    peak_index: int


class EntityCompareSamplesResultPairsItem(TypedDict):
    face_id: str
    other_face_id: str
    status: Literal['unknown', 'exceeded', 'within']
    forward: EntityCompareSamplesResultPairsItemForward
    reverse: EntityCompareSamplesResultPairsItemForward


class _EntityCompareSamplesResultRequired(TypedDict):
    ok: bool
    action: Literal['entity.compare-samples']


class EntityCompareSamplesResult(_EntityCompareSamplesResultRequired, total=False):
    document: DocumentState
    session_id: str
    warnings: List[DocumentCreateResultWarningsItem]
    error: DocumentCreateResultError
    other_document_id: str
    other_update_stamp: int
    configuration: str
    other_configuration: str
    face_ids: List[str]
    other_face_ids: List[str]
    tolerance_mm: float
    match_limit_mm: float
    coordinate_system: Literal['part-model']
    forward: EntityCompareSamplesResultForward
    reverse: EntityCompareSamplesResultForward
    status: Literal['unknown', 'exceeded', 'within']
    pair_by_index: bool
    report_pairs: bool
    analyze_coverage: bool
    coverage: EntityCompareSamplesResultCoverage
    pairs: List[EntityCompareSamplesResultPairsItem]


class FeatureRevolveCutParameters(TypedDict):
    sketch_id: str
    expected_profile_mm: List[float]
    axis_mm: List[float]
    angle_deg: Literal[90]


class _FeatureRevolveCutResultFeatureRequired(TypedDict):
    name: str
    type: Literal['RevCut']


class FeatureRevolveCutResultFeature(_FeatureRevolveCutResultFeatureRequired, total=False):
    feature_id: str


class FeatureRevolveCutResultEvidenceStock(TypedDict):
    hits: Literal[60]
    inside: List[int]


class FeatureRevolveCutResultEvidenceCut(TypedDict):
    hits: Literal[66]
    inside: List[int]


class FeatureRevolveCutResultEvidenceBefore(TypedDict):
    solid_body_count: Literal[1]
    volume_mm3: float
    surface_area_mm2: float
    centroid_mm: AssemblyAddComponentResultPlacementRequestedCenter


class FeatureRevolveCutResultEvidence(TypedDict):
    axis_matches: Literal[True]
    scope_same: List[int]
    scope_count: Literal[1]
    angle_rad: float
    rebuilt: Literal[True]
    stock: FeatureRevolveCutResultEvidenceStock
    cut: FeatureRevolveCutResultEvidenceCut
    before: FeatureRevolveCutResultEvidenceBefore
    after: FeatureRevolveCutResultEvidenceBefore


class _FeatureRevolveCutResultRequired(TypedDict):
    ok: bool
    action: Literal['feature.revolve-cut']
    sketch_id: str
    expected_profile_mm: List[float]
    axis_mm: List[float]
    angle_deg: Literal[90]
    mutation: FeatureSweepResultMutation
    cleanup_errors: List[DocumentCreateResultCleanupErrorsItem]
    native_execution_verified: bool
    full_acceptance_eligible: Literal[False]


class FeatureRevolveCutResult(_FeatureRevolveCutResultRequired, total=False):
    document: DocumentState
    session_id: str
    feature: FeatureRevolveCutResultFeature
    removed_mm3: float
    evidence: FeatureRevolveCutResultEvidence
    update_stamp: int
    error: DocumentCreateResultError


FeatureSetCutEndResultReferences = FeatureSetCutEndParametersReferences


FeatureFilletResultReferences = FeatureSetFilletRadiusParametersReferences


DocumentAnnotationFontResultFont = DocumentFontScopesResultFontsDimensions
