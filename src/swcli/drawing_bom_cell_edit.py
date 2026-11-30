"""Offline preflight for a future single local BOM cell edit."""

from dataclasses import dataclass
import re


_LOCAL_TEXT = re.compile(r"[\w .,:()/+\-]{0,128}")
_USER_DEFINED_COLUMN = 0


@dataclass(frozen=True)
class CellWitness:
    """Native facts for the selected row and column at the guarded snapshot."""

    editable: bool
    row_hidden: bool
    column_hidden: bool
    merged: bool
    raw_text: str


def qualify_bom_cell(snapshot, *, table_name, row, column, expected_text, replacement, witness):
    """Refuse targets without evidence of a visible, unbound literal body cell."""
    if type(row) is not int or type(column) is not int or min(row, column) < 0:
        raise ValueError("BOM coordinates must be nonnegative integer indices")
    if (type(expected_text) is not str or type(replacement) is not str
            or _LOCAL_TEXT.fullmatch(expected_text) is None
            or _LOCAL_TEXT.fullmatch(replacement) is None):
        raise ValueError("BOM text must be a bounded plain literal")
    if len(snapshot) != 1 or not table_name or snapshot[0]["name"] != table_name:
        raise ValueError("BOM feature identity does not match the request")
    table = snapshot[0]
    if row >= len(table["rows"]) or column >= len(table["columns"]):
        raise ValueError("BOM coordinates are outside the observed table")
    target_row, target_column = table["rows"][row], table["columns"][column]
    if (target_row["index"] != row or target_column["index"] != column
            or len(target_row["cells"]) != len(table["columns"])):
        raise ValueError("BOM observation has inconsistent indices")
    if target_row["header"] is not False or not target_row["components"]:
        raise ValueError("BOM edit requires a component data row")
    if (type(target_column["native_type"]) is not int or target_column["native_type"] != _USER_DEFINED_COLUMN
            or target_column["custom_property"] != ""):
        raise ValueError("BOM column is generated or property-bound")
    if (witness.editable is not True or witness.row_hidden is not False
            or witness.column_hidden is not False or witness.merged is not False):
        raise ValueError("BOM cell must be explicitly editable, visible and unmerged")
    if witness.raw_text != expected_text or target_row["cells"][column] != expected_text:
        raise ValueError("BOM raw and displayed text no longer match the expected literal")
    return replacement != expected_text
