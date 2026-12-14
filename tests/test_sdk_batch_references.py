"""Pure offline reference plan tests. No client, daemon or CAD instance."""

from dataclasses import replace
import unittest

from swcli.sdk import BatchReceipt, BatchStep, Response
from swcli.sdk._batch_references import prepare_references
from test_sdk import document, envelope


ADD = "document.property-add"
SET = "document.property-set"
DOC = "d-ab12cd"
FIELD = "property.evaluated_value"


def ref(number=1, field=FIELD):
    return {"$ref": {"step": number, "field": field}}


def add(name="A", value="input", **kwargs):
    return BatchStep(ADD, {"name": name, "value": value, **kwargs})


def prepare(*steps, ids=None):
    return prepare_references(steps, document_id=DOC, session_id="test",
                              request_ids=ids if ids is not None else [str(i + 1) for i in range(len(steps))])


def row(name, raw, evaluated):
    return {"name": name, "raw_value": raw, "evaluated_value": evaluated, "type": "text",
            "type_code": 30, "linked": False, "resolution": "resolved", "was_resolved": True}


def receipt(number=1, name="A", raw="input", evaluated="解析值", operation=ADD, **kwargs):
    result = {"ok": True, "action": operation, "document": document(1), "session_id": "test",
              "scope": "document", "name": name, "before": None, "changed": True,
              "property": row(name, raw, evaluated), "mutation": {"attempted": True, "may_have_changed": True},
              **kwargs}
    return BatchReceipt(operation, str(number), "succeeded", Response(envelope(result, request_id=str(number))))


class ReferenceTests(unittest.TestCase):
    def test_plan_snapshot_and_literal_nonrecursive_output(self):
        first, second = add(), add("B", ref())
        plan = prepare(first, second)
        first.parameters.clear()
        second.parameters["value"]["$ref"]["step"] = 2
        plan.resolve_next([]).parameters.clear()
        self.assertEqual(plan.resolve_next([]), add())
        for value in ("", "測試", '{"$ref":{"step":2}}', "${request_id}"):
            resolved = plan.resolve_next([receipt(evaluated=value)])
            self.assertEqual(resolved, add("B", value))

    def test_chain_and_fanout_keep_literal_preconditions(self):
        edit = BatchStep(SET, {"name": "B", "value": ref(), "expected_value": "old"}, 23)
        plan = prepare(add(), edit, add("C", ref(2)), add("D", ref()))
        prefix = [receipt()]
        self.assertEqual(plan.resolve_next(prefix), replace(edit, parameters={**edit.parameters, "value": "解析值", "expected_type": "text"}))
        second = receipt(2, "B", "解析值", "next", SET, before=row("B", "old", "old"))
        self.assertEqual(plan.resolve_next(prefix + [second]), add("C", "next"))
        third = receipt(3, "C", "next")
        self.assertEqual(plan.resolve_next(prefix + [second, third]), add("D", "解析值"))
        second.response.result["before"]["raw_value"] = "wrong"
        with self.assertRaises(ValueError):
            plan.resolve_next(prefix + [second])

    def test_exact_scope_only(self):
        plan = prepare(add(configuration="C"), add("B", ref(), configuration="C"))
        result = plan.resolve_next([receipt(configuration="C", scope="configuration")])
        self.assertEqual(result, add("B", "解析值", configuration="C"))
        with self.assertRaises(ValueError):
            plan.resolve_next([receipt(configuration="D", scope="configuration")])
        with self.assertRaises(ValueError):
            prepare(add(configuration="C"), add("B", ref()))

    def test_malformed_or_cyclic_references_and_implicit_overwrites(self):
        bad = [ref(n) for n in (False, True, None, -1, 0, 1.0, "1", 2, 3)]
        bad.extend([{"$ref": 1}, {"$ref": {"step": 1}}, {**ref(), "default": "x"},
                    {"$ref": {**ref()["$ref"], "fallback": "x"}}, [ref()], None])
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValueError):
                prepare(add(), add("B", value), add("C", ref(2)))
        with self.assertRaises(ValueError):
            prepare(add("A", ref(2)), add("B", ref()))
        for step in (BatchStep(SET, {"name": "B", "value": ref()}),
                     BatchStep(SET, {"name": "B", "value": ref(), "expected_value": ref()}),
                     BatchStep("document.property-delete", {"name": ref()}),
                     BatchStep("document.save", {"value": ref()}), add("B", ref(), type="double")):
            with self.subTest(step=step), self.assertRaises(ValueError):
                prepare(add(), step)

    def test_identity_and_arbitrary_paths_cannot_be_read_or_replaced(self):
        for field in ("document_id", "document.document_id", "lease_id", "request_id", "session_id",
                      "expected_update_stamp", "snapshot_id", "operation", "path", "property.raw_value",
                      "name", "configuration", "property.evaluated_value[0]", "__class__", ["property"]):
            with self.subTest(field=field), self.assertRaises(ValueError):
                prepare(add(), add("B", ref(field=field)))
            if isinstance(field, str):
                with self.subTest(slot=field), self.assertRaises(ValueError):
                    prepare(add(), BatchStep(ADD, {"name": "B", "value": "old", field: ref()}))
        with self.assertRaises(ValueError):
            prepare(add(), replace(add("B", ref()), expected_update_stamp=ref()))

    def test_rejects_unbound_context_and_ambiguous_inputs(self):
        for doc, session in (("", "test"), (DOC, ""), (DOC, "t" * 257), (ref(), "test")):
            with self.assertRaises(ValueError):
                prepare_references([add()], document_id=doc, session_id=session, request_ids=["one"])
        duplicate = [("name", "B"), ("value", "old"), ("value", ref())]
        with self.assertRaises(ValueError):
            prepare(add(), BatchStep(ADD, duplicate))
        with self.assertRaises(ValueError):
            prepare(*([add()] * 257))

    def test_binding_and_bad_or_incomplete_receipts(self):
        for ids in ([], ["1"], ["1", "1"], ["1", ""]):
            with self.assertRaises(ValueError):
                prepare(add(), add("B", ref()), ids=ids)
        plan = prepare(add(), add("B", ref()))
        source = receipt()
        invalid = [replace(source, status=s) for s in ("not_executed", "failed", "outcome_unknown")]
        invalid.extend([replace(source, request_id="other"), replace(source, operation=SET),
                        replace(source, error=ValueError()), replace(source, response=None),
                        receipt(session_id="other"), receipt(document={**document(), "document_id": "d-others"}),
                        receipt(document=document(None)), receipt(name="X"), receipt(raw="wrong"),
                        receipt(property=None), receipt(ok=False), receipt(evaluated="a\0b")])
        for changes in ({"request_id": "other"}, {"success": False}, {"replayed": True}, {"result": {}}):
            invalid.append(replace(source, response=Response({**source.response.raw, **changes})))
        for changes in ({"name": "wrong"}, {"resolution": "cached"}, {"was_resolved": False},
                        {"linked": True}, {"type_code": 3}, {"evaluated_value": ref()}):
            invalid.append(receipt(property={**source.response.result["property"], **changes}))
        for bad in invalid:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                plan.resolve_next([bad])
        with self.assertRaises(ValueError):
            plan.resolve_next([source, source])

    def test_cannot_skip_failed_unreferenced_step(self):
        plan = prepare(add(), add("B"), add("C", ref()))
        with self.assertRaises(ValueError):
            plan.resolve_next([receipt(), replace(receipt(2, "B"), status="failed")])
        with self.assertRaises(ValueError):
            plan.resolve_next([receipt(2, "B")])
