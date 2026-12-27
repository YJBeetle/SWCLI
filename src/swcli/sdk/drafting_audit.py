"""Compare open documents against one explicit drafting baseline, without activation."""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Callable, Literal, Optional, Sequence
from uuid import uuid4

from ..document_drafting_standard import DRAFTING_DEFAULTS_PROFILE, drafting_defaults_coverage
from .client import Client
from .models import DocumentDraftingStandardResult
from .runtime import ProtocolError, RemoteError, Response, TransportError

MAX_DOCUMENTS = 32
_OPERATION = "document.drafting-standard"
_coverage: Callable[[int], dict[str, object]] = drafting_defaults_coverage
_Status = Literal["baseline", "match", "different", "indeterminate", "incompatible",
                  "no_baseline", "failed", "not_executed"]


@dataclass(frozen=True)
class DraftingTarget:
    document_id: str
    expected_update_stamp: int


@dataclass(frozen=True)
class DraftingDifference:
    path: tuple[str, ...]
    baseline: object
    observed: object


@dataclass(frozen=True)
class DraftingReceipt:
    """One requested target. Retain the validated response separately from the compact summary."""
    target: DraftingTarget
    request_id: Optional[str]
    status: _Status
    response: Optional[Response[DocumentDraftingStandardResult]] = None
    error: Optional[Exception] = None
    differences: tuple[DraftingDifference, ...] = ()
    unknown: tuple[tuple[str, ...], ...] = ()

    def to_dict(self) -> dict[str, object]:
        result = self.response.result if self.response is not None and self.response.success else None
        doc = result.get("document") if isinstance(result, dict) else None
        problem = None
        if self.error is not None:
            remote = self.error.error if isinstance(self.error, RemoteError) else None
            problem = dict(type=type(self.error).__name__, code=remote.code if remote else None,
                           message=str(self.error))
        return dict(document_id=self.target.document_id, expected_update_stamp=self.target.expected_update_stamp,
                    request_id=self.request_id, status=self.status, error=problem,
                    document=dict(doc) if doc is not None else None,
                    differences=[dict(path=list(d.path), baseline=d.baseline, observed=d.observed)
                                 for d in self.differences], unknown=[list(key) for key in self.unknown])


@dataclass(frozen=True)
class DraftingAudit:
    endpoint: str
    session_id: str
    receipts: tuple[DraftingReceipt, ...]

    def to_dict(self) -> dict[str, object]:
        return dict(operation=_OPERATION, profile=DRAFTING_DEFAULTS_PROFILE, session_id=self.session_id,
                    endpoint=self.endpoint, baseline_id=self.receipts[0].target.document_id,
                    receipts=[item.to_dict() for item in self.receipts])


def _key(value: object) -> str:
    # Match the host's exact JSON comparison, including bool vs integer and signed zero.
    return json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=True)


_Fields = dict[tuple[str, ...], object]


def _flatten(source: dict[str, Any], path: tuple[str, ...] = ()) -> _Fields:
    fields: _Fields = {}
    for key in sorted(source):
        value = source[key]
        if isinstance(value, dict):
            fields.update(_flatten(value, (*path, key)))
        elif type(value) in (bool, int, float, str):
            fields[(*path, key)] = value
        else:
            raise ValueError("missing or unsupported drafting field")
    return fields


def _snapshot(result: DocumentDraftingStandardResult, session: str, target: DraftingTarget) -> _Fields:
    doc = result.get("document")
    if (not doc or result.get("session_id") != session or doc.get("document_id") != target.document_id
            or type(doc.get("update_stamp")) is not int or doc["update_stamp"] != target.expected_update_stamp):
        raise ValueError("drafting document, session or update stamp changed")
    defaults = result.get("observed_defaults")
    standard = result.get("standard")
    if (not defaults or not standard or defaults["document_type"] != doc["type"]
            or defaults["profile"] != DRAFTING_DEFAULTS_PROFILE
            or _key(defaults["coverage"]) != _key(_coverage(doc["type"]))):
        raise ValueError("missing or incompatible drafting snapshot")
    return _flatten(dict(standard=standard, observed_defaults={
        k: v for k, v in defaults.items() if k != "coverage"}))


def audit_drafting(client: Client, targets: Sequence[DraftingTarget]) -> DraftingAudit:
    """Read each explicit target once. Compare only same-kind snapshots to the first.

    A failed baseline is never replaced. Results are sequential observations,
    not a simultaneous view or a token authorizing edits.
    """
    if not isinstance(targets, Sequence) or not 2 <= len(targets) <= MAX_DOCUMENTS:
        raise ValueError(f"expected 2–{MAX_DOCUMENTS} drafting targets, baseline first")
    plan = tuple(targets)
    seen: set[str] = set()
    for target in plan:
        if (type(target) is not DraftingTarget or type(target.document_id) is not str
                or not re.fullmatch(r"d-[0-9a-hjkmnp-tv-z]{6}", target.document_id) or target.document_id in seen
                or type(target.expected_update_stamp) is not int or target.expected_update_stamp < 0):
            raise ValueError("expected distinct explicit document IDs and nonnegative integer stamps")
        seen.add(target.document_id)

    endpoint, session = client.endpoint, client.session_id
    rows: list[DraftingReceipt] = []
    baseline: Optional[_Fields] = None
    for i, target in enumerate(plan):
        if (client.endpoint, client.session_id) != (endpoint, session):
            rows.extend(DraftingReceipt(item, None, "not_executed", error=ValueError("audit client changed"))
                        for item in plan[i:])
            break
        request = str(uuid4())
        response = None
        try:
            response = client.document.drafting_standard(document_id=target.document_id, request_id=request,
                        expected_update_stamp=target.expected_update_stamp)
            if response.replayed or response.request_id != request:
                raise ValueError("expected a fresh drafting response for the requested document")
            fields = _snapshot(response.require_result(), session, target)
        except (ProtocolError, TransportError, RemoteError, ValueError) as exc:
            rows.append(DraftingReceipt(target, request, "failed", response, error=exc))
            continue

        unknown = tuple(key for key, value in fields.items()
                        if key[-1] in ("value", "length_unit") and value in ("other", "custom"))
        status: _Status
        differences: tuple[DraftingDifference, ...] = ()
        if i == 0:
            baseline = fields
            status = "baseline"
        elif baseline is None:
            status = "no_baseline"
        elif fields.keys() != baseline.keys() or fields["observed_defaults", "document_type"] != baseline[
                "observed_defaults", "document_type"]:
            status = "incompatible"
        else:
            differences = tuple(DraftingDifference(k, baseline[k], v) for k, v in fields.items()
                                if _key(baseline[k]) != _key(v))
            status = "different" if differences else "indeterminate" if unknown else "match"
        rows.append(DraftingReceipt(target, request, status, response, differences=differences, unknown=unknown))
    return DraftingAudit(endpoint, session, tuple(rows))
