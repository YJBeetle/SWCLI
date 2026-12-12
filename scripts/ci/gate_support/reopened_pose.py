"""Private generated-only trial. No token, model or transform input from the caller."""
from hashlib import sha256
from secrets import token_bytes

from swcli.hosts import windows_assembly_mates as mates
from swcli.hosts import windows_assembly_pose as native
from swcli.hosts.native_trace import native_call
from swcli.hosts.windows_assembly_target_observation import require

from .component_move import move_once
from .concentric_fixture import run_pairs

CASE = "reopened-pose"
NAMES = ("cylinder-1", "cylinder-2")


class Tickets:
    """Per-execution authority. A live ticket is consumed before the first native attempt."""
    def __init__(self, authorized):
        require(authorized is True, "explicit generated move grant required")
        self.current = None
        self.spent = False

    def issue(self):
        require(not self.spent, "spent generation")
        self.current = token_bytes(32)
        return self.current

    def consume(self, token):
        require(self.current is not None and token is self.current, "absent or stale ticket")
        self.current, self.spent = None, True


def refused(tickets, token):
    from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError
    try:
        tickets.consume(token)
    except AssemblyTargetObservationError as exc:
        require(str(exc) == "absent or stale ticket", "unexpected ticket refusal")
        return str(exc)
    raise RuntimeError("control ticket authorized a move")


class Guard:
    def __init__(self, witness, grant):
        self.witness = witness
        self.grant = grant
        self.tickets = Tickets(grant["write_generated_once"])

    def observe(self, app, doc, part, stamp, pair):
        assembly, source, hashes, config, _, names, target, delta, angle = self.witness.key
        require(names == NAMES and target == names[1] and delta == (5., -2., 1.) and angle == 90.,
                "unexpected generated target or motion")
        live = []
        facts = native.observe(app, doc, part, assembly, source, pair[0].facts["state"]["update_stamp"],
                               names, stamp=stamp, capture=live)
        require(facts["configuration"] == config and len(live) == 2
                and all(mates.same(app, a.native, b.native) for a, b in zip(pair, live)),
                "reopened cylinder or configuration differs")
        return dict(facts=facts, stamp=stamp, inputs=list(hashes), grant=self.grant["nonce"])

    def issue(self, app, doc, part, stamp, pair, frame):
        # Only the already re-resolved writable open reaches this point.
        self.issued = self.observe(app, doc, part, stamp, pair)
        self.document = doc
        old = self.tickets.issue()
        token = self.tickets.issue()
        frame["authorization"] = dict(binding=self.issued, superseded=sha256(old).hexdigest(),
                                      issued=sha256(token).hexdigest(), missing=refused(self.tickets, None),
                                      stale=refused(self.tickets, old))
        return token

    def consume(self, token, app, doc, part, stamp, pair, frame):
        require(doc is self.document and self.observe(app, doc, part, stamp, pair) == self.issued,
                "writer identity or stamp changed")
        self.document = None
        native_call(CASE, "consume-reopened-ticket", lambda: self.tickets.consume(token))
        frame["authorization"].update(consumed=sha256(token).hexdigest(), replay=refused(self.tickets, token))


def study(app, output, call, case, live, check, grant):
    require(grant["write_generated_once"] is True and grant["case"] == CASE
            and grant["fixtures"] == [] and grant["public_acceptance"] is False, "wrong private scope")
    for name in ("free.SLDASM", "cylinder.SLDPRT", "moved.SLDASM"):
        path = output/name
        require(not path.exists() and not path.is_symlink() and path.resolve() == path, "occupied fixture")
    witness = None

    def capture(app, asm, part, label, args, row, previous):
        nonlocal witness
        result, current = check(app, asm, part, label, args, row, previous)
        if previous is not None:
            witness = current
        return result, current

    preview, = run_pairs(app, output, call, case, live, fixtures=(("free", None),), check=capture)
    require(witness is not None and preview["prior_references_checked"] is True, "missing reopen witness")
    gate = Guard(witness, grant)
    move_once(app, output, call, case, live, witness, asymmetric=False, gate=gate)
    require(gate.tickets.spent and mates.read(app, "GetDocumentCount") == 0, "incomplete study")
    case["success"] = True
