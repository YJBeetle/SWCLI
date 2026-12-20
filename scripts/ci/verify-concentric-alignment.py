"""Create private concentric controls or resolve the saved references in a new owned CAD."""
import argparse
from functools import partial
import importlib.util
from pathlib import Path
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generate", action="store_true")
    mode.add_argument("--reopen", type=Path, metavar="WRITER_ROOT")
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cad-image", required=True, type=Path)
    args = parser.parse_args(argv)
    if (args.reopen is None) != (args.manifest_sha256 is None):
        parser.error("--reopen requires --manifest-sha256 and --generate does not take it")
    image = args.cad_image.resolve(strict=True)
    library = image.with_name("swconst.tlb")
    if image.name.casefold() != "sldworks.exe" or not image.is_file() or not library.is_file():
        parser.error("expected the installed SOLIDWORKS executable and adjacent swconst.tlb")

    scripts = Path(__file__).resolve().parent
    sys.path.insert(0, str(scripts))
    from gate_support import concentric_alignment as alignment

    scenario = alignment.writer
    if args.reopen is not None:
        root = args.reopen.resolve(strict=True)
        alignment.load_controls(root, args.manifest_sha256)
        if root in args.output.resolve().parents:
            parser.error("the reader output must be outside the writer root")
        scenario = partial(alignment.reader, writer_root=root, digest=args.manifest_sha256)

    spec = importlib.util.spec_from_file_location("owned_runner", scripts/"verify-circle-position.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    args.output.mkdir()
    output = args.output.resolve(strict=True)
    rc = runner.run(output, library, image, scenario=scenario,
                    label="concentric-writer" if args.generate else "concentric-reader")
    if rc == 0 and args.generate:
        print("manifest_sha256=" + alignment.seal(output))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
