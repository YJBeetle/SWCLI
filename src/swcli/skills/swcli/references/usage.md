# Agent usage guide

This guide is for AI systems **using** SWCLI, rather than maintaining its source.
It is distributed with the skill and Python package. Use the running daemon's
capabilities to resolve version differences; pre-release interfaces can change.

## Choose a workflow

Start with the task at hand.

- [Connect and discover](#connect-and-discover): host identity, JSON envelopes and supported scope.
- [Select documents and coordinate writers](#select-documents-and-coordinate-writers): sessions, leases and stamps.
- [Check an assembly open](#assess-assembly-coverage) and [measure a selected pair](#measure-a-selected-pair).
- [Edit an existing model](#edit-an-existing-model) and [verify a drawing refresh](#verify-a-drawing-refresh).
- [Navigate drawing sheets](#navigate-drawing-sheets) under a guarded read-only open.
- [Run or cancel a batch](#run-an-ordered-batch) on one leased document.
- [Save a profile and check it in another process](#verify-a-saved-profile).
- [Compare drafting settings](sdk.md#compare-drafting-settings) on open documents.
- [Check an offline update](#check-an-offline-update) for a standalone pip installation.
- [Model and verify](#model-and-verify) with sketches and parameterized geometry.
- [Drive a full-circle hole pattern](#full-circle-hole-patterns) or [check a loft scope](#inspect-a-loft-scope).
- [Read and edit file metadata](#read-and-edit-file-metadata): properties and document options.
- [Observe features and edit depth](#observe-features-and-edit-depth): feature guards.
- [Observe exact faces and edges](#observe-exact-faces-and-edges-since-a8): stale handles and geometry.
- [Create a drawing](#create-a-drawing): supported drawing workflow.
- [Export files](#file-exports) and [recover after a failure](#recover-after-a-failure).
- [Compare geometric evidence](#compare-geometric-evidence) when reporting samples, contact or mesh deviations.

For Python scripts use [SDK](sdk.md); for agent tools use [MCP](mcp.md);
for TLS and large files use [remote files](remote-files.md).

## MCP clients

Use [the MCP guide](mcp.md) for stdio configuration, explicit daemon start/stop,
host launcher selection, read-only status, remote use and multi-client sessions. MCP tool
responses contain the complete protocol envelope; the CLI field paths below
apply only to CLI output. Both routes share the same live operation schemas,
COM worker, native limits, lease/CAS checks and execution-host paths.

## Connect and discover

```bash
swcli version --json
swcli daemon status --json
swcli capabilities --json
```

Compare `client_version` and `protocol_version` from the client with
`server_version` and `protocol_versions` from the daemon. Check `host_connected`
and, when present, `host.platform` and `host.solidworks_revision` from `capabilities --json`.
Report a missing host as unavailable. A newer client alone cannot add host support.
Discover the live operation schema, then check the host and document conditions.
For example, an advertised `assembly.mates.list` can still return
`UnsupportedAssemblyMateScope`. Report the actual refusal and inspect its
message before changing the setup. Never interpret this as an empty mate list.

The client runs on Windows, macOS or Linux. Within SWCLI, swclid's STA worker performs
SOLIDWORKS COM operations. Typed commands never start a daemon implicitly or
fall back to direct COM. For an authorized local Windows test:

```powershell
swcli daemon start --visible --json
```

The default start requires an exclusive host; explicitly use `--attach-existing`
only when sharing an existing interactive instance is intended. Attach mode
does not create a host if none exists and does not take ownership of it.

If `daemon start --help` advertises `--attach-pid`, native Windows can
target a specific process in the caller's desktop session. Require explicit
permission to share it. Check `daemon status --details --json` and use
`--attach-existing --attach-pid PID` with a local `127.0.0.1` endpoint.
A PID observed on another machine or a stale PID is unsafe. Verify the returned
host before selecting documents. On `HostTargetConflict`, check the endpoint.
Do not stop or redirect an occupied service. Keep one daemon per instance and
reacquire document IDs and leases after switching endpoints.

JSON stdout is UTF-8. When capturing native CLI output in Windows PowerShell
5.1, set `[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)` before
`ConvertFrom-Json`; its legacy decoder can corrupt Unicode or JSON delimiters.
The public plate example scopes and restores this setting for its CLI calls.
DockerSW starts its own service; do not launch a second Windows worker there.

Use `--endpoint HOST:PORT` or `SWCLI_ENDPOINT` for another endpoint. The current
default plaintext transport has no authentication. For remote use configure
certificate-verified TLS and token-file authentication using the
[remote/workspace guide](remote-files.md), or use an authenticated tunnel.
`--allow-remote` alone does not secure a listener. Native save/open/output paths
belong to the server. DockerSW's Linux entry point translates mounted Linux
paths for Wine; this is not a general remote file-transfer facility.

The capabilities summary publishes `operations` and
`export_formats` (adapter extensions grouped by `part`, `assembly`, `drawing`).
It does not probe whether every native translator is installed. Query details
only as needed:

```bash
swcli capabilities --operation sketch.rectangle --json
swcli capabilities --operation document.export --json
```

The selected view contains `operations: [NAME]`, `operation_schemas[NAME]` and
`operation_result_schemas[NAME]`. Check `x-swcli-context` before assembling a
request. `--full` explicitly requests all schemas; CI uses it for contract
validation, not as an agent's routine status probe. `daemon status` contains
runtime state only. Older clients may expose only the full default catalog. `--help` is available locally.
If the host lacks a requested operation, consult the
[official SOLIDWORKS API workflow](solidworks-api.md) for the uncovered part.

### JSON field paths

Always check the process exit code first; a missing JSON key is not an empty
successful result. Current CLI views deliberately distinguish protocol status
from typed CAD results; do not apply one view's `jq` path to another.

| Command | Successful JSON fields |
| --- | --- |
| `version --json` | `.client_version`, `.protocol_version` |
| `daemon status --json` | `.success == true`, runtime `.result.host_connected`, `.result.host` |
| `capabilities --json` | top-level `.operations`, `.export_formats`, `.server_version` |
| `document list --json` | `.ok == true`, top-level `.count`, `.documents` |
| Typed open/create/export | `.ok == true`, `.document` or `.artifact` as described by that operation's result schema |

Status failures use `.success == false` and `.error.code`; capabilities/typed
CLI failures use `.ok == false` and usually `.error.type`. Read `.error.message`
as well. Capabilities success does not contain an `.ok` field.

### Host identity and visibility

`host` is null when unavailable. Its `process_id` is the SOLIDWORKS Windows
process ID, including inside Wine, **not** the Linux/macOS host PID. Do not
compare it directly with host `ps`; OS PID mapping belongs to the host product.
`owned_by_daemon: true` identifies a host acquired for daemon ownership;
`shared_interactive: true` means explicit attachment without ownership.
`visible` reports the SOLIDWORKS application visibility, not proof that its
window is foreground, unminimized or the same instance as a host menu's window.
The flags do not grant permission to stop or modify a user's host/documents.

### Current modeling limits

For supported hosts, SWCLI provides origin-plane (`front`, `top`, `right`) rectangle and
full-circle sketches, polygons, the [front-plane capsule](#horizontal-capsule)
development candidate, boxes, blind boss/cut extrusions and the documented narrow
dimension/depth edits. Check the host catalog for `plane.create` (offset or midplane),
`document.set-curve` (edit an existing equation curve) and `feature.guided-loft`
(ordered sections and guides). Each operation has its own geometry limits. The narrow fillet and chamfer scopes are described below.
Assembly insertion accepts approximate-center
coordinates, not a verified exact transform or mates. Entity observation does
not imply entity-targeted editing. These are CLI limits, not SOLIDWORKS limits;
check the actual advertised version before proposing a workflow. A voxel-style
composition is a reasonable bounded example; do not promise organic sculpting
or invent an unsupported operation to make a requested model seem achievable.

## Check an offline update

Identify the installed client with `swcli version --json`. For a bundled
client, use the app's or container's own update process.
For standalone pip installations check `swcli update --help` on both computers.
Only use these steps if the listed options exist. Replace `OLD` with the
offline client's version and `NEW` with a newer stable version, both as `X.Y.Z`.

On a trusted connected machine, use a directory that does not exist yet.

```bash
swcli update --download-dir swcli-files --from-version OLD --version NEW --json
```

Transfer the directory. Obtain the two `sums_sha256` values independently
through a trusted channel, installed version first. Never derive the expected
digests from the transferred files. On the offline machine, replace the digest
placeholders with those values and check both versions before installing.

```bash
swcli update --offline swcli-files --version NEW --sums-sha256 OLD_SUM NEW_SUM --check --json
```

Installation requires separate permission, saved work and a stopped local
daemon. With that permission, replace `--check` with `--yes`. Verify the
installed version afterwards. On failure inspect `rollback` before any retry.

## Select documents and coordinate writers

```bash
swcli --session bracket document open model.SLDPRT --json
swcli --session bracket document list --json
swcli --session bracket document inspect --document d-ab12cd --json
```

Replace example IDs with real returned handles. Open/create sets the requesting
session's current document. `document use ID` changes that current handle.
`--document ID` and `--document active` select a document for one call without
changing current. Temporary foreground activation restores the previous tab.
Different session names isolate current-document state, not SOLIDWORKS itself.

Document IDs are worker-local and expire on close or worker replacement. Sketch,
feature and dimension IDs are additionally scoped to their document; they are
not persistent native references or names. Reopening a file does not promise
the same IDs.

```bash
swcli --session bracket document lease acquire --document d-ab12cd --ttl-seconds 60 --json
# Use the returned token, and the stamp from a recent document observation.
swcli --session bracket document rebuild --document d-ab12cd --lease l-ab12cd34ef56 --if-update-stamp 0 --json
swcli --session bracket document lease release l-ab12cd34ef56 --json
```

Reuse the same session with the token. Renew if work approaches expiry and
release after the guarded work; a crashed holder blocks cooperating writers
until TTL expiry. Leases are per daemon, not distributed/file locks. Reads and
human GUI actions are not prevented. A stamp conflict means re-inspect and
re-plan; do not blindly replace the stamp to force the original action.

### Navigate drawing sheets

Use a saved, clean, active drawing opened read-only, outside detailing and
view-only modes. Replace the IDs and update stamp below with live values
from the same daemon and session. Check the current sheet before switching.

```sh
swcli --session review document open drawing.SLDDRW --read-only --json
swcli --session review drawing sheet list --document d-ab12cd --if-update-stamp 7 --json
swcli --session review drawing sheet current --document d-ab12cd --if-update-stamp 7 --json
swcli --session review document lease acquire --document d-ab12cd --ttl-seconds 600 --json
swcli --session review drawing sheet activate Review-3 --if-current-sheet 定位-2 --document d-ab12cd --if-update-stamp 7 --lease l-123456789abc --json
swcli --session review document close --document d-ab12cd --lease l-123456789abc --json
```

Both reads return `sheet_names` in native tab order, `current_sheet` and
`update_stamp` without selecting anything. Names must be exact, nonblank,
unique ignoring case and at most 256 characters. Up to 256 tabs are supported.
The document must already be in the foreground. Activation changes the
shared foreground tab, so it requires a lease even on a read-only file.
Leave no selection, active drawing view, format edit or custom sketch edit.
An exact same-tab request returns `changed=false` without calling ActivateSheet.
A switch calls it once and checks the active tab, order, stamp and clean state.
No save, rebuild, retry or automatic rollback is requested. If
`mutation.may_have_changed` is true on failure or the response is lost,
inspect the drawing and its active tab again before deciding how to proceed.

### Run an ordered batch

For text property plans and front-plane extrusions of a centered
rectangle, a simple polygon, a horizontal capsule or a mixed contour, use
`swcli batch-check PLAN.json --json` first. This offline check reports the
reference edges and stamp sources without accessing the daemon. It does
not check live state, create a lease or authorize execution.

Use `swcli batch` with a trusted local plan and an existing document lease.
For example, save this UTF-8 JSON array as `review.json` to add a document
property and save the document. Replace the sample handles and stamp below
with the lease holder's session, document ID, token and observed update stamp.

```json
[
  {"operation": "document.property-add", "parameters": {"name": "Reviewed", "value": "Yes"}},
  {"operation": "document.save"}
]
```

```bash
swcli --session bracket batch review.json --document d-ab12cd --lease l-ab12cd34ef56 --if-update-stamp 0 --json
```

If `swcli batch --help` lists the options, add `--progress` and
`--cancel-file ./stop-this-run` to the same invocation. Use a fresh local
path. Progress events go to stderr as JSON lines. Final receipts go to stdout.
Creating the file prevents the next dispatch. An active operation can still
complete and save. Check `BatchCancelled`, `progress_error`, and the last
completed receipt before deciding what remains. Never replay the entire plan
because progress reporting failed.

Pass `-` instead of the filename to read standard input. A CLI plan contains
1–256 steps and is limited to 1 MiB. Each step names one catalog operation
that supports a selected document. Writes must support a lease. Check its parameter
schema with `swcli capabilities --operation NAME --json`. Omitted
`parameters` default to `{}`. The only other step field is an optional
nonnegative integer `expected_update_stamp`. The first step must agree with
`--if-update-stamp`. Later steps without an explicit stamp use the preceding
successful response's `result.document.update_stamp` for that same ID.
A missing or mismatched document stamp blocks the next dependent step.

A text property plan may copy an earlier result into a later `value` using
`{"$ref":{"step":1,"field":"property.evaluated_value"}}`. Count steps from 1.
Use only `document.property-add` and `document.property-set` in such a plan,
optionally followed by one `document.save`. Provide a literal `expected_value`
for every set. Keep both properties in the same scope and configuration.
A failed, cached, linked or unresolved source blocks the copy. Check the
[SDK example](sdk.md#ordered-batches) before using a reference.

For a separate modeling plan, a centered front `sketch.rectangle` may supply
`{"$ref":{"step":1,"field":"sketch.sketch_id"}}` as the next
`feature.extrude` step's `sketch_id`. Specify only `plane`, `width_mm` and
`height_mm` for the rectangle and `sketch_id` and `depth_mm` for the boss.
An optional third step `feature.inspect` accepts only
`{"$ref":{"step":2,"field":"feature.feature_id"}}` as its `feature_id`.
The read must confirm the same boss, blind depth and unchanged state.
Let later stamps chain automatically. Either path may end with `document.save`.

A second modeling plan starts with `sketch.polygon` on `front`. Use an
ordered `vertices_mm` array of 3–64 objects with literal `x` and `y` in mm.
Use one simple cycle without repeating the first vertex. Follow it with
the same referenced `feature.extrude` and optionally `document.save`.
Only the rectangle plan allows the extra inspection step.

A [horizontal capsule](#horizontal-capsule) may also supply its sketch ID
to the immediately following blind extrusion. Use `sketch.contour` with
`plane`, `start_mm` and `segments` as step 1 and the same sketch binding
and literal depth in step 2. Only an optional save may follow.

For a [mixed loop](#mixed-loop) on `front`, include `profile: "mixed"`
in the same plan. Omit `holes` or supply 1–16 internal circular holes
with `center_mm` and `radius_mm`. Review the preview and measurements
of each boss separately when combining several plans in one part.

The CLI uses [the SDK batch dispatcher](sdk.md#ordered-batches). It validates
the entire plan locally before sending requests. Each step has a separate
request ID and timeout. The daemon checks session and stamp on every
call. Only writes send the lease token. Global `--request-id` is unavailable for a batch. The CLI never renews
the lease, refreshes a stale stamp or retries a step. Release the lease when
finished. Other clients and GUI actions can still affect the session.

With `--json`, read `.ok` and the ordered `.receipts` array. Every entry has
`operation`, `request_id` and `status`. Inspect `response` for the daemon
envelope, including any partial result, or `error` for a local failure.

- Exit 0 means every step `succeeded`.
- Exit 1 means execution stopped. `.error.step` is the first unsuccessful
  step, numbered from 1. A refusal can be `failed` or `outcome_unknown`.
  Unsent requests are `not_executed`, including a step blocked by a missing
  stamp. Earlier changes and saves persist. Inspect the document and output
  files before deciding whether another write is safe.
- Exit 2 indicates invalid arguments or a rejected plan. Plan validation
  failures return an empty receipt list and send no daemon requests.

### Verify a saved profile

For clients supporting `batch.verify-reopen`, reserve an empty local reader
on a different Windows SOLIDWORKS PID. Use an isolated, named, writable part
and explicit permission for extrusion and saving. The writer needs a lease.
In `profile.json`, replace both sketch IDs with the same registered sketch.
Choose a point in exactly one material region in sketch-local mm, clear of
holes and boundaries. If you first edit a linked diameter, inspect again
and bind the extrusion to the fresh result.

```json
[
  {"operation":"sketch.inspect","parameters":{"sketch_id":"s-ab12cd","material_profiles":true}},
  {"operation":"feature.extrude-profile","parameters":{
    "sketch_id":"s-ab12cd","depth_mm":6,
    "profile_id":{"$ref":{"step":1,"field":"material_profiles","point_mm":{"x":10,"y":6}}}
  }},
  {"operation":"document.save"},
  {"operation":"batch.verify-reopen"}
]
```

Check the plan offline. Before execution replace the session, document ID,
lease, stamp, and both endpoints. Pin a shared reader with its actual
SOLIDWORKS PID. Reader and writer services must already be running.

```bash
swcli batch-check profile.json --include-types --json
swcli --endpoint 127.0.0.1:19581 --session modeler batch profile.json \
  --document d-ab12cd --lease l-ab12cd34ef56 --if-update-stamp 7 \
  --reader-endpoint 127.0.0.1:19582 --reader-pid 5678 --json
```

The reader opens the saved file read-only and checks its measured geometry.
Report the save and verification separately. A failed reopen or cleanup can
follow a successful save. Inspect both hosts before further action and leave
the writer's document open.

### Native document open modes

Omit `--mode` to keep the host's existing open behavior. To choose a mode, use
`swcli document open PATH --mode MODE --json` on a closed document.

| Input | Allowed modes |
| --- | --- |
| SLDPRT | `resolved`, `quick-view` |
| SLDDRW | `resolved`, `lightweight`, `detailing` |
| SLDASM | `resolved`, `lightweight`, `large-design-review` |

With `resolved` or `lightweight` assemblies, `--[no-]load-hidden-components`,
`--[no-]use-speedpak` and `--[no-]use-large-assembly-settings` map to the
corresponding native options. Unspecified options use native defaults. The large
assembly option temporarily changes an application preference on a daemon-owned
host and reports its restoration. A missing SpeedPak or an ineligible model can
limit what SOLIDWORKS loads.

The JSON response includes `open_mode.requested`, `open_mode.actual` and
`open_mode.matches_request`. If SOLIDWORKS mixes lightweight and resolved
components or views, the actual mode is `mixed`. `unknown` and a null match
indicate that the native state could not be determined, such as an assembly
without any loaded components. A successful open supplies the document ID even
if the native mode differs. Native errors and warnings remain in the open receipt.

### Assess assembly coverage

For a closed, trusted assembly that the task allows you to open, request the
desired mode explicitly. Replace the example path with one on the execution host.
For a document already in use, inspect its current state without reopening it.
Check the live schemas for `explain_load` and `assembly_references` before using
these options. Older hosts can still provide the raw masks and mode counts.

```bash
swcli --session review document open example.SLDASM --read-only --mode resolved --explain-load --json
```

Read the typed CLI result in three passes.

1. Check `ok`, document ID and path. Check `open_mode.actual_read_only`,
   `actual` and `matches_request` against the request.
2. Preserve `api_errors` and `api_warnings` separately. They are bitmasks
   with different native enums. On SOLIDWORKS 2025, `api_errors & 2` flags
   file not found. Independently, `api_warnings & 2` flags read-only and
   `api_warnings & 32` flags a need to rebuild. Keep any other bits for
   diagnosis. With `ok=true`, `matches_request=true` and both masks equal
   to 2, report a read-only warning and a file-load error. The identity of
   the missing file and completeness of the assembly remain unverified.
3. Read assembly `resolved_count`, `lightweight_count` and `suppressed_count`
   inside `open_mode`. The drawing field `unloaded_count` is not an assembly
   count. A suppressed instance can be intentional. A missing document-list
   entry cannot identify a broken reference. Record unknowns separately.

For an active assembly, use its current ID and stamp. Read the whole inventory
first with `--assembly-references`. If you know the exact occurrence names and
may read local sibling file headers, the following example adds both checks.

```bash
swcli --session review document diagnose --document d-abcdef --if-update-stamp 412 \
  --assembly-references --reference-pair Base-1 Rotor-1 --check-reference-files --json
```

Check `assembly_references.coverage` and `pair.coverage` separately. A loaded
pair may be part of an incomplete assembly. `interference_checked` stays false.
Compare `reported_path` with `loaded_path` when available. A suppressed
instance can still report an old directory after a move. `sibling_candidate`
only describes a same-name file beside the assembly. It establishes no identity.
The optional check reads at most the first KiB per file per pass, on local
sibling parts and assemblies only. `present` does not validate CAD content.
An open can leave even a read-only assembly marked modified. Preserve that
state and report it before any close, rebuild, or save.

For a suspected missing dependency, compare expected and resolved paths and
configurations where available. A Git LFS pointer or conflict text in place of a
CAD payload is a clue. Matching a stored hash alone cannot prove a usable model.
After a separately authorized repair, verify a fresh read-only open on an isolated
copy. Recheck the masks and resolved occurrences. Never rewrite or fetch files
as a side effect of diagnosis.

## Model and verify

### Edit an existing model

Record the target ID, path, configuration, stamp, active document and modified
flags on the target and referenced documents. Check rollback position, suppression,
dependencies and baseline geometry before choosing an edit. If a user switches
documents or edits the target, recheck those bindings before continuing.

Check whether the host offers `document.preview-variables` for this source. A disk copy
cannot represent unsaved changes. For an authorized application, request
`prepare_apply` in the preview and use the returned one-use `preview_id`
with `document.apply-variables` under its own guards. Saving is separate.
For other edits, confirm which copy or source the user authorized. Refresh
references after selection access or rebuild, then check downstream features
and the geometry that matters (e.g. fillet radius and every patterned hole).
Check both added and removed volume when comparing states. Net zero can hide
material moved from one region to another. If persistence matters, verify
the saved result by independently reopening it read-only.

### Verify a drawing refresh

A rebuild can return success while a referenced part becomes dirty in memory,
even when that part was opened read-only. Compare background stamps and save
flags before saving or exporting. Stop on unexpected changes. A top-level
assembly rebuild does not certify deeper levels. Confirm the drawing points
to the intended source and configuration. Compare a view or linked dimension
against the edited geometry and check an unaffected region as a control.
A strict export refusal on a dirty drawing requires a decision about saving.
Do not drop `--strict` to get past it. After an authorized save, verify
the requested output itself. File size alone cannot detect a stale view.

### Create a new model

On hosts advertising these operations:

```bash
swcli --session bracket document create --type part --json
swcli --session bracket sketch rectangle --plane front --width-mm 100 --height-mm 50 --json
swcli --session bracket document inspect --detail structure --json
swcli --session bracket document diagnose --json
```

The rectangle is a fresh sketch using millimeters in sketch-local coordinates.
Its result verifies native edges after leaving edit mode, but does not add
driving dimensions or guarantee full definition. Preserve its sketch ID for
later supported feature commands; do not substitute a feature name. Hosts
advertising `feature.extrude` accept `swcli feature extrude SKETCH_ID
--depth-mm 20 --json`; it requires an unabsorbed 2D sketch in the selected part.
`--reverse` and `--no-merge` are explicit optional choices. Hosts advertising
`sketch.circle` accept `swcli sketch circle --plane front --radius-mm 8 --json`
with optional local center coordinates. Radius means radius, not diameter;
the closed sketch result verifies a single complete native circle. Its handle
can also be passed to `feature extrude`. A new
document is unsaved: do not assume `document save` names it or that export saves
the native source. Hosts advertising `document.save-as` accept:

```bash
swcli --session bracket document save-as new-part.SLDPRT --json
swcli --session bracket document close --json
swcli --session bracket document open new-part.SLDPRT --read-only --json
swcli --session bracket document inspect --detail structure --json
swcli --session bracket document diagnose --json
```

Hosts advertising `sketch.polygon` accept:

```bash
swcli --session bracket sketch polygon --plane front --vertices-mm '[[0,0],[20,0],[0,15]]' --json
```

The 3–64 ordered numeric pairs use sketch-local millimeters with implicit
closure. Do not repeat the first point. Simple concave and either winding order
are allowed; holes, arcs, self crossing/touching, redundant collinear vertices
and ambiguous short edges are refused. Coordinates locate geometry without
adding driving dimensions or guaranteeing full definition. Preserve the exact
returned sketch ID for blind extrusion/cut. Through-all and feature depth
editing are separately scoped. Depth editing on a14 supports triangles and
axis-aligned concave L profiles. Through-all supports the documented circle and
rectangle profiles. Partial creation
is not rolled back; inspect the returned surviving sketch handle on failure.

On supported hosts, save-as accepts parts (`.SLDPRT`), assemblies (`.SLDASM`)
and drawings (`.SLDDRW`). It rejects
existing targets; use the host's advertised schemas, not an
older package's assumed support. There is no overwrite or copy mode. Assembly
and drawing references are not copied or requested to be saved; this is not Pack and Go.
Renaming preserves the live document/lease/sketch IDs,
but close/reopen creates a new document handle and drops the old handles. Its
file-size/native-state checks are not a full integrity proof; reopen and verify
the geometry. Saving is allowed only when the task authorizes source changes.
Use only the save-as/feature operations the host advertises.

For hosts advertising assembly creation and insertion, use
`document create --type assembly` and
`assembly add-component PATH --document ID`. Open the saved, clean source PRT
first; insertion never opens or saves it implicitly. Choose an explicit
configuration when needed. Millimeter insertion coordinates are approximate
native component-center inputs, not an exact transform or mate guarantee.
Insertion failure may leave a modified assembly: inspect before retrying.
Native ASM/DRW saving does not package references; keep them accessible on
reopen. Check the running daemon's schemas instead of assuming a client version
also upgrades a managed DockerSW/MacSW host.

### Measure a selected pair

Check [assembly coverage](#assess-assembly-coverage) first. Replace all
example identifiers, stamps, occurrence names and poses with actual values.
In one session, bind the two distinct open source parts and keep the
assembly active. Verify which occurrence is fixed and which moves, their
source configurations and their initial placements. Inspect the preflight
result before deciding whether the second command applies.

```bash
swcli --session review assembly scan-preflight --document d-abcdef --if-update-stamp 412 --json
swcli --session review assembly scan-solids --document d-abcdef --if-update-stamp 412 \
  --part-document d-fixed1 --part-update-stamp 235 --fixed-component Base-1 \
  --moving-part-document d-wheel1 --moving-part-update-stamp 310 --moving-component Rotor-1 \
  --selected-pair-only --snapshot-pose --rotation-axis '[0,0,1]' --pivot-mm '[0,0,0]' \
  --angles-deg '[0,5,10]' --interference-details --json
```

This example applies a virtual rotation around the assembly Z axis through
the origin. Record the input angles, axis, pivot, units and initial pose.
Afterward confirm that the actual placements, active document, selection,
configuration, save flags and stamps remain as observed before the scan.
List the tested pair and any excluded, unresolved or unverified instances.
Keep a separate conclusion for whole-assembly coverage.

For an already active assembly, `swcli assembly scan-preflight --document DOC_ID
--if-update-stamp STAMP --json` reads selection count, rebuild state, document
flags and up to 64 top-level component instances. A writable assembly or a
nonempty selection can be inspected without clearing it. Compare
`source_face_count` and `status` for a loaded, configuration-matched part
with `component_face_count` and `component_status` for each instance.
A resolved part instance reports its own solid count even when the source
reports `configuration_mismatch` or `unsupported_bodies`. For one solid,
`component_body_info` is the raw GetBodies3 code. Codes 0 and 1 have face counts.
Other codes alone do not identify which feature changed the instance.
Missing counts are unknown. Even matching counts within the limit do not
verify topology, mates or interference.

For a default virtual motion check, open the saved fixed and moving parts and then
their assembly resolved, read-only and clean in one session. Keep the assembly
active. `assembly scan-solids` uses two distinct one-solid source documents,
with at most 2048 input faces per source and per component instance. Check
both counts against the running daemon's preflight `face_limit` before scanning.
Bind all three document IDs and current stamps,
and specify the exact fixed and moving instance names. The default accepts
only two unmated components. If a third unmated component is another floating
instance of the moving source and configuration, name it with
`--peer-component`. The scan checks its placement and identity but excludes
it from the calculation. Swap the two floating names in a second scan to
measure the other pair.

For an unmated assembly with 2 to 64 top-level instances, use
`--selected-pair-only` to check and scan just the named fixed and moving
instances. They still require two distinct source parts. Other instances are
not analyzed, so the result says nothing about their interference. This option
excludes `--peer-component`. In SDK or MCP requests, pass `selected_pair_only`
as true or omit it. A successful response echoes the flag when requested.

To scan from the current poses in a mated assembly or with clean writable
documents, combine `--selected-pair-only` with `--snapshot-pose`. In SDK or MCP
requests, set both `selected_pair_only` and `snapshot_pose` to true. Both flags
are echoed on success. Keep the assembly active and all three documents clean and resolved.
Keep one assembly configuration. A snapshot accepts up to 256 configurations
per source part when its active name exactly matches the instance reference.
Check each source with `assembly scan-preflight` before scanning. A
`configuration_mismatch` blocks a default snapshot. To measure the currently
resolved instances, pass both exact reference names in fixed then moving order,
e.g. `--instance-configurations '["Default","Short6"]'` (`instance_configurations`
in SDK/MCP). Check the references in `placements`. The volumes in
`source_volumes_mm3` describe the scanned instance bodies. This does not
switch configurations or certify the rebuild state of inactive configurations.
By default both bodies must be normal (code 1). For a snapshot with a user
body (code 0), check the two single-solid instances in preflight and pass
their exact codes in fixed, moving order, e.g. `--instance-body-info '[0,1]'`
(`instance_body_info` in SDK/MCP). The user body is measured in the assembly
even if its volume and face count differ from the source part. Preflight reports
the instance limit separately from the source limit. The snapshot checks
the instance face limit itself. Never substitute the source for a rejected body.

Snapshots allow up to 32 unmarked component or face selections. The scanner
checks order, type, mark, object and owning instance without clearing or
restoring selections. Other scan modes still require an empty selection. The scan moves temporary copies without
activating documents, rebuilding or solving mates. Sampled poses may violate
the actual mate constraints.

Use an assembly axis and pivot for rotation, or both local gear descriptions
for a coupled scan. `--observe-distance` requests native point pairs. A positive
witness records a sampled distance. An unknown distance must remain unknown.
`--interference-details` adds intersection volumes and centroids.
`--interference-faces` adds temporary face areas and sample points, limited to
128 faces per side per sample and 4096 across the request. No scan
proves clearance between samples or solves mates. For real mate changes use
the lease-bound `assembly mates` operations and verify the resulting pose.

### Compare geometric evidence

- Bounding boxes help select candidates. Use native solid intersection to
  measure overlap at each tested pose. Review individual regions and, when
  available, request source traces with `--interference-details`,
  `--interference-faces` and `--trace-interference-faces`. Preserve unresolved mappings.
- Report adjacent tested angles around a contact change and untested gaps.
  Two clear samples can hide an intervening collision. A native point pair
  alone does not establish global clearance, penetration depth or angular play.
- For mesh comparisons, specify units, transforms, sampling density, direction
  and region. Report unmatched samples and missing faces. Finite bidirectional
  samples do not bound all deviations. Keep fitting and engineering tolerances
  with the caller.

### Inspect sketches

If `sketch.inspect` is advertised, use `swcli sketch inspect SKETCH_ID --json`
to re-observe current native geometry, constraint code and absorption/owner
state, even after the sketch becomes a feature's profile. This is read-only and
does not activate or edit the document. Coordinates/radii are sketch-local mm;
transform translation remains native meters. Lines/arcs are decoded, other
types have null geometry and an explicit incomplete warning. Respect the
segment limit and never use these array indices as stable entity references.
The constraint code is `swConstrainedStatus_e`, not a promise that the sketch
is dimensioned or design intent has been verified.

If `sketch.list` is advertised, `swcli sketch list --document DOCUMENT_ID --json`
discovers 2D profiles in an opened/reopened part, including absorbed profiles.
Use the returned IDs with `sketch inspect`; listing preserves foreground,
session current and native document state. Repeated listing retains IDs for
the same live native sketch, but close/reopen requires fresh discovery.
Respect `--max-sketches` (default 1000); traversal/limit errors are not a partial
successful list. It does not discover 3D sketches or saved dimension handles.

If `dimension.discover-diameter` is advertised, use
`swcli dimension discover-diameter SKETCH_ID --document DOCUMENT_ID --json`
to recover the observable unique diameter of an exact single-circle profile,
including an absorbed sketch in a reopened part. Use its returned fresh
`m-xxxxxx` with `dimension inspect/set`; never reuse the old closed-document ID.
Discovery is read-only and preserves foreground, session current and native
state. It does not enable display or create a missing dimension. An empty chain
means observation is unavailable, not proof of absence; ambiguity/incomplete
observations fail without a handle. Report the limitation instead of guessing
by name or forcing display changes. A discovered equation/design-table-controlled
dimension is observable but remains protected from typed value editing.

If capabilities advertises the a5 driving-diameter operations, an exact registered
single circle can become a parameterized profile:

```bash
swcli sketch dimension-diameter SKETCH_ID --diameter-mm 16 --json
swcli dimension inspect DIMENSION_ID --json
swcli feature extrude SKETCH_ID --depth-mm 10 --json
swcli dimension set DIMENSION_ID --value-mm 20 --json
```

Replace placeholders with returned `s-xxxxxx`/`m-xxxxxx` handles, and use the
document/session/lease/stamp context for the task. Creation requires an unabsorbed
complete circle with no dimensions. Inspect is read-only; set works after
absorption and changes only the reported current configuration. It refuses
equation/design-table control, driven/read-only dimensions and existing edits,
rather than overriding parameter ownership. Verify circle radius/center, native
value, rebuild health and actual downstream body metrics against the task.
Neither adding a diameter nor changing its value fully constrains the center.
Failure may leave a partial dimension with a usable handle. Foreground recovery
failure is an error with retained native evidence, not permission to repeat the
mutation. These commands are available since a5, not in the older a4 package.

### Driving a through-hole center

Check capabilities for all three names.
Use one active single-configuration part in a daemon-owned hidden SOLIDWORKS
33.5.0 instance. Clear selections and leave sketch edit mode. Each command
requires the exact document ID and current update stamp. Preserve any required
lease on writes. Stop on failure, since partial dimensions can remain.

1. On an unsaved 40 × 30 × 10 mm plate centered in X/Y on the Front plane,
   draw a radius 3 mm circle at (4, 5) mm on that plane. Drive its diameter
   to 6 mm. Pass the returned IDs to `sketch.dimension-circle-position`.
2. Cut through all with the same profile and rebuild. Use
   `dimension.set-circle-position` once per axis with the latest stamp.
   Change only the requested offset. Keep X and Y positive and the hole clear
   of every edge. Verify the diameter, other axis, rebuild and solid centroid.

```powershell
swcli sketch dimension-circle-position SKETCH_ID --diameter-id DIAMETER_ID --document DOC_ID --if-update-stamp DIAMETER_STAMP --json
swcli feature cut-extrude SKETCH_ID --through-all --document DOC_ID --json
swcli document rebuild --document DOC_ID --json
swcli dimension set-circle-position SKETCH_ID --axis x --value-mm 8 --document DOC_ID --if-update-stamp REBUILD_STAMP --json
swcli dimension set-circle-position SKETCH_ID --axis y --value-mm 7 --document DOC_ID --if-update-stamp X_STAMP --json
```

3. After authorized save, close and clean read-only reopen, find the new
   absorbed circle ID with `sketch list` and `sketch inspect`. Call
   `dimension.discover-circle-position` using
   `swcli dimension discover-circle-position NEW_SKETCH_ID --document NEW_DOC_ID --if-update-stamp OPEN_STAMP --json`.
   Compare `dimensions`, `geometry_mm` and `metrics`. Expect (8, 7) mm and
   Ø6 mm here. Never reuse old IDs or infer edit permission from these values.

### Full-circle hole patterns

Check capabilities for `feature.full-circle-pattern`. Use the registered through-all Cut ID
and the disk **outer cylinder face** ID in that order. Supply `--total-instances` (2–60,
including the seed), `--document`, `--lease` and `--if-update-stamp`. This operation
requires a single disk with one offset axial hole and sets equal spacing over a full turn.
On versions advertising `principal_axis`, pass `--principal-axis x` (YZ) or
`--principal-axis y` (ZX) consistently for creation and count edits, including
edits after reopening. Read the UV coordinates in that order. For Z, omit the
option and use the original XY fields. Tilted axes are unsupported.
Use `feature.circular-pattern` for the supported straight-edge pitch combinations.
If the write outcome is uncertain, inspect the part before any further edits.

If available, use `feature.set-circle-count` once after explicitly saving the
new pattern in the original session and lease. Pass the registered pattern ID,
`--expected-instances` and `--total-instances` including the seed, plus the
same document, stamp and lease flags. Selection access consumes the edit.
Refresh geometry IDs and explicitly save the result if required.

For a clean saved disk reopened writable, register a fresh pattern ID using
`feature list --circular-patterns` and pass `--reopen-sha256` with the verified
lowercase SHA-256 of the saved input. Use a current lease and update stamp.
Listing a pattern alone does not establish edit eligibility. Only a single
through cut with a full circle pattern on a supported disk is accepted.
Do not retry after selection access, even with a newly listed ID.

### Inspect a loft scope

For `document.verify-loft-scope`, read `loft_scope.guides` in native order for
two guides. Check each guide's intersections with every section. Single-guide
results retain `guide` and optional `guide_intersections`. Refresh the stamp after access.
An explicit zero count remains a refusal. If present, `empty_scope_rollback_order[i]`
gives the temporary rollback index of snapshot solid `i` (zero for a single
solid). It does not identify a member of the loft scope or authorize repair.
A passive count of -1 means unknown.

### Mixed loop

For a single ordered loop on front, top or right, opt into `sketch contour --profile mixed`
with an explicit document ID, lease and stamp. Supply a sketch-local start in mm
and 2–64 segments including both lines and arcs. Each segment needs `kind`
and `end_mm`. Use `arc` with `center_mm` and `direction` (`cw` or `ccw`),
or `arc3` with `through_mm` for a point along the desired arc.
Return exactly to the start. Check native closure and refresh the stamp.
Batch preflight and estimates for this profile require the front plane.
Estimates describe an isolated extrusion. Measure again after merging solids.

### Disjoint loops

Check for `sketch.loops` in daemon capabilities. Use a writable part, an
explicit document ID, its current update stamp and a lease from the same
session. Use `--plane front`, `top` or `right`, or pass `--plane face --support-id e-…`
for a planar face or `--plane reference --support-id f-…` for a datum.
Check the sketch transform before editing. Supply `--loops` with one JSON
array of 1–16 outer loops. Each has a sketch-local `start_mm`, ordered
`segments` and optional `holes`. Use 3–64 straight edges or the mixed
line and arc syntax above. Close each loop exactly. Keep outer loops
separate, without touching, crossing or nesting them. Each hole needs
`center_mm` and `radius_mm` inside its own loop. Omit empty hole lists.
Allow at most 16 holes per outer loop and 256 primitives in total.

The zero-based indices in `geometry_verification.loops` describe the
returned segment and hole arrays. To get live contour and endpoint IDs,
use `sketch inspect SKETCH_ID --references` with the returned document ID
and stamp. Reopen requires fresh IDs. A whole-sketch extrusion may include
other boundaries. Do not use it to target one loop.

For equal holes in one outline, check that `sketch.link-diameter` advertises
`profile_id`. Inspect with `--material-profiles --circle-relations` and match
the region's `hole_contour_ids` to the circles' `references.contour`. Submit
that `--profile-id` and all 2–16 corresponding segment IDs in `--segment-ids`,
driver first. Without a profile ID the command requires every circle in the
sketch. Only one diameter driver and its direct equal-radius links are
supported per sketch. Creation temporarily suppresses the input prompt on
an owned worker. Query new IDs and check the solved geometry after each edit.

For the first solid in an active writable single-configuration part, check
for `feature.extrude-profile`. Run `sketch inspect SKETCH_ID --material-profiles`
at the current document ID and stamp. Match segment groups by their
`references.contour` and verify the chosen profile's outer contour and all
hole IDs. Use the returned `sp-` ID with `feature extrude-profile SKETCH_ID
--profile-id PROFILE_ID --depth-mm D --document DOC --if-update-stamp N --lease LEASE`.
Start the first solid from an unconsumed sketch on a standard origin plane.
For one existing solid use `--material add` or `--material cut` with the
intended direction. A planar support is required. `--depth-mm` includes
any gap specified with `--support-distance-mm`. Check net depth and volume.
It includes all inner circles of that outline. Inspect again after edits
or reopening. Check `mutation` on failure and never repeat an uncertain write.

### Horizontal capsule

Check that the daemon advertises
`sketch.contour` and the intended feature operation. Use a writable part in
session `modeler`. Set `DOC` to its explicit document ID, `LEASE` to
`lease.lease_id` from `document lease acquire` and `STAMP` to
`document.update_stamp` from `document inspect` in that session.

Without a profile option, only one new horizontal capsule on `front` is accepted. Use sketch-local
millimeters, positive span and radius. Start at the lower left tangent point,
go right, trace the right semicircle counterclockwise, go left, then trace
the left semicircle counterclockwise. Each center lies midway between the
arc endpoints. The last endpoint must exactly match `start_mm`.

```bash
swcli --session modeler sketch contour --plane front \
  --start-mm '{"x":-10,"y":-5}' \
  --segments '[
    {"kind":"line","end_mm":{"x":10,"y":-5}},
    {"kind":"arc","center_mm":{"x":10,"y":0},"end_mm":{"x":10,"y":5},"direction":"ccw"},
    {"kind":"line","end_mm":{"x":-10,"y":5}},
    {"kind":"arc","center_mm":{"x":-10,"y":0},"end_mm":{"x":-10,"y":-5},"direction":"ccw"}
  ]' --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

Check exit status and `ok`, verify the target document and inspect the
four segments. Set `SKETCH` to the returned `sketch.sketch_id` and update
`STAMP` from the creation result's `document.update_stamp`. Choose one
operation per unused sketch. For a 10 mm boss use `feature.extrude`.

```bash
swcli --session modeler feature extrude "$SKETCH" --depth-mm 10 \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

For a 5 mm blind cut use `feature.cut-extrude` on a part with material
in the cut direction, for example a centered 40 × 30 mm front rectangle
already extruded 10 mm along the sketch normal.

```bash
swcli --session modeler feature cut-extrude "$SKETCH" --depth-mm 5 \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

Check rebuild diagnostics and measure the solid before any authorized save.
Through-all remains unsupported. The development depth candidate accepts
only the centered profile shown above, as the first solid and final feature,
with forward merged blind depth 10 mm and target 15 mm. Use the exact boss
ID from creation or a fresh `feature list` after writable reopen. Verify the
feature and geometry first. Supply the explicit document, lease and a current
stamp. Public Windows validation is pending.

```bash
swcli --session modeler feature set-depth "$BOSS" --depth-mm 15 \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

A successful result must show a committed rebuild, depth 15 mm and volume
about 4178.097245 mm³. No other target, equal-depth request or blind cut
qualifies for this capsule edit. On failure inspect the mutation flags and
the model before any further write.

### Parameterized rectangle

On a matching host advertising `sketch.fix-center`, `sketch.dimension-rectangle`
and `dimension.discover-rectangle`, a supported axis-aligned center rectangle
can have separate native width/height driving dimensions. These operations are
not in the a5 wheel; use capabilities rather than assuming a version upgrade.

```powershell
swcli document create --json
$rectangle = swcli sketch rectangle --plane front --width-mm 40 --height-mm 30 --center-x-mm 3 --center-y-mm 4 --json | ConvertFrom-Json
swcli sketch fix-center $rectangle.sketch.sketch_id --json
$size = swcli sketch dimension-rectangle $rectangle.sketch.sketch_id --width-mm 40 --height-mm 30 --json | ConvertFrom-Json
swcli feature extrude $rectangle.sketch.sketch_id --depth-mm 10 --json
swcli dimension inspect $size.dimensions.width.dimension_id --json
swcli dimension set $size.dimensions.width.dimension_id --value-mm 50 --json
swcli dimension set $size.dimensions.height.dimension_id --value-mm 35 --json
swcli document measure --json
```

Center fixing is an explicit design choice, not a hidden step in dimension
creation. It fixes the verified current center of a supported unabsorbed native
center rectangle; an exact existing fix is a verified no-op. Extra, suppressed
or origin relations are refused, not removed. Coordinates at (0,0) alone do
not prove an origin constraint. Do not move a profile or discard relations to
make a refusal disappear.

Size creation verifies both native driving dimensions and each solver step's
geometry/placement before returning width/height IDs. Failure can leave partial
dimensions without a public pair; observe state before a new attempt. `dimension
inspect` is read-only and reports native controls; `dimension set` changes only
the current configuration, preserving the other size and center and checking
rebuild diagnostics and applicable downstream body measures. Equation/design-
table, driven and read-only controls are not overridden. Verified width/height
does not imply general constraint solving or engineering approval.

After authorized native save/close/reopen, obtain a fresh profile with `sketch
list`, then use `swcli dimension discover-rectangle --document DOCUMENT_ID
SKETCH_ID --json`. It returns `.dimensions.width` and `.dimensions.height`, each
with a fresh live dimension ID for `dimension inspect/set`. Repeated discovery
of the same live native pair reuses those IDs; closed-document IDs stay expired.
Discovery observes without activation, selection or display changes and requires
one unambiguous exact native axis pair agreeing with independent geometry and
unchanged state. Missing/partial/ambiguous observations publish no IDs; an empty
display chain is not proof of absent dimensions. Do not create replacements or
guess names. Reads may observe a leased background document, but discovered
handles do not grant modification authority or bypass lease/stamp guards.

For a proposed width and height, call `dimension discover-rectangle` with both
`--target-width-mm` and `--target-height-mm`, an explicit `--document` and
`--if-update-stamp`. SDK and MCP use `target_width_mm` and `target_height_mm`.
Omit `--width-only`. Check both returned preflight targets before taking a
lease. This checks current driving controls and numeric resolution without
solving. A driving dimension can still belong to an overdefined sketch.
Rectangle preflight and size edits require an underdefined or fully defined
sketch. If the solver reports a conflict, inspect the relations before editing.
Use the returned IDs and a fresh stamp for each sequential write.
A later solver failure can leave the first edit applied. Stop and inspect
before deciding how to proceed.

## Read and edit file metadata

The metadata commands operate on the selected open SOLIDWORKS document.
Discover each needed operation through `capabilities --operation NAME --json`;
an installed client having a command does not prove the connected daemon
implements it. File summary, custom properties and configuration properties
cover the file Properties dialog. Settings under Options > Document Properties,
such as units, fonts and drafting standards, require separate capability
discovery. For an unsupported task, use the [official API workflow](solidworks-api.md).

```powershell
swcli document summary --document d-ab12cd --json
swcli document summary-set author "Drawing Office" --document d-ab12cd --if-value "Old author" --json
swcli document properties --document d-ab12cd --name "Drawing No" --json
swcli document properties --document d-ab12cd --configuration Default --json
swcli document property-summary --document d-ab12cd --name "Drawing No" --json
swcli document property-add "Drawing No" "A-104" --configuration Default --document d-ab12cd --json
swcli document property-set "Drawing No" "A-105" --configuration Default --document d-ab12cd --if-value "A-104" --json
swcli document property-delete "Drawing No" --configuration Default --document d-ab12cd --if-value "A-105" --json
```

Summary fields `title`, `subject`, `author`, `keywords` and `comment` are editable.
The saved-by, creation and save statistics and the version history from disk
are read-only. Date strings retain SOLIDWORKS's native representation. Comment
line endings use LF in responses and comparisons across save/reopen.

Property rows distinguish stored text or expressions from evaluated values,
including cached evaluation. A missing name returns an empty list. An existing
empty property returns a row with empty strings. Omit `--configuration` for
document scope. A named configuration uses the exact spelling and stays
separate from the document scope. `property-summary` lists the matching rows
per configuration. Edit each intended configuration explicitly.

Adds refuse existing names and default to text. When the advertised contract
permits it, `property-add --type` accepts `text`, `integer`, `double`, `yes-no`
or `date`. Supply the intended native raw value and verify its returned type
and value. Sets preserve the existing native type. Set/delete refuse linked
properties. A cached evaluated value can differ from its raw expression;
compare `--if-value` against `raw_value`, and keep the expression when that is
the user's intended value. An inactive configuration read can return cached
evaluation without activating or rebuilding that configuration.

For a cooperating writer, acquire the lease in the same session used for the
edit. The following is one conditional update, using placeholders for the
returned document ID, lease token and most recently observed update stamp.

```powershell
swcli --session metadata document properties --name "Drawing No" --configuration Default --document DOCUMENT_ID --json
swcli --session metadata document lease acquire --document DOCUMENT_ID --ttl-seconds 600 --json
swcli --session metadata document inspect --document DOCUMENT_ID --json
swcli --session metadata document property-set "Drawing No" "A-105" --configuration Default --if-value "A-104" --document DOCUMENT_ID --lease LEASE_ID --if-update-stamp STAMP --json
```

Replace `STAMP` with the returned integer, including zero when observed.
After a successful write, use its returned document state or a fresh inspection
for a subsequent write's stamp. A conflict calls for re-reading the intended
property and reconsidering the edit. Release the lease when the work is done.
Writes use document lease and stamp guards, and `--if-value` compares the
previous raw value before editing. A failed write with
`mutation.may_have_changed` may have altered the open document. Inspect the
resulting property and document before deciding on another mutation.
Use `document save` or `document save-as` explicitly to persist verified edits.
When persistence matters, verify the saved copy after read-only reopen, using
fresh document handles and the intended configuration scope.

`document.units` and `document.units-set` cover document length display options.
The Windows public CLI gate verified part and assembly edits, same-value no-ops,
and saved-copy readback. Drawing and fractional display profiles need separate
native acceptance before their write scope is extended.

```powershell
swcli document units --document d-ab12cd --json
swcli document units-set --length-unit inch --decimal-places 4 --if-length-unit mm --if-decimal-places 2 --document d-ab12cd --lease l-ab12cd34ef56 --if-update-stamp 7 --json
```

`units` preserves all five native GetUnits fields, including the unit and
fraction codes. The typed length names in this increment are `mm` and `inch`;
other native length units remain visible as `other` with their exact code.
`units-set` requires a length unit, decimal places, or both, and uses the existing
session, document lease and update-stamp guards. Unrequested native format
fields remain unchanged. Native SetUnits does not advance the tested document's
update stamp. Use `--if-length-unit` and `--if-decimal-places` with the observed
values to detect a prior display-option edit, in addition to the document lease
and optional update-stamp check. Fractional display profiles require separate
native proof before editing. A failed native setter may have changed the open
document and is never automatically retried or rolled back. Save explicitly
after a verified edit. These display settings keep all existing modeling and
measurement arguments and results in their documented millimeter units.

`document.annotation-options` and `document.annotation-option-set` cover seven
annotation scalars. The a18 Windows public CLI gate verified changed-value
save/reopen, reverse-arrow writes and same-value no-ops for parts, assemblies
and drawings. This is a subset of Options → Document Properties; consult the
running daemon's capabilities for the operations available on the current host.

```powershell
swcli document annotation-options --document d-ab12cd --json
swcli document annotation-option-set arrow.edge_vertex dot --if-value closed --document d-ab12cd --lease l-ab12cd34ef56 --json
swcli document annotation-option-set bent_leader.enabled true --if-value false --document d-ab12cd --lease l-ab12cd34ef56 --json
swcli document annotation-option-set bent_leader.length_mm 10 --if-value 6.35 --document d-ab12cd --lease l-ab12cd34ef56 --json
```

Fields are `arrow.edge_vertex` and `arrow.face_surface` (`closed`/`dot`),
`arrow.unattached` (`closed`/`none`), `bent_leader.enabled` (`true`/`false`),
`bent_leader.length_mm` (positive finite millimeters), `zero.leading`
(`standard`/`show`/`remove`), and `zero.trailing`
(`show`/`remove`/`remove_only_on_zero`/`same_as_source`). Reads preserve both
`value` and `native_value`; unknown native enums are returned as `other` with
their original code. Writes always require `--if-value`, in addition to lease
and optional stamp guards. An equal value does not invoke a native setter.
Unrequested scalar options remain unchanged; a changed value marks the document
for an explicit save. Partial failures report possible mutation and are never
retried or rolled back. These seven scalars do not imply font or standard support.

This development batch also advertises three separate document-preference
read/write pairs. Their bounded public native acceptance is documented for Windows 2025 SP5;
check the running daemon's selected operation schema and host limits before use.

| Read command | Write command | Bounded scope |
| --- | --- | --- |
| `document annotation-font` | `document annotation-font-set FIELD VALUE --if-font JSON` | Overall annotation font only: typeface, millimeter/point height, bold, italic, underline, strikeout. Read the complete 17-field `font` snapshot; do not infer dimensions/table subtype fonts or rendered glyphs. |
| `document display-options` | `document display-option-set FIELD VALUE --if-value OLD` | `grid.display`, `grid.major_spacing_mm`, `grid.minor_lines_per_major`, `grid.snap_points_per_minor`, `virtual_sharp.style`; parts/assemblies additionally expose `plane.front_face_color`, `plane.back_face_color`, `plane.intersection_line_color`, `plane.transparency`, `plane.show_intersections`. Native color integers are not RGB rendering evidence. |
| `document drafting-standard` | `document drafting-standard-set NAME --if-snapshot JSON` | Named standards (`ansi`, `iso`, `din`, `jis`, `bsi`, `gost`, `gb`) only on explicitly calibrated source/target/type transitions. Custom/unknown sources are read-only; arbitrary standard files are unsupported. |

Prefix these commands with `swcli`; every new write requires `--lease TOKEN` and fresh `--if-update-stamp STAMP` in a consistent
session. The target may also be selected through the session when no document
argument is given. `--if-font` takes exactly the just-read `font` object, and
`--if-snapshot` takes exactly `{standard, observed_defaults}` from the standard
read. Preserve both full objects; never manufacture a subset CAS. Strict JSON
rejects duplicate keys, nonfinite values and undeclared fields at any depth. The standard
snapshot names its finite `drafting-defaults-v1` observation coverage; it does
not observe all document defaults. A standard switch can legitimately change
related defaults and reports before/after/final snapshots.

Font setters may normalize the inactive height representation; explicit
`native_normalizations` records this, while active height/mode, unrequested
members and full raw save/reopen equality remain guarded. Partial mutation can
begin with the ITextFormat property assignment before the final document Set.
Same-value requests have no assignment, setter or SaveFlag, including on clean
copies. Save explicitly only after successful readback and task authorization;
failures are not retried or rolled back. MCP uses the same six operation names
through `execute`, not a separate native API surface.


`document inspect` defaults to a summary with `.document.modified` and top-level
`needs_rebuild`; there is no separate `document status` command or invented
`export_ready` flag. Structure inspection and diagnosis add feature evidence.
`modified` means the native save flag is set; `needs_rebuild` is a separate native
state. Neither should be
silently resolved by saving/rebuilding if the task is only to validate committed
CI sources. Rebuild diagnostics, requested dimensions and geometry checks form
the acceptance loop; an API returning success alone is insufficient.

Hosts advertising `document.measure` support `swcli document measure --json`
for all solid bodies of a part. It reports kernel-derived mm³ volume, mm² area
and the volume-weighted center in part-model millimeters without selection or
rebuild changes. It is a read, available even while another session holds a
lease. Totals sum bodies rather than unioning overlapping geometry, and area
includes each body's contact/internal faces. It does not report real material
mass; approximate boxes remain a different kind of evidence.

Hosts advertising `feature.cut-extrude` accept a live sketch ID and positive
`--depth-mm`, with the same normal/default and `--reverse` convention as bosses.
It cuts all intersected solids and requires native-definition/rebuild checks
plus measured volume reduction. It does
not choose a body from GUI selection or roll back a failed partial feature.
Create a profile that intersects existing solid material and verify the actual
removed volume/shape against the task, not merely `ok: true`.

For a daemon whose `feature.cut-extrude` request schema includes
`end_condition: "through-all"`, choose `--through-all` instead of `--depth-mm`.
This requires exactly one solid/no other bodies and an unused full-circle or
axis-aligned rectangle profile, with no pre-existing selection. Directions and
all document/lease/update-stamp guards are unchanged. Never send a depth with
through-all or infer travel/thickness from its unused native depth argument:
the result's `depth_mm` and verified depth/tolerance are `null`. Inspect the
native end condition and actual before/after geometry; `feature.set-depth`
remains blind-only.

For a clean saved single-configuration rectangular plate with a final
through-all circular cut, use `feature set-cut-end CUT --face-id BACK_FACE
--offset-mm 2` for 2 mm of material at the back. To terminate directly on
the back face, specify `--end-condition up-to-face --offset-mm 0`. Passing a
zero offset alone keeps the default `offset-from-face` condition. Confirm the current +Z back face and supply the session,
document, expected stamp and lease. Check `geometry.depth_mm` for the actual
hole depth. Save explicitly only after success. Retain both entries of the
returned `references` JSON. To verify after reopening, rediscover both IDs
and use `feature verify-cut-end CUT --face-id BACK_FACE --expected-offset-mm 2
--references "$REFS"` with fresh context. For a direct termination, use
`--end-condition up-to-face --expected-offset-mm 0` with the original references.
Selection access changes the stamp
even in read-only mode. Rediscover entity IDs before continuing. Never replay
the write on a possibly modified document.


### Observe features and edit depth

Use this only when the running daemon advertises `feature.list`,
`feature.inspect` and, for editing, `feature.set-depth`. These require a matching
a7 daemon; the older a6 wheel does not implement them.

```bash
swcli feature list --document DOCUMENT_ID --json
swcli feature inspect FEATURE_ID --document DOCUMENT_ID --json
swcli --request-timeout 600 feature set-depth FEATURE_ID --depth-mm 25 \
  --document DOCUMENT_ID --lease LEASE_ID --if-update-stamp STAMP --json
swcli document measure --document DOCUMENT_ID --json
```

Replace placeholders with returned IDs/token and a freshly observed stamp.
Creation returns `.feature.feature_id` for a supported boss/cut; listing recovers
fresh exact live handles after reopen. `feature list` defaults to part extrusions. To query a different
family, choose only one of `--revolves`, `--chamfers`, `--fillets`,
`--circular-patterns` or `--reference-axes`. Read-only inspection does not activate, enter selection
access or rebuild, and does not promise that the feature is editable. Native
`depth_mm` is the forward parameter, not actual material thickness or through-all
travel. A cut's native direction flag is not the creation CLI's normalized flag.

The setter supports writable, single-configuration parts with one solid, an
exact absorbed profile and a simple one-direction solid blind boss/cut.
Supported profiles are a full circle or axis-aligned rectangle. Starting in
a14, a simple triangle or six-edge axis-aligned concave L also qualifies when
its native sketch has exactly one closed contour and no construction segments.
The [horizontal capsule](#horizontal-capsule) candidate is limited to the exact
10 to 15 mm transition described above. Equations/design tables, ongoing edits,
suppression/freeze/rollback, thin/draft/nonblind/reference-start features,
explicit direction/contour references and unsupported body scopes are refused,
not removed or silently normalized. A supported depth read is not permission
to override these controls. Do not change the model merely to evade a refusal.

Editing preserves non-depth parameters, verifies current-configuration scope,
native depth, complete rebuild health and independent body metrics. Temporary
activation restores the previous foreground and does not change session current.
The request budget is explicit; a larger budget does not authorize retries or
host restarts. Compare geometry with the task's expected result: depth alone
does not predict arbitrary downstream topology or removed material.

Equal depth is a verified mutation no-op, not a pure read: preflight native
selection access/release may advance the update stamp even when depth/geometry
and the modified flag stay unchanged. Refresh the stamp after the call; never
reuse the preflight stamp for a subsequent write.

Failures retain `mutation` and `selection_checks` evidence, including possible
staging/commit and access/release failures. `depth_changed: null` means the final
outcome is not verified. Inspect native state before another mutation; no
automatic rollback, setter retry, source save or host restart is provided.
Successful in-memory editing does not save the native part. Save only with task
authority, then close/reopen and use fresh handles to verify persistence.

## Topology counts

When `entity.counts` is advertised, check the selected part before listing geometry.

```shell
swcli entity counts --document DOCUMENT_ID --if-update-stamp STAMP --json
```

The current configuration must have 1–4 solids and no sheet bodies. Hidden
solids count too. The host reads each solid's face and edge counts twice
without requesting face or edge arrays. Body positions are local to this
response. The result contains no selection handles.

`count_checks.list_faces` and `list_edges` use the single-solid requirement
and default complete count limit. `surfaces` checks the total face budget
across solids. A true flag only confirms the counts fit. Topology, geometry
and identity still need verification during the actual read. Pass the same
update stamp to that read. A false flag does not enable partial listing.

## Surface pages

Use `entity.surface-page` for local geometry when the complete list is too
large. Check that the daemon advertises it. For example, read cylinders with
a budget of 32 visited faces per call.

```shell
swcli entity surface-page --document DOCUMENT_ID --if-update-stamp STAMP --page-size 32 --surface-kind cylinder --json
swcli entity surface-page --document DOCUMENT_ID --if-update-stamp STAMP --cursor NEXT_CURSOR --json
```

Keep the same session and document. Follow `next_cursor` while `has_more` is
true, even if the page is empty. Each cursor advances once and preserves the
filter and page size. Restart if it expires or the part changes. Never use
page positions as selection IDs or as correspondence across rebuilds.

When the daemon advertises `points_mm`, repeat the same 1–32 part-model XYZ
triples in mm on every call, e.g. `--points-mm '[[5,0,5],[0,3,6]]'`.
Each `page_samples` row gives the nearest point on matching faces of that
page for the corresponding input. Skip empty arrays and continue. Compare
`distance_mm` per input across all pages before reporting a minimum for the
filter. Use `all` for the whole part. Discard partial minima on failure.
The tie count applies only to the current page.

In Python, `client.closest_points_paged(document_id=doc_id, expected_update_stamp=stamp,
points_mm=points, surface_kind="all")` visits all pages. Read `report.samples`
in input order. A missing match is `None`. Equal distances keep the first
face in traversal order. Failures raise without returning partial minima.
Use the SDK helper only when both it and the daemon's page sampling are available.
If supported, pass `samples_only=True` to the helper to reduce response size.
For individual pages, repeat `--samples-only` with `--points-mm` (or
`samples_only: true` with `points_mm`) on every request. This replaces `faces`
with zero-based `matched_offsets` within this page. Sample face indices are
still relative to their body. Omit the flag for full descriptors.


### Observe exact faces and edges (since a8)

Only use this when both `entity.list` and `entity.inspect` are advertised. They
are available since a8, **not** in the older a7 wheel. Check the
running parameter/result schemas for explicit edge support as well.

```bash
swcli entity list --document DOCUMENT_ID --json
swcli entity inspect FACE_ID --document DOCUMENT_ID --json
swcli entity list --kind edge --document DOCUMENT_ID --json
swcli entity inspect EDGE_ID --kind edge --document DOCUMENT_ID --json
```

Take `ENTITY_ID` from `.entities[].entity_id`, not a face index/name or a geometric
signature. List requires a complete single-solid part (including hidden solids),
no surface bodies and 1–64 objects of the selected kind. Face results have
`face_count`, edge results `edge_count`; one list never mixes kinds. `--max-faces`
and `--max-edges` lower the complete count limit. For example, `--max-faces 10`
rejects a 12-face part without returning any faces. It does not request a page.
Supplying the other kind's limit is invalid. Both commands default to faces, even when given an edge ID.
The opaque `e-` ID does not encode its kind. Unsupported
document/body/count cases fail without a partial list. Inspect returns `.entity`
and verifies the complete bounded set, so it is not a constant-time lookup.
These reads preserve foreground/session current and configuration/edit/stamp/
modified state. They can observe another holder's leased document but do not
accept a write token or grant edit authority.

Planar `surface_geometry.plane` contains a native point in part-model mm,
surface normal and independently verified outward face normal. Cylinders expose
`axis_point_mm`, unit `axis_direction` and `radius_mm`, not a constant outward
normal. Geometry is labelled `untrimmed-surface`; it is not the face's boundary,
center or a guaranteed point on its trimmed region. Area is explicitly
approximate mm². Unclassified surfaces have unavailable analytic geometry, not
a guessed plane/cylinder.

Edge `parameter_data` reports native start/end points in part-model mm, raw
`u_min_native`/`u_max_native`, curve type and `curve_and_edge_same_direction`.
These are native parameter-space evidence, not normalized traversal, length,
vertices, closed/seam status or adjacency. Opposite sense is valid; do not
reverse/normalize the data or assume equal endpoints prove a closed edge.
The separate `curve_geometry` is labelled `untrimmed-curve`: a line has a native
root point and unit direction; a circle has center, unit axis and radius in mm.
Unsupported curves explicitly report unavailable analytic geometry. A complete
observation is not permission to fillet, chamfer or otherwise modify a target.

The short `e-xxxxxx` handles are local to the worker and document. Close/reopen
requires fresh discovery. Face and edge discovery share scope but preserve
each other's same-scope handles; neither replaces the other kind's list.
An observed configuration/stamp change permanently retires both kinds even
when geometry may be unchanged; rebuild or equal-depth
selection access can advance that stamp. A verified scope change also retires
IDs when geometry observation fails; that failure never publishes partial IDs.
An unchanged-scope geometry failure alone does not retire them.
`EntityReferenceStale` means explicitly
rediscover and re-evaluate the intended target. `EntityNotFound` means unknown,
wrong-kind, cross-document or closed handle. Verify the document and explicit
kind before rediscovering; never revive an old token or automatically select
the nearest geometric match. Entity-targeted mutations are not implemented
by these read commands.

## Create a drawing

Check `capabilities --operation document.create --json` and
`capabilities --operation drawing.standard-views --json` first. If advertised,
open a saved, clean, rebuilt PRT/ASM first;
use its returned document ID and actual current configuration. Do not silently
switch configuration or save/rebuild the source if the task only authorizes
making a drawing from committed input.

```bash
swcli document create --type drawing --template HOST_A4.DRWDOT --projection third-angle --json
swcli drawing standard-views SOURCE_DOCUMENT_ID --configuration CONFIGURATION --document DRAWING_ID --json
swcli document save-as new-drawing.SLDDRW --document DRAWING_ID --json
swcli document export drawing.PDF --document DRAWING_ID --strict --json
```

Replace placeholders with host paths and returned IDs; add the drawing's lease
and current update stamp when coordinating writers. The source must be already
open; a source held by another session's lease is refused. Creation makes the
drawing session-current. Standard-view insertion temporarily activates the
target and restores foreground/current state; automatic native title changes
do not change the live document ID or lease.

The first slice is A4, one writable sheet without existing model views, and
explicit `first-angle` or `third-angle` projection. It verifies three exact
model references/configurations, calibrated standard-frame directions, scale,
alignment and nonoverlapping paper bounds. Source-redefined standard views may
be refused rather than relabeled. Sheet/view geometric values are meters;
the native model-to-view matrix retains its scale and meter translations.
Automatic native layout may change sheet scale. This is not automatic
dimensioning, title-block layout, BOM or manufacturing approval.

A missing external sheet-format path is reported, never rewritten. Export file
validation does not establish embedded title-block fidelity. Failure can leave
partial views: preserve `mutation`, `views`, `verification` and cleanup evidence,
inspect before any further mutation, and do not repeat insertion blindly.
Save-as does not copy model references. Keep source files available, close and
reopen the saved drawing with task authority, then check native state and export.
No public view inspection/editing command is implied by creation support.

## Hole and revision table instances

Discover each operation through `capabilities --operation OPERATION --json`.
The Python SDK exposes `client.drawing.hole_table` and
`client.drawing.revision_table`. In MCP, use `capabilities` followed by
`execute` with the same operation names and parameters.

```bash
swcli drawing hole-table insert PART_ID --document DRAWING_ID --sheet Sheet1 \
  --parent-view FRONT_VIEW --configuration CONFIGURATION --if-update-stamp STAMP --lease LEASE_ID --json
swcli drawing hole-table inspect PART_ID --document DRAWING_ID --sheet Sheet1 \
  --parent-view FRONT_VIEW --configuration CONFIGURATION --if-update-stamp STAMP --json

swcli drawing revision-table insert --document DRAWING_ID --sheet Sheet1 \
  --template HOST_STANDARD_REVISION_BLOCK --if-update-stamp STAMP --lease LEASE_ID --json
swcli drawing revision-table edit --document DRAWING_ID --sheet Sheet1 \
  --expected-text "" --replacement "Checked" --if-update-stamp STAMP --lease LEASE_ID --json
swcli drawing revision-table inspect --document DRAWING_ID --sheet Sheet1 --if-update-stamp STAMP --json
swcli drawing revision-table print-pdf --document DRAWING_ID --sheet Sheet1 \
  --output NEW_ABSOLUTE_HOST_PDF --if-update-stamp STAMP --json
```

These instances use native Windows x64 SOLIDWORKS 2025 SP5. The hole chart
supports the verified two-hole rectangular plate in an English or Simplified
Chinese environment. It requires an IPS drawing with two decimal places, a
2:1 front view, and three resolved views of the supplied part. Insertion uses
the exact installed standard letters hole-table template for the active language. The revision block supports a single A4 sheet with revision A and
the installed Simplified Chinese standard revision block template. Writes
return the current drawing stamp. Save explicitly before reopening.

For revision PDF, first reopen the saved drawing and its source part
resolved and read-only. The drawing must be active, with four resolved
model views and the visible revision table clear of those views. Microsoft
Print to PDF must already be the default, idle local queue. Give a fresh
absolute output path. The receipt gives the PDF SHA-256 and records whether
the transient print job was observed.

## Export and recover

### Single-edge fillet

Use only when `capabilities --operation feature.fillet --json` confirms support.
First discover edges with
`entity list --kind edge --document DOCUMENT_ID --json` and choose the intended
native edge from the task's geometry, not an array index or a localized name.

```bash
swcli --session bracket feature fillet EDGE_ID --radius-mm 2 \
  --document DOCUMENT_ID --lease LEASE_ID --if-update-stamp STAMP --json
```

The first slice creates one circular constant-radius fillet without tangent
propagation, in a writable, single-configuration, single-solid part with no
surface bodies, active sketch/command or preexisting selection. The complete
edge set is bounded at 64. Native feasibility is proven on a convex box edge,
not arbitrary topology or arbitrary radii. Refusals do not authorize clearing
someone else's selection, changing configuration or deleting existing features.

Successful creation verifies exact target/settings, rebuild health, one solid
and a finite nonzero volume change; those checks are not an engineering-design
approval. Temporary activation preserves session current and restores the old
foreground. Creation does not save the document. Save only with task authority.

`mutation` distinguishes attempted creation, a returned native feature and
possible changes. Partial native/cleanup failures retain that evidence and any
registered exact feature ID; there is no automatic deletion, retry or rollback.
A possible topology write (including failed creation) retires old face/edge
IDs even if the host stamp did not change. Rediscover and re-evaluate targets,
never select the nearest match automatically. Fillet feature IDs do not make
the extrusion-only `feature.inspect/set-depth` adapters applicable; their depth
semantics do not describe a fillet. Save/reopen requires fresh document/entity
handles; general fillet-radius discovery/editing remains unsupported.

### Fixed single-edge chamfer

Check `capabilities --operation feature.chamfer --json` before using the command.
On native Windows SOLIDWORKS 2025 SP5 (33.5.0), the operation accepts the
centered 40 × 30 × 10 mm box at Z=0–10 mm and its vertical edge at
X=20 mm, Y=15 mm. Discover the edge with
`entity list --kind edge --document DOCUMENT_ID --json`, and use the returned
document update stamp and the lease held by the same session.

```bash
swcli --session model feature chamfer EDGE_ID --distance-mm 2 \
  --document DOCUMENT_ID --lease LEASE_ID --if-update-stamp STAMP --json
```

`--distance-mm 2` creates a 2 mm setback on each side. Successful readback
reports `verification.distance_mm` and `verification.second_distance_mm`.
`--distance-mm 2.54` creates the fixed 2.54 mm / 45° angle-distance profile
and reports `verification.distance_mm` and `verification.angle_deg`.
SDK callers use `client.feature.chamfer(...)`. MCP callers use `execute`
with operation `feature.chamfer`.

Creation leaves the part unsaved. A possible topology change retires old
face and edge handles. On failure, inspect the `mutation` receipt and the
document state before issuing another write.

To resize the supported saved 2 mm chamfer to 3 mm, open a writable copy,
discover its chamfer handle, and pass the observed update stamp and session
lease. The part must be clean and have one configuration.

```bash
swcli --session model feature list --chamfers --document DOCUMENT_ID --json
swcli --session model feature set-chamfer-width FEATURE_ID --distance-mm 3 \
  --document DOCUMENT_ID --lease LEASE_ID --if-update-stamp STAMP --json
```

Use `client.feature.set_chamfer_width(...)` in the SDK or
`feature.set-chamfer-width` through MCP `execute`. The result records both
setbacks and volume before and after the edit. Save explicitly to persist
the change, and rediscover face and edge handles after a write attempt.

### Three-instance linear pattern pitch

For the supported three-hole plate, use `feature linear-pattern` at 6, 8, 10
or 12 mm. Add `--include-references --json` to keep the complete `references`
object for reopening. Only an 8 mm creation starts a sequence of edits
in the same session. For example, use `feature linear-pattern-set-pitch
PATTERN_ID --pitch-mm 6 --document DOCUMENT_ID --if-update-stamp STAMP
--lease LEASE_ID`. Pass the pattern ID, never the seed ID. Targets are 6,
10 or 12 mm and must differ from the current pitch. Before each subsequent
edit, save explicitly, retain the session and lease, and pass the previous
pitch as `--expected-pitch-mm` with the current stamp.

On a clean read-only copy, `feature linear-pattern-verify-axis --references
JSON` verifies identity without granting an edit. To prepare one edit on a
clean writable reopen, include `--prepare-edit-sha256 SHA256` instead of
performing a read-only check. Both paths require the new document ID,
stamp and lease. Selection access advances the stamp and invalidates old
entity handles. Check `prepared_edit_sha256` against the saved file digest
before editing. Pass the returned `feature_id`, `snapshot.update_stamp` and
`snapshot.pitch_mm` to the edit as the pattern ID, stamp and expected pitch.
Save separately after verification.

### Single-edge fillet radius (F17)

For the centered 40 x 30 x 10 mm box, create a 2 mm fillet on the positive
X/Y vertical edge. To enable a later reopen edit, supply `--include-references`
at creation with explicit document, stamp and lease. Keep all four returned
references (fillet, edge and both support faces). Save the baseline explicitly.
Use `feature set-fillet-radius FEATURE_ID --radius-mm 3 --document DOCUMENT_ID
--if-update-stamp STAMP --lease LEASE_ID` on the clean active part. Choose a
target in [0.1, 0.3] mm or one of 1.5, 2.5 and 3 mm. The change must exceed
0.00002 mm. To edit again in the creation session,
save first, retain the lease and feature ID, refresh the stamp and pass the
previous radius with `--expected-radius-mm`.

For a single edit after a clean writable reopen, get the new document ID,
stamp and lease. Obtain the current unique fillet ID with `feature list
--fillets --document DOCUMENT_ID --if-update-stamp STAMP --json`. Listing
alone grants no authority. Supply the original `--references JSON`, current
`--expected-radius-mm` and `--reopen-sha256 SHA256` to `feature set-fillet-radius`.
Save separately. A reopened edit does not grant a second edit.

For an existing uniform fillet on two vertical edges of the same
block, keep the original four fields for the feature and first selected edge.
On hosts supporting unrestricted vertical-edge order, either edge can be
first. Earlier paired implementations require the +X/+Y edge first.
Include `second_edge`, `second_support_x` and `second_support_y` for the
other corner in the same references object. Adjacent corners share the X or Y
support. Keep both fields with the returned shared value. All seven fields
must have been captured during construction. To capture both sets with a supporting daemon, run
`feature fillet FIRST_ID --second-entity-id SECOND_ID --radius-mm 2
--include-references` with explicit document, stamp and lease on the original
40 × 30 × 10 mm block. Keep all seven returned fields, save explicitly and
reopen for a single edit. Both radii change together.

For both features, use the 64 lowercase hexadecimal SHA-256 characters of
the saved SLDPRT. Use `--json` for structured receipts. SDK and MCP parameters
use underscores, e.g. `include_references=True` in Python. After a failed
capture or uncertain write, inspect mutation and document state before any
further action. Never repeat creation to recover missing references.

### File exports

```bash
swcli --session bracket document export output.STEP --document d-ab12cd --strict --json
```

Normal export is permissive and reports warnings when the source needs saving,
needs rebuilding or changes during export. Strict export rejects those source
states and post-export changes. Both modes verify a temporary artifact before
replacing the final path; overwrite requires explicit `--overwrite` authority.
Filename routing (which sources/formats CI wants) is the caller's policy, not
an SWCLI export rule. Surface the failing source and structured reason.

The capabilities summary advertises supported mesh formats by document type.
Check the requested format against the part or assembly list.
Use the same command with an explicit `.STL`, `.3MF`, `.AMF` or `.GLB` output;
drawings remain PDF/DWG. OBJ is not supported. Mesh container/basic-geometry
checks do not prove tessellation accuracy, watertightness or material fidelity.
Native translators and tessellation settings belong to the execution host;
STL does not encode units. Assembly STL scopes and restores single-file output
before publishing; restoration failure preserves the old target and fails.

If `ExportVerificationFailed` includes `error.glb_buffer`, report the declared
and available byte counts. Preserve the original result and existing target.
For a saved, clean part with an unchanged stamp and no pending rebuild, the
host may suggest `gltf-repack`. Confirm the live `document.export` schema
and authorization for another export. Replace the example ID, stamp and path
with fresh values and use a new destination. This separately
exports glTF and BIN, checks the buffers and builds the GLB.

```bash
swcli document export packed.glb --document d-ab12cd --if-update-stamp 7 --glb-mode gltf-repack --json
```

### Recover after a failure

Check the exit code, `error.type` or `error.code`, failed stage and request ID.
A scope refusal calls for checking prerequisites. A timeout may have occurred
after dispatch. On `outcome_unknown` or a possible mutation, stop, read current
state and inspect artifacts before any further write. Keep the first error
alongside cleanup failures. There is no general transaction rollback. After external host death, stale
document handles cannot be used and business commands do not silently restart
SOLIDWORKS. Report `HostDisconnected` and recover with an authorized daemon
restart. Shared-host timeouts require inspection and explicit recovery as well.

Distinguish failures by their execution boundary, not just their error text:

| Failure | Meaning and next action |
| --- | --- |
| `HostBusy` | The pre-operation COM probe was temporarily rejected; the operation was not dispatched and the worker/session remains intact. Wait for the host to become available and use a new request ID for a new attempt; do not restart it automatically. |
| `DocumentUpdateConflict` / `DocumentLeaseConflict` | A concurrency guard rejected execution. Re-observe/re-plan or coordinate with the holder; do not silently bypass the stamp/token. |
| `OperationResultInvalid` / `InvalidResponse` | Execution or state observation may already have occurred before response validation/encoding failed. Inspect native state and artifacts before deciding whether another mutation is safe. |
| `HostDisconnected` | The document session was lost. Report the loss; an authorized explicit restart creates a new session with new handles. |
| `ExperimentRecoveryRequired` | The owned host may still be finishing an in-memory trial. Do not replay it. Read `document.list` in the same session with a fresh request ID, then inspect the document, stamp and lease. |
| `ExperimentHostUncertain` | Stop and inspect the original SOLIDWORKS process. No safe state or rollback is implied. |
| `SharedHostRecoveryRequired` | A shared-host request timed out; the human's instance remains running but its state is unknown. Inspect it and obtain explicit recovery authority. |

Other operation-specific failures may also leave partial geometry. Do not
generalize `HostBusy`'s no-dispatch guarantee to every COM error, especially one
returned after a modeling handler started. Saving, closing or restarting to
"clean up" can destroy evidence or unsaved work and needs task authority.

Request IDs protect nearby transport retries: reuse the same explicit
`--request-id` only for the same semantic request. The daemon replays the first
terminal result, including failure; a genuinely new retry needs a new ID.
This bounded in-memory cache is lost on daemon restart, not a durable
exactly-once log. Unknown outcomes require inspection, not blind retries.

### Equal-section loft

`feature.weldment` creates a native weldment and one structural member in a
new, unsaved, empty part on native Windows SOLIDWORKS 2025 SP5 (`33.5.0`).
It creates a 200 mm 3D sketch segment from the model origin along +Z. The
operation requires the verified installation copy of `al cs.sldlfp` and
uses its `Al CHANNEL C10x10.4` configuration.

```console
swcli feature weldment --length-mm 200 --configuration "Al CHANNEL C10x10.4" \
  --document DOCUMENT_ID --if-update-stamp STAMP --lease LEASE_ID --json
```

Use `client.feature.weldment` in the Python SDK or `execute` with operation
`feature.weldment` and parameters `length_mm` and `configuration` in MCP.
Success includes the registered structural member, installed profile
identity, and the observed single solid and cut-list body. SOLIDWORKS converts
the active configuration to as-machined and creates an as-welded child. The
receipt records the original and resulting configuration names. If a write fails
after the first native mutation, inspect the returned mutation receipt and
document before taking further action.

`feature.loft` supports native Windows SOLIDWORKS 2025 SP5 (`33.5.0`) for a
body-free, single-configuration part. Supply two registered, distinct and
unabsorbed sketch IDs in order. The first is a full Ø10 mm circle centered
on the Top origin frame. The second is an equal coaxial circle on the same
frame offset to model Y = +30 mm. The operation requires the document ID,
an active lease held by the calling session, and the current update stamp.

```sh
swcli feature loft START_SKETCH_ID END_SKETCH_ID --document DOCUMENT_ID \
  --if-update-stamp STAMP --lease LEASE_ID --json
```

The SDK entry is `client.feature.loft`. MCP uses `execute` with operation
`feature.loft` and parameter keys `sketch_id` and `end_sketch_id`. The operation
creates a native loft boss, verifies the ordered section bindings and returns
the exact feature handle and kernel measurements. Volume and area each have
a 0.01% relative bound against the ideal cylinder. The centroid bound is
0.0001 mm per axis and the approximate bounding box bound is 0.25 mm per
component. Inspect the mutation receipt before retrying a failed write.

### Bounded revolve boss

`feature.revolve` supports only native Windows SOLIDWORKS revision `33.5.0`.
Use an empty single-configuration part with a registered unabsorbed center
rectangle on a standard origin plane. Supply complete expected bounds
`[0,min_y,radius,max_y]`, explicit left-edge axis `[0,min_y,0,max_y]`,
a document ID and expected update stamp. The 360° full turn uses these bounds.
Partial angles 45°, 90°, 120°, 180° and 270° support front, top and right with
fixed bounds `[0,-5,10,15]` mm. The 120° angle verifies the sketch references
the actual built-in origin plane in its native coordinate frame. Partial
revolves use an axis ordered in local +Y and sweep toward local −Z.

The standard front 120° also accepts an existing 10×20 mm center rectangle
with bounds `[2,-5,12,15]` mm and an independent construction centerline
`[0,-5,0,15]` mm in the same sketch. The rectangle must retain both
construction diagonals. Open the part, use `sketch list` to register the
unabsorbed sketch, and use the new bounds in `feature revolve`. A successful
offset receipt includes `construction_axis_verified: true`.
Writes obey document leases, verify the native definition, axis and analytic
mass properties, preserve
partial mutation and the first error, and restore the previous foreground.
Wine, other revisions, other axes/profiles/angles and existing bodies fail closed.
No request flag or environment variable enables an unsupported native write.

```sh
swcli feature revolve SKETCH_ID --document DOCUMENT_ID --if-update-stamp STAMP \
  --expected-profile-mm 0 -5 10 15 --axis-mm 0 -5 0 15 --angle-deg 120 --json
```

The Python SDK uses `client.feature.revolve`; MCP uses generic `execute` with
the same protocol parameters and context. Inspect operation schemas first.
The existing `feature.list/inspect` scope remains part extrusions; revolve
creation returns its exact feature handle and verified definition evidence.

### Sheet-metal Base Flange/Tab

On native Windows SOLIDWORKS 2025 SP5.0, create a new part with the exact
calibrated GB `gb_part.prtdot` and add a centered 80 × 40 mm rectangle on the
standard Front plane. Acquire a writer lease and use the document's current
update stamp. The feature uses 1.5 mm thickness, a 1 mm bend radius and a
K factor of 0.4.

```sh
swcli feature sheet-metal-base-flange SKETCH_ID --document DOCUMENT_ID \
  --if-update-stamp STAMP --lease LEASE_ID
```

The receipt identifies the editable native Base Flange/Tab and reports native
sheet-metal geometry and the suppressed FlatPattern. If a failed receipt
reports `mutation.may_have_changed`, inspect the same part before deciding what
to do next. Save using `document save-as`. Use
`client.feature.sheet_metal_base_flange` in the Python SDK or
`feature.sheet-metal-base-flange` with the MCP `execute` tool.


### Experimental document default tolerances

`swcli document tolerances --document DOCUMENT_ID --json` reads the document's
linear-dimension tolerance type and precision defaults, with native integer values.
This does not inspect or edit individual model dimensions. `tolerance-set` is
restricted to native Windows revision 33.5.0 (Wine is blocked), type none/basic and
precision 0/3/8. It requires
a document lease, update stamp, and the complete `expected_options` snapshot;
old type must be none/basic and old precision follow_nominal/0/3/8. The bounded public CLI/daemon acceptance passed on native Windows SW33.5.0
(run 42277528349, source 59f29e8).

### Document font scopes (development)

`swcli document font-scopes --document d-xxxxxx --json` reads complete 17-field
snapshots for `dimensions`, `notes`, `tables`, and the read-only `annotations`
guard scope. `height_mm` uses millimeters; `height_points` is an integer;
`height_mode` identifies the active representation. A document default does not
prove a locally formatted annotation or table inherits that font.

On native Windows with SOLIDWORKS 33.5.0, add `--include-linear` for a drawing
to read its independent Linear dimension default in the top-level `linear`
field. It has the same 17 fields as the other defaults. The four entries in
`fonts` keep their existing meanings and are the complete write CAS payload.
Add `--include-general-table` for a standard drawing in that same runtime to
read the document's General table default in the top-level `general_table`
field. Read-only drawings are supported. View-only and Detailing mode are
excluded. Both flags can be combined. `fonts.tables` still reports the total
table default, and `fonts` remains the four-scope CAS payload. These opt-in
fields report document defaults.

`document.font-scope-set` requires explicit document, lease, update stamp and
`expected_fonts` containing all four complete snapshots (`--if-fonts` in CLI).
The Notes profile applies to part, assembly and drawing documents on native
Windows SOLIDWORKS 33.5.0. The `general_table` scope accepts `typeface`,
`height_mm`, `height_points`, `bold` and `italic`. Supply the complete, separate 17-field
`expected_general_table` snapshot from `font-scopes --include-general-table`,
using `--if-general-table` in the CLI. The original four keys still go in
`--if-fonts`. The receipt includes `before_general_table` and `general_table`,
while `before` and `fonts` preserve the original four scopes.

The General profile requires an active, saved, writable single-sheet drawing
with no model views and one General table of one row and two columns. The
table and left cell inherit the 3.5 mm standard format. The right cell uses
a Courier New 20 pt standard local override. The typeface change uses a
clean Century Gothic 3.5 mm drawing and requests Arial. The millimeter change
uses a clean Century Gothic drawing without pending rebuild and changes
3.5 to 4.5 mm. The active mode stays millimeters, and the inactive point
readback changes from 13 to 17. The point change requires the same clean
Century Gothic 3.5 mm starting profile without pending rebuild and sets
`height_points` to the active 22 pt mode. For point requests, only that
transition and an already matching 22 pt profile are accepted. The bold path
requires the measured Century Gothic profile at active 3.5 mm and inactive 13 pt.
It sets `bold=false` to `true` on a clean drawing without a pending rebuild.
An already matching bold value performs zero writes in that profile. The
separate italic path likewise permits only false to true in the measured
Century Gothic 3.5 mm/13 pt profile, with bold and the other style flags
unchanged and no pending rebuild. Supported same-value requests perform zero writes. The writer compares the table, cells and
other defaults and records possible partial mutation from the first native
assignment. On failure, inspect the receipt before saving or retrying.

The `linear` scope accepts `typeface`, `height_mm`, `height_points`, `bold` and `italic`
on native Windows SOLIDWORKS 33.5.0.
Pass the complete `expected_linear` snapshot from `font-scopes --include-linear`
as `--if-linear`, together with the four snapshots in `--if-fonts`. The write
receipt carries `before_linear` and `linear`, with `observed_linear` once the
native post-write read returns. General and Linear snapshot arguments are
exclusive to their own scope.

The Linear profile requires a saved, active, writable single-sheet drawing
with no model views or pending rebuild. It checks exactly two horizontal dimensions on the same
sheet sketch. One inherits the standard 3.5 mm Linear default, and the other
has a Courier New 20 pt local override. A clean Century Gothic drawing can be
changed to Arial. The inactive points value changes from 13 to 14. A supported
same-value request performs zero writes. The operation verifies annotation and
display text format, preserves the local override and other defaults, and
reports possible partial mutation starting with the first native assignment.

The Linear height path accepts only the measured Century Gothic 3.5 to 4.5 mm
transition or an already-matching height in that profile. It checks the two
measured inch dimensions independently, including their system values, units,
precision, override state and complete logical text. For the inherited 1.57
display segment, the recorded transition removes exactly one U+0020 at each
end. It preserves the local Courier New 20 pt override and the other font
defaults. The active mode stays millimeters, with inactive points 13 to 17.
The separate point-height path accepts an active 3.5 mm source from the same
Century Gothic profile and changes it to active 22 pt. A verified active 22 pt
target is a no-op. The document default and inheriting annotation read back
an inactive meter height of `0.005820833333333333`; the actual display height
is checked separately at `0.005820833333333332` m. The same exact U+0020
transition and persistence guards apply. Other point values and a return
from active points to millimeters are outside the profile.

The separate Linear bold path accepts only standard Century Gothic, active
3.5 mm and inactive 13 pt, from false to true on a clean drawing. Matching
requests on either qualified endpoint make zero writes. It checks both
persistent dimensions and keeps the exact D1 display fragment, including
the single space on each end of `" 1.57 "`. The original D2 override and
all other observed font defaults stay fixed. The separately measured italic
path applies to the same non-bold 3.5 mm/13 pt profile with the other style
flags unchanged. It permits false to true on a clean drawing and matching
no-op requests. It preserves the exact D1 display, persistent dimensions,
D2 local override and protected font defaults through the write.

Wine, unknown runtimes, other revisions and writes to the total `tables` or
`dimensions` defaults remain outside the calibrated profile. The operation
schema advertises the native profiles through `x-swcli-font-write-profiles`.
Use an explicit save operation to persist a successful edit.


## Part image quality and GLB

`swcli document image-quality --document d-ab12cd --json` observes document
Image Quality, with normalized `shaded_mode`, `shaded_deviation_mm`,
`optimize_edge_length`, two observed toggles, raw `native` values and
`deviation_range`. It supports parts only and preserves the selected background
handle, foreground, configuration, dirty flag and update stamp.

`document image-quality-set FIELD VALUE --if-quality '<complete quality JSON>'
--if-update-stamp N --lease TOKEN --document ID` edits one field on SOLIDWORKS
33.5.0 with native Windows CPython 3.12.10 x64. Presets accept `coarse` and
`fine`, and edge optimization accepts `true` or `false`. Changed
`shaded_deviation_mm` writes require a verified fine-to-custom profile. The
exact calibrated targets in millimeters are `0.018750000000000003` and
`0.03186887195995491`, each with its corresponding native fine value and range.
The result records the custom mode transition. Use the entire observed `quality`
object as `expected_quality`, including native values and range. Obtain a fresh
snapshot and stamp before submitting another write. A failed setter may have
modified the document. Inspect the mutation receipt and re-read before deciding
what to do next.

These fields are document display properties. GLTF/GLB Export Options (views,
cameras, lights, motion, exploded views, Draco) have no verified API mapping in
this profile. The exporter has no newly supported GLB options object or triangle
budget. Do not use Image Quality or STL-specific options as a replacement.


Native save-as, box output saves and neutral exports use the SOLIDWORKS 2025
IModelDocExtension.SaveAs3 API. Inspect its actual boolean `api_saved` and
integer `save_errors` / `save_warnings` outputs. A nonzero warning is retained
even when saving succeeds. `save_attempted` marks an entered save call. An
exception after entry may have changed the live document or new output. Inspect
the retained receipt and current document state before a further request.
Historical artifact audits must use their exact source commit and schemas,
which may describe unknown warnings as null.

### Fixed single-face shell

On native Windows SOLIDWORKS 2025 SP5.0, `feature.shell` creates a 2 mm inward
shell on the centered 40 × 30 × 10 mm box (X ±20, Y ±15, Z 0–10 mm). Use
`entity list --kind face` on the selected part to obtain the unique +Z face
handle at Z = 10 mm, with outward normal +Z and area 1200 mm². Pass that handle
with the explicit document ID, listing update stamp and lease from the same
session.

```powershell
swcli feature shell e-ab12cd --thickness-mm 2 --document d-ab12cd --if-update-stamp 12 --lease l-ab12cd34ef56 --json
```

The SDK method is `client.feature.shell(...)`. For MCP, query
`capabilities` for `feature.shell`, then call `execute` with
`entity_id`, `thickness_mm` and the required document context. Success
reports the registered feature, verified opening, thickness, volume and native
diagnostics. Save separately. If a failed result reports
`mutation.may_have_changed`, inspect the part before continuing.


### T18 抽壳编辑候选（Windows 原生验收待完成）

`feature.set-shell-thickness` 只接受本会话成功创建的固定 Shell，保持创建时的
feature_id、session、lease、document 与 update stamp，只允许一次 2→3 mm。
SDK 为 `client.feature.set_shell_thickness(...)`；MCP 用同名 operation 的 execute。
未知原生返回拒绝，staging/commit 状态与 cleanup_errors 分开记录；任何晚期失败
均不得通过重试或重新发现 feature 重置编辑资格。创建仍只支持 2 mm。

编辑成功后的 `readback_reference` 是只读身份观察材料，不是写授权。保存、关闭、
确认 writer 退出并在独立 reader 实际 resolved/read-only 重开后，可调用
`feature.verify-shell-opening`（SDK `client.feature.verify_shell_opening(...)`，MCP 同名 execute）。
传入 readback_reference、活动文档 ID、当前 update stamp 和租约。该操作会临时回滚，
要求访问和释放各推进一戳，保留只读、未修改状态及文件 SHA-256。后续请求用
`final_stamp`，重新枚举面和边。被动 `feature.inspect-shell` 无法证明已移除开口的身份，
会在回滚前返回 `ShellOpeningAccessRequired`。
候选始终返回 `native_acceptance: pending`，不得据此声称已原生验收或已发布。

### DimXpert feature types

Run `swcli document dimxpert-features --document ID --json` on native Windows
SOLIDWORKS 2025 SP5. The query reports the active configuration, whether it has
a DimXpert Part, and the native `swDimXpertFeatureType_e` codes in enumeration
order. A missing DimXpert Part returns `dimxpert_part_present: false` and an
empty list. The query uses `CreateSchema=False` and reads feature types only.

### DimXpert flatness

Use `swcli document dimxpert-flatness --document ID --json` on native Windows
SOLIDWORKS 2025 SP5 with a millimeter part. The query requires one DimXpert
flatness annotation in the active configuration, a single planar face, and a
matching model PMI frame with one tolerance box in millimeters. It returns
the native annotation name, associated feature name and tolerance in millimeters.
