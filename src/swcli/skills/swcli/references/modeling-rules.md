# Modeling and native observation rules

Read these for modeling, dimension/feature edits, entity observation or drawing creation.
The [usage guide](usage.md) contains the concrete workflows and schema examples.

- If `sketch.list` is advertised, discover fresh live sketch handles after
  opening/reopening a part, then inspect the returned IDs. Never reuse IDs
  from a closed document or assume listing also discovers dimensions.
- If `dimension.discover-diameter` is advertised, recover the observable unique
  single-circle diameter using a fresh exact sketch ID. Unobservable is not
  absent; do not guess by name or create a replacement dimension on failure.
- For hosts advertising driving dimensions, use their returned dimension handles
  and inspect parameter ownership before editing. A diameter is not a radius;
  edits target the current configuration and must not override equations or
  design tables. See the usage guide's parameterized-circle workflow.
- For `sketch.contour`, use the [horizontal capsule workflow](usage.md#horizontal-capsule) by default or explicitly select a [mixed loop](usage.md#mixed-loop).
- Use [sketch.loops](usage.md#disjoint-loops) for independent outer boundaries in one sketch. Fetch fresh element references after creation. A sketch ID alone addresses the whole sketch.
  Require a front-plane capsule with explicit closure, a document ID, lease and
  current update stamp. Use a fresh stamp for the blind boss or blind cut.
  Broader offline preview shapes are outside the public write scope.

- For supported rectangles, positioning and size are separate: `sketch.fix-center`
  is explicit; `sketch.dimension-rectangle` does not anchor the center implicitly.
  Inspect/edit the returned width/height roles, not guessed native dimensions.
  See the usage guide's parameterized-rectangle workflow and discovery limits.
- If feature observation/depth editing is advertised, use returned exact feature
  handles, not tree names. Inspection is read-only, not edit eligibility.
  `feature.set-depth` has narrow profile/scope/control guards; equal depth still
  performs native selection access and can advance the update stamp. Read the
  usage guide's depth-editing boundary before editing or handling a failure.
- Verify native state and geometry after a change. A failed operation can leave
  partial geometry; inspect before retrying. Do not claim automatic rollback,
  full constraint solving, or exact measurements from approximate body boxes.
- If `entity.list/inspect` is advertised, use the returned `e-` handles for exact
  read-only faces (default) or edges (explicit `--kind edge` on both commands).
  Never infer kind from an opaque ID. A configuration/stamp change permanently
  retires both kinds; rediscover and reconsider the target, never choose the
  nearest-looking entity. Untrimmed surfaces/curves and raw edge parameters
  are not trimmed boundaries, length/closure guarantees or edit authority.
  See the usage guide for scope/units and unknown/stale handling.
- If `feature.fillet` is advertised, read
  the guide's single-edge boundary first. Use a freshly observed edge ID;
  possible creation retires face/edge IDs even on failure. Do not retry a failed
  fillet or assume its returned feature supports extrusion depth editing.
- For a host advertising `drawing.standard-views`, read the
  guide's drawing workflow. It needs an explicit A4 DRWDOT, projection and a
  saved clean source/configuration. Do not infer drawing creation from PDF/DWG
  export support or save/modify the source to bypass a refusal.
- For `assembly.targets.list/validate`, read [the target contract](assembly-targets.md)
  first. Use exact `at-` assembly-face IDs and their `as-` snapshot in the issuing
  session/worker/document. The ASM must already be active and all documents clean
  readonly; the daemon never activates it. Validate compares every target and
  grants no write authority. Do not reuse part IDs, refresh a stale token silently,
  or treat readonly/native37 evidence as a mate-tree CAS or write/save-reopen gate.
