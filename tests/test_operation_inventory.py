"""Keep the published inventory internally consistent against its release snapshot."""
import ast
from collections import Counter
from pathlib import Path
import re
import unittest

from swcli.operation_schemas import OPERATION_CATALOG

ROOT = Path(__file__).resolve().parents[1]


class InventoryTests(unittest.TestCase):
    def test_catalog_context_and_sdk(self):
        text = (ROOT / "docs/operations.zh-CN.md").read_text(encoding="utf-8")
        rows = [[x.strip() for x in line.split("|")[1:-1]]
                for line in text.splitlines() if line.startswith("| `")]
        names = [row[0].strip("`") for row in rows]
        self.assertCountEqual(names, OPERATION_CATALOG.keys())
        sdk = ast.parse((ROOT / "src/swcli/sdk/_generated.py").read_text(encoding="utf-8"))
        targets = [n.args[0].value for n in ast.walk(sdk) if isinstance(n, ast.Call)
                   and getattr(n.func, "attr", "") == "_execute"]
        self.assertCountEqual(names, targets)
        marks = {"required": "必", "optional": "可", "forbidden": "禁"}
        counts = Counter()
        for name, (_, mode, context, note, _, _) in zip(names, rows):
            spec = OPERATION_CATALOG[name].parameters["x-swcli-context"]
            self.assertEqual(context, "".join(marks[spec[k]] for k in (
                "document_id", "expected_update_stamp", "lease_id")), name)
            self.assertTrue(note, name)
            self.assertIn(mode, ("通用", "限定", "只读", "写入关闭"))
            counts[mode] += 1
        self.assertIn("| 合计 | " + " | ".join(str(counts[m]) for m in (
            "通用", "限定", "只读", "写入关闭")) + f" | {len(rows)} |", text)

    def test_native_evidence_counts_and_menu_totals(self):
        text = (ROOT / "docs/operations.zh-CN.md").read_text(encoding="utf-8")
        hits = Counter(line.split("|")[5].strip() for line in text.splitlines()
                       if line.startswith("| `"))
        self.assertEqual(hits, {"CLI": 31, "协议": 7, "CLI、协议": 15, "—": 159})
        menu = (ROOT / "docs/insert-menu.zh-CN.md").read_text(encoding="utf-8")
        totals = re.findall(r"^\| [^|]+ \| (\d+) / (\d+) \|", menu, re.MULTILINE)
        self.assertEqual(len(totals), 14)
        self.assertEqual([sum(map(int, values)) for values in zip(*totals)], [18, 160])
