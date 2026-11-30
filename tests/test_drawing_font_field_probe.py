"""Portable tests of the isolated drawing font experiment and its stop rules."""

from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci.gate_support import drawing_font_field_probe as probe
from swcli.document_font_scopes import FONT_SCOPES, GENERAL_TABLE_STANDARD_STYLE
from swcli.font_snapshot import FONT_MEMBERS, font_snapshot


def start_snapshot(scope):
    native = {FONT_MEMBERS[key]: value for key, value in GENERAL_TABLE_STANDARD_STYLE.items()}
    native.update(TypeFaceName="Century Gothic", CharHeight=0.0035, CharHeightInPts=13,
                  IsHeightSpecifiedInPts=False)
    local = dict(native, TypeFaceName="Courier New", CharHeight=0.004323594835069444,
                 CharHeightInPts=20, IsHeightSpecifiedInPts=True)
    witness = dict(identity={"name": "inheriting object plus local override"}, local=local,
                   inherited=[native] if scope == "linear" else [native, native])
    if scope == "linear":
        witness["display"] = {"face": "Century Gothic", "height_m": 0.0035}
    legacy = {key: font_snapshot(native) for key in FONT_SCOPES}
    return dict(raw=native, legacy=legacy, protected={"legacy": {key: native for key in legacy},
                                                     "neighbors": {"other": native}}, witness=witness)


class MockHosts:
    def __init__(self, scope, failure):
        self.snap = start_snapshot(scope)
        self.starting = self.snap
        self.failure = failure
        self.hosts = []
        self.calls = []
        self.saved_snapshot = None

    def __call__(self, scope, journal, phase, paths):
        host = MockHost(self, journal, phase, paths)
        self.hosts.append(host)
        return host


class MockHost:
    def __init__(self, group, journal, phase, paths):
        self.group, self.journal, self.phase, self.paths = group, journal, phase, paths
        self.dirty = False
        self.ended = False

    def start(self):
        pid = 123 if self.phase == "writer" else 456
        self.info = self.journal.data["hosts"][self.phase] = dict(pid=pid, owned=True, exit_confirmed=False,
                                                                 revision="33.5.0", visible=False)

    def open(self, path, *, read_only):
        self.path, self.read_only = path, read_only
        self.journal.data["open"][self.phase] = dict(ok=True, read_only=read_only, api_errors=0,
                                                     api_warnings=2 if read_only else 0)
        self.journal.data.setdefault("open_state", {})[self.phase] = dict(
            self.state(read_only=read_only), active=True, view_only=False, detailing=False)
        if read_only:
            self.group.snap = deepcopy(self.group.saved_snapshot)
            if self.group.failure == "persisted-style":
                self.group.snap["witness"]["inherited"][0]["Bold"] = False

    def observe(self):
        return self.group.snap["raw"].copy(), deepcopy(self.group.snap)

    def qualify(self, snapshot):
        pass

    def state(self, *, read_only):
        if self.read_only and not read_only:
            raise probe.ReadOnly("actually read only")
        return dict(modified=self.dirty, path=str(self.path), stamp=103, read_only=read_only, rebuild=0)

    def check(self, expected, *, read_only):
        assert expected == self.state(read_only=read_only)

    def assign(self, buffer, member, value):
        self.group.calls.append(("assign", member, value))
        buffer[member] = value
        if self.group.failure == "aliased-buffer":
            self.group.snap["raw"]["Bold"] = True

    def raw_font(self, buffer):
        return buffer

    def set_format(self, pair, buffer):
        self.group.calls.append(("setter", pair))
        if self.group.failure == "setter-and-cleanup":
            raise RuntimeError("the original setter failure")
        newer = deepcopy(self.group.snap)
        newer["raw"] = dict(buffer)
        field = next(key for key, value in buffer.items() if value != self.group.snap["raw"][key])
        if field == "CharHeightInPts":
            newer["raw"].update(CharHeight=0.0059, IsHeightSpecifiedInPts=True)
        witness = newer["witness"]
        witness["inherited"] = [newer["raw"].copy() for _ in witness["inherited"]]
        if "display" in witness:
            if field == "CharHeight":
                witness["display"]["height_m"] = buffer[field]
            elif field == "CharHeightInPts":
                witness["display"]["height_m"] = 0.00595
        if self.group.failure == "local":
            witness["local"]["Italic"] = True
        if self.group.failure == "active-size":
            newer["raw"]["CharHeight"] = 0.0037
        if self.group.failure == "protected":
            newer["protected"]["neighbors"]["other"]["Underline"] = True
        self.group.snap = newer
        return True

    def mark_dirty(self):
        assert not self.read_only
        self.group.calls.append(("dirty",))
        self.dirty = True

    def save_as(self, path, receipt):
        self.group.calls.append(("save",))
        if self.group.failure == "save":
            receipt.update(api_saved=False, save_errors=128, save_warnings=0)
            raise RuntimeError("SaveAs3 failed")
        self.group.saved_snapshot = deepcopy(self.group.snap)
        self.path = path
        self.dirty = False
        path.write_bytes(b"saved test copy" * 100)
        receipt.update(save_attempted=True, api_saved=True, save_errors=0, save_warnings=0)

    def cleanup(self):
        self.ended = True
        if self.group.failure == "setter-and-cleanup":
            self.journal.clean("cleanup-writer", self.failed_cleanup)
            return
        self.info["exit_confirmed"] = True

    @staticmethod
    def failed_cleanup():
        raise RuntimeError("later cleanup failure")


class FontFieldProbeTests(unittest.TestCase):
    def run_probe(self, scope, field, failure=None):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed = root / "synthetic.SLDDRW"
            seed.write_bytes(b"untouched synthetic seed")
            group = MockHosts(scope, failure)
            sealed = {"cas": {"legacy": group.snap["legacy"], "scope": font_snapshot(group.snap["raw"])}}
            with patch.dict(probe.SEED_SHA256, {scope: probe.digest(seed)}):
                record = probe.run_case(root / "output", scope, field, seed, sealed, group, {"test": True})
            self.assertEqual(seed.read_bytes(), b"untouched synthetic seed")
            self.assertTrue(all(host.ended for host in group.hosts))
            return record, group

    def test_every_case_uses_one_detached_write_and_independent_read_only_reopen(self):
        for scope in probe.PAIRS:
            for field in probe.FIELDS:
                with self.subTest(scope=scope, field=field):
                    r, group = self.run_probe(scope, field)
                    self.assertTrue(r["success"], r.get("failure"))
                    target = probe.FIELDS[field] / 1000.0 if field == "height_mm" else probe.FIELDS[field]
                    self.assertEqual(group.calls, [("assign", FONT_MEMBERS[field], target),
                                                   ("setter", probe.PAIRS[scope]), ("dirty",), ("save",)])
                    self.assertEqual(r["calls"], {"assignment": 1, "setter": 1, "save_flag": 1, "save": 1})
                    self.assertTrue(group.hosts[1].read_only)
                    self.assertEqual(set(r["controls"]), {"legacy_cas", "scope_cas", "stale_stamp", "same_value", "same_target", "read_only"})
                    self.assertTrue(all(item["mutation_calls"] == 0 for item in r["controls"].values()))
                    if field == "height_points":
                        self.assertFalse(r["buffer"]["IsHeightSpecifiedInPts"])
                        self.assertTrue(r["frames"]["reopened_read_only"]["raw"]["IsHeightSpecifiedInPts"])

    def test_early_stop_keeps_first_failure_and_attempted_write_count(self):
        cases = (
            ("aliased-buffer", "assign-buffer", 0, 0),
            ("setter-and-cleanup", "set-document-default", 1, 0),
            ("local", "set-document-default", 1, 0),
            ("active-size", "set-document-default", 1, 0),
            ("protected", "set-document-default", 1, 0),
            ("save", "save-as", 1, 1),
            ("persisted-style", "open-independent-reader", 1, 1),
        )
        for problem, phase, setters, saves in cases:
            with self.subTest(problem=problem):
                r, _ = self.run_probe("linear", "bold", problem)
                self.assertFalse(r["success"])
                self.assertEqual(r["failure"]["stage"], phase)
                self.assertEqual((r["calls"]["setter"], r["calls"]["save"]), (setters, saves))
                if problem == "setter-and-cleanup":
                    self.assertEqual(r["failure"]["message"], "the original setter failure")
                    self.assertEqual(r["cleanup_errors"][0]["message"], "later cleanup failure")
                if problem == "save":
                    self.assertEqual(r["save"], dict(api_saved=False, save_errors=128, save_warnings=0))

    def test_offline_audit_detects_wrong_worker_exit_and_forged_saved_inheritance(self):
        script = Path(__file__).resolve().parents[1] / "scripts/ci/audit-drawing-font-field-probe.py"
        spec = spec_from_file_location("drawing_font_probe_audit", script)
        audit = module_from_spec(spec)
        spec.loader.exec_module(audit)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed = root / "seed.SLDDRW"
            seed.write_bytes(b"fixture")
            group = MockHosts("linear", None)
            sealed = {"cas": {"legacy": group.snap["legacy"], "scope": font_snapshot(group.snap["raw"])}}
            out = root / "output"
            with patch.dict(probe.SEED_SHA256, {"linear": probe.digest(seed)}), \
                    patch.dict(audit.probe.SEED_SHA256, {"linear": probe.digest(seed)}):
                report = probe.run_case(out, "linear", "height_points", seed, sealed, group, {"test": True})
                self.assertTrue(audit.audit(out, 0)["ok"])
                self.assertFalse(audit.audit(out, 1)["ok"])
                report["frames"]["reopened_read_only"]["witness"]["inherited"][0]["IsHeightSpecifiedInPts"] = False
                (out / "report.json").write_text(json.dumps(report))
                rejected = audit.audit(out, 0)
                self.assertFalse(rejected["ok"])
                self.assertIn("Inheriting object", rejected["audit_error"])

    def test_inactive_numeral_is_not_an_active_point_match(self):
        snapshot = start_snapshot("linear")
        old = probe.font_snapshot(snapshot["raw"])
        self.assertEqual(old["height_points"], 13)
        self.assertFalse(probe.font_requested_value_matches(old, "height_points", 13))
        self.assertFalse(probe.exact({"count": 1}, {"count": True}))


if __name__ == "__main__":
    unittest.main()
