"""Hosted x64 trial of bounded plate dimensions on three fresh blank parts."""
import argparse
from copy import deepcopy
import importlib
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gate_support.assembly_target_public_plan import durable, require
from gate_support.public_next_trace import verify_edits
from gate_support.public_plate import exercise

public = importlib.import_module("verify-public-next")
OP = "feature.two-hole-plate"


def plate(width, height, *holes):
    return dict(plane="front", depth_mm=10, lower_left_mm=dict(x=-width/2, y=-height/2),
                upper_right_mm=dict(x=width/2, y=height/2),
                holes=[dict(center_mm=dict(x=x, y=y), radius_mm=r) for x, y, r in holes])


def cases():
    return {
        "cli": plate(40, 20, (12, 0, 3), (-12, 0, 3)),
        "sdk": plate(57.5, 32, (15, 6, 4.5), (-9, -5, 2.5)),
        "mcp": plate(30, 50, (0, 14, 5), (0, -10, 4)),
    }


class PlateClients(public.Clients):
    def sdk(self, label, operation, parameters, **context):
        require(operation == OP, "unexpected SDK operation")
        request_id = str(uuid.uuid4())
        args = dict(operation=OP, session_id=self.session, parameters=parameters, request_id=request_id, **context)
        durable(self.root / (label + ".intent.json"), dict(surface="sdk", arguments=args))
        reply = self.client.feature.two_hole_plate(request_id=request_id, **parameters, **context)
        durable(self.root / (label + ".json"), dict(reply.raw))
        require(reply.ok and not reply.replayed, "SDK plate rejected or replayed")
        self.surfaces.add("sdk")
        return reply.result

    def refusals(self, parameters):
        for control, y, message in (("web", -0.5, "hole walls must be separated"),
                                    ("edge", 19.5, "hole must clear every plate edge")):
            bad = deepcopy(parameters)
            bad["holes"][0]["center_mm"]["y"] = y
            yield control, bad, message

    def mcp(self, label, operation, parameters, **context):
        require(operation == OP, "unexpected MCP operation")
        target = ["--document", context["document_id"]]
        before = self.cli("control-before", "document", "inspect", *target)["document"]
        for control, bad, message in self.refusals(parameters):
            rid = str(uuid.uuid4())
            arguments = dict(operation=OP, parameters=bad, session_id=self.session, request_id=rid, **context)
            durable(self.root / (control + ".intent.json"), arguments)
            body, presentation = self.stdio.call("execute", arguments)
            durable(self.root / (control + ".json"), body)
            durable(self.root / (control + ".mcp.json"), presentation)
            require(body["request_id"] == rid and body["success"] is False and presentation["isError"] is True
                    and "result" not in body and body["error"]["code"] == "ValueError"
                    and body["error"]["message"].startswith(message), "unexpected geometry refusal")
            require(self.cli(control + "-after", "document", "inspect", *target)["document"] == before,
                    "rejected plate changed document")
        return super().mcp(label, operation, parameters, **context)


def scenario(root, endpoint, session, cli, *, plan=cases, clients=PlateClients):
    require(cli("catalog-before", "document", "list")["count"] == 0, "initial documents")
    client = clients(root, endpoint, session, cli)
    try:
        results = []
        for route, params in plan().items():
            item = exercise(client, root, route, params)
            results.append(dict(item, dimensions=params))
        require(client.surfaces == {"sdk", "mcp"} and len({item["sha256"] for item in results}) == 3,
                "missing client evidence or identical saved parts")
        require(cli("catalog-after", "document", "list")["count"] == 0, "documents remain")
        return dict(cases=results, native_edits=verify_edits(root, "plate"))
    finally:
        try:
            client.stdio.close()
        finally:
            durable(root / "mcp-info.json", client.stdio.info)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    host = importlib.import_module("verify-cli-batch")
    raise SystemExit(host.run_host(parser.parse_args().output, scenario, "public"))
