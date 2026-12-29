"""Typed SDK dispatcher over the existing swclid TCP transport."""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from dataclasses import dataclass, field, replace
import json
import os
from pathlib import Path
from typing import Callable, Dict, List, Literal, Mapping, Optional, Sequence, TypedDict, Union, cast
import uuid
from re import fullmatch

from jsonschema import Draft202012Validator, ValidationError

from .. import PROTOCOL_VERSION
from ..reply_contracts import for_reply
from ..daemon.client import DEFAULT_ENDPOINT, call_daemon, parse_endpoint
from ..daemon.timeouts import validate_timeout
from ..file_transfer import FileTransferClient
from ..operation_schemas import OPERATION_CATALOG, validate_operation_request
from ..protocol import load_schema
from ..result_schemas import validate_operation_result
from ..secure_transport import ClientSecurity
from ._batch_progress import BatchCallbackError, Cancelled, Progress, report, stop_reason, validate_hooks
from ._generated import GeneratedAPI
from .models import EntitySurfacePageResult, EntitySurfacePageParametersRegionMm
from .runtime import JSONValue, ProtocolError, Response, TLSConfig, TransportError


class _FileReceiptRequired(TypedDict):
    success: Literal[True]
    direction: Literal["upload", "download"]
    transfer_id: str
    path: str
    size_bytes: int
    sha256: str


class FileReceipt(_FileReceiptRequired, total=False):
    local_path: str
    cleanup_error: str


SurfaceKind = Literal["all", "plane", "cylinder", "cone", "unclassified"]


class PagedHit(TypedDict):
    input_mm: List[float]
    point_mm: List[float]
    distance_mm: float
    uv_native: List[float]
    body_index: int
    face_index: int


@dataclass(frozen=True)
class PagedClosestPoints:
    """One winner per input after complete traversal of the requested surface kind."""
    document_id: str
    update_stamp: int
    surface_kind: SurfaceKind
    body_face_counts: tuple[int, ...]
    page_count: int
    visited_count: int
    matched_count: int
    samples: tuple[Optional[PagedHit], ...]
    region_mm: Optional[EntitySurfacePageParametersRegionMm] = None


@dataclass(frozen=True)
class BatchStep:
    operation: str
    parameters: Mapping[str, object] = field(default_factory=dict)
    expected_update_stamp: Optional[int] = None


@dataclass(frozen=True)
class BatchReceipt:
    operation: str
    request_id: str
    status: Literal["succeeded", "failed", "outcome_unknown", "not_executed"]
    response: Optional[Response[JSONValue]] = None
    error: Optional[Exception] = None
    verification: Optional[Mapping[str, object]] = None
    progress_error: Optional[BatchCallbackError] = None


@dataclass(frozen=True)
class _ReferenceTransport:
    endpoint: str
    security: ClientSecurity


class WorkspaceFiles:
    """High-level bounded streaming between explicitly configured roots."""
    def __init__(self, client: Client, root: Optional[Union[str, Path]]) -> None:
        self._client = client
        self._root = root

    def _transfer(self) -> FileTransferClient:
        client = self._client
        return FileTransferClient(self._root, endpoint=client.endpoint,
            session_id=client.session_id, timeout_seconds=client.timeout_seconds,
            connect_timeout_seconds=client.connect_timeout_seconds, security=client._security)

    def upload(self, source: str, destination: str, *, overwrite: bool = False,
               request_id: Optional[str] = None, resume_transfer: Optional[str] = None,
               progress: Optional[Callable[[int, int], None]] = None) -> FileReceipt:
        return cast(FileReceipt, self._transfer().upload(source, destination, overwrite=overwrite,
            request_id=request_id, resume_transfer=resume_transfer, progress=progress))

    def download(self, source: str, destination: str, *, overwrite: bool = False,
                 request_id: Optional[str] = None,
                 progress: Optional[Callable[[int, int], None]] = None) -> FileReceipt:
        return cast(FileReceipt, self._transfer().download(source, destination, overwrite=overwrite,
            request_id=request_id, progress=progress))


@lru_cache(maxsize=2)
def _envelope_validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(load_schema(name))


class Client(GeneratedAPI):
    """Synchronous, connection-only SDK. Construction does not start SW or connect.

    Each instance owns a stable default session, not a SOLIDWORKS instance.
    Context and request IDs are explicit; methods never retry or refresh CAS.
    """
    def __init__(self, *, endpoint: Optional[str] = None, session_id: Optional[str] = None,
                 timeout_seconds: float = 600, connect_timeout_seconds: float = 3,
                 tls: Optional[TLSConfig] = None,
                 client_workspace: Optional[Union[str, Path]] = None) -> None:
        self.endpoint = endpoint if endpoint is not None else os.environ.get("SWCLI_ENDPOINT", DEFAULT_ENDPOINT)
        parse_endpoint(self.endpoint)
        self.session_id = (session_id if session_id is not None
                           else os.environ.get("SWCLI_SESSION_ID") or "sdk-" + str(uuid.uuid4()))
        if not self.session_id or len(self.session_id) > 256:
            raise ValueError("SDK session_id must contain 1–256 characters")
        self.timeout_seconds = validate_timeout(timeout_seconds, name="request timeout", margin=10)
        self.connect_timeout_seconds = validate_timeout(connect_timeout_seconds, name="connection timeout")
        self._security = tls.load() if tls is not None else None
        super().__init__()
        root = client_workspace if client_workspace is not None else os.environ.get("SWCLI_CLIENT_WORKSPACE")
        self.files = WorkspaceFiles(self, root)

    def execute(self, operation: str, parameters: Optional[Mapping[str, object]] = None, *,
                request_id: Optional[str] = None, document_id: Optional[str] = None,
                expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None) -> Response[JSONValue]:
        """Dynamic dictionary route for known operations; prefer typed namespace methods."""
        return self._execute(operation, dict(parameters) if parameters is not None else None,
            request_id=request_id, document_id=document_id,
            expected_update_stamp=expected_update_stamp, lease_id=lease_id)

    def _reference_transport(self, endpoint: str) -> _ReferenceTransport:
        security = self._security
        return _ReferenceTransport(endpoint, ClientSecurity.from_environment()
                                   if security is None else replace(security))

    def closest_points_paged(self, *, document_id: str, expected_update_stamp: int,
                             points_mm: List[List[float]], page_size: int = 32,
                             surface_kind: SurfaceKind = "all", samples_only: bool = False,
                             region_mm: Optional[EntitySurfacePageParametersRegionMm] = None) -> PagedClosestPoints:
        """Reduce validated surface pages in one session, without retries or partial results.

        Distances are unsigned, in part-model mm. Exact ties prefer the earlier
        traversal position. No matched faces gives None per point. Per-page tie
        counts cannot establish a global count and are deliberately omitted.
        samples_only=True skips transmitting face descriptors on each page.
        region_mm selects entire faces by native closest distance to center_mm.
        A returned hit on a selected face can lie outside radius_mm.
        """
        if type(samples_only) is not bool:
            raise ValueError("samples_only must be boolean")
        operation = "entity.surface-page"
        session = self.session_id
        transport = self._reference_transport(self.endpoint)
        points = deepcopy(points_mm)
        params: Dict[str, object] = dict(points_mm=points, page_size=page_size,
                                         surface_kind=surface_kind)
        region = deepcopy(region_mm)
        if region is not None:
            params["region_mm"] = region
        if samples_only:
            params["samples_only"] = True
        best: List[Optional[PagedHit]] = []
        cursors: set[str] = set()
        visited = matched = pages = 0
        baseline = None
        while True:
            envelope = self._prepare(operation, params, request_id=None, document_id=document_id,
                                     expected_update_stamp=expected_update_stamp, lease_id=None)
            if envelope["session_id"] != session:
                raise ValueError("SDK session changed during surface traversal")
            reply = self._dispatch(envelope, transport)
            page = cast(EntitySurfacePageResult, reply.require_result())
            state = (page["document"], page["observation"], tuple(page["body_face_counts"]))
            if baseline is None:
                baseline = deepcopy(state)
                best = [None] * len(points)
            token = page.get("next_cursor")
            if reply.replayed or state != baseline or page["offset"] != visited or token in cursors:
                raise ProtocolError(operation, reply.request_id, reply.raw,
                                    ValueError("surface traversal state or continuation changed"))
            pages += 1
            visited += page["visited_count"]
            matched += len(page["matched_offsets"]) if samples_only else len(page["faces"])
            for i, hit in enumerate(page["page_samples"]):
                previous = best[i]
                if previous is None or hit["distance_mm"] < previous["distance_mm"]:
                    best[i] = PagedHit(input_mm=hit["input_mm"], point_mm=hit["point_mm"],
                                       distance_mm=hit["distance_mm"], uv_native=hit["uv_native"],
                                       body_index=hit["body_index"], face_index=hit["face_index"])
            if token is None:
                return PagedClosestPoints(document_id, expected_update_stamp, surface_kind,
                                          state[2], pages, visited, matched, tuple(best), region)
            cursors.add(token)
            params["cursor"] = token

    def execute_batch(self, steps: Sequence[BatchStep], *, document_id: str, lease_id: str,
                      expected_update_stamp: int, reader: Optional[Client] = None,
                      reader_pid: Optional[int] = None, progress: Optional[Progress] = None,
                      cancelled: Optional[Cancelled] = None) -> tuple[BatchReceipt, ...]:
        """Run selected-document operations under one writer lease in order, stopping at the first failure.

        progress receives an immutable summary after each dispatched step.
        cancelled is polled immediately before dispatch. Cancellation leaves
        BatchCancelled on the first not_executed receipt. A progress callback
        exception sets progress_error without changing the step's outcome and
        prevents the next dispatch. Neither hook interrupts a running request.

        A step without its own stamp uses the initial stamp (first step) or the
        prior successful receipt's document stamp, using document_after for
        document.save. Each step has a fresh request ID.
        Text property plans may bind value to an earlier property.evaluated_value
        using {"$ref": {"step": 1, "field": "property.evaluated_value"}}.
        A front rectangle, polygon, capsule or mixed contour can feed the next extrusion's sketch_id
        using {"$ref": {"step": 1, "field": "sketch.sketch_id"}}.
        An existing sketch inspection can bind material_profiles by point_mm
        to the profile_id of a single feature.extrude-profile. An optional
        sketch.link-diameter set requires a fresh inspection before extrusion.
        Profile plans may end in document.save on a part with an existing path.
        Append batch.verify-reopen with an independent empty reader to verify
        the saved part. An attached reader requires its explicit reader_pid.
        The writer remains open. Neither host is started here.
        Only the rectangle plan may immediately read the returned feature_id
        using {"$ref": {"step": 2, "field": "feature.feature_id"}} without sending the lease.
        """
        if (not isinstance(document_id, str) or not fullmatch(r"d-[a-z0-9]{6}", document_id)
                or not isinstance(lease_id, str) or not fullmatch(r"l-[a-z0-9]{12}", lease_id)
                or type(expected_update_stamp) is not int or expected_update_stamp < 0):
            raise ValueError("batch requires an explicit document ID, lease ID and nonnegative update stamp")

        validate_hooks(progress, cancelled)
        # Snapshot and validate all requests before the first potentially mutating call.
        from ._batch_references import _Value, check_save, prepare_references

        snapshot = []
        for step in steps:
            if not isinstance(step.parameters, Mapping):
                raise ValueError("batch step parameters must be an object")
            snapshot.append(BatchStep(step.operation, deepcopy(dict(step.parameters)), step.expected_update_stamp))
        if reader is not None or reader_pid is not None or any(step.operation == "batch.verify-reopen" for step in snapshot):
            from ._batch_reopen import execute_reopen
            return execute_reopen(self, reader, snapshot, document_id, lease_id, expected_update_stamp, reader_pid,
                                  progress=progress, cancelled=cancelled)
        references = None
        transport = None
        if any(isinstance(value, dict) and "$ref" in value
               for step in snapshot for value in step.parameters.values()):
            endpoint = self.endpoint
            parse_endpoint(endpoint)
            if snapshot[0].operation == "sketch.inspect" and snapshot[0].expected_update_stamp is None:
                snapshot[0] = replace(snapshot[0], expected_update_stamp=expected_update_stamp)
            references = prepare_references(snapshot, request_ids=[str(uuid.uuid4()) for _ in snapshot],
                                            document_id=document_id, session_id=self.session_id)
            if snapshot[0].expected_update_stamp not in (None, expected_update_stamp):
                raise ValueError("first reference step conflicts with initial stamp")
        prepared = []
        for index, step in enumerate(snapshot):
            planned_id = None
            if references is not None:
                item = references.steps[index]
                step = item.preflight()
                planned_id = item.request_id
            spec = OPERATION_CATALOG.get(step.operation)
            # Only the statically bound read may omit the writer lease.
            inspection = references is not None and step.operation in ("feature.inspect", "sketch.inspect")
            if spec is None or not spec.selected_document or not (spec.lease_guarded or inspection):
                raise ValueError(f"batch requires a lease-guarded document operation: {step.operation}")
            stamp = step.expected_update_stamp
            if stamp is not None and (type(stamp) is not int or stamp < 0):
                raise ValueError("batch step update stamp must be a nonnegative integer")
            envelope = self._prepare(step.operation, dict(step.parameters), request_id=planned_id,
                document_id=document_id, expected_update_stamp=expected_update_stamp if stamp is None else stamp,
                lease_id=None if inspection else lease_id)
            prepared.append((envelope, stamp))

        if references is not None:
            # Never forward an earlier daemon's evaluated text or lease to a newly
            # selected endpoint. Resolve environment credentials once, before IO.
            transport = self._reference_transport(endpoint)
        receipts: list[BatchReceipt] = []
        values: list[_Value] = []
        stamp = expected_update_stamp
        stopped = False
        identity = (self.endpoint, self.session_id)

        def finish(receipt: BatchReceipt) -> None:
            receipts.append(report(receipt, len(receipts) + 1, len(prepared), progress))

        for envelope, explicit_stamp in prepared:
            operation = cast(str, envelope["operation"])
            request_id = cast(str, envelope["request_id"])
            if stopped:
                receipts.append(BatchReceipt(operation, request_id, "not_executed"))
                continue
            if receipts and receipts[-1].progress_error is not None:
                receipts.append(BatchReceipt(operation, request_id, "not_executed", error=receipts[-1].progress_error))
                stopped = True
                continue
            if explicit_stamp is not None:
                stamp = explicit_stamp
            if stamp is None:
                missing_stamp = ValueError("previous batch receipt has no matching document update stamp")
                receipts.append(BatchReceipt(operation, request_id, "not_executed", error=missing_stamp))
                stopped = True
                continue
            if references is not None and transport is not None:
                try:
                    if self.session_id != references.session_id:
                        raise ValueError("batch session changed")
                    if receipts:
                        concrete = references.advance(values, receipts[-1])
                        envelope = self._prepare(operation, dict(concrete.parameters), request_id=request_id,
                            document_id=document_id, expected_update_stamp=stamp,
                            lease_id=cast(Optional[str], envelope.get("lease_id")))
                    if envelope["session_id"] != references.session_id:
                        raise ValueError("batch session changed")
                    if self.endpoint != transport.endpoint:
                        raise ValueError("batch endpoint changed")
                except (ValueError, ValidationError) as exc:
                    # A prior write may already have succeeded. Never report a preflight failure here.
                    error_message = exc.message if isinstance(exc, ValidationError) else str(exc)
                    receipts.append(BatchReceipt(operation, request_id, "not_executed",
                        error=ValueError("batch reference blocked: " + error_message)))
                    stopped = True
                    continue
            reason = stop_reason(None, cancelled)
            if reason is None and (progress is not None or cancelled is not None) and identity != (self.endpoint, self.session_id):
                reason = ValueError("batch endpoint or session changed")
            if reason is not None:
                receipts.append(BatchReceipt(operation, request_id, "not_executed", error=reason))
                stopped = True
                continue
            envelope["expected_update_stamp"] = stamp
            try:
                response = self._dispatch(envelope) if transport is None else self._dispatch(envelope, transport)
            except (TransportError, ProtocolError) as exc:
                finish(BatchReceipt(operation, request_id,
                    "outcome_unknown" if exc.outcome_unknown else "failed",
                    response=exc.response if isinstance(exc, ProtocolError) else None, error=exc))
                stopped = True
                continue
            if not response.ok:
                result = response.result
                mutation = result.get("mutation") if isinstance(result, dict) else None
                error = response.error
                # A handler can report the same conflict after ModifyDefinition.
                # Only a bare daemon rejection has no handler receipt to interpret.
                preflight = "result" not in response.raw and error is not None and error.code in {
                    "DocumentUpdateConflict", "DocumentUpdateStampUnavailable",
                    "DocumentLeaseConflict", "DocumentLeaseNotFound",
                }
                unchanged = (isinstance(mutation, dict) and mutation.get("may_have_changed") is False
                             and mutation.get("committed", False) is False
                             and mutation.get("creation_returned", False) is False)
                finish(BatchReceipt(operation, request_id,
                    "failed" if preflight or unchanged else "outcome_unknown", response=response))
                stopped = True
                continue

            success = BatchReceipt(operation, request_id, "succeeded", response=response)
            try:
                if references is not None and len(receipts) + 1 == len(prepared):
                    references.finish(values, success, stamp=stamp)
                elif operation == "document.save":
                    check_save(success, document_id, cast(str, envelope["session_id"]), stamp)
            except ValueError as exc:
                # A write may already have happened even though its proof is invalid.
                invalid = ProtocolError(operation, request_id, response.raw, exc)
                finish(BatchReceipt(operation, request_id, "outcome_unknown", response, invalid))
                stopped = True
                continue
            finish(success)
            result = response.result
            document = result.get("document") if isinstance(result, dict) else None
            # check_save already bound document_after to this document. Never
            # fall back to the pre-save stamp if Save3 lost the current stamp.
            if operation == "document.save" and isinstance(result, dict):
                document = result["document_after"]
            elif not isinstance(document, dict) or document.get("document_id") != document_id:
                document = None
            observed_stamp = document.get("update_stamp") if isinstance(document, dict) else None
            stamp = observed_stamp if type(observed_stamp) is int and observed_stamp >= 0 else None

        return tuple(receipts)

    def _execute(self, operation: str, parameters: Optional[Dict[str, object]] = None, *,
                 request_id: Optional[str] = None, document_id: Optional[str] = None,
                 expected_update_stamp: Optional[int] = None, lease_id: Optional[str] = None) -> Response[JSONValue]:
        return self._dispatch(self._prepare(operation, parameters, request_id=request_id,
            document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id))

    def _prepare(self, operation: str, parameters: Optional[Dict[str, object]], *,
                 request_id: Optional[str], document_id: Optional[str],
                 expected_update_stamp: Optional[int], lease_id: Optional[str]) -> Dict[str, object]:
        request_id = str(uuid.uuid4()) if request_id is None else request_id
        values = deepcopy(parameters) if parameters is not None else {}
        envelope: Dict[str, object] = {"api_version": PROTOCOL_VERSION, "request_id": request_id,
            "session_id": self.session_id, "operation": operation, "parameters": values,
            "timeout_ms": max(1, int(self.timeout_seconds * 1000))}
        context = {"document_id": document_id, "expected_update_stamp": expected_update_stamp, "lease_id": lease_id}
        envelope.update({key: value for key, value in context.items() if value is not None})
        # Finite JSON, shared conditional checks, exact schema and context before IO.
        json.dumps(envelope, ensure_ascii=False, allow_nan=False).encode("utf-8")
        _envelope_validator("request").validate(envelope)
        validate_operation_request(operation, values, document_id=document_id,
            expected_update_stamp=expected_update_stamp, lease_id=lease_id)
        Draft202012Validator(OPERATION_CATALOG[operation].parameters).validate(values)
        return envelope

    def _dispatch(self, envelope: Dict[str, object],
                  transport: Optional[_ReferenceTransport] = None) -> Response[JSONValue]:
        operation = cast(str, envelope["operation"])
        request_id = cast(str, envelope["request_id"])
        try:
            security = self._security if transport is None else transport.security
            options = {"security": security} if security is not None else {}
            response = call_daemon(operation, cast(Dict[str, object], envelope["parameters"]),
                endpoint=self.endpoint if transport is None else transport.endpoint,
                session_id=cast(str, envelope["session_id"]),
                timeout_seconds=self.timeout_seconds, connect_timeout_seconds=self.connect_timeout_seconds,
                request_id=request_id, document_id=cast(Optional[str], envelope.get("document_id")),
                expected_update_stamp=cast(Optional[int], envelope.get("expected_update_stamp")),
                lease_id=cast(Optional[str], envelope.get("lease_id")), **options)
        except Exception as exc:
            raise TransportError(operation, request_id, exc) from exc
        try:
            # Schema validation alone accepts non-finite numbers and unpaired
            # surrogates. A bad envelope must stop a batch before its next write.
            json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8")
            _envelope_validator("response").validate(response)
            if response["request_id"] != request_id:
                raise ValueError("Daemon response request_id differs from the submitted ID")
        except Exception as exc:
            raise ProtocolError(operation, request_id, response, exc) from exc

        received: Response[JSONValue] = Response(cast(Dict[str, JSONValue], response))
        try:
            contract = for_reply(operation, cast(Dict[str, object], envelope["parameters"]), response)
            if contract is not None:
                contract.validate_reply(operation, response, envelope)
            elif response["success"]:
                validate_operation_result(operation, response["result"])
        except Exception as exc:
            problem = ProtocolError(operation, request_id, response, exc)
            result = received.result
            if isinstance(result, dict) and result.get("action") == operation:
                problem.response = received
            raise problem from exc
        return received
