# Offline batch check

Use `swcli batch-check PLAN.json --json` to review a supported plan before
opening a document. Use `-` for standard input. Omitting `--json` prints a
step list. A valid plan exits 0. An invalid plan exits 2 and reports
`InvalidBatch`. The CLI accepts a local UTF-8 JSON array with 1–256 steps,
up to 1 MiB. Duplicate keys, nonfinite values and lossy floating-point JSON
tokens are rejected. `parse_batch_json(raw)` exposes the same bounded raw
bytes/text decoder in the SDK; call `check_batch` on its returned steps.
Already decoded SDK/MCP inputs cannot recover discarded original tokens.

Model plans also require bounded, nondegenerate analytic geometry: rectangle
width/height and extrusion depth in `(2e-6, 1e6] mm`, profile coordinates and
conservative capsule and mixed arc envelopes within `+/- 1e6 mm`, and no nonzero coordinate
lost on conversion to metres. These are offline policy limits, not native kernel
guarantees. The shared reference executor rejects these cases before sending its
first request; unrelated single operations and non-reference batches retain their
own guards. Text property support and the report shape are unchanged. See the
[Z26 verification and evidence boundaries](../verification/batch-numeric-preflight.md).

Save this example as `box.json`.

```json
[
  {"operation":"sketch.rectangle","parameters":{"plane":"front","width_mm":40,"height_mm":30}},
  {"operation":"feature.extrude","parameters":{"sketch_id":{"$ref":{"step":1,"field":"sketch.sketch_id"}},"depth_mm":10}},
  {"operation":"feature.inspect","parameters":{"feature_id":{"$ref":{"step":2,"field":"feature.feature_id"}}}},
  {"operation":"document.save"}
]
```

```bash
swcli batch-check box.json --json
```

The four-step plan describes a centered 40 × 30 mm rectangle, a 10 mm
blind boss, inspection of that boss and a final save. The CLI, SDK and
MCP `batch_check` tool all report these bindings for the model. Pass the
same decoded array as `plan` to MCP, without a filename or lease token.

| Step | Operation | Binding | Stamp source |
| --- | --- | --- | --- |
| 1 | `sketch.rectangle` | None | `initial` |
| 2 | `feature.extrude` | `sketch_id` from step 1 `sketch.sketch_id` | `previous` |
| 3 | `feature.inspect` | `feature_id` from step 2 `feature.feature_id` | `previous` |
| 4 | `document.save` | None | `previous` |

Step 3 accepts only the immediate extrusion's feature ID. A literal handle,
a different field or an explicit stamp on step 3 fails preflight. Inspection
and save can each be omitted. During execution the inspection uses the
post-extrusion stamp without sending a lease token. A save still requires
the original write lease. Only a live inspection can confirm the boss's
identity, depth and unchanged document state.

Python callers can pass a sequence of `BatchStep` objects to `check_batch`
or use `parse_batch_plan` on an already decoded array. Validation failures
raise `ValueError`.

```python
from swcli.sdk import BatchStep, check_batch

summary = check_batch([
    BatchStep("document.property-add", {"name": "Source", "value": "A"}),
    BatchStep("document.property-set", {
        "name": "Label", "expected_value": "old",
        "value": {"$ref": {"step": 1, "field": "property.evaluated_value"}},
    }),
])
assert summary["steps"][1]["bindings"] == [
    {"parameter": "value", "step": 1, "field": "property.evaluated_value"}
]
```

The checker shares the [reference plan rules](batch-references.md) for
text property add/set steps and four front-plane profiles feeding a
blind extrusion. The rectangle plan allows an additional inspection.
The [simple polygon](batch-references.md#front-polygon-to-blind-boss)
[horizontal capsule](batch-contour.md) and [mixed contour](batch-mixed.md) plans require the extrusion
immediately after the sketch and allow only a final save after that.
An [existing-sketch plan](batch-references.md#select-one-material-profile-by-a-point)
uses two steps, or [four with a linked diameter edit](batch-references.md#edit-linked-holes-before-extrusion).
Either form can append a [final save](batch-references.md#save-a-profile-plan).
Only execution can verify an existing path. Saving is optional. A property set needs a literal previous
value. References are one-based and point backwards. General batches with
other operations are outside this checker's scope.

The result identifies `batch.check` with `offline=true`, `executed=false`
and `live_state_checked=false`. Each step lists its bindings and
`stamp_source`. An omitted stamp uses `initial` on the first step and
`previous` afterwards. An `explicit` stamp comes from the plan. The first
explicit stamp on step 1 must match the initial stamp supplied at execution.

Checking sends no operations and creates no session, lease, handle or
receipt. The example cannot establish whether Label exists or still has
the expected value. Document suitability, lease ownership, update stamps,
runtime reference values and SOLIDWORKS results all require separate
verification at execution. Use the existing guarded `batch` command or
`Client.execute_batch` only when ready to modify the selected document.

For inspected material profile plans only, a parameterless
[`batch.verify-reopen`](batch-references.md#verify-a-saved-profile) may follow
the save. The checker reports `stamp_source="reopened"`. No daemon, process
or model is checked offline. MCP `batch_check` does not execute the plan.
