# Horizontal capsule to blind boss in one batch

For other line and arc profiles and optional circular holes, see the
[mixed contour plan](batch-mixed.md).

For a fresh part, this example makes a front-plane capsule with a 20 mm straight
span and 5 mm end radii, then extrudes it 10 mm and saves the part. Save the
array as `capsule-batch.json`.

```json
[
  {"operation":"sketch.contour","parameters":{
    "plane":"front","start_mm":{"x":-10,"y":-5},
    "segments":[
      {"kind":"line","end_mm":{"x":10,"y":-5}},
      {"kind":"arc","center_mm":{"x":10,"y":0},"end_mm":{"x":10,"y":5},"direction":"ccw"},
      {"kind":"line","end_mm":{"x":-10,"y":5}},
      {"kind":"arc","center_mm":{"x":-10,"y":0},"end_mm":{"x":-10,"y":-5},"direction":"ccw"}
    ]
  }},
  {"operation":"feature.extrude","parameters":{
    "sketch_id":{"$ref":{"step":1,"field":"sketch.sketch_id"}},"depth_mm":10
  }},
  {"operation":"document.save"}
]
```

Run `swcli batch-check capsule-batch.json --json` locally, or pass the decoded
array as `plan` to MCP `batch_check`. Neither performs a write. For execution
use one leased, writable part in the same session. Set `DOC`, `LEASE` and
`STAMP` from its document ID, lease acquisition and latest inspection.
Omit the final step to leave the changes in memory. The save needs an existing
native path and persists **all** outstanding changes in the part.

```sh
swcli --session modeler batch capsule-batch.json \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

Alternatively, pass the decoded array to `swcli.sdk.parse_batch_plan` and
supply its result to `Client.execute_batch` with `document_id`, `lease_id` and
`expected_update_stamp`. Execute only once.

This reference plan takes exactly the [public horizontal capsule](mixed-contour-sketch.md),
the immediate forward blind boss with a positive literal depth in millimeters
and an optional argument-free save. No cut, extra inspection, later explicit
stamp, alternative handle field or direction override is accepted. Plans
without references retain the existing ordinary batch behavior. The client
checks the closed native segments and echoed geometry against the request,
then sends the observed sketch ID with the new stamp. A bad receipt blocks
the next write. Inspect existing changes before recovery, since a stopped
batch can leave a sketch or solid in memory.

## Dedicated Windows check

With an installed wheel on a dedicated Windows x64 host, use a new direct
child of `RUNNER_TEMP` for `OUTPUT`.

```sh
python -I scripts/ci/verify-batch-contour-reference.py --output OUTPUT
```

The trial starts with a saved blank part, rejects a stale stamp and captures
the three successful wire exchanges. It measures the saved model, closes it,
reopens it resolved and read-only, rejects retired IDs and checks the fresh
profile, owner and blind definition. The expected volume is 2000 + 250π mm³,
surface area 800 + 150π mm² and centroid (0, 0, 5) mm. Preserve the part, wire
captures and `report.json` including the CAD and daemon exits. The earlier
[standalone capsule results](../verification/public-modeling-sheets-2026-12-12.md)
cover individual commands. They do not establish native batch acceptance.
