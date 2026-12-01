"""Four scoped defaults and finite native document font writes."""

import ctypes
import sys
from functools import lru_cache
from pathlib import Path

from ..document_font_scopes import (
    FONT_SCOPES, GENERAL_TABLE_FONT_SCOPE, GENERAL_TABLE_SCOPE, GENERAL_TABLE_RELATED_PREFERENCES,
    LINEAR_DIMENSION_TEXT_PARTS, LINEAR_FONT_SCOPE, LINEAR_SCOPE, NATIVE_FONT_WRITE_PROFILES,
    validate_font_scopes, validate_font_edit,
)
from ..font_snapshot import (FONT_MEMBERS, font_snapshot, font_requested_value_matches,
                             font_native_normalizations)
from .native_trace import native_call
from .windows import _com_value, _error, _discover_com_registration
from .windows_custom_properties import _require_writable, _state, _verify_metadata_state
from .windows_document_annotations import _edit_context, _verify_context, _writable_context
from .windows_feature_inspection import _same


class DocumentFontScopeConflict(RuntimeError):
    """Any field in any observed font scope changed before the mutation."""


class DocumentFontScopeNotCalibrated(RuntimeError):
    """The selected scope/runtime/revision is outside the audited native profile."""


def read_font_constants(pythoncom, path, *, include_linear=False, include_general_table=False,
                        general_table_write=False, linear_write=False, linear_height=False):
    """Resolve symbolic IDs from the official swconst type library, never guess."""
    wanted = {name for pair in FONT_SCOPES.values() for name in pair}
    if include_linear or linear_write:
        wanted.update(LINEAR_FONT_SCOPE)
    if linear_write:
        wanted.update(("swDisplayDimension", "swHorLinearDimension"))
    if linear_height:
        wanted.update(LINEAR_DIMENSION_TEXT_PARTS)
        wanted.update(GENERAL_TABLE_RELATED_PREFERENCES)
    if include_general_table or general_table_write:
        wanted.update(GENERAL_TABLE_FONT_SCOPE)
    if general_table_write:
        wanted.update(GENERAL_TABLE_RELATED_PREFERENCES)
        wanted.add("swTableAnnotation_General")
    found = {}
    library = pythoncom.LoadTypeLib(str(path))
    for index in range(library.GetTypeInfoCount()):
        info = library.GetTypeInfo(index)
        attributes = info.GetTypeAttr()
        if attributes.typekind != pythoncom.TKIND_ENUM:
            continue
        for offset in range(attributes.cVars):
            descriptor = info.GetVarDesc(offset)
            name = info.GetDocumentation(descriptor[0])[0]
            if name in wanted:
                if name in found or type(descriptor.value) is not int:
                    raise RuntimeError("duplicate or unreadable official font enum")
                found[name] = descriptor.value
    if found.keys() != wanted:
        raise RuntimeError("official swconst type library lacks required font enums")
    return found


@lru_cache(maxsize=6)
def _installed_constants(*, include_linear=False, include_general_table=False,
                         general_table_write=False, linear_write=False, linear_height=False):
    import pythoncom
    import winreg
    registration = _discover_com_registration(winreg)
    executable = registration.get("local_server")
    if not executable or registration.get("local_server_exists") is not True:
        raise RuntimeError("registered SOLIDWORKS installation is unavailable")
    library = Path(executable).parent / "swconst.tlb"
    if not library.is_file():
        raise RuntimeError("registered SOLIDWORKS swconst.tlb is unavailable")
    return read_font_constants(pythoncom, library, include_linear=include_linear,
                               include_general_table=include_general_table, general_table_write=general_table_write,
                               linear_write=linear_write, linear_height=linear_height)


def _read_member(font, member):
    def read():
        value = getattr(font, member)
        return value() if callable(value) else value
    return native_call("document-font-scopes", "ITextFormat." + member + ".get", read)


def _read_font(extension, constants, binding, label):
    preference, option = binding
    obj = native_call("document-font-scopes", "IModelDocExtension.GetUserPreferenceTextFormat",
                      lambda: extension.GetUserPreferenceTextFormat(constants[preference], constants[option]))
    if obj is None:
        raise RuntimeError("native font scope unavailable: " + label)
    native = {member: _read_member(obj, member) for member in FONT_MEMBERS.values()}
    return obj, font_snapshot(native), native


def _read_fonts(document, constants):
    extension = _com_value(document, "Extension")
    objects, fonts, native = {}, {}, {}
    for scope, binding in FONT_SCOPES.items():
        objects[scope], fonts[scope], native[scope] = _read_font(extension, constants, binding, scope)
    return objects, fonts, native


def _other_foreground_snapshot(app, document, foreground):
    if foreground is None or _same(app, document, foreground):
        return None
    access = (_com_value(foreground, "IsOpenedReadOnly"), _com_value(foreground, "IsOpenedViewOnly"))
    if any(type(value) is not bool for value in access):
        raise RuntimeError("foreground document access is unreadable")
    return {
        "state": _state(foreground),
        "identity": (_com_value(foreground, "GetPathName"), _com_value(foreground, "GetTitle")),
        "edit": _edit_context(foreground), "access": access,
    }


def _verify_other_foreground(app, foreground, snapshot):
    if snapshot is None:
        return
    identity = (_com_value(foreground, "GetPathName"), _com_value(foreground, "GetTitle"))
    if identity != snapshot["identity"]:
        raise RuntimeError("foreground document identity changed during font operation")
    if _state(foreground) != snapshot["state"]:
        raise RuntimeError("foreground document state changed during font operation")
    access = (_com_value(foreground, "IsOpenedReadOnly"), _com_value(foreground, "IsOpenedViewOnly"))
    if access != snapshot["access"]:
        raise RuntimeError("foreground document access changed during font operation")
    _verify_context(app, foreground, snapshot["edit"])


def _verify_identity(app, document, foreground, edit, state, identity, foreground_snapshot, *, changed=False):
    if (_com_value(document, "GetPathName"), _com_value(document, "GetTitle")) != identity:
        raise RuntimeError("document font operation changed document identity")
    _verify_context(app, document, edit)
    _verify_metadata_state(app, document, state, foreground, changed=changed)
    _verify_other_foreground(app, foreground, foreground_snapshot)


def _general_table_read_access(document):
    access = tuple(_com_value(document, member) for member in
                   ("IsOpenedReadOnly", "IsOpenedViewOnly", "IsDetailingMode"))
    if any(type(flag) is not bool for flag in access) or any(access[1:]):
        raise DocumentFontScopeNotCalibrated(
            "General table font read requires a standard drawing outside view-only and Detailing mode")
    return access


def read_document_font_scopes_windows(*, app, document, include_linear=False, include_general_table=False):
    result = {"ok": False, "action": "document.font-scopes"}
    try:
        foreground, edit, state = _com_value(app, "ActiveDoc"), _edit_context(document), _state(document)
        identity = (_com_value(document, "GetPathName"), _com_value(document, "GetTitle"))
        foreground_snapshot = _other_foreground_snapshot(app, document, foreground)
        if include_linear and (not _native_windows_runtime() or _com_value(app, "RevisionNumber") != "33.5.0"
                               or _com_value(document, "GetType") != 3):
            raise DocumentFontScopeNotCalibrated("Linear font read requires a native Windows 33.5.0 drawing")
        if include_general_table and (not _native_windows_runtime() or _com_value(app, "RevisionNumber") != "33.5.0"
                                      or state[0] != 3):
            raise DocumentFontScopeNotCalibrated("General table font read requires a native Windows 33.5.0 drawing")
        access = _general_table_read_access(document) if include_general_table else None
        options = {name: True for name, enabled in (("include_linear", include_linear),
                                                   ("include_general_table", include_general_table)) if enabled}
        constants = _installed_constants(**options)
        _, fonts, _ = _read_fonts(document, constants)
        observed = {"fonts": fonts}
        if include_linear:
            _, observed["linear"], _ = _read_font(_com_value(document, "Extension"), constants, LINEAR_FONT_SCOPE, "linear")
        if include_general_table:
            _, observed["general_table"], _ = _read_font(
                _com_value(document, "Extension"), constants, GENERAL_TABLE_FONT_SCOPE, "general_table")
        _verify_identity(app, document, foreground, edit, state, identity, foreground_snapshot)
        if include_general_table and _general_table_read_access(document) != access:
            raise RuntimeError("drawing access changed during the General table font read")
        result.update(ok=True, **observed)
    except Exception as exc:
        result["error"] = _error(exc)
    return result


def _native_windows_runtime():
    # Same Wine export probe used by windows_tray; unknown loading fails closed.
    if sys.platform != "win32":
        return False
    try:
        return getattr(ctypes.WinDLL("ntdll"), "wine_get_version", None) is None
    except (AttributeError, OSError):
        return False


def _profile_supported(app, document, scope, field):
    profile = NATIVE_FONT_WRITE_PROFILES.get(scope)
    if profile is None or field not in profile["fields"] or not _native_windows_runtime():
        return False
    try:
        revision = _com_value(app, "RevisionNumber")
        kind = _com_value(document, "GetType")
    except Exception:
        return False
    return (type(revision) is str and revision == profile["solidworks_revision"]
            and type(kind) is int and kind in profile["document_types"])


def set_document_font_scope_windows(*, app, document, scope, field, value, expected_fonts,
                                    expected_general_table=None, expected_linear=None,
                                    expected_update_stamp=None, check_binding=None):
    """Write only the finite, audited native profile; preserve all normal guards."""
    result = {"ok": False, "action": "document.font-scope-set",
              "mutation": {"attempted": False, "may_have_changed": False}}
    try:
        validate_font_edit(scope, field, value, expected_fonts, expected_general_table,
                           expected_linear=expected_linear)
        if scope in (GENERAL_TABLE_SCOPE, LINEAR_SCOPE):
            result.update(scope=scope, field=field)
        _require_writable(document)
        if not _profile_supported(app, document, scope, field):
            raise DocumentFontScopeNotCalibrated(
                "font scope/field is not calibrated for this runtime, SOLIDWORKS revision and document type")
        if scope == GENERAL_TABLE_SCOPE:
            from .windows_general_table_font import apply_general_table_font
            return apply_general_table_font(app, document, field, value, expected_fonts, expected_general_table,
                                            expected_update_stamp, check_binding, result)
        if scope == LINEAR_SCOPE:
            from .windows_linear_dimension_font import apply_linear_font
            return apply_linear_font(app, document, field, value, expected_fonts, expected_linear,
                                         expected_update_stamp, check_binding, result)
        return _apply_document_font_scope(app=app, document=document, scope=scope, field=field,
                                         value=value, expected_fonts=expected_fonts)
    except Exception as exc:
        result["error"] = _error(exc)
    return result


def _apply_document_font_scope(*, app, document, scope, field, value, expected_fonts):
    """Guarded implementation; caller MUST use the normal guarded dispatcher.

    The public caller additionally checks its finite profile. Assignment may mutate a live
    object, so the partial-mutation receipt starts before the first assignment.
    """
    result = {"ok": False, "action": "document.font-scope-set",
              "mutation": {"attempted": False, "may_have_changed": False}}
    try:
        validate_font_edit(scope, field, value, expected_fonts)
        foreground, edit = _com_value(app, "ActiveDoc"), _edit_context(document)
        _require_writable(document)
        state = _state(document)
        identity = (_com_value(document, "GetPathName"), _com_value(document, "GetTitle"))
        foreground_snapshot = _other_foreground_snapshot(app, document, foreground)
        constants = _installed_constants()
        _verify_identity(app, document, foreground, edit, state, identity, foreground_snapshot)
        objects, before, native_before = _read_fonts(document, constants)
        result.update(scope=scope, field=field, before=before)
        if before != expected_fonts:
            raise DocumentFontScopeConflict("document font scopes no longer match the complete expected snapshot")
        _verify_identity(app, document, foreground, edit, state, identity, foreground_snapshot)
        if font_requested_value_matches(before[scope], field, value):
            result.update(ok=True, changed=False, fonts=before)
            return result
        if not _writable_context(app, edit):
            raise ValueError("font editing requires a normal sheet or no active model sketch")
        member = FONT_MEMBERS[field]
        native_value = value / 1000.0 if field == "height_mm" else value
        _require_writable(document)
        _verify_identity(app, document, foreground, edit, state, identity, foreground_snapshot)
        result["mutation"] = {"attempted": True, "may_have_changed": True}
        native_call("document-font-scopes", "ITextFormat." + member + ".set",
                    lambda: setattr(objects[scope], member, native_value))
        _require_writable(document)
        property_state = _state(document)
        if (property_state[0], property_state[3]) != (state[0], state[3]):
            raise RuntimeError("font property assignment changed the document configuration")
        _verify_identity(app, document, foreground, edit, property_state, identity, foreground_snapshot)
        preference, option = FONT_SCOPES[scope]
        returned = native_call("document-font-scopes", "IModelDocExtension.SetUserPreferenceTextFormat",
                               lambda: document.Extension.SetUserPreferenceTextFormat(
                                   constants[preference], constants[option], objects[scope]))
        if returned is not True:
            raise RuntimeError("native font scope setter did not return success")
        post = _state(document)
        _, after, native_after = _read_fonts(document, constants)
        result["observed_fonts"] = after
        _verify_identity(app, document, foreground, edit, post, identity, foreground_snapshot)
        if not font_requested_value_matches(after[scope], field, value):
            raise RuntimeError("native font scope did not read back the requested value and mode")
        font_native_normalizations(native_before[scope], native_after[scope], member)
        if any(native_after[key] != native_before[key] for key in FONT_SCOPES if key != scope):
            raise RuntimeError("native font setter changed an unrequested scope")
        _require_writable(document)
        _verify_identity(app, document, foreground, edit, state, identity, foreground_snapshot, changed=True)
        post = _state(document)
        _, final, native_final = _read_fonts(document, constants)
        if final != after or native_final != native_after:
            raise RuntimeError("font scopes changed while marking the document for saving")
        _verify_identity(app, document, foreground, edit, post, identity, foreground_snapshot)
        result.update(ok=True, changed=True, fonts=after)
    except Exception as exc:
        result["error"] = _error(exc)
    return result


def _calibrate_set_document_font_scope(*, app, document, scope, field, value, expected_fonts):
    """Private candidate probe; protocol cannot select this path or bypass CAS."""
    return _apply_document_font_scope(app=app, document=document, scope=scope, field=field,
                                     value=value, expected_fonts=expected_fonts)
