from contextlib import redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

from swcli.cli import main


class PreviewOutputTests(unittest.TestCase):
    def invoke(self, command, result, *flags):
        output = StringIO()
        args = [*command, "--document", "d-abcdef", "--if-update-stamp", "7",
                "--lease", "l-123456789abc", *flags]
        with patch("swcli.cli.call_daemon", return_value=dict(success=result["ok"], result=result)), redirect_stdout(output):
            self.assertEqual(main(args), 0 if result["ok"] else 1)
        return output.getvalue()

    def test_volume_even_when_net_zero_and_explicit_prepare(self):
        plan = dict(configuration="Default", scope="all-configurations",
                    changes=[dict(name="depth", expected='"depth"=10', value=12)])
        result = dict(action="document.preview-variables", ok=True, added_mm3=2, removed_mm3=2,
                      net_mm3=0, intersection_mm3=10)
        cmd = ["document", "preview-variables", "--plan"]
        text = self.invoke([*cmd, json.dumps(plan)], result)
        self.assertIn("added 2 removed 2 net 0 intersection 10", text)
        self.assertNotIn("Preview ID", text)
        prepared = [*cmd, json.dumps(dict(plan, prepare_apply=True))]
        token = "pv-" + "a"*32
        result.update(preview_id=token)
        self.assertIn(token, self.invoke(prepared, result))
        self.assertEqual(json.loads(self.invoke(prepared, result, "--json")), result)
        self.assertNotIn(token, self.invoke(prepared, dict(result, ok=False)))
        apply = ["document", "apply-variables", "--plan", json.dumps(dict(plan, preview_id=token))]
        text = self.invoke(apply, dict(action="document.apply-variables", ok=True))
        self.assertIn("Applied in memory", text)
        self.assertNotIn(token, text)
