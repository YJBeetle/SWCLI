# Preview a batch sketch as SVG

From a checkout with SWCLI's Python dependencies installed, pipe a UTF-8
batch plan to the previewer or pass its filename. The script writes a
self-contained SVG to stdout. Use a fresh output filename.

```sh
python -I -B scripts/dev/preview-batch-sketch.py > rectangle.svg <<'JSON'
[
  {"operation":"sketch.rectangle","parameters":{"plane":"front","width_mm":40,"height_mm":30}},
  {"operation":"feature.extrude","parameters":{
    "sketch_id":{"$ref":{"step":1,"field":"sketch.sketch_id"}},"depth_mm":10
  }}
]
JSON
```

To preview the [horizontal capsule plan](batch-contour.md), save that page's
JSON as `capsule-batch.json` and run

```sh
python -I -B scripts/dev/preview-batch-sketch.py capsule-batch.json > capsule.svg
```

The script uses the same strict input parser and SDK check as
`swcli batch-check`. It accepts a centered front rectangle, a simple front
polygon in either winding, a four-segment horizontal capsule or a mixed
front contour. Each sketch must be followed by its referenced forward blind
extrusion. The check covers the entire plan, including optional inspection
and save steps where supported. No step runs. The script never connects to
a daemon or invokes a renderer.
The SVG metadata contains the batch-check summary, including
`executed=false` and `live_state_checked=false`.

## Mixed contour with a circular hole

This example draws the larger circular segment above an 18 mm chord.
Its outer bounds are X = 5 to 35 mm and Y = 8 to 35 mm. The hole is
6 mm across and centered at (20, 20) mm.

```sh
python -I -B scripts/dev/preview-batch-sketch.py > segment.svg <<'JSON'
[
  {"operation":"sketch.contour","parameters":{
    "plane":"front","profile":"mixed","start_mm":{"x":11,"y":8},
    "segments":[
      {"kind":"line","end_mm":{"x":29,"y":8}},
      {"kind":"arc3","through_mm":{"x":20,"y":35},"end_mm":{"x":11,"y":8}}
    ],
    "holes":[{"center_mm":{"x":20,"y":20},"radius_mm":3}]
  }},
  {"operation":"feature.extrude","parameters":{
    "sketch_id":{"$ref":{"step":1,"field":"sketch.sketch_id"}},"depth_mm":6
  }}
]
JSON
```

With `profile="mixed"`, supply a closed loop of 2–64 ordered segments,
including at least one line and one arc. For `arc3`, the arc passes through
`through_mm`. For `arc`, supply `center_mm` and `direction` (`ccw` or `cw` in
sketch XY). Omit `holes` for a solid profile or supply 1–16 disjoint circles
strictly inside the loop. The extrusion takes only the step 1 sketch
reference and `depth_mm`. An optional final `document.save` takes no arguments.

## Reading the sketch

The front plane uses millimeters with positive X to the right and positive
Y up. Outer width and height include the capsule's two semicircular ends.
Mixed contours use circular SVG arcs and cut out each hole regardless of
loop winding. Bounds include the endpoints and the horizontal and vertical
extrema swept by each arc. The panel counts outer segments and circular holes.
The side panel shows the requested +Z depth and coordinate bounds in the
original sketch frame. A dot marks the origin at the intersection of dashed
axes when visible. A distant origin stays outside the plot so that the
profile remains readable.

The preview fits both axes at one scale. An outer span or a hole diameter
below three SVG units at the default 1200 × 760 size gets a warning.
For a subpixel rectangle, a stroke marks its long axis even if the renderer
drops the fill. Read the
dimensions for narrow features. Stroke thickness has no physical meaning.
The diagram represents nominal inputs and cannot establish native geometry,
document state, or a successful extrusion.

A successful preview returns 0. Invalid JSON, unsupported plans and failed
checks return 2 with a diagnostic on stderr and no SVG bytes. Shell
redirection can still create or truncate a file before Python starts.
