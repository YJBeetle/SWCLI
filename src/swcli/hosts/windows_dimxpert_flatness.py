"""Read the native single-frame millimeter DimXpert flatness profile."""

from math import isclose, isfinite

from .windows import _com_value, _dispatch, _error
from .windows_dimxpert import _existing_dimxpert_part, _part_state
from .windows_document_preferences_guard import require_native_windows
from .windows_feature_inspection import _same

ACTION = "document.dimxpert-flatness"
FLATNESS_TYPE = 215
PLANE_TYPE = 1
GTOL_ANNOTATION_TYPE = 5
PMI_MM = 9


def checked(condition, message):
    if not condition:
        raise RuntimeError(message)


def _read_flatness(app, document, name):
    part = _existing_dimxpert_part(document, name)
    checked(part is not None, "expected an existing DimXpert Part")
    part = _dispatch(part)
    count = _com_value(part, "GetAnnotationCount")
    checked(type(count) is int and 0 < count <= 200, "unexpected DimXpert annotation count")
    rows = _com_value(part, "GetAnnotations")
    checked(isinstance(rows, (tuple, list)) and len(rows) == count, "unexpected DimXpert annotation array")
    candidates = []
    for raw in rows:
        annotation = _dispatch(raw)
        if _com_value(annotation, "Type") == FLATNESS_TYPE:
            candidates.append(annotation)
    checked(len(candidates) == 1, "expected exactly one DimXpert flatness annotation")
    annotation = candidates[0]
    annotation_name = _com_value(annotation, "Name")
    checked(type(annotation_name) is str and annotation_name, "flatness annotation has no native name")
    raw_feature = _com_value(annotation, "Feature")
    checked(raw_feature is not None, "flatness annotation is missing its feature")
    feature = _dispatch(raw_feature)
    feature_name = _com_value(feature, "Name")
    checked(type(feature_name) is str and feature_name, "flatness feature has no native name")
    checked(_com_value(feature, "Type") == PLANE_TYPE and _com_value(feature, "GetFaceCount") == 1,
            "expected flatness on one plane face")
    faces = _com_value(feature, "GetFaces")
    checked(isinstance(faces, (list, tuple)) and len(faces) == 1 and faces[0] is not None,
            "DimXpert feature face array does not contain one face")
    face = _dispatch(faces[0])
    checked(_com_value(_com_value(face, "GetSurface"), "IsPlane") is True, "associated face is not planar")

    # The official example uses the independent model annotation chain.
    matches = []
    item = _com_value(document, "GetFirstAnnotation2")
    for _ in range(200):
        if item is None:
            break
        item = _dispatch(item)
        if _com_value(item, "IsDimXpert") is True:
            model_name = _com_value(item, "GetDimXpertName")
            if model_name == annotation_name:
                matches.append(item)
        item = _com_value(item, "GetNext3")
    checked(item is None and len(matches) == 1, "matching model annotation is absent or ambiguous")
    model_annotation = matches[0]
    attached = _com_value(model_annotation, "GetAttachedEntities3")
    checked(_com_value(model_annotation, "GetType") == GTOL_ANNOTATION_TYPE
            and isinstance(attached, (list, tuple)) and attached
            and all(target is not None and _same(app, _dispatch(target), face) for target in attached),
            "model geometric tolerance does not attach to the same native face")
    pmi = _com_value(model_annotation, "GetPMIData")
    checked(pmi is not None, "flatness requires a model PMI frame")
    pmi = _dispatch(pmi)
    checked(_com_value(pmi, "GetFrameCount") == 1, "flatness requires one PMI frame")
    frame = _dispatch(pmi.GetFrameAtIndex(0))
    checked(_com_value(frame, "GetGtolBoxCount") == 1 and _com_value(frame, "GetGtolDatumCount") == 0,
            "flatness requires one PMI tolerance box and no frame datums")
    box = _dispatch(frame.GetGtolBoxAtIndex(0))
    magnitude = _com_value(box, "TolValue")
    tolerance = _com_value(annotation, "Tolerance")
    checked(type(magnitude) is float and isfinite(magnitude) and magnitude > 0
            and _com_value(box, "GetTolTypes") is None
            and _com_value(box, "Unit") == PMI_MM
            and type(tolerance) is float and isfinite(tolerance) and tolerance > 0
            and isclose(magnitude, tolerance, rel_tol=1e-12)
            and _com_value(_dispatch(document.GetUserUnit(0)), "GetConversionFactor") == 1000.0,
            "expected matching native and PMI flatness values in a millimeter document")
    return {"annotation_name": annotation_name, "annotation_type": FLATNESS_TYPE,
            "feature_name": feature_name, "feature_type": PLANE_TYPE, "tolerance_mm": magnitude}


def read_dimxpert_flatness_windows(*, app, document):
    result = {"ok": False, "action": ACTION}
    try:
        require_native_windows()
        checked(_com_value(app, "RevisionNumber") == "33.5.0",
                "flatness discovery requires native Windows SOLIDWORKS 2025 SP5")
        kind = _com_value(document, "GetType")
        checked(type(kind) is int and kind == 1, "flatness discovery requires a part document")
        state = _part_state(document)
        flatness = _read_flatness(app, document, state[0])
        checked(_part_state(document) == state, "flatness discovery changed the part state")
        result.update(ok=True, configuration=state[0], flatness=flatness)
    except Exception as exc:
        result["error"] = _error(exc)
    return result
