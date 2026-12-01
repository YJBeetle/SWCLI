"""Read existing DimXpert feature types from the active part configuration."""

import sys

from .native_trace import native_call
from .windows import _com_value, _dispatch, _error

ACTION = "document.dimxpert-features"
# Indexed PROPERTYGET from the SOLIDWORKS 2025 SP5 installed type library.
MANAGER_DISPID = 195
PROPERTYGET = 2


def _part_state(document):
    configuration = _com_value(_com_value(document, "ConfigurationManager"), "ActiveConfiguration")
    name = _com_value(configuration, "Name")
    stamp = _com_value(document, "GetUpdateStamp")
    dirty = _com_value(document, "GetSaveFlag")
    if type(name) is not str or not name or type(stamp) is not int or type(dirty) is not bool:
        raise RuntimeError("DimXpert requires observable configuration and document state")
    return name, stamp, dirty


def _existing_dimxpert_part(document, configuration):
    extension = _com_value(document, "Extension")
    manager = native_call(
        "read", "IModelDocExtension.DimXpertManager",
        lambda: extension._oleobj_.Invoke(MANAGER_DISPID, 0, PROPERTYGET, True, configuration, False),
    )
    return None if manager is None else _com_value(_dispatch(manager), "DimXpertPart")


def read_dimxpert_features_windows(*, app, document):
    result = {"ok": False, "action": ACTION}
    try:
        if sys.platform != "win32" or _com_value(app, "RevisionNumber") != "33.5.0":
            raise ValueError("DimXpert feature discovery requires native Windows SOLIDWORKS 2025 SP5")
        kind = _com_value(document, "GetType")
        if type(kind) is not int or kind != 1:
            raise ValueError("DimXpert feature discovery requires a part document")
        state = _part_state(document)
        part = _existing_dimxpert_part(document, state[0])
        types = []
        if part is not None:
            part = _dispatch(part)
            count = _com_value(part, "GetFeatureCount")
            if type(count) is not int or count < 0:
                raise RuntimeError("DimXpert feature count is invalid")
            features = _com_value(part, "GetFeatures")
            if features is None:
                features = ()
            if not isinstance(features, (list, tuple)) or len(features) != count:
                raise RuntimeError("DimXpert feature array does not match the feature count")
            for raw_feature in features:
                feature_type = _com_value(_dispatch(raw_feature), "Type")
                if type(feature_type) is not int:
                    raise RuntimeError("DimXpert feature type is invalid")
                types.append(feature_type)
        if _part_state(document) != state:
            raise RuntimeError("DimXpert feature discovery changed the part state")
        result.update(ok=True, configuration=state[0], dimxpert_part_present=part is not None,
                      feature_types=types)
    except Exception as exc:
        result["error"] = _error(exc)
    return result
