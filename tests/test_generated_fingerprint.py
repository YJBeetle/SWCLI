"""Fingerprint consistency for the generated assembly and drawing paths."""
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.daemon.pose_generation import fingerprint
from swcli.daemon import pose_generation, view_generation
import test_pose_reopen_public as reopening


class GeneratedFingerprintTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve()/"part.SLDPRT"
        self.path.write_bytes(b"original")

    def test_windows_projection_and_stable_return_shape(self):
        info = self.path.stat()
        held = SimpleNamespace(st_dev=info.st_dev, st_ino=info.st_ino, st_size=info.st_size,
                               st_mtime_ns=info.st_mtime_ns, st_nlink=1,
                               st_ctime_ns=info.st_ctime_ns + 1, st_mode=info.st_mode ^ 0o111)
        with mock.patch("os.fstat", return_value=held) as calls:
            self.assertEqual(view_generation.fingerprint(self.path),
                             (self.path, info.st_dev, info.st_ino, info.st_mtime_ns, sha256(b"original").hexdigest()))
        self.assertEqual(calls.call_count, 2)
        self.assertEqual(*calls.call_args_list)

    def test_handle_mismatch_before_or_after_read(self):
        info = self.path.stat()
        for key in ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_nlink"):
            bad = SimpleNamespace()
            for field in ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_nlink", "st_mode"):
                setattr(bad, field, getattr(info, field) + int(key == field))
            bad.st_file_attributes = 0
            for responses in ([bad], [info, bad]):
                with self.subTest(key=key, call=len(responses)), mock.patch("os.fstat", side_effect=responses):
                    with self.assertRaises(ValueError):
                        fingerprint(self.path)

    def test_path_rechecked_while_stream_is_open(self):
        original = pose_generation._path_identity
        with self.path.open("rb") as stream:
            def observe(path):
                dev, ino, size, mtime = original(path)
                self.assertFalse(stream.closed)
                return dev, ino + int(stream.tell() > 0), size, mtime

            with mock.patch.object(Path, "open", return_value=stream), \
                    mock.patch.object(pose_generation, "_path_identity", observe):
                with self.assertRaisesRegex(ValueError, "during reading"):
                    fingerprint(self.path)

    def test_short_or_growing_read(self):
        with self.path.open("rb") as stream:
            for value in (b"origina", b"original!"):
                reader = mock.MagicMock()
                reader.__enter__.return_value = reader
                reader.fileno.return_value = stream.fileno()
                reader.read.return_value = value
                with mock.patch.object(Path, "open", return_value=reader):
                    with self.assertRaisesRegex(ValueError, "during reading"):
                        fingerprint(self.path)
                reader.read.assert_called_once_with(9)

    def test_identical_replacement_before_setter_or_during_postcheck(self):
        for index in (0, 1):
            for at in (1, 2, 3, 4):
                with self.subTest(index=index, at=at):
                    fixture = reopening.ReopenTests()
                    try:
                        fixture.setUp()
                        fixture.rebind()
                        token = fixture.fx.call()["snapshot_id"]
                        target = fixture.paths[index]
                        replacement = target.with_name("other" + target.suffix)
                        replacement.write_bytes(target.read_bytes())
                        info = target.stat()
                        os.utime(replacement, ns=(info.st_atime_ns, info.st_mtime_ns))
                        self.assertNotEqual(replacement.stat().st_ino, info.st_ino)
                        original = Path.open
                        reads = 0

                        def swap(path, *args, **kwargs):
                            nonlocal reads
                            if path == target:
                                reads += 1
                                if reads == at:
                                    os.replace(replacement, target)
                            return original(path, *args, **kwargs)

                        with mock.patch.object(Path, "open", swap):
                            result = fixture.fx.call(token)
                        self.assertEqual(reads, at)
                        self.assertFalse(result["ok"])
                        self.assertIs(result["mutation"]["attempted"], at == 4)
                        self.assertIs(result["mutation"]["may_have_changed"], at == 4)
                        self.assertEqual(fixture.fx.asm.EditRebuild3.call_count, int(at == 4))
                    finally:
                        fixture.doCleanups()
