"""Verify the three-step public L-profile polygon reference batch on dedicated hosted Windows x64."""
import argparse
from pathlib import Path
import runpy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    gate = runpy.run_path(str(Path(__file__).with_name("verify-cli-batch.py")))
    return gate["run_host"](args.output, gate["drive_polygon_references"], "batch")


if __name__ == "__main__":
    raise SystemExit(main())
