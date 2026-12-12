"""One owned hosted Windows daemon, three public capsule depth transports."""

import argparse
import importlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gate_support.assembly_target_public_plan import durable
from gate_support.public_capsule_depth import run


def scenario(root, endpoint, session, cli):
    client = importlib.import_module("verify-public-next").Clients(root, endpoint, session, cli)
    try:
        return run(client, root)
    finally:
        try:
            client.stdio.close()
        finally:
            durable(root / "mcp-info.json", client.stdio.info)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    host = importlib.import_module("verify-cli-batch")
    raise SystemExit(host.run_host(args.output, scenario, "public-depth"))
