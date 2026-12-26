# Batch references

## Text properties

The development CLI and `Client.execute_batch` resolve these references locally.
For example, the following plan creates Source and copies its evaluated text into
an existing Label whose current raw value must be `old`. The save runs only
after both writes return usable receipts.

```json
[
  {"operation": "document.property-add", "parameters": {"name": "Source", "value": "A"}},
  {"operation": "document.property-set", "parameters": {
    "name": "Label", "expected_value": "old",
    "value": {"$ref": {"step": 1, "field": "property.evaluated_value"}}
  }},
  {"operation": "document.save"}
]
```

Use the same object for `BatchStep.parameters["value"]` in Python. The step
number starts at one and must point strictly backwards. The field name is
fixed. The entire value is replaced once, without interpreting strings as
templates. The daemon receives only normal operation requests.

### Property limits and failure behavior

- A reference plan accepts 1–256 property add/set steps including an optional
  final save. Adds use text. Every set in a plan containing references requires
  a literal `expected_value` and sends `expected_type: "text"` automatically,
  including sets whose value is literal. The host checks native text/30,
  resolved and unlinked state against that raw value before Set2 or a no-op.
  An older daemon must reject the unknown guard; the client never retries
  without it. Direct unguarded sets and batches without references retain
  their existing native-type contract. See [Y25 candidate boundaries](batch-write-guard.md).
- The client preflights all static inputs, generates unique request IDs and
  applies the existing session, lease and update stamp checks. Only a free-text
  value slot can be deferred. The resolved request is validated again before
  dispatch. The first explicit stamp must match the batch's initial stamp.
- The SDK pins the endpoint and resolves transport security once for the whole
  reference plan. Changing the selected endpoint or session between steps
  stops the batch before sending the next request.
- The client checks each property receipt, including the last, against the request,
  session, document, scope, property name and raw value. Only resolved, unlinked
  text in the same configuration or document scope can be copied. A later edit
  never refreshes an earlier observation. Adds and changed sets must report
  a mutation. A set with identical raw text must report an unchanged property
  and no mutation attempt.
- A final save must report native success with zero errors and a clean snapshot
  of the same document. Warnings remain visible. A contradictory final success
  receipt is retained with status `outcome_unknown`. Check the document before
  taking further action.
- A local resolution failure leaves previous receipts intact and marks remaining
  steps `not_executed`. An earlier change may persist. The dispatcher never
  retries a request or rolls back. Plans without references retain the existing
  batch behavior.

## Document identity for modeling plans

The first verified sketch binds the part path and title for the rest of
the plan. A plan ending in `document.save` requires an existing path. If
the sketch reports an unnamed part, the sketch may already exist in
memory and the client stops before extrusion. Omit the save to model an
unnamed part. Offline validation cannot inspect the part's path.

The extrusion must report the same part. The optional inspection and the
save's **pre-save** `document` snapshot must match the verified boss's
part and update stamp. A conflicting save receipt is retained with
`outcome_unknown`. Check the part before attempting further writes.
The clean `document_after` snapshot may have a different update stamp.

## Rectangle to blind boss

Use an already open, writable part. Acquire its lease and read its update
stamp in the same session. For an optional final save the part must already
have a native path. A save persists all outstanding changes to that part.
For a first trial use a blank part saved to a new file.

```json
[
  {"operation":"sketch.rectangle","parameters":{"plane":"front","width_mm":40,"height_mm":30}},
  {"operation":"feature.extrude","parameters":{
    "sketch_id":{"$ref":{"step":1,"field":"sketch.sketch_id"}},"depth_mm":10}},
  {"operation":"feature.inspect","parameters":{
    "feature_id":{"$ref":{"step":2,"field":"feature.feature_id"}}}},
  {"operation":"document.save"}
]
```

Run `swcli --session SESSION batch PLAN.json --document DOC --lease LEASE --if-update-stamp STAMP --json`.
The two writes must appear first in this order with exactly the parameters
shown. Width, height and depth are positive numeric literals in millimeters.
The rectangle is centered at the origin. The extrusion uses the normal
direction and default merge behavior. Inspection and save are independently
optional. The original direct extrusion-to-save path remains available.

The daemon receives the sketch handle from the first verified response.
Each later operation must use its predecessor's observed stamp. Later literal
stamps are rejected during preflight. Session, document, endpoint and lease
remain fixed. The client verifies the rectangle bounds and returned handle,
then checks the consumed sketch ID, new boss ID, native definition and rebuild
before allowing another step. A failure can leave a sketch or boss in memory.
Inspect the individual responses before recovery. The document ID is always
literal. Property copies and modeling use separate plans.

This rectangle plan permits a read at step 3. It takes just the second
step's returned `feature.feature_id`, never a literal ID, another field,
a nested path or a handle from another batch. The client sends the same
session, document and post-extrusion stamp. The read contract excludes a
lease token. The client compares the observed ID, name and boss type with
the extrusion receipt and checks a merged blind depth (within 0.000001 mm),
normal direction, sketch start, no draft and no thin wall. The observation
must show the same configuration and unedited state before and after reading,
with the original dirty part and unchanged stamp. The optional save uses
this stamp and the original lease. If inspection fails validation, no save
is sent. A read does not renew the lease or guarantee a subsequent save.

On a dedicated hosted Windows x64 runner, use the installed wheel and
`python -I scripts/ci/verify-cli-batch.py --model-references --output OUTPUT`
with a fresh direct child of `RUNNER_TEMP`. This trial records the three
public requests, closes the saved part, reopens it read-only in the same
daemon and rejects the old handles. It verifies newly discovered sketch
ownership, four edges, blind depth, volume, area and centroid. Portable
tests simulate this trial and provide no native acceptance on their own.

To run the four-step trial separately, use
`python -I scripts/ci/verify-batch-feature-reference.py --output OUTPUT`
in the same hosted environment with a different fresh directory. Its wire
observer checks the inspection request against the live extrusion receipt
and verifies the native definition before forwarding the save. The reader
rediscovers the boss and compares the persisted definition and identity
fields under a fresh handle. Keep `wire/`, `batch.json`, `definition.json`,
the part and `report.json` together for review.

## Front polygon to blind boss

Use the same explicit document, lease and stamp as the rectangle plan.
For example, save this L-shaped profile plan as `ell.json`.

```json
[
  {"operation":"sketch.polygon","parameters":{"plane":"front","vertices_mm":[
    {"x":-10,"y":-5},{"x":10,"y":-5},{"x":10,"y":0},
    {"x":-5,"y":0},{"x":-5,"y":10},{"x":-10,"y":10}
  ]}},
  {"operation":"feature.extrude","parameters":{
    "sketch_id":{"$ref":{"step":1,"field":"sketch.sketch_id"}},"depth_mm":10}},
  {"operation":"document.save"}
]
```

Run `swcli batch-check ell.json --json` offline. The Python SDK accepts
`check_batch(parse_batch_plan(plan))` and the MCP `batch_check` tool takes
the decoded array in `plan`. Only the guarded live batch runs the writes.

Supply 3–64 ordered `{"x": …, "y": …}` vertices in sketch-local mm on the
front plane. The last edge closes implicitly. Either winding and concave
corners are supported. The [polygon validator](polygon-sketch.md) rejects
self-intersections, touching edges, repeated or redundant collinear corners
and tolerance-ambiguous geometry. Multiple loops, holes, arbitrary paths
and a subsequent batch `feature.inspect` are outside this plan. Only the
final save may be omitted.

The client checks the exact vertex order echoed by the native polygon
operation and its single closed edge cycle before forwarding its sketch ID.
As for rectangles, the next operation uses the previous document stamp.
A rejected receipt blocks further steps without undoing earlier writes.

For the dedicated Windows x64 trial, run
`python -I scripts/ci/verify-batch-polygon-reference.py --output OUTPUT`
with the installed wheel and a new direct child of `RUNNER_TEMP`.
The gate verifies the three public requests, closes the saved part, reopens
it read-only and checks six profile edges, ownership, fresh handles, the
blind boss definition, document health and unchanged saved bytes. The
two arms have a combined area of 150 mm² and perimeter of 70 mm. For a
10 mm depth the expected single solid has volume 1500 mm³, surface area
1000 mm² and centroid (−2.5, 0, 5) mm. Earlier [polygon trials](../releases/v0.1.0a14.md)
cover the individual operations. Keep the native batch results separate
from those earlier trials.

## Horizontal capsule to blind boss

Use the [capsule reference plan](batch-contour.md) for a front-plane
`sketch.contour` with two straight sides and two semicircular ends.
It supplies `sketch.sketch_id` to the immediately following blind
extrusion. Only an optional save may follow. The rectangle inspection
step is unavailable in this sequence.

## Mixed contour to blind boss

Use the [mixed contour plan](batch-mixed.md) for an explicit front-plane
`profile="mixed"` with line and arc segments and optional round openings.
The next step must be a blind extrusion referencing that exact sketch.
Only an optional save may follow. The offline checker and previewer use
the supplied arc direction or through point.

## Verification

`tests/test_batch_reference_wire.py` exercises the SDK, CLI and wire verifier
against a loopback daemon. The optional Windows check is
`python -I scripts/ci/verify-cli-batch.py --references --output OUTPUT` with the
installed wheel and a new direct child of `RUNNER_TEMP` on the dedicated hosted
x64 machine. It checks two adds, a final save and both values after read-only
reopen. The default check still exercises the intentional stale-value refusal.

## Select one material profile by a point

Use an existing registered sketch on the active part. Replace both sketch IDs
with the same current ID. Choose a point in solid material in **sketch-local
millimetres**. For example, the plan below uses a point between two holes.

```json
[
  {"operation":"sketch.inspect","parameters":{"sketch_id":"s-ab12cd","material_profiles":true}},
  {"operation":"feature.extrude-profile","parameters":{
    "sketch_id":"s-ab12cd","depth_mm":6,
    "profile_id":{"$ref":{"step":1,"field":"material_profiles","point_mm":{"x":10,"y":6}}}
  }}
]
```

Use `swcli batch-check plan.json --include-types --json` to check the
`profile-handle` binding offline. The SDK and MCP `batch_check` can also
check the plan. Only execution resolves the point against the actual loops.

```sh
swcli --session modeler batch plan.json --document "$DOC" --if-update-stamp "$STAMP" --lease "$LEASE" --json
```

The CLI and SDK send a read at the initial stamp, then at most one
[profile extrusion](../verification/profile-extrusion.md) with the same stamp
and the writer lease. The point is a local selector. The host receives the
verified profile ID and checks its complete membership again. Selection
requires exactly one outer loop containing the point, outside all its holes
and more than 0.000002 mm from the boundaries. Use a point well inside
the intended material. A missing or ambiguous match leaves step 2
`not_executed`. The example ends at extrusion. You can [append an explicit save](#save-a-profile-plan). Do not retry an uncertain write.

## Edit linked holes before extrusion

For a sketch with an existing diameter driver and 2–16 linked round holes
in one material region, add an edit and a fresh inspection. This route
requires the complete direct equal-radius group with one writable driver.
The selector must remain in the material at both diameters.

```json
[
  {"operation":"sketch.inspect","parameters":{
    "sketch_id":"s-ab12cd","material_profiles":true,"circle_relations":true}},
  {"operation":"sketch.link-diameter","parameters":{
    "sketch_id":"s-ab12cd","mode":"set","from_mm":4,"diameter_mm":5,
    "profile_id":{"$ref":{"step":1,"field":"material_profiles","point_mm":{"x":10,"y":6}}},
    "segment_ids":{"$ref":{"step":1,"field":"profile.holes","count":2}}
  }},
  {"operation":"sketch.inspect","parameters":{
    "sketch_id":"s-ab12cd","material_profiles":true,"circle_relations":true}},
  {"operation":"feature.extrude-profile","parameters":{
    "sketch_id":"s-ab12cd","depth_mm":6,
    "profile_id":{"$ref":{"step":3,"field":"material_profiles","point_mm":{"x":10,"y":6}}}
  }}
]
```

The client checks the expected count and diameter, resolves the driving circle
first and verifies clearance before sending the edit. A second inspection at
the edit's final stamp supplies fresh handles. The client checks the same
driver, all hole centers, neighboring diameters and unchanged line/arc
boundaries. The host also checks native membership. If inspection or extrusion
fails, an earlier diameter change can remain. Check each receipt and inspect
the current part before deciding what to do next. This plan has no save step.

## Save a profile plan

To save in place, append `{"operation":"document.save"}` as the last write
in either profile example. The initial inspection must show a part
with an existing path. An unnamed part stops before the first write. Save
uses the extrusion's update stamp and the original lease. It saves the
**whole document**, including earlier unsaved changes. Use a working copy
if those changes must stay separate.

Omit this step to leave the part in memory. A failed edit or an inconsistent
extrusion receipt stops the plan before saving. If the save outcome is
unknown, check the document and the file before doing anything else.
The batch does not close the document or open a second SOLIDWORKS instance.

## Verify a saved profile

Append `{"operation":"batch.verify-reopen"}` immediately after the explicit
save in either inspected material profile example. This SDK/CLI step uses
two local daemons. Start them separately and reserve the empty reader for
this plan. For an attached reader, explicitly pin its **SOLIDWORKS** PID
with `--reader-pid` or `reader_pid`. For a daemon-owned reader the PID
can be omitted. Never choose a reader that someone else is using.

```python
receipts = writer.execute_batch(
    parse_batch_plan(plan), document_id=document_id, lease_id=lease_id,
    expected_update_stamp=stamp, reader=reader, reader_pid=pid,
)
print(receipts[-1].status, receipts[-1].verification)
```

Pass `--reader-endpoint 127.0.0.1:PORT --reader-pid PID` to `swcli batch`.
The client checks distinct Windows processes, an empty reader and an existing
local SLDPRT before any write. It opens the saved part read-only and resolved,
checks feature health, volume, surface area, caps and circular bores, then
closes only the unchanged reader document. The writer stays open. A failed
verification retains the previous save receipt, failing stage and any cleanup
error. Inspect both hosts before recovery. Never repeat a save on this basis.
This checks the measured profile invariants, not exact B-rep equivalence.

For an existing solid use the same plan with `"material":"cut"` or
`"material":"add"` in the extrusion parameters. Set `support_distance_mm`
only with a material operation. Depth is measured from the sketch, including
this gap. Check the signed material change in the extrusion reply. The final
reader checks the overall area, volume and face count, the new end face and
the axes, diameters, heights and orientation of the selected holes or islands.
See the [two-region SDK example](../../scripts/ci/verify_profile_material.py).
