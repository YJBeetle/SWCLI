"""Decode independent SOLIDWORKS file-load masks without inferring reference health."""

from .entity_contracts import _object

# SW 2025 SP5 swconst.tlb, swFileLoadError_e and swFileLoadWarning_e.
# The two masks overlap. Preserve even legacy names and all unrecognized bits.
_ERRORS = (
    "swGenericError", "swFileNotFoundError", "swIdMatchError", "swReadOnlyWarn",
    "swSharingViolationWarn", "swDrawingANSIUpdateWarn", "swSheetScaleUpdateWarn",
    "swNeedsRegenWarn", "swBasePartNotLoadedWarn", "swFileAlreadyOpenWarn",
    "swInvalidFileTypeError", "swDrawingsOnlyRapidDraftWarn", "swViewOnlyRestrictions",
    "swFutureVersion", "swViewMissingReferencedConfig", "swDrawingSFSymbolConvertWarn",
    "swFileWithSameTitleAlreadyOpen", "swLiquidMachineDoc", "swLowResourcesError",
    "swNoDisplayData", "swAddinInteruptError", "swFileRequiresRepairError",
    "swFileCriticalDataRepairError", "swApplicationBusy", "swConnectedIsOffline",
)
_WARNINGS = tuple("swFileLoadWarning_" + name for name in (
    "IdMismatch", "ReadOnly", "SharingViolation", "DrawingANSIUpdate", "SheetScaleUpdate",
    "NeedsRegen", "BasePartNotLoaded", "AlreadyOpen", "DrawingsOnlyRapidDraft",
    "ViewOnlyRestrictions", "ViewMissingReferencedConfig", "DrawingSFSymbolConvert",
    "RevolveDimTolerance", "ModelOutOfDate", "DimensionsReferencedIncorrectlyToModels",
    "ComponentMissingReferencedConfig", "InvisibleDoc_LinkedDesignTableUpdateFail",
    "MissingDesignTable", "AutomaticRepair", "CriticalDataRepair", "MissingExternalReferences",
))

_BITS = {"type": "integer", "minimum": 0, "maximum": 0xFFFFFFFF}
LOAD_DIAGNOSTICS = _object({
    "errors": {"type": "array", "items": {"type": "string", "enum": list(_ERRORS)}},
    "warnings": {"type": "array", "items": {"type": "string", "enum": list(_WARNINGS)}},
    "unknown_error_bits": _BITS,
    "unknown_warning_bits": _BITS,
    "references_checked": {"const": False},
})


def _decode(value, names):
    if type(value) is not int or not -(1 << 31) <= value <= 0xFFFFFFFF:
        raise ValueError("expected a 32-bit file load mask")
    bits = value & 0xFFFFFFFF
    return [name for i, name in enumerate(names) if bits & (1 << i)], bits & ~((1 << len(names)) - 1)


def explain(errors, warnings):
    error_names, error_bits = _decode(errors, _ERRORS)
    warning_names, warning_bits = _decode(warnings, _WARNINGS)
    return dict(errors=error_names, warnings=warning_names, unknown_error_bits=error_bits,
                unknown_warning_bits=warning_bits, references_checked=False)


def format_masks(errors, warnings):
    info = explain(errors, warnings)
    for field, raw in (("error", errors), ("warning", warnings)):
        labels = info[field + "s"]
        if info["unknown_" + field + "_bits"]:
            labels.append(f"unknown=0x{info['unknown_' + field + '_bits']:08x}")
        yield f"Load {field}s {raw} " + (", ".join(labels) or "(none)")
