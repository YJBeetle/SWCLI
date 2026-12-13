# Horizontal and vertical line constraints

## Scope

The operation is limited to one front-plane sketch on native Windows
SOLIDWORKS 2025 SP5 (33.5.0). The [private trial](../verification/line-constraints-fd472ec9.md)
verified this geometry. The [public driving-length check](#driving-length-verification) also verifies the two starting lines.

Use a fresh, active, unsaved, writable part without existing geometry or
selection. Acquire its lease and read its update stamp. Supply the explicit
document ID, stamp and lease from that same session. The create operation adds
a sketch with these two independent lines and applies one relation to each.

| Direction | Original endpoints (mm) | Expected solved endpoints (mm, rounded) |
| --- | --- | --- |
| Horizontal | (2,3) → (12,4) | (2,3) → (12.0498756211,3) |
| Vertical | (22,13) → (23,24) | (22,13) → (22,24.0453610172) |

No dimensions fix the endpoints. The sketch remains underconstrained
(`constraint_status=2`). The operation checks the two solved lines within
0.000001 mm, verifies both relation bindings and returns the new sketch ID.
It does not save the part. On a failure with `modification_may_have_happened`,
inspect the partial sketch before making another change. There is no automatic
retry or rollback.

With the CLI, set `DOC`, `LEASE`, and `STAMP` to values from your modeler session.
Set `SKETCH` to the returned `sketch_id` before inspecting.

```sh
swcli --session modeler sketch line-constraints --plane front \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
swcli --session modeler sketch line-constraints-inspect "$SKETCH" --document "$DOC" --json
```

The read-only query requires an active part containing just the matching
free sketch and no bodies. It supports an actual read-only reopen. Obtain a
fresh document ID and rediscover the sketch using `sketch list` after reopening.

```python
import os
from swcli.sdk import Client

client = Client(session_id="modeler")
context = dict(document_id=os.environ["DOC"], lease_id=os.environ["LEASE"],
               expected_update_stamp=int(os.environ["STAMP"]))
created = client.sketch.line_constraints(plane="front", **context).result
query = dict(document_id=context["document_id"], expected_update_stamp=created["update_stamp"])
observed = client.sketch.line_constraints_inspect(sketch_id=created["sketch_id"], **query).result
```

For MCP use `execute` with `session_id="modeler"`. For creation supply
`operation="sketch.line-constraints"`, `parameters={"plane":"front"}` and
the three fields from `context`. For inspection supply
`operation="sketch.line-constraints-inspect"`, `parameters={"sketch_id":created["sketch_id"]}`
and the two fields from `query`. These examples are separate alternatives.
No operation accepts an arbitrary line ID for mutation.

### Drive the horizontal length once

With the SOLIDWORKS input prompt for dimension creation **already off**, use
the sketch ID and **returned** update stamp from the creation above. Keep the
same session, worker, lease and single active unsaved part. SWCLI never changes
that preference. An enabled prompt stops the operation before sketch editing.

```sh
swcli --session modeler sketch line-length "$SKETCH" --document "$DOC" \
  --lease "$LEASE" --if-update-stamp "$CREATED_STAMP" --json
swcli --session modeler sketch line-length-inspect "$SKETCH" --document "$DOC" --json
```

Alternatively, continue the SDK example in the same session.

```python
profile = dict(sketch_id=created["sketch_id"], document_id=context["document_id"])
edited = client.sketch.line_length(**profile, lease_id=context["lease_id"],
                                   expected_update_stamp=created["update_stamp"]).result
measured = client.sketch.line_length_inspect(
    **profile, expected_update_stamp=edited["update_stamp"]).result
```

MCP `execute` takes `operation="sketch.line-length"` with
`parameters={"sketch_id":created["sketch_id"]}`, the same document ID,
creation stamp and lease. For `sketch.line-length-inspect`, use the updated
stamp or omit it, and omit the lease.

The edit creates one horizontal driving dimension at √101 mm, changes it to
11 mm, and rebuilds. The verified profile has horizontal, vertical and distance
relations. Its horizontal left endpoint moves to approximately (1.049876, 3)
mm and the other three endpoints stay fixed. Inspect this profile with
`line-length-inspect`. The original `line-constraints-inspect` requires
exactly two relations.

Entering the native adapter consumes the edit opportunity, including when
the prompt prevents creation. A stale update stamp is rejected before entry.
There is no automatic save, retry or rollback. Check
`modification_may_have_happened` on failure. After saving and reopening
read-only, rediscover the sketch ID with `sketch list` for inspection.
Discovery never grants permission to create a dimension.

### Public Windows verification

Use the matching installed wheel with MCP dependencies on an exclusive,
idle native x64 Windows host. The final directory name selects this scenario
and must be new.

```powershell
python -I scripts/ci/verify-public-next.py --output "$env:RUNNER_TEMP\public-constraints"
```

CLI, SDK and MCP each create and inspect their own generated part. The CLI
also checks stale and duplicate rejections. The verifier checks the native
write trace against request IDs, saves each part once, closes and reopens it
read-only, then checks fresh sketch handles, geometry, relations and file
hashes. Require the separate daemon and held CAD process exits to be zero.

## Private horizontal and vertical line experiment

This Windows experiment creates one new unsaved part, then saves only its generated
`LineConstraints.SLDPRT`. The private entry accepts no existing model or target.
It exercises the host directly. The [private Windows trial](../verification/line-constraints-fd472ec9.md) passed for the generated fixture only.

The existing [center evidence](../verification/rectangle-dimensions-2026-10-08.md)
covers FIXED and COINCIDENT. This experiment reuses its owner, line and endpoint
identity checks and passes a one-element dispatch array to
[AddRelation](https://help.solidworks.com/2022/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketchRelationManager~AddRelation.html).
The installed swconst type library must confirm the
[direction codes](https://help.solidworks.com/2012/english/api/sldworksapi/Get_Sketch_Relations_Example_VB.htm),
[relation filters](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swSketchRelationFilterType_e.html)
and [solver state](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swConstrainedStatus_e.html?id=2.10.1.179).

Run once in an exclusive Windows session with the matching installed wheel and
SOLIDWORKS 2025 SP5. Supply an unused directory under an existing parent.

```powershell
python -I scripts/ci/verify-line-constraints.py --write-generated-part --output-dir C:\Workspace\SWCLI-native-acceptance\line-constraints-01
```

The front sketch starts with two separate oblique lines in millimetres.
The first runs from (2,3) to (12,4) and receives HORIZONTAL.
The second runs from (22,13) to (23,24) and receives VERTICAL.
The expected relation counts are 0, 1 and 2. Both lines retain free position
and length, so the sketch must remain underconstrained (2). Each solved endpoint
must remain within 2 mm of its seed. The constrained coordinate difference and
subsequent geometry drift must each stay within 0.000001 mm.

Both relation entity arrays must identify the intended local line and endpoints.
Any extra, suppressed, external, dangling or overdefining relation fails the run.
Sketch-local IDs apply within an edit only. After closing and reopening in the
same owned CAD process the verifier rediscovers the only free sketch by feature
type and matches geometry independently of enumeration order and IDs. It checks
actual read-only and non-view-only flags, configuration, transform, health,
update stamp stability and file SHA-256.

Review `report.json`, both trace files, `identity.json`, `admission.json` and
`exit.json` together. Require successful business checks, empty cleanup errors,
zero harness and retained CAD exit codes, and independent worker/launcher success.
Keep failures and partial files in their original directory.

## Driving length verification

[Run 49111975895](https://github.com/YJBeetle/SWCLI/actions/runs/49111975895)
used the installed wheel on Windows x64 at `8928d59de8b1012833773262cb7c481a4fb35696`.
CLI, Python SDK and MCP each created a separate part, added the driving
dimension, changed it to 11 mm and verified the endpoints in memory and
after a read-only reopen in the same CAD process. The stale stamp and
duplicate edit were refused. CAD and the daemon exited naturally with code 0.
The original trial ZIP SHA-256 is
`9ce5175ed1b56c23d6d2e27edd90269894cfa458d99a117dff2495991fddf961`.

The dedicated hosted test script temporarily disabled the dimension prompt
on the owning thread for three specific write requests. It restored and
checked the original setting after each request. This setup applies only
to the disposable test host. On a normal installation, check the setting
**before** creating the part. The public operation refuses to edit while
the prompt is enabled.
