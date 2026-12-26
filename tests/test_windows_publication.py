"""Competing writers at the actual render/export publication boundary."""
import struct
import tempfile
from pathlib import Path
from types import ModuleType
from unittest import TestCase, mock

from swcli.hosts import windows_documents as host
from tests.save_as_fixture import save_as_fixture


class PublicationTests(TestCase):
    def run_case(self, suffix, strict, overwrite):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / ("result." + suffix)
            doc = mock.Mock()
            doc.Extension.NeedsRebuild2 = 0
            description = dict(title="A", type=1, path="A.SLDPRT", modified=False, update_stamp=1)
            other = b"other output"

            def stage(path, data):
                Path(path).write_bytes(data)
                out.write_bytes(other)
                return True

            def save(path, version, options, data, extra, errors, warnings):
                errors.value = warnings.value = 0
                return stage(path, b"ISO-10303-21;")

            def render(path, width, height):
                return stage(path, b"BM" + bytes(16) + struct.pack("<ii", width, height))

            doc.SaveAs3.side_effect = save
            doc.SaveBMP.side_effect = render
            params = dict(app=mock.Mock(), document=doc, overwrite=overwrite)
            with (mock.patch.object(host.sys, "platform", "win32"),
                  mock.patch.dict("sys.modules", {name: ModuleType(name) for name in
                                  ("pythoncom", "win32com", "win32com.client")}),
                  mock.patch.object(host, "_describe_document", return_value=description),
                  mock.patch.object(host, "save_as3", side_effect=save_as_fixture)):
                if suffix == "bmp":
                    result = host.render_active_windows_document(str(out), fit=False, **params)
                    doc.SaveBMP.assert_called_once()
                else:
                    result = host.export_active_windows_document(str(out), strict=strict, **params)
                    doc.SaveAs3.assert_called_once()
            self.assertEqual(list(out.parent.iterdir()), [out])
            self.assertTrue(result["api_saved"])
            if overwrite:
                self.assertTrue(result["ok"], result)
                self.assertTrue(out.read_bytes().startswith(b"BM" if suffix == "bmp" else b"ISO-"))
            else:
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["error"]["type"], "OutputExists")
                self.assertNotIn("artifact", result)
                self.assertEqual(out.read_bytes(), other)

    def test_race_and_explicit_overwrite(self):
        for suffix, strict in (("bmp", False), ("step", False), ("stp", True)):
            for overwrite in (True, False):
                with self.subTest(suffix=suffix, strict=strict, overwrite=overwrite):
                    self.run_case(suffix, strict, overwrite)

    def test_existing_dangling_link_is_not_a_free_name(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "result.bmp"
            try:
                out.symlink_to("missing.bmp")
            except OSError:
                self.skipTest("no symlink support")
            with mock.patch.object(host.sys, "platform", "win32"):
                result = host.render_active_windows_document(str(out))
            self.assertEqual(result["error"]["type"], "OutputExists")
            self.assertTrue(out.is_symlink())
            self.assertFalse(out.exists())

    def test_windows_no_replace_does_not_fall_back(self):
        staged, target = mock.Mock(), mock.Mock()
        staged.rename.side_effect = FileExistsError
        with mock.patch.object(host.os, "name", "nt"), self.assertRaises(FileExistsError):
            host._publish_artifact(staged, target, False)
        staged.replace.assert_not_called()
