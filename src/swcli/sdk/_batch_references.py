"""Client-side validation and materialization of explicit property, sketch and feature references."""

from __future__ import annotations

from dataclasses import dataclass
from re import fullmatch
from types import MappingProxyType
from typing import Any, cast, Mapping, Optional, Sequence, Union

from jsonschema import Draft202012Validator

from ..property_write_guard import require_text_write
from ..operation_schemas import OPERATION_CATALOG
from ..result_schemas import OperationResultInvalid, validate_operation_result
from .client import BatchReceipt, BatchStep, _envelope_validator


@dataclass(frozen=True)
class _Boss:
    feature_id: str
    name: str
    native_type: str
    depth_mm: float
    stamp: int
    path: str
    title: str


@dataclass(frozen=True)
class _Sketch:
    sketch_id: str
    path: str
    title: str


@dataclass(frozen=True)
class _Profile:
    row: dict[str, Any]
    inspection: dict[str, Any]

    @property
    def document(self) -> dict[str, Any]:
        return cast(dict[str, Any], self.inspection["document"])


@dataclass(frozen=True)
class _Edited:
    before: _Profile
    result: dict[str, Any]


_Value = Union[str, _Sketch, _Boss, _Profile, _Edited]
_MODEL_STARTS = ("sketch.rectangle", "sketch.polygon", "sketch.contour")


@dataclass(frozen=True)
class _Prepared:
    step: BatchStep
    request_id: str
    source: Optional[int]
    point: Optional[tuple[float, float]] = None
    hole_count: Optional[int] = None

    def preflight(self) -> BatchStep:
        """Use a schema-valid placeholder only for static envelope validation."""
        if self.source is None:
            return self.step
        if self.step.operation == "sketch.link-diameter":
            return BatchStep(self.step.operation, {**self.step.parameters, "profile_id": "sp-" + "0" * 32,
                             "segment_ids": ["se-" + str(i).zfill(32) for i in range(self.hole_count or 0)]})
        if self.step.operation == "feature.extrude-profile":
            return BatchStep(self.step.operation, {**self.step.parameters, "profile_id": "sp-" + "0" * 32})
        if self.step.operation == "feature.extrude":
            return BatchStep(self.step.operation, {**self.step.parameters, "sketch_id": "s-000000"})
        if self.step.operation == "feature.inspect":
            return BatchStep(self.step.operation, {"feature_id": "f-000000"})
        return BatchStep(self.step.operation, {**self.step.parameters, "value": ""}, self.step.expected_update_stamp)

    def materialize(self, values: list[_Value]) -> BatchStep:
        params = dict(self.step.parameters)
        if self.source is not None:
            value = values[self.source]
            if self.step.operation == "sketch.link-diameter":
                from ._batch_profile import diameter_parameters
                if not isinstance(value, _Profile) or self.point is None:
                    raise ValueError("missing material profile for diameter edit")
                params.update(diameter_parameters(value, params, self.point, self.hole_count))
            elif self.step.operation == "feature.extrude-profile":
                if not isinstance(value, _Profile):
                    raise ValueError("expected a verified material region")
                params["profile_id"] = value.row["profile_id"]
            elif self.step.operation == "feature.inspect":
                if not isinstance(value, _Boss):
                    raise ValueError("expected a verified boss")
                params["feature_id"] = value.feature_id
            elif self.step.operation == "feature.extrude":
                if not isinstance(value, _Sketch):
                    raise ValueError("expected a verified sketch")
                params["sketch_id"] = value.sketch_id
            else:
                if not isinstance(value, str):
                    raise ValueError("expected a verified text property")
                params["value"] = value
        return BatchStep(self.step.operation, params, self.step.expected_update_stamp)


def _text(value: object) -> bool:
    if type(value) is not str or "\0" in value:
        return False
    value.encode("utf-8")
    return True


def _prepare(step: BatchStep, request_id: str, prior: list[_Prepared], *, last: bool) -> _Prepared:
    operation = step.operation
    final_save = last and operation == "document.save"
    if type(operation) is not str or (not final_save and operation not in ("document.property-add", "document.property-set")):
        raise ValueError("references require property add/set steps with an optional final save")
    stamp = step.expected_update_stamp
    if stamp is not None and (type(stamp) is not int or stamp < 0):
        raise ValueError("invalid literal update stamp")
    if not isinstance(step.parameters, Mapping):
        raise ValueError("expected a parameters object")
    params = dict(step.parameters)
    value = params.get("value")
    source = None
    if isinstance(value, dict) and not final_save:
        ref = value.get("$ref")
        if (set(value) != {"$ref"} or not isinstance(ref, dict)
                or set(ref) != {"step", "field"} or ref["field"] != "property.evaluated_value"):
            raise ValueError("expected an exact property.evaluated_value reference")
        number = ref["step"]
        if type(number) is not int or not 1 <= number <= len(prior):
            raise ValueError("references require a strictly earlier one-based step")
        source = number - 1
        if prior[source].step.parameters.get("configuration") != params.get("configuration"):
            raise ValueError("cannot copy across property scopes")
        # Only this required free-text slot is deferred. Never dispatch a placeholder.
        del params["value"]
    if (not all(_text(v) for v in params.values())
            or params.get("type", "text") != "text"
            or (operation == "document.property-set" and "expected_value" not in params)):
        raise ValueError("expected literal text parameters and a literal previous value for set")
    if operation == "document.property-set":
        if params.get("expected_type", "text") != "text":
            raise ValueError("reference plans require expected_type=text")
        # Every set in a reference plan is text-only, not just the deferred slot.
        # Older hosts reject this unknown parameter; never retry without it.
        params["expected_type"] = "text"
    item = _Prepared(BatchStep(operation, MappingProxyType(params), stamp), request_id, source)
    if not Draft202012Validator(OPERATION_CATALOG[operation].parameters).is_valid(dict(item.preflight().parameters)):
        raise ValueError("invalid property parameters")
    return item


def _verified(item: _Prepared, receipt: BatchReceipt, sent: BatchStep,
              document_id: str, session_id: str) -> dict[str, Any]:
    response = receipt.response
    if (receipt.status != "succeeded" or receipt.error is not None
            or receipt.request_id != item.request_id or receipt.operation != sent.operation
            or response is None or not _envelope_validator("response").is_valid(response.raw)
            or response.request_id != item.request_id or not response.ok or response.raw.get("replayed")):
        raise ValueError("missing or mismatched successful batch receipt")
    result = response.result
    try:
        validate_operation_result(sent.operation, result)
    except OperationResultInvalid as exc:
        raise ValueError("invalid batch receipt") from exc
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise ValueError("batch operation did not succeed")
    doc = result["document"]
    stamp = doc.get("update_stamp") if isinstance(doc, dict) else None
    if (not isinstance(doc, dict) or doc.get("document_id") != document_id
            or type(stamp) is not int or stamp < 0
            or result.get("session_id", session_id) != session_id):
        raise ValueError("batch receipt outside the requested document or session")
    return result


def _read(item: _Prepared, receipt: BatchReceipt, sent: BatchStep,
          document_id: str, session_id: str, values: list[_Value]) -> _Value:
    result = _verified(item, receipt, sent, document_id, session_id)
    if sent.operation == "sketch.inspect":
        from ._batch_profile import select_profile
        if item.point is None or result.get("session_id") != session_id:
            raise ValueError("missing profile selector or session")
        edited = values[-1] if values else None
        if edited is not None and not isinstance(edited, _Edited):
            raise ValueError("expected a verified diameter edit")
        return select_profile(result, sent, item.point, edited)
    if sent.operation == "sketch.link-diameter":
        from ._batch_profile import read_diameter
        source = values[-1]
        if not isinstance(source, _Profile) or result.get("session_id") != session_id:
            raise ValueError("missing profile or diameter edit session")
        return read_diameter(source, sent, result)
    if sent.operation == "feature.extrude-profile":
        profile = values[-1]
        if (not isinstance(profile, _Profile) or result["profile"] != profile.row
                or result["before_update_stamp"] != profile.document["update_stamp"]
                or any(result["document"][k] != profile.document[k] for k in ("path", "title"))
                or any(result[k] != sent.parameters[k] for k in ("profile_id", "sketch_id", "depth_mm"))
                or result.get("material") != sent.parameters.get("material")
                or result.get("support_distance_mm", 0) != sent.parameters.get("support_distance_mm", 0)
                or result["reverse"] is not sent.parameters.get("reverse", False)):
            raise ValueError("extrusion differs from the selected material profile")
        doc, feature = result["document"], result["feature"]
        return _Boss(feature["feature_id"], feature["name"], feature["native_type"], result["depth_mm"],
                     doc["update_stamp"], doc["path"], doc["title"])
    if sent.operation == "feature.inspect":
        from ._batch_model import read_boss
        boss = values[-1]
        if not isinstance(boss, _Boss):
            raise ValueError("expected a verified boss")
        read_boss(sent, result, session_id, boss)
        return boss
    if sent.operation in _MODEL_STARTS or sent.operation == "feature.extrude":
        from ._batch_model import read_model
        model = read_model(sent, result, session_id)
        if isinstance(model, str):
            doc = result["document"]
            return _Sketch(model, doc["path"], doc["title"])
        sketch = values[-1]
        if (not isinstance(sketch, _Sketch) or not isinstance(model, _Boss)
                or model.path != sketch.path or model.title != sketch.title):
            raise ValueError("extrusion document differs from the referenced sketch")
        return model
    prop = result["property"]
    config = sent.parameters.get("configuration")
    name = sent.parameters["name"]
    if (result["name"] != name
            or result["scope"] != ("document" if config is None else "configuration")
            or result.get("configuration") != config):
        raise ValueError("property receipt outside the requested document or scope")
    before = result["before"]
    if sent.operation == "document.property-add":
        if before is not None:
            raise ValueError("unexpected existing property")
    elif (not isinstance(before, dict) or before["name"] != name
          or before["type"] != "text" or before["type_code"] != 30
          or before["raw_value"] != sent.parameters["expected_value"] or before["linked"] is not False):
        raise ValueError("unexpected previous property")
    if sent.operation == "document.property-set":
        require_text_write(sent.parameters, before)
    # Set2 is skipped only for an exact raw-value no-op. Add3 always mutates.
    changed = before is None or before["raw_value"] != sent.parameters["value"]
    mutation = result["mutation"]
    if (result["changed"] is not changed or mutation["attempted"] is not changed
            or mutation["may_have_changed"] is not changed or (not changed and before != prop)):
        raise ValueError("inconsistent property mutation receipt")
    if (not isinstance(prop, dict) or prop["name"] != name or prop["type"] != "text"
            or prop["type_code"] != 30 or prop["linked"] is not False
            or prop["raw_value"] != sent.parameters["value"]
            or prop["resolution"] != "resolved" or prop["was_resolved"] is not True):
        raise ValueError("missing or unresolved property readback")
    value = prop["evaluated_value"]
    if not isinstance(value, str) or not _text(value):
        raise ValueError("invalid evaluated text")
    return value


def check_save(receipt: BatchReceipt, document_id: str, session_id: str, stamp: Optional[int]) -> None:
    """Verify a schema-checked Save3 response before reporting success or chaining writes."""
    response = receipt.response
    if response is None or not isinstance(response.result, dict):
        raise ValueError("missing save receipt")
    result: dict[str, Any] = response.result
    doc, after = result["document"], result["document_after"]
    # Native document_after lacks the registry ID, so bind it to the saved file.
    if (result.get("session_id", session_id) != session_id or doc.get("document_id") != document_id
            or (stamp is not None and doc["update_stamp"] is not None and doc["update_stamp"] != stamp)
            or result["api_saved"] is not True or result["save_errors"] != 0 or result["save_error_names"]
            or after.get("document_id", document_id) != document_id
            or ("document_id" not in after and not doc["path"].strip())
            or any(after[k] != doc[k] for k in ("path", "title", "type"))
            or after["modified"] is not False):
        raise ValueError("inconsistent save receipt")


@dataclass(frozen=True)
class _Plan:
    document_id: str
    session_id: str
    steps: tuple[_Prepared, ...]

    def advance(self, values: list[_Value], receipt: BatchReceipt) -> BatchStep:
        """Consume exactly one previous receipt and produce the next concrete step."""
        index = len(values)
        item = self.steps[index]
        value = _read(item, receipt, item.materialize(values), self.document_id, self.session_id, values)
        if (isinstance(value, _Profile) and self.steps[-1].step.operation == "document.save"
                and (value.document["type"] != 1 or not value.document["path"].strip())):
            raise ValueError("saving a profile requires an existing part path before editing")
        if isinstance(value, _Sketch) and self.steps[-1].step.operation == "document.save" and not value.path:
            raise ValueError("a modeling batch with a final save requires a part with an existing path")
        values.append(value)
        return self.steps[index + 1].materialize(values)

    def finish(self, values: list[_Value], receipt: BatchReceipt, *, stamp: Optional[int] = None) -> None:
        """The final response has no following advance to check it."""
        if len(values) != len(self.steps) - 1:
            raise ValueError("missing batch prefix")
        item = self.steps[-1]
        sent = item.materialize(values)
        if sent.operation != "document.save":
            _read(item, receipt, sent, self.document_id, self.session_id, values)
            return
        result = _verified(item, receipt, sent, self.document_id, self.session_id)
        doc = result["document"]
        if self.steps[0].step.operation in (*_MODEL_STARTS, "sketch.inspect"):
            # Save3 captures document before saving. The stamp may change in document_after.
            boss = values[-1]
            if (not isinstance(boss, _Boss) or result.get("session_id") != self.session_id
                    or doc["type"] != 1 or not doc["path"] or doc["path"] != boss.path
                    or doc["title"] != boss.title or doc["update_stamp"] != boss.stamp):
                raise ValueError("pre-save document differs from the verified boss or update stamp")
        check_save(receipt, self.document_id, self.session_id, stamp)

    def resolve_next(self, receipts: Sequence[BatchReceipt]) -> BatchStep:
        """Validate the contiguous prefix, including steps not directly referenced."""
        if len(receipts) >= len(self.steps):
            raise ValueError("no pending step")
        values: list[_Value] = []
        step = self.steps[0].materialize(values)
        for receipt in receipts:
            step = self.advance(values, receipt)
        return step


def prepare_references(steps: Sequence[BatchStep], *, request_ids: Sequence[str],
                       document_id: str, session_id: str) -> _Plan:
    """Bind a whole plan to IDs generated by the dispatcher, never supplied by plan JSON."""
    if (type(document_id) is not str or not fullmatch(r"d-[a-z0-9]{6}", document_id)
            or not _text(session_id) or not 1 <= len(session_id) <= 256):
        raise ValueError("invalid batch context")
    if (not 1 <= len(steps) <= 256 or len(request_ids) != len(steps)
            or isinstance(request_ids, str) or not all(_text(r) and r.strip() for r in request_ids)
            or len(set(request_ids)) != len(steps)):
        raise ValueError("expected one unique request ID for each of 1–256 steps")
    if steps[0].operation == "sketch.inspect":
        from ._batch_profile import prepare_profile
        return _Plan(document_id, session_id, prepare_profile(steps, request_ids))
    if steps[0].operation in _MODEL_STARTS:
        from ._batch_model import prepare_model
        return prepare_model(steps, request_ids, document_id, session_id)
    prepared: list[_Prepared] = []
    for step, request_id in zip(steps, request_ids):
        prepared.append(_prepare(step, request_id, prepared, last=len(prepared) + 1 == len(steps)))
    return _Plan(document_id, session_id, tuple(prepared))
