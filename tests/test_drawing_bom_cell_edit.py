from dataclasses import replace
import unittest

from swcli.drawing_bom_cell_edit import CellWitness, qualify_bom_cell


class DrawingBomCellEditTests(unittest.TestCase):
    def setUp(self):
        # Column types and bindings observed in the Windows 33.5.0 gate.
        self.table = {
            "name": "BOM1",
            "columns": [
                {"index": index, "native_type": kind, "custom_property": binding}
                for index, (kind, binding) in enumerate(((202, ""), (201, ""), (0, "Description"), (203, "")))
            ],
            "rows": [
                {"index": 0, "header": True, "components": [], "cells": ["ITEM", "PART", "DESCRIPTION", "QTY"]},
                {"index": 1, "header": False, "components": [{"name": "part-1"}], "cells": ["1", "part", "", "1"]},
            ],
        }
        self.witness = CellWitness(True, False, False, False, "")

    def qualify(self, **overrides):
        arguments = dict(table_name="BOM1", row=1, column=2, expected_text="", replacement="Local note",
                         witness=self.witness)
        return qualify_bom_cell([self.table], **(arguments | overrides))

    def test_all_native_standard_columns_reject_writes(self):
        for column in range(4):
            with self.subTest(column=column), self.assertRaisesRegex(ValueError, "generated or property-bound"):
                self.qualify(column=column)

    def test_unbound_literal_data_cell_and_noop(self):
        self.table["columns"][2]["custom_property"] = ""
        self.assertTrue(self.qualify())
        self.assertFalse(self.qualify(replacement=""))

    def test_rejects_ambiguous_or_stale_witness(self):
        self.table["columns"][2]["custom_property"] = ""
        for overrides in (
            {"witness": replace(self.witness, editable=False)},
            {"witness": replace(self.witness, row_hidden=True)},
            {"witness": replace(self.witness, column_hidden=True)},
            {"witness": replace(self.witness, merged=True)},
            {"witness": replace(self.witness, raw_text='$PRP:"Description"')},
            {"replacement": '$PRP:"Description"'},
            {"expected_text": "stale"},
            {"table_name": "other"},
            {"row": 0}, {"row": True}, {"column": -1}, {"column": 4},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.qualify(**overrides)
