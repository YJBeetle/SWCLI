"""Hosted public plate trials at both inclusive blind-depth limits."""
import argparse
import importlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

sizes = importlib.import_module("verify-public-plate-sizes")


def cases():
    # Change only depth from the three 10 mm size controls.
    fixtures = sizes.cases()
    for route, depth in (("cli", 1), ("sdk", 50), ("mcp", 1)):
        fixtures[route]["depth_mm"] = depth
    return fixtures


class DepthClients(sizes.PlateClients):
    def refusals(self, parameters):
        yield from super().refusals(parameters)
        yield "too-thin", dict(parameters, depth_mm=0.99), "depth_mm must be at least 1"
        yield "too-deep", dict(parameters, depth_mm=50.01), "depth_mm must be at most 50"


def scenario(root, endpoint, session, cli):
    return sizes.scenario(root, endpoint, session, cli, plan=cases, clients=DepthClients)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    host = importlib.import_module("verify-cli-batch")
    raise SystemExit(host.run_host(parser.parse_args().output, scenario, "public"))
