"""Check paired SDK results from an unchanged large-topology part reopened read-only.

Pass the two result objects and the exact reference sent by the comparison
request. This checks reported descriptors, not equivalence of entire surfaces.
"""
import math

from swcli.multibody_reference_contracts import COMPARE, SNAPSHOT
from swcli.result_schemas import validate_operation_result


def _equivalent(a, b):
    if type(a) in (int, float) and type(b) in (int, float):
        return math.isclose(a, b, rel_tol=1e-8, abs_tol=1e-7)
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_equivalent(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_equivalent(a[k], b[k]) for k in a)
    return a == b


def check_reopen(snapshot, comparison, *, submitted_reference):
    """Require different document handles in one session and a full correspondence."""
    for operation, result in ((SNAPSHOT, snapshot), (COMPARE, comparison)):
        validate_operation_result(operation, result)
        if (not result["ok"] or not result.get("large_topology")
                or result["document"]["modified"] or not result["observation"]["unchanged"]):
            raise ValueError("expected clean large topology observation")
    if ("added_members" in comparison or snapshot["reference"] != submitted_reference
            or snapshot["session_id"] != comparison["session_id"]
            or snapshot["document"]["document_id"] == comparison["document"]["document_id"]
            or snapshot["reference_scope"] != comparison["reference_scope"]
            or snapshot["captured_update_stamp"] != comparison["captured_update_stamp"]):
        raise ValueError("comparison not bound to original capture and reopened document")
    original = snapshot["bodies"]
    mapping = comparison["correspondence"]
    if len(original) != len(mapping):
        raise ValueError("body count changed")
    order = [row["body"] for row in mapping]
    report = dict(body_order=order, faces=0, edges=0, faces_reordered=0, edges_reordered=0)
    for index, (old, row) in enumerate(zip(original, mapping)):
        new = comparison["bodies"][row["body"]]
        for kind in ("faces", "edges"):
            if len(old[kind]) != len(row[kind]):
                raise ValueError(f"body {index} {kind} count changed")
            for i, j in enumerate(row[kind]):
                if not _equivalent(old[kind][i], new[kind][j]):
                    raise ValueError(f"body {index} {kind}[{i}] differs at body {row['body']} index {j}")
                report[kind] += 1
                report[kind + "_reordered"] += int(i != j)
    return report
