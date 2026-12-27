"""Check the portable skill examples without a daemon or user documents."""
from pathlib import Path
import re
import shlex
from unittest import TestCase

from swcli.cli import _typed_operation, build_parser
from swcli.operation_schemas import validate_operation_request


ROOT = Path(__file__).resolve().parents[1] / "src/swcli/skills/swcli"


def sections(path):
    """Anchor style used by the skill's plain Markdown headings."""
    text = path.read_text(encoding="utf-8")
    headings = list(re.finditer(r"^#{1,6} (.+)$", text, re.M))
    for index, match in enumerate(headings):
        anchor = re.sub(r"[^\w -]", "", match[1].lower().strip()).replace(" ", "-")
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        yield anchor, text[match.end():end]


class SkillWorkflows(TestCase):
    def test_bundled_relative_links_and_anchors(self):
        guides = {p.resolve(): dict(sections(p)) for p in ROOT.rglob("*.md")}
        for source in guides:
            links = re.findall(r"\]\(([^()\s]+)\)", source.read_text(encoding="utf-8"))
            for href in links:
                if "://" in href:
                    continue
                with self.subTest(source=source.name, link=href):
                    path, _, fragment = href.partition("#")
                    target = (source.parent / path).resolve() if path else source
                    self.assertIn(target, guides)
                    if fragment:
                        self.assertIn(fragment, guides[target].keys())

    def test_documented_assembly_checks_bind_to_the_same_session_and_schema(self):
        guide = dict(sections(ROOT / "references/usage.md"))
        parser = build_parser()
        requests = {}
        for topic in ("assess-assembly-coverage", "measure-a-selected-pair"):
            for code in re.findall(r"^```bash\n(.*?)^```", guide[topic], re.M | re.S):
                for line in code.replace("\\\n", " ").splitlines():
                    if not line.strip():
                        continue
                    binary, *args = shlex.split(line)
                    self.assertEqual(binary, "swcli")
                    parsed = parser.parse_args(args)
                    self.assertEqual(parsed.session, "review")
                    operation, params, as_json, doc, stamp, lease = _typed_operation(parsed)
                    self.assertTrue(as_json)
                    self.assertIsNone(lease)
                    validate_operation_request(
                        operation, params, document_id=doc, expected_update_stamp=stamp
                    )
                    self.assertNotIn(operation, requests)
                    requests[operation] = doc, stamp, params
        self.assertEqual(
            list(requests), ["document.open", "document.diagnose", "assembly.scan-preflight", "assembly.scan-solids"]
        )
        opened = requests["document.open"][2]
        self.assertTrue(opened["read_only"])
        self.assertEqual(opened["mode"], "resolved")
        self.assertTrue(opened["explain_load"])
        diagnose = requests["document.diagnose"]
        self.assertTrue(diagnose[2]["assembly_references"] and diagnose[2]["check_reference_files"])
        scan = requests["assembly.scan-solids"]
        self.assertEqual(diagnose[:2], scan[:2])
        self.assertEqual(diagnose[2]["reference_pair"], [scan[2]["fixed_component"], scan[2]["moving_component"]])
        self.assertEqual(requests["assembly.scan-preflight"][:2], scan[:2])
        self.assertTrue(scan[2]["selected_pair_only"] and scan[2]["snapshot_pose"])
        self.assertNotEqual(scan[2]["part_document_id"], scan[2]["moving_part_document_id"])
