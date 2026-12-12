"""Exercise installed public clients on generated, disposable Windows fixtures."""
import argparse
import importlib
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gate_support.assembly_target_public_plan import digest, durable, require
from gate_support.public_next_trace import verify_edits
from gate_support.unit_public_transports import MCPStdio
from swcli.sdk import Client


class Clients:
    def __init__(self, root, endpoint, session, cli):
        self.root, self.session, self.cli = root, session, cli
        address = "%s:%d" % endpoint
        self.client = Client(endpoint=address, session_id=session, timeout_seconds=120)
        self.stdio = MCPStdio(address, session, root)
        self.surfaces = set()

    def _request(self, label, surface, operation, parameters, context):
        arguments = dict(operation=operation, parameters=parameters, session_id=self.session, **context)
        durable(self.root / (label + ".intent.json"), dict(surface=surface, arguments=arguments))
        if surface == "sdk":
            body = dict(self.client.execute(operation, parameters, **context).raw)
        else:
            body, presentation = self.stdio.call("execute", arguments)
            durable(self.root / (label + ".mcp.json"), presentation)
        durable(self.root / (label + ".json"), body)
        require(body["success"] is True and not body.get("replayed") and body["result"]["ok"] is True,
                f"{label}: {body.get('error')}")
        self.surfaces.add(surface)
        return body["result"]

    def sdk(self, label, operation, parameters, **context):
        return self._request(label, "sdk", operation, parameters, context)

    def mcp(self, label, operation, parameters, **context):
        return self._request(label, "mcp", operation, parameters, context)


def scenario(root, endpoint, session, cli):
    name = root.name.removeprefix("public-")
    require(name in ("circle", "contour", "drawing", "plate", "constraints"), "unknown scenario")
    probe = importlib.import_module("gate_support.public_" + name)
    if name == "drawing":
        fixture = root.parent / "drawing-fixture" / "drawing-3.SLDDRW"
        require(fixture.is_file() and not fixture.is_symlink(), "missing generated drawing")
        copied = Path(shutil.copyfile(fixture, root / fixture.name))
        require(digest(fixture) == digest(copied), "drawing copy differs")
    require(cli("catalog-before", "document", "list")["count"] == 0, "initial documents")
    client = Clients(root, endpoint, session, cli)
    try:
        result = probe.run(client, root)
        require(client.surfaces == {"sdk", "mcp"} and result, "missing public surface evidence")
        require(cli("catalog-after", "document", "list")["count"] == 0, "documents remain")
        result["native_edits"] = verify_edits(root, name)
        return result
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
    raise SystemExit(host.run_host(args.output, scenario, "public"))
