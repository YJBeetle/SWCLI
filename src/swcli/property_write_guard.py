"""Fail-closed text CAS guard; no native calls, coercion, refresh or repair."""

from typing import Mapping, Optional


def _text(value: object) -> bool:
    if type(value) is not str or "\0" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def validate_text_write_parameters(values: Mapping[str, object]) -> None:
    if values.get("expected_type") != "text" or not all(
        _text(values.get(key)) for key in ("name", "value", "expected_value")
    ):
        raise ValueError("text write guard requires expected_type=text and literal text CAS values")


def require_text_write(values: Mapping[str, object], before: Optional[dict]) -> None:
    """Check the same native snapshot used by Set2, including no-op requests.

    Absence preserves the existing direct property-set contract. The only new
    supported expectation is resolved, unlinked native text (30). This is not
    a conversion request and does not make the whole batch transactional.
    """
    if "expected_type" not in values:
        return
    validate_text_write_parameters(values)
    if (not isinstance(before, dict) or before.get("name") != values["name"]
            or before.get("type") != "text" or type(before.get("type_code")) is not int
            or before["type_code"] != 30 or before.get("linked") is not False
            or before.get("resolution") != "resolved" or before.get("was_resolved") is not True
            or not _text(before.get("raw_value")) or not _text(before.get("evaluated_value"))
            or before["raw_value"] != values["expected_value"]):
        raise ValueError("text write guard requires matching resolved unlinked native text (30)")
