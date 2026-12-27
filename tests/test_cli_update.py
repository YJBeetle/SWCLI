"""No network, package writes or daemon lifecycle calls."""
import contextlib
from email.message import Message
import io
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from swcli import updater as u
from swcli.cli import main


class UpdateTests(unittest.TestCase):
    def setUp(self):
        current = patch.object(u, "__version__", "1.2.9")
        current.start()
        self.addCleanup(current.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.urls: dict[str, bytes] = {}
        self.name = "swcli-1.2.10-py3-none-any.whl"
        self.target = self.assets("1.2.10")
        self.original = self.assets("1.2.9")
        self.urls[u.API + "latest"] = self.urls[u.API + "tags/v1.2.10"]
        network = patch.object(u, "fetch", side_effect=lambda url, limit: self.urls[url])
        self.fetch = network.start()
        self.addCleanup(network.stop)

    def assets(self, number, **changes):
        tag = "v" + number
        name = "swcli-" + number + "-py3-none-any.whl"
        files = {name: b"fixture"}
        proof = dict(repository=u.REPO, tag=tag, version=number, prerelease=False, native_verified=True,
                     packages={name: u.digest(files[name])})
        proof.update(changes)
        files["provenance.json"] = json.dumps(proof).encode()
        files["SHA256SUMS"] = "".join(u.digest(b) + "  " + n + "\n" for n, b in files.items()).encode()
        info = dict(tag_name=tag, prerelease=False, draft=False, assets=[])
        for filename, data in files.items():
            self.urls[u.DOWNLOAD + tag + "/" + filename] = data
            info["assets"].append(dict(name=filename, size=len(data), digest="sha256:" + u.digest(data)))
        self.urls[u.API + "tags/" + tag] = json.dumps(info).encode()
        return info

    def cli(self, *args, rc=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["update", "--json", *args]), rc)
        return json.loads(out.getvalue())

    def offline_args(self):
        folder = self.root / "安装包"
        report = self.cli("--download-dir", str(folder))
        self.assertEqual((report["status"], report["from_version"], report["target"]),
                         ("downloaded", "1.2.9", "1.2.10"))
        self.fetch.reset_mock()
        self.fetch.side_effect = AssertionError("an offline update tried to use GitHub")
        return ["--offline", str(folder), "--version", "1.2.10", "--sums-sha256", *report["sums_sha256"]]

    def test_download_for_another_client_pins_both_official_manifests(self):
        self.assets("1.1.0")
        folder = self.root / "transfer"
        args = ["--from-version", "1.1.0", "--version", "1.2.10", "--download-dir", str(folder)]
        with patch.object(u, "installation") as installed, patch.object(u, "idle") as idle:
            result = self.cli(*args)
            self.assertEqual(result["current"], "1.2.9")
            self.assertEqual(result["from_version"], "1.1.0")
            for number, pin in zip(["1.1.0", "1.2.10"], result["sums_sha256"]):
                files = folder / ("v" + number)
                self.assertEqual(len(list(files.iterdir())), 3)
                for path in files.iterdir():
                    self.assertEqual(path.read_bytes(), self.urls[u.DOWNLOAD + "v" + number + "/" + path.name])
                self.assertEqual(pin, u.digest((files / "SHA256SUMS").read_bytes()))
            marker = folder / "v1.1.0" / "SHA256SUMS"
            marker.write_bytes(b"existing")
            self.assertIn("new directory", self.cli(*args, rc=1)["error"])
            self.assertEqual(marker.read_bytes(), b"existing")
            installed.assert_not_called()
            idle.assert_not_called()

    def test_download_checks_source_and_target_before_creating_directory(self):
        folder = self.root / "transfer"
        self.cli("--from-version", "beta", "--download-dir", str(folder), rc=1)
        self.fetch.assert_not_called()
        self.cli("--from-version", "1.2.11", "--download-dir", str(folder), rc=1)
        self.assets("1.2.10", native_verified=False)
        self.cli("--version", "1.2.10", "--download-dir", str(folder), rc=1)
        self.assertFalse(folder.exists())

    def test_invalid_modes_do_not_fall_back_to_network(self):
        for args in (["--from-version", "1.2.8"], ["--sums-sha256", "x", "x"],
                     ["--offline", "dir", "--version", "1.2.10"], ["--offline", "dir", "--sums-sha256", "x", "x"],
                     ["--download-dir", "out", "--yes"], ["--download-dir", "out", "--check"],
                     ["--download-dir", "out", "--offline", "dir", "--version", "1.2.10", "--sums-sha256", "x", "x"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
                main(["update", *args])
            self.assertEqual(e.exception.code, 2)
        self.fetch.assert_not_called()

    def test_offline_check_and_install_with_no_network_and_no_reread_of_source(self):
        args = self.offline_args()
        with patch.object(u, "installation") as installed, patch.object(u, "idle") as idle:
            for check in ([], ["--check"]):
                report = self.cli(*args, *check)
                self.assertTrue(report["offline"])
                self.assertEqual((report["status"], report["sha256"]), ("available", u.digest(b"fixture")))
            installed.assert_not_called()
            idle.assert_not_called()
        target = Path(args[1]) / "v1.2.10" / self.name

        def change_after_verification():
            target.write_bytes(b"replaced")
            return self.root

        def verify_verified_file(path, *unused):
            self.assertEqual(path.read_bytes(), b"fixture")

        with patch.object(u, "installation", side_effect=change_after_verification), patch.object(u, "idle") as idle, \
                patch.object(u, "verify", side_effect=verify_verified_file) as verify, \
                patch.object(u, "stage", return_value=[]):
            self.assertEqual(self.cli(*args, "--yes")["status"], "updated")
            self.assertEqual(idle.call_count, 2)
            self.assertEqual(verify.call_count, 2)
        self.assertFalse((self.root / ".swcli-update.lock").exists())
        self.fetch.assert_not_called()

    def test_offline_refuses_bad_pins_wrong_version_and_corrupt_files_before_install(self):
        args = self.offline_args()
        with patch.object(u, "installation") as installed:
            for index, value in ((3, "1.2.8"), (3, "1.2.9"), (3, "1.2.11"), (3, "../other"),
                                 (-2, "0" * 64), (-1, "1" * 64), (-1, "invalid")):
                bad = args.copy()
                bad[index] = value
                with self.subTest(index=index, value=value):
                    self.cli(*bad, "--yes", rc=1)
            for path in Path(args[1]).glob("*/*"):
                original = path.read_bytes()
                with self.subTest(name=path.name):
                    path.write_bytes(b"tampered")
                    self.cli(*args, "--yes", rc=1)
                    path.unlink()
                    self.cli(*args, "--yes", rc=1)
                    path.write_bytes(original)
            installed.assert_not_called()
        self.fetch.assert_not_called()

    def test_offline_refuses_false_provenance_and_oversized_manifest_even_with_matching_pin(self):
        args = self.offline_args()
        folder = Path(args[1]) / "v1.2.10"
        manifest = folder / "SHA256SUMS"
        proof = folder / "provenance.json"
        proof.write_bytes(proof.read_bytes().replace(b"true", b"false"))
        manifest.write_bytes((u.digest(proof.read_bytes()) + "  provenance.json\\n").encode("ascii"))
        args[-1] = u.digest(manifest.read_bytes())
        self.assertIn("provenance", self.cli(*args, rc=1)["error"])
        manifest.write_bytes(b"0" * 16385)
        args[-1] = u.digest(manifest.read_bytes())
        self.assertIn("file size", self.cli(*args, rc=1)["error"])

    def test_offline_refuses_nonregular_inputs_and_cleans_up_on_busy_endpoint(self):
        args = self.offline_args()
        with patch.object(u, "installation", return_value=self.root), \
                patch.object(u, "idle", side_effect=[None, u.UpdateError("busy")]), \
                patch.object(u, "verify"), patch.object(u, "stage", return_value=[]):
            self.assertEqual(self.cli(*args, "--yes", rc=1)["error"], "busy")
            self.assertFalse((self.root / ".swcli-update.lock").exists())
        wheel = Path(args[1]) / "v1.2.10" / self.name
        wheel.unlink()
        wheel.mkdir()
        self.assertIn("regular", self.cli(*args, "--yes", rc=1)["error"])
        self.fetch.assert_not_called()

    def test_default_and_check_never_apply(self):
        with patch.object(u, "apply") as apply:
            self.assertEqual(self.cli()["status"], "available")
            self.assertEqual(self.cli("--check", "--version", "1.2.10")["target"], "1.2.10")
            self.assertEqual(self.cli("--yes", "--version", "1.2.9")["status"], "current")
            self.assets("1.2.8")
            self.assertIn("Downgrade", self.cli("--yes", "--version", "1.2.8", rc=1)["error"])
            apply.assert_not_called()

    def test_invalid_versions_never_reach_network(self):
        for value in ("", "latest", "1.0", "1.0.0rc1", "../../x", "1.01.0", "v1.0.0"):
            self.cli("--version", value, rc=1)
        self.fetch.assert_not_called()

    def test_network_and_metadata_failures(self):
        for data in (b"bad", b"{}", b"null", b'{"tag_name":123}', b'{"tag_name":"v1.2.10","draft":true}'):
            self.urls[u.API + "latest"] = data
            self.cli("--yes", rc=1)

    def test_metadata_errors_report_stage_without_echoing_network_details(self):
        private = "https://example.invalid/?key=private /private/path"
        # Python 3.9 only initializes the response closer when fp is supplied.
        failure = HTTPError(private, 503, private, Message(), io.BytesIO())
        self.addCleanup(failure.close)
        for exc, reason in ((socket.timeout(private), "timed out"),
                            (URLError(TimeoutError(private)), "timed out"),
                            (failure, "HTTP 503"),
                            (OSError(private), "OSError")):
            with self.subTest(reason=reason):
                self.fetch.side_effect = exc
                error = self.cli("--check", rc=1)["error"]
                self.assertIn("latest release metadata", error)
                self.assertIn(reason, error)
                self.assertNotIn("private", error)
                self.assertIn("release metadata v1.2.10",
                              self.cli("--version", "1.2.10", rc=1)["error"])

    def test_asset_timeout_names_version_and_file_before_package_switch(self):
        for number in ("1.2.9", "1.2.10"):
            for name in ("SHA256SUMS", "provenance.json", f"swcli-{number}-py3-none-any.whl"):
                def response(url, limit):
                    if url == u.DOWNLOAD + "v" + number + "/" + name:
                        raise URLError(socket.timeout("https://example.invalid/?key=private"))
                    return self.urls[url]

                self.fetch.side_effect = response
                with self.subTest(number=number, name=name), patch.object(u, "idle"), \
                        patch.object(u, "installation", return_value=self.root), patch.object(u, "stage") as stage:
                    error = self.cli("--yes", rc=1)["error"]
                    self.assertEqual(error, f"Download timed out for v{number} {name}")
                    stage.assert_not_called()
                    self.assertFalse(list(self.root.iterdir()))

    def test_digest_manifest_and_native_proof_required(self):
        for change in (dict(native_verified=False), dict(repository="fork"), dict(version="1.2.8"),
                       dict(packages={self.name: "bad"}), dict(prerelease=True)):
            info = self.assets("1.2.10", **change)
            with self.assertRaises(u.UpdateError):
                u.wheel(info, self.root)
        info = self.assets("1.2.10")
        info["assets"].append(info["assets"][0])
        with self.assertRaises(u.UpdateError):
            u.wheel(info, self.root)
        self.urls[u.DOWNLOAD + "v1.2.10/" + self.name] = b"corrupt"
        with self.assertRaisesRegex(u.UpdateError, "digest"):
            u.wheel(self.target, self.root)
        self.assertFalse(list(self.root.iterdir()))

    def test_active_or_uncertain_local_endpoint_blocks_install(self):
        with patch.object(u.socket, "create_connection") as connect:
            connect.side_effect = [ConnectionRefusedError(), contextlib.nullcontext()]
            with self.assertRaisesRegex(u.UpdateError, "in use"):
                u.idle("localhost:20001")
            connect.side_effect = socket.timeout()
            with self.assertRaises(socket.timeout):
                u.idle(u.DEFAULT_ENDPOINT)

    def test_idle_checks_selected_loopback_address_even_on_default_port(self):
        default = u.parse_endpoint(u.DEFAULT_ENDPOINT)
        for selected in (("127.0.0.2", 20123), ("127.0.0.2", default[1]), ("::1", 20123)):
            with self.subTest(selected=selected), patch.object(u.socket, "create_connection") as connect:
                endpoint = "%s:%s" % selected
                connect.side_effect = [ConnectionRefusedError(), contextlib.nullcontext()]
                with self.assertRaisesRegex(u.UpdateError, "in use"):
                    u.idle(endpoint)
                self.assertEqual([c.args[0] for c in connect.call_args_list], [default, selected])
                connect.side_effect = [ConnectionRefusedError(), socket.timeout()]
                with self.assertRaises(socket.timeout):
                    u.idle(endpoint)

    def test_idle_never_probes_remote_or_duplicates_default(self):
        for endpoint in ("localhost:18495", "0.0.0.0:18495", "remote:20123", "192.0.2.1:20123"):
            with self.subTest(endpoint=endpoint), patch.object(u.socket, "create_connection",
                                                          side_effect=ConnectionRefusedError) as connect:
                u.idle(endpoint)
                connect.assert_called_once_with(u.parse_endpoint(u.DEFAULT_ENDPOINT), timeout=6)

    def test_editable_and_wrong_interpreter_rejected(self):
        dist = Mock(version="1.2.9")
        dist.locate_file.return_value = self.root
        with patch.object(u.metadata, "distribution", return_value=dist):
            for editable in (True, False):
                dist.read_text.side_effect = [json.dumps({"dir_info": {"editable": editable}}), "pip"]
                with self.assertRaises(u.UpdateError):
                    u.installation()

    def attempt(self, outcomes, rc=0, idle_effect=None, missing=False):
        active = self.root / "swcli"
        active.mkdir()
        (active / "original").touch()
        old = self.root / "old-info"
        old.mkdir()
        new = self.root / "new"
        new.mkdir()
        (new / "updated").touch()
        moves = [(active, self.root / "backup"), (old, self.root / "old-backup"), (new, active)]
        if missing:
            moves.append((self.root / "missing", self.root / "new-info"))
        with patch.object(u, "installation", return_value=self.root), \
                patch.object(u, "idle", side_effect=idle_effect) as idle, \
                patch.object(u, "verify", side_effect=outcomes) as verify, \
                patch.object(u, "stage", return_value=moves):
            report = self.cli("--yes", rc=rc)
            self.assertEqual(idle.call_count, 2)
            self.assertEqual([c.args[2] for c in verify.call_args_list],
                             ["1.2.9", "1.2.10", "1.2.9"][:len(outcomes)] if not missing else ["1.2.9"]*2)
            return report

    def test_verified_install(self):
        result = self.attempt([None, None])
        self.assertEqual(result["status"], "updated")
        self.assertTrue((self.root / "swcli/updated").exists())
        self.assertEqual(result["sha256"], u.digest(b"fixture"))
        self.assertFalse((self.root / ".swcli-update.lock").exists())

    def test_restore_and_report(self):
        result = self.attempt([None, u.UpdateError("failed check"), None], rc=1)
        self.assertEqual(result["rollback"], "verified")
        self.assertTrue((self.root / "swcli/original").exists())
        self.assertTrue((self.root / "old-info").is_dir())

    def test_partial_swap_restores_both_directories(self):
        result = self.attempt([None, None], rc=1, missing=True)
        self.assertEqual(result["rollback"], "verified")
        self.assertTrue((self.root / "swcli/original").exists())
        self.assertTrue((self.root / "old-info").is_dir())

    def test_preserve_recovery_wheel_when_both_fail(self):
        result = self.attempt([None, u.UpdateError("failure"), u.UpdateError("restore")], rc=1)
        self.assertEqual(result["rollback"], "failed")
        self.assertEqual(Path(result["recovery_wheel"]).read_bytes(), b"fixture")

    def test_second_idle_check_catches_daemon_start_during_download(self):
        result = self.attempt([None], rc=1, idle_effect=[None, u.UpdateError("busy")])
        self.assertEqual(result["error"], "busy")
        self.assertTrue((self.root / "swcli/original").exists())

    def test_existing_lock_never_removed(self):
        lock = self.root / ".swcli-update.lock"
        lock.mkdir()
        with patch.object(u, "installation", return_value=self.root), patch.object(u, "idle"):
            self.assertIn("lock exists", self.cli("--yes", rc=1)["error"])
        self.assertTrue(lock.exists())

    def test_stage_keeps_real_launcher_records_and_canonical_download_url(self):
        lock = self.root / "lock"
        old = self.root / "swcli-1.2.9.dist-info"
        old.mkdir()
        staged = lock / "stage/lib"
        new = staged / "swcli-1.2.10.dist-info"
        new.mkdir(parents=True)
        package = staged / "swcli"
        package.mkdir()
        (package / "__init__.py").write_bytes(b"new")
        target = lock / self.name
        with u.zipfile.ZipFile(target, "w") as z:
            z.writestr("swcli/__init__.py", b"new")
        scripts = self.root / "scripts"
        scripts.mkdir()
        ext = ".exe" if u.os.name == "nt" else ""
        names = ["swcli" + ext, "swcli-tray" + ext]
        for name in names:
            (scripts / name).touch()
        for info, prefix in [(old, "../root/scripts"), (new, "../../bin")]:
            (info / "entry_points.txt").write_bytes(b"entry points")
            (info / "RECORD").write_text("".join(prefix + "/" + name + ",,\n" for name in names)
                                         + info.name + "/direct_url.json,,\n")
        (new / "direct_url.json").write_text('{"url":"file:///tmp"}')
        with patch.object(u, "python"):
            # A custom script installation missing its launchers must fail before switching.
            with self.assertRaisesRegex(u.UpdateError, "Missing installed launcher"):
                u.stage(target, lock, self.root, "1.2.10")
            (old / "RECORD").write_text("".join("../" + self.root.name + "/scripts/" + n + ",,\n" for n in names))
            moves = u.stage(target, lock, self.root, "1.2.10")
            self.assertEqual(len(moves), 4)
            self.assertIn("../" + self.root.name + "/scripts/", (new / "RECORD").read_text())
            self.assertEqual(json.loads((new / "direct_url.json").read_text())["url"],
                             u.DOWNLOAD + "v1.2.10/" + self.name)
            (new / "entry_points.txt").write_bytes(b"changed")
            with self.assertRaisesRegex(u.UpdateError, "Launchers changed"):
                u.stage(target, lock, self.root, "1.2.10")
