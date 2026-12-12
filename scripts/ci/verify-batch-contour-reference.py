"""Verify a public capsule batch using the installed wheel on dedicated Windows x64."""
import argparse
import importlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support import batch_contour_reference

host = importlib.import_module("verify-cli-batch")


def scenario(root, endpoint, session, cli):
    return host.drive(root, endpoint, session, cli, model=True, profile_gate=batch_contour_reference)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    return host.run_host(parser.parse_args().output, scenario, "batch", cleanup_batch=True)


if __name__ == "__main__":
    raise SystemExit(main())
