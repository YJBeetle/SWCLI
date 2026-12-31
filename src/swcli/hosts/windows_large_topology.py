"""Complete part references with bounded native matching on the owning STA."""

from ..multibody_reference_contracts import LARGE_LIMITS, LARGE_TOKEN_CHARS
from ..topology_references import _b64
from .native_trace import native_call
from .windows import _com_value
from .windows_entity_observation import _identical, _sequence, confirm_face_chain, solid_face_member
from .windows_entity_references import _reference_bytes, capture_and_resolve
from .windows_multibody_references import (
    BodyCensus, _counts, _resolve, _solid_bodies,
)
from .windows_topology_references import PersistentReferenceTopologyChanged as Changed


def _chain_member(obj, name):
    return solid_face_member(obj, name, "large-topology", Changed)


def _same(app, first, second, label):
    if not _identical(app, first, second) or not _identical(app, second, first):
        raise Changed(f"unverified {label} identity")


def _key(extension, member):
    raw = native_call("large-topology", "IModelDocExtension.GetPersistReference3",
                      lambda: extension.GetPersistReference3(member))
    return _reference_bytes(raw)


class _ReferenceBudget:
    def __init__(self, *, capture):
        self.capture = capture
        self.token_json_bytes = 0
        self.index_bytes = 0

    def add(self, raw, keys):
        # Bound retained native keys, including aliases from resolved objects.
        self.index_bytes += sum(map(len, keys))
        if self.index_bytes > 2 * LARGE_TOKEN_CHARS:
            raise Changed("large topology native reference index exceeds its byte budget")
        if self.capture:
            token = _b64(raw)
            self.token_json_bytes += len(token) + 2  # ASCII token and quotes.
            # This lower bound omits scope and punctuation. The encoder still
            # enforces the exact final token size including base64 and prefix.
            if self.token_json_bytes * 4 > (LARGE_TOKEN_CHARS - len("swref3.")) * 3:
                raise Changed("large topology snapshot exceeds its token budget")
            return token
        return None


class _Index:
    """Current reference bytes only suggest a candidate. IsSame decides in both directions."""

    def __init__(self, app, extension, members, budget, owner=None):
        self.app = app
        self.extension = extension
        self.members = members
        self.positions = {}
        self.tokens = []
        for i, member in enumerate(members):
            if owner is not None:
                _same(app, owner, _com_value(member, "GetBody"), "owner")
            raw, resolved = capture_and_resolve(app, extension, member)
            if not _identical(app, resolved, member):
                raise Changed("asymmetric topology resolution")
            keys = {raw, _key(extension, resolved)}
            token = budget.add(raw, keys)
            for key in keys:
                if key in self.positions:
                    raise Changed("duplicate native topology reference")
                self.positions[key] = i
            if token is not None:
                self.tokens.append(token)

    def find(self, member):
        i = self.positions.get(_key(self.extension, member))
        if i is None:
            raise Changed("resolved entity cannot be indexed in current census")
        _same(self.app, self.members[i], member, "indexed member")
        return i

    def match(self, stored, *, allow_added=False, body_index=None, kind=None):
        from .windows_topology_references import PersistentReferenceNativeState

        def diagnose(exc, reason, *old_indices):
            if kind is not None:
                exc.topology_diagnostic = dict(body_index=body_index, kind=kind, reason=reason,
                                               stored_count=len(stored), current_count=len(self.members),
                                               stored_indices=list(old_indices))

        if len(stored) > len(self.members) or (not allow_added and len(stored) != len(self.members)):
            error = Changed("complete topology counts changed")
            diagnose(error, "count_decreased" if len(stored) > len(self.members) else "count_increased")
            raise error
        matches, first = [], {}
        for i, ref in enumerate(stored):
            try:
                position = self.find(_resolve(self.extension, ref))
            except PersistentReferenceNativeState as exc:
                diagnose(exc, "unresolved", i)
                raise
            except Changed as exc:
                diagnose(exc, "identity_unverified", i)
                raise
            if position in first:
                error = Changed("multiple stored references resolve to one member")
                diagnose(error, "many_to_one", first[position], i)
                raise error
            first[position] = i
            matches.append(position)
        return matches


def _arrays(document, app):
    bodies = _solid_bodies(app, document, 1)
    counts = {kind: _counts(bodies, kind, LARGE_LIMITS[kind.lower() + "s"]) for kind in ("Face", "Edge")}
    rows = []
    for i, body in enumerate(bodies):
        faces = _sequence(_com_value(body, "GetFaces"), "GetFaces")
        edges = _sequence(_com_value(body, "GetEdges"), "GetEdges")
        if len(faces) != counts["Face"][i] or len(edges) != counts["Edge"][i]:
            raise Changed("incomplete face or edge enumeration")
        rows.append(BodyCensus(body, faces, edges))
    return rows


def _check_edges(app, faces, edges):
    # All occurrences of the same solid edge must have the same unordered
    # adjacent face pair. Compare identities within each pair, including seams.
    groups = {}
    for edge in edges:
        sides = _sequence(_com_value(edge, "GetTwoAdjacentFaces2"), "adjacent faces")
        if len(sides) != 2:
            raise Changed("expected two incident faces")
        pair = tuple(sorted(faces.find(side) for side in sides))
        previous = groups.setdefault(pair, [])
        if len(previous) >= 64:
            raise Changed("too many edges for one adjacent face pair")
        if any(_identical(app, edge, other) or _identical(app, other, edge) for other in previous):
            raise Changed("repeated native edge")
        previous.append(edge)


def observe_large(app, document, extension, payload, *, allow_added_members=False):
    rows = _arrays(document, app)
    budget = _ReferenceBudget(capture=payload is None)
    bodies = _Index(app, extension, [row.body for row in rows], budget)
    captured, indices = [], []
    for i, row in enumerate(rows):
        confirm_face_chain(app, row.body, row.faces, "snapshot", _chain_member, Changed)
        faces = _Index(app, extension, row.faces, budget, row.body)
        _check_edges(app, faces, row.edges)
        edges = _Index(app, extension, row.edges, budget, row.body)
        indices.append((faces, edges))
        if payload is None:
            captured.append(dict(body=bodies.tokens[i], faces=faces.tokens, edges=edges.tokens))
    if payload is None:
        return rows, captured
    stored = payload["bodies"]
    order = bodies.match([b["body"] for b in stored])
    mapping = []
    for old_index, (old, index) in enumerate(zip(stored, order)):
        faces, edges = indices[index]
        mapping.append(dict(body=index,
                            faces=faces.match(old["faces"], allow_added=allow_added_members,
                                              body_index=old_index, kind="faces"),
                            edges=edges.match(old["edges"], allow_added=allow_added_members,
                                              body_index=old_index, kind="edges")))
    return rows, mapping


def confirm_large(app, document, rows):
    # A reorder across requests is supported. A reorder inside one read is not.
    final = _arrays(document, app)
    if len(rows) != len(final):
        raise Changed("solid count changed during observation")
    for first, last in zip(rows, final):
        _same(app, first.body, last.body, "body")
        for kind in ("faces", "edges"):
            old, new = getattr(first, kind), getattr(last, kind)
            if len(old) != len(new):
                raise Changed(f"{kind} count changed during observation")
            for a, b in zip(old, new):
                _same(app, a, b, kind)
                _same(app, _com_value(b, "GetBody"), last.body, "final owner")
