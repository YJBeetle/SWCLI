"""Static batch planning. This module never builds or sends a daemon request."""

from __future__ import annotations

import json
from typing import Literal, Mapping, Sequence, TypedDict

from ..batch_preflight import MAX_PLAN_BYTES, decode_plan_json
from ..operation_schemas import validate_operation_request
from ._batch_model import prepare_model_steps
from ._batch_references import _MODEL_STARTS, _prepare, _Prepared
from ._batch_types import ReferenceType, reference_type
from .client import BatchStep

MAX_BATCH_STEPS = 256
MAX_BATCH_BYTES = MAX_PLAN_BYTES


class _Binding(TypedDict):
    parameter: str
    step: int
    field: str


class Binding(_Binding, total=False):
    value_type: ReferenceType


class CheckedStep(TypedDict):
    step: int
    operation: str
    stamp_source: Literal["initial", "previous", "explicit", "reopened"]
    bindings: list[Binding]


class BatchCheck(TypedDict):
    action: Literal["batch.check"]
    ok: Literal[True]
    offline: Literal[True]
    executed: Literal[False]
    live_state_checked: Literal[False]
    step_count: int
    steps: list[CheckedStep]


def parse_batch_json(raw: object) -> list[BatchStep]:
    """Parse bounded raw UTF-8 JSON, rejecting lossy float tokens before checking.

    Returns structural steps, not a checked or authorized execution plan.
    Call check_batch for geometry and reference validation.
    """
    return parse_batch_plan(decode_plan_json(raw))


def parse_batch_plan(plan: object) -> list[BatchStep]:
    """Decode step objects; original numeric tokens are unavailable here."""
    if not isinstance(plan, list) or not 1 <= len(plan) <= MAX_BATCH_STEPS:
        raise ValueError(f"expected an array of 1–{MAX_BATCH_STEPS} batch steps")
    steps = []
    for number, item in enumerate(plan, 1):
        if not isinstance(item, dict) or set(item) - {"operation", "parameters", "expected_update_stamp"}:
            raise ValueError(f"step {number}: expected an object with only operation, parameters, expected_update_stamp")
        operation = item.get("operation")
        parameters = item.get("parameters", {})
        if not isinstance(operation, str) or not operation or not isinstance(parameters, dict):
            raise ValueError(f"step {number}: expected an operation name and a parameters object")
        stamp = item.get("expected_update_stamp")
        if "expected_update_stamp" in item and (type(stamp) is not int or stamp < 0):
            raise ValueError(f"step {number}: expected_update_stamp must be a nonnegative integer")
        steps.append(BatchStep(operation, parameters, stamp))
    return steps


def _prepare_steps(steps: Sequence[BatchStep]) -> tuple[_Prepared, ...]:
    # Empty internal slots: execution alone allocates IDs and binds a document/session.
    if steps[0].operation == "sketch.inspect":
        from ._batch_profile import prepare_profile
        return prepare_profile(steps, [""] * len(steps))
    if steps[0].operation in _MODEL_STARTS:
        return prepare_model_steps(steps, [""] * len(steps))
    prepared: list[_Prepared] = []
    for index, step in enumerate(steps):
        prepared.append(_prepare(step, "", prepared, last=index + 1 == len(steps)))
    return tuple(prepared)


def check_batch(steps: Sequence[BatchStep], *, include_types: bool = False) -> BatchCheck:
    """Validate a reference plan offline or raise ValueError.

    Covers front rectangle, polygon, capsule or mixed contour extrusions and text property plans, with
    optional final save. A profile plan may edit linked holes and inspect them again before extrusion. The result describes dependencies only. It cannot
    establish document state, leases, live handles, stamps or native success.
    """
    if type(include_types) is not bool:
        raise ValueError("include_types must be a boolean")
    if not isinstance(steps, Sequence) or not 1 <= len(steps) <= MAX_BATCH_STEPS:
        raise ValueError(f"expected 1–{MAX_BATCH_STEPS} batch steps")
    raw = []
    for index, step in enumerate(steps, 1):
        if not isinstance(step, BatchStep) or not isinstance(step.parameters, Mapping):
            raise ValueError(f"step {index}: expected a BatchStep with a parameters object")
        row: dict[str, object] = dict(operation=step.operation, parameters=dict(step.parameters))
        if step.expected_update_stamp is not None:
            row["expected_update_stamp"] = step.expected_update_stamp
        raw.append(row)
    try:
        encoded = json.dumps(raw, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, OverflowError, RecursionError, ValueError) as exc:
        raise ValueError("expected finite UTF-8 JSON batch steps") from exc
    if len(encoded) > MAX_BATCH_BYTES:
        raise ValueError("batch plan exceeds 1 MiB")
    snapshot = parse_batch_plan(raw)
    reopen = snapshot[-1].operation == "batch.verify-reopen"
    if reopen:
        marker = snapshot.pop()
        if (marker.parameters or marker.expected_update_stamp is not None or len(snapshot) not in (3, 5)
                or snapshot[0].operation != "sketch.inspect"
                or "material" in snapshot[-2].parameters
                or snapshot[-1].operation != "document.save"):
            raise ValueError("batch.verify-reopen requires a saved profile plan and no arguments")
    checked: list[CheckedStep] = []
    for number, (original, item) in enumerate(zip(snapshot, _prepare_steps(snapshot)), 1):
        # Same schema-only substitution used by execution. No value or handle
        # is resolved here, and no substituted value appears in the output.
        static = item.preflight()
        # Contours require live document, lease and stamp arguments. The
        # shared model preflight already checked their full schema and geometry.
        if static.operation not in ("sketch.contour", "feature.extrude-profile", "sketch.link-diameter"):
            validate_operation_request(static.operation, dict(static.parameters))
        bindings: list[Binding] = []
        if item.source is not None:
            for parameter, value in original.parameters.items():
                if isinstance(value, dict) and "$ref" in value:
                    field = value["$ref"]["field"]
                    binding: Binding = dict(parameter=parameter, step=item.source + 1, field=field)
                    if include_types:
                        binding["value_type"] = reference_type(field, original.operation, parameter)
                    bindings.append(binding)
        checked.append(dict(step=number, operation=original.operation, bindings=bindings,
                            stamp_source="explicit" if original.expected_update_stamp is not None else
                            "initial" if number == 1 else "previous"))
    if reopen:
        checked.append(dict(step=len(checked)+1, operation="batch.verify-reopen", bindings=[],
                            stamp_source="reopened"))
    return dict(action="batch.check", ok=True, offline=True, executed=False,
                live_state_checked=False, step_count=len(checked), steps=checked)
