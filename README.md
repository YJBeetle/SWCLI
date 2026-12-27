# SWCLI

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

[English](README.md) | [简体中文](README.CN.md) | [Main acceptance routes (中文)](docs/verification/main-acceptance.md) | [Contributor instructions](AGENTS.md) | [Project status](docs/status.md) | [Modeling roadmap](docs/roadmap.md#native-modeling-roadmap)

SWCLI is an independent, cross-platform automation protocol, command-line
client, and agent runtime for controlling SOLIDWORKS on native Windows and
Wine-based hosts.

The project is designed around a stable automation contract rather than raw
GUI interaction. Its primary consumers are AI agents, CI systems, and engineers
who need repeatable model creation, inspection, validation, rendering, and
export workflows.

> [!IMPORTANT]
> SWCLI is an independent open-source project. It is not affiliated with,
> endorsed by, or supported by Dassault Systèmes or SOLIDWORKS.

## Host targets

- Windows with a native SOLIDWORKS installation
- macOS with SOLIDWORKS running through Wine
- Linux with SOLIDWORKS running through Wine
- DockerSW, which installs and pins SWCLI as its default automation interface

The current SOLIDWORKS development and acceptance baseline is **2025**. Other
major versions are not currently developed, validated, or advertised as
supported; they may be considered if a concrete need arises. Individual
features can require a specific service pack, native revision or runtime.
See the [version baseline](docs/roadmap.md#solidworks-version-baseline).

## Naming

- Project: **SWCLI**
- Command: `swcli`
- Python package: `swcli`
- Resident service: `swclid`, managed through `swcli daemon`
- Protocol: **SWCLI Protocol**

## Current status

SWCLI is pre-alpha but already provides the versioned local protocol, resident
daemon lifecycle, native Windows discovery, document open/inspect/save/close,
rebuild diagnostics, deterministic BMP rendering, verified STEP/GLB/PDF/DWG
export, and a reusable native part-modeling loop. The public typed commands are
daemon-only; there is no direct-COM fallback mode.

[v0.6.1](docs/releases/v0.6.1.md) separates [assembly reference coverage](docs/verification/assembly-reference-diagnostics.md)
from file-open status. Use `document open --explain-load` to decode load errors
and warnings, then `document diagnose --assembly-references` to inspect the
active assembly. The release also adds [offline updates](docs/cli-update.md),
batch progress and cancellation between steps.

[v0.6.0](docs/releases/v0.6.0.md) adds sketch and feature editing, selected
profile extrusion, isolated trial edits and assembly scans with up to 2,048
faces per source and component body. The [scenario checklist](docs/verification/modeling-progress.md)
describes which inputs were tested and where edits can still be refused.
See the [modeling roadmap](docs/modeling-roadmap.zh-CN.md) for open work.

A stdio MCP adapter reuses the same daemon and operation schemas. The daemon now publishes the JSON Schema used to validate each supported
operation through capability discovery. Since `v0.1.0a4`, it also advertises
`operation_result_schemas` and validates worker results before returning them.
The a4 release added unsaved part creation, verified rectangle/circle sketches,
blind bosses/cuts, native volume/area observation and new-filename part save-as.
Since `v0.1.0a5`, single-circle driving diameters can be created/edited and
rediscovered after native save/reopen. `v0.1.0a6` adds explicit rectangle center
fixing, driving width/height creation/editing and saved-pair discovery. This is
not general dimension editing or a promise of fully defined sketches.

**v0.1.0a7** additionally exposes read-only `feature list`
and `feature inspect`, with exact short feature handles. Successful boss/cut
creation also returns `.feature.feature_id` from the exact native creation
object. It also provides guarded `feature set-depth`. Formal installed Windows
visible/hidden and DockerSW Wine gates passed, including native save/reopen and
the six existing exports before image promotion. See the
[feature-depth plan](docs/design/feature-depth-editing.md) and
[runtime verification](docs/verification/a7-depth-runtime-2026-10-10.md).

## MCP for AI clients

Install the optional MCP support with Python 3.10+ (`python -m pip install
".[mcp]"` from this checkout). Configure the AI client to run `swcli mcp serve`
as a **stdio** server. Initialization, status and CAD calls never start SW
implicitly. Call `daemon_start` explicitly when needed; startup of daemon
and SW may take several minutes. Linux/macOS clients use the host daemon utilities
configured by `--daemon-utils` or `SWCLI_DAEMON_UTILS`, rather than starting
their own Python as a Windows daemon. Remote startup stays host-managed.
Existing visible SW requires explicit attach. MCP disconnect leaves swclid/SW
running; `daemon_stop` is explicit and respects open-document guards.

Use `swcli mcp serve --compact` with clients that consume `structuredContent`. Successful actions can return a short text summary alongside the complete structured result. Text-only clients should keep the default mode. Attachment delivery is unchanged.

Retry after reconnecting only when the connection failed before submission. After a possible write, cleanup error or unknown outcome, inspect the document and output first. Refresh document state, leases and stamps after conflicts. The client never automatically repeats writes.

```json
{"mcpServers":{"swcli":{"command":"swcli","args":["mcp","serve"]}}}
```

`status`, `daemon_start`, `daemon_stop`,
`capabilities` and `execute` reuse the existing
protocol, sessions, leases, CAS and native error handling. Use `batch_check`
to validate an inline plan offline without contacting swclid or executing any
steps. See the packaged
[MCP agent guide](src/swcli/skills/swcli/references/mcp.md) for exact arguments,
response envelopes and lifecycle. The base CLI keeps Python 3.9 compatibility;
this is not an HTTP listener or a new raw-COM execution surface.

Since 0.2.2, MCP render/export results can include a PNG preview
or the original exported file as an embedded resource (up to 8 MiB). Content is
transferred by the daemon, so its output path need not exist on the MCP client's
machine. The MCP guide describes attachment status and metadata-only mode.
For larger files, SWCLI 0.2.3 adds `swcli transfer upload|download` and
optional MCP `upload_file` / `download_file` tools for explicitly configured
workspaces. See [TLS authentication and file transfer](src/swcli/skills/swcli/references/remote-files.md).

SWCLI supports bounded read-only face/edge persistence with `entity reference-create` / `entity reference-resolve`. Saved path/configuration scope and complete native topology correspondence are required; existing short-ID expiry remains. See [scope and native calibration boundaries](docs/design/topology-references.md).

The CLI, SDK and MCP share two edits for specific models generated in the current session. Save separately to keep the changes.

- [Two-line sketch](docs/design/line-constraints.md) — After `sketch line-constraints`, use `sketch line-length` to add a horizontal driving dimension and set it to 11 mm. The operation refuses to edit if the dimension input prompt is enabled. After reopening, get a fresh sketch ID with `sketch list` and check it with `sketch line-length-inspect`.
- [Independent right view](docs/design/drawing-view-public.md) — Use the snapshot from `drawing view position` for either `drawing view move` or `drawing view scale`. Scaling changes the view from 2:1 to 1:1 and keeps the sheet at 2:1. A read-only reopen allows verification without issuing a write ticket.

Check a front rectangle or polygon extrusion plan or a text property plan offline with
`swcli batch-check PLAN.json --json` or [Python `check_batch`](docs/design/batch-check.md).
No document or lease is required. The check sends no requests.

Use `swcli batch PLAN.json` to run ordered operations on
one leased document. It checks the plan before sending any request, stops at
the first error and reports each step. Earlier changes can persist. See the
[batch example and recovery guidance](src/swcli/skills/swcli/references/usage.md#run-an-ordered-batch).

## Typed Python SDK

SWCLI 0.2.4 includes `from swcli.sdk import Client` with generated typed
methods/results for all current protocol operations. It uses the existing daemon,
TLS and session/lease/CAS rules, without implicit startup, retries or document
cleanup. See the [SDK guide](src/swcli/skills/swcli/references/sdk.md) for typed
results, error receipts and workspace file streaming.

## Installation

The a11 pre-release adds A4 drawing creation and standard three-view insertion.
Installed Windows and DockerSW full gates passed at the released commit;
Mac integration/smoke passed with a documented software-rendering CI limitation.
See the [a11 release notes](docs/releases/v0.1.0a11.md).

The a10 pre-release adds exact single-edge constant-radius `feature fillet`
creation. Installed typed Windows/Wine acceptance passed. It is not in older
a9 wheels; see the [a10 notes](docs/releases/v0.1.0a10.md).

The a9 pre-release additionally supports unsaved assembly creation with
`document create --type assembly` and insertion of an already-open saved part
with `assembly add-component PATH --document ID`. This is a minimal native
assembly surface, not mates or reference packaging, plus native `.SLDASM` and
`.SLDDRW` save-as. These capabilities are included in the stable wheel below.
See the [assembly contract](docs/design/assembly-creation.md) and
[a9 release notes](docs/releases/v0.1.0a9.md) and [runtime receipt](docs/verification/a9-runtime-2026-10-23.md).

### Windows

Requirements:

- Python 3.9 or newer;
- a native SOLIDWORKS installation with working COM registration;
- pywin32, installed automatically on Windows by the package metadata.

Check that the [v0.6.1 release](https://github.com/YJBeetle/SWCLI/releases)
lists the wheel before using this pinned installation command.

```powershell
python -m pip install --upgrade "swcli @ https://github.com/YJBeetle/SWCLI/releases/download/v0.6.1/swcli-0.6.1-py3-none-any.whl"
swcli version --json
```

See [v0.6.1](docs/releases/v0.6.1.md) for installation and compatibility notes and
[verification scope](docs/verification/modeling-progress.md) for tested combinations.
Keep the CLI, SDK, MCP server and daemon on matching versions. Older clients
may reject a response containing a cone.

The package installs pywin32 automatically when running on Windows. The
`[windows]` suffix shown in the `v0.1.0a1` notes is no longer needed.

**Updating the CLI.** Standard pip installations support `swcli update`
from v0.3.1 onward. For older installations, upgrade with pip first.
Use `swcli update --check` to see the latest stable version and current interpreter.
Only `swcli update --yes` installs a newer version. Add `--version X.Y.Z` to
select a stable release or `--json` for scripts. See [checks and recovery](docs/cli-update.md).

Stop the old daemon before upgrading, then explicitly start the matching version.
Temporary document/sketch/dimension/feature handles and leases expire on restart.
See the [a9 release notes](docs/releases/v0.1.0a9.md) for portable-client
installation, exact verification evidence and known limits.

The installation creates `swcli.exe` in Python's scripts directory. If a new
terminal cannot find `swcli`, add that directory to the user `PATH`, then
reopen the terminal:

```powershell
$scripts = python -c "import sysconfig; print(sysconfig.get_path('scripts'))"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (($userPath -split ";") -notcontains $scripts) {
    [Environment]::SetEnvironmentVariable("Path", "$userPath;$scripts", "User")
}
```

Verify both package installation and host discovery:

```powershell
swcli version --json
swcli doctor --json
swcli daemon status --json
```

`daemon status` may report that no service is running; that is not an
installation failure. Before using `document` or `part`, start the daemon
explicitly with `swcli daemon start` (hidden by default) or
`swcli daemon start --visible`. These commands wait for SOLIDWORKS to become
ready. If SOLIDWORKS is already running, use
`swcli daemon start --attach-existing` instead.

`python -m swcli` is an equivalent fallback when the scripts directory is not
yet on `PATH`:

```powershell
python -m swcli version --json
```

### DockerSW

DockerSW images install and pin a tested SWCLI revision. Do not install a second
copy inside the container. Verify the bundled client with:

```bash
swcli version --json
swcli doctor --json
```

DockerSW runs the `swcli` client with Linux Python and the daemon/COM worker
with Windows Python under Wine. DockerSW owns that split runtime, Wine setup,
SOLIDWORKS registration, and process lifecycle.

### Exact face/edge observation

Since a8, read-only `entity list/inspect` observes exact faces (default)
or edges (`--kind edge`) and short scope-sensitive IDs. Edge output separates
raw native parameters from untrimmed line/circle geometry; it does not claim
length, closure or edit authority. The older a7 wheel does not include it.
Formal installed Windows visible/hidden and DockerSW hidden Wine delivery gates
passed, including the six exports, modeling, dimensions, Toolbox and image
promotion; see the [formal receipt](docs/verification/a8-formal-runtime-2026-10-11.md).
See the [entity slice](docs/design/entity-observation.md) for explicit limits and
the [a9 release notes](docs/releases/v0.1.0a9.md) for installation and proof boundaries.

### Development checkout

Contributors who intentionally want source edits to take effect immediately can
use an editable install:

```powershell
python -m pip install --editable .
```

An editable installation depends on the checkout remaining at the same path.
Do not use it for a VM or deployment whose shared source drive may be absent
after restart. On macOS or Linux, the same command installs only the portable
client and protocol tooling because the pywin32 dependency is platform-gated:

```bash
python3 -m pip install --editable .
```

Wine host installation is normally performed by DockerSW or another host
integration project; installing the portable client alone does not configure
Wine, Windows Python, pywin32, SOLIDWORKS, or COM registration.

## Quick start

The following is one read-only-source workflow after installation:

```bash
swcli version --json
swcli protocol show request
swcli doctor --json
swcli daemon start --visible --json
swcli document open model.SLDPRT --read-only --json
swcli document inspect --json
swcli document inspect --detail structure --json
swcli document diagnose --json
swcli document render view.bmp --view isometric \
  --width 1024 --height 768 --json
swcli document export model.step --strict --json
swcli document close --json
```

Create and verify a new part in a separate workflow:

```bash
swcli daemon start --json
swcli part create-box box.SLDPRT \
  --width-mm 100 --height-mm 50 --depth-mm 20 --json
swcli document inspect --detail structure --json
swcli document diagnose --json
swcli document close --json
```

Use `swcli document --help` for modifying operations such as `save` and
`rebuild`.

On Windows, `doctor` reports the Python architecture, registered
SOLIDWORKS version and executable, installed versions, pywin32 availability,
details from the active `SldWorks.Application` COM object, and `swclid` health.
It does not start, stop, or otherwise modify SOLIDWORKS or the daemon.

## Resident service

Run the resident service in the foreground when developing or inspecting its
logs:

```powershell
swcli daemon serve
```

The service binds to `127.0.0.1:18495` by default. Its supervisor accepts
versioned local JSON requests while one spawned COM worker owns the
`SldWorks.Application` instance and executes operations serially on a single
COM apartment. `swcli daemon start` launches the same `serve` implementation
in the background and is idempotent. `swcli daemon status` reports the worker
and host state, including the explicit `host_connected` flag; `swcli daemon
stop` requests a graceful shutdown and also succeeds when SOLIDWORKS has already
exited. While idle, the worker probes a lightweight COM property once per
second on its owning apartment. Explicit disconnect HRESULTs are acted on
immediately, temporary COM call rejection is retried, and unknown errors must
occur three times consecutively before the host is considered disconnected.
If SOLIDWORKS exits externally, the daemon clears the stale host, reports
`HostDisconnected`, and rejects typed operations instead of silently starting
a different session. Recover explicitly with:

```powershell
swcli daemon restart
```

A timed-out operation terminates the worker and any daemon-owned SOLIDWORKS
process tree; the following request may start a clean owned host. This timeout
recovery policy is separate from unexpected external host exit.
Exclusive ownership is the default. If a user-started SOLIDWORKS instance
already exists, `swcli daemon start` fails with
`ExistingHostRequiresAttach` instead of silently sharing it. Close that
instance, or explicitly opt into an interactive shared session:

```powershell
swcli daemon start --attach-existing
```

An explicitly attached instance preserves its visibility and is reported as
`owned_by_daemon: false` and `shared_interactive: true`. Daemon shutdown and
timeout recovery never close or force-terminate it. Since a8,
`daemon stop` can detach while its user documents remain open; an owned host
still refuses shutdown until its documents are closed. Because its state is unknown
after a timed-out COM call, swclid rejects further typed operations with
`SharedHostRecoveryRequired` until the user inspects SOLIDWORKS and restarts the
daemon. Typed commands never start or attach to a host implicitly.
`--attach-existing` requires an active COM host and fails with
`ExistingHostNotFound` when none exists; it never falls back
to creating a daemon-owned instance. After an attached host exits, start
SOLIDWORKS yourself and run `swcli daemon restart --attach-existing`.

The development build can also target a PID from the same native Windows
desktop session. Inspect `swcli daemon status --details --json` first and
replace the example PID and port.

```powershell
swcli daemon start --endpoint 127.0.0.1:19581 --attach-existing --attach-pid 1234 --json
swcli --endpoint 127.0.0.1:19581 document list --json
```

`daemon serve` accepts the same attachment flags. PID targeting requires
`127.0.0.1` and no host launcher. A running daemon must already share that
instance. Use separate endpoints for distinct instances and confirm the PID,
document IDs and leases on each. Use only one daemon per instance because
leases are local to a daemon. A new PID-targeted service disables tray
reconnection. After disconnection, inspect the host, stop the service,
recheck the PID and start explicitly. `daemon restart` does not accept a PID.

On native Windows, open `swcli-tray.exe` for interactive startup on
`127.0.0.1:18495`. With no local session instance it starts a visible owned
SOLIDWORKS. With one it asks you to confirm the PID before sharing it with
all clients. For multiple instances choose No for the next PID or Cancel to exit.
A change in the candidate list aborts attachment. The tray shows the connected PID. After
**HostDisconnected**, open SOLIDWORKS and use **重新连接 SOLIDWORKS…** in the
tray menu. Confirm again, then refresh document IDs. Shared timeouts still
require inspection and restart. CLI and MCP retain explicit attachment.

TCP connection establishment has a separate three-second timeout so an absent
daemon can be reported promptly without reducing the operation budget.
Override it with `--connect-timeout`; `--request-timeout` controls the CAD
operation after a connection has been established.

Connection, request and startup timeouts must be positive, finite values within
the platform's timer limits. `daemon restart` validates local startup conditions
before stopping the running service; invalid parameters do not shut it down.
This is a preflight check, not a guarantee that a subsequent COM startup succeeds.

Every typed CLI request gets a random request ID. Automation that may retry an
uncertain request can provide a stable key explicitly:

```bash
swcli --request-id export-build-42 document export output.STEP --strict --json
```

Within one running daemon, swclid caches the most recent completed responses,
including failures and timeouts. Repeating the same semantic request with the
same ID returns that first terminal result without re-entering SOLIDWORKS and
reports `replayed: true`; execute again after a failure with a new request ID.
The CLI generates a fresh UUID for each invocation unless `--request-id` is
provided explicitly. Changing the operation, parameters, session, document,
update stamp, or lease while reusing that ID fails with `RequestIdConflict`.
The timeout is not part of the semantic request, so a retry may choose a
different waiting budget. Capability discovery reports the replay cache size
and scope. The cache is bounded and is lost when the daemon restarts, so it
protects immediate transport retries rather than providing durable exactly-once
execution across daemon failures.

All typed `swcli` document, sketch, feature and part commands use this service. The
default endpoint is `127.0.0.1:18495`; select another daemon with
`--endpoint HOST:PORT` or `SWCLI_ENDPOINT`. Failure to reach the daemon is an
error and never falls back to a second direct-COM execution mode. No endpoint,
local or remote, is started implicitly; an unavailable local endpoint produces
`DaemonUnavailable` with an explicit startup hint. SWCLI 0.2.3 supports
certificate-verified TLS plus token-file authentication on the same endpoint,
and bounded workspace file transfers. See the [remote connection/file guide](src/swcli/skills/swcli/references/remote-files.md).
Plain non-loopback listeners still require the explicit `--allow-remote` opt-in
behind a trusted boundary/tunnel; that flag adds no authentication. `doctor`
remains read-only.

Query the versioned capabilities of an already running daemon without starting
SOLIDWORKS implicitly:

```bash
swcli capabilities --json
swcli capabilities --operation document.export --json
swcli capabilities --full --json
```

On success, the JSON output directly conforms to the published capabilities
schema. In a9, the default is a small summary with protocol/server
versions, operation names, adapter `export_formats` by document type, replay
policy and host/recovery state. `--operation NAME` returns only that operation's
request/result schemas and supported context; `--full` returns the complete
catalog. These switches require the matching a9 client/daemon, not
the published a8 wheel. `daemon status` now returns runtime state only, without
the operation catalog. Export extensions describe adapter support, not proof
that a particular native translator is installed. The server
validates requests against the same operation catalog it publishes. In the
`v0.1.0a4` release, the catalog also declares handlers, document
selection, lease guards, temporary activation and result contracts. Result
schemas describe the protocol envelope's `result` field; typed CLI JSON flattens
that field and may add `request_id` and `replayed`. Adapter contract violations
return `OperationResultInvalid`, which may occur after the CAD operation has
already changed state. Inspect the document before attempting a new request.
A missing
or older daemon is reported as an error rather than being started or silently
accepted.

### Host path translation

Hosts that run the Linux client against a Windows Python worker (Wine, for
example) can point the client at a small helper so POSIX paths in typed
requests reach SOLIDWORKS as Windows paths. Set `SWCLI_PATH_TRANSLATE_CMD` to
an executable that accepts one path argument on `argv[1]` and prints the
translated path to stdout. The client applies it only to the parameters it
knows to be paths — `path`, `output`, and `template` — before sending the
request, so the mapping never depends on command-line argument positions. When
the variable is unset (native Windows, or a client that already passes Windows
paths) translation is skipped entirely. DockerSW ships a helper that calls
`winepath -w` for POSIX paths and passes drive-letter paths through untouched.

## Document operations

On the active, saved, unmodified read-only drawing, use `drawing sheet list` and
`drawing sheet current` with an explicit document ID and update stamp.
`drawing sheet activate` also requires the session's writer lease and exact
current name. It changes the active tab without saving or rebuilding.
See [drawing sheet examples](src/swcli/skills/swcli/references/usage.md#navigate-drawing-sheets).

Since `v0.1.0a4`, `document create` creates an **unsaved
part** using a real `.PRTDOT` template. It does not build geometry, rebuild,
or save a file. The exact `NewDocument` handle becomes this session's current
document and receives a short-lived ID, including when it has no file path.
The a8 release supports `--type part` (the default); current source also supports
`--type assembly` with a real `.ASMDOT` template. Template resolution is
the same as `part create-box`: explicit path, configured default, then installed
template discovery; a missing template fails without opening a selection dialog.

```powershell
swcli document create --type part --json
# Alternatively: swcli document create --template C:\Templates\Part.PRTDOT --json
swcli document inspect --detail structure --json
swcli document close --discard
```

General sketch editing remains forthcoming; `document save-as` names a new
part, while `document save` saves an already named document. If creation succeeds but
a later check fails, the partial document is not rolled back or silently closed;
an acquired handle is registered when readable, allowing explicit inspection
and cleanup.

`document open` supports native part, assembly, and drawing files and returns
the exact `OpenDoc6` error and warning bitmasks. Every open or create returns a
short-lived ID such as `d-k7m2q9` and makes that document current for the
selected CLI session. IDs expire when the document closes or the worker
restarts. `document list` reports every open document plus its `active` and
`current` state; `document use ID` explicitly changes the session current.

Commands use the session current when `--document` is omitted. Pass
`--document ID` for a one-off exact target, or `--document active` to target the
SOLIDWORKS foreground document once; neither form changes the remembered
current. Use `--session NAME` or `SWCLI_SESSION_ID` to isolate current-document
state between concurrent clients. The unnamed default session keeps linear
shell scripts concise:

```powershell
swcli document open model.SLDPRT
swcli document rebuild
swcli document export output.STEP --strict
swcli document close
```

For plain STEP exports of saved, unmodified SLDPRT files, `--strict --allow-part-rebuild-1` additionally accepts `NeedsRebuild2=1`. The receipt records `needs_rebuild` and the rebuild state must remain unchanged throughout export. This option does not verify external reference freshness. Assemblies, drawings and explicit STEP protocols are excluded.

`document inspect` reports the selected document's type, path, title, modified
state, SOLIDWORKS `GetUpdateStamp` value, and rebuild status. The update stamp
tracks model-state and geometry changes, but is not a complete revision for
cosmetic or naming edits. JSON output is always UTF-8 so paths and model names
remain machine-readable across remote runners.

Callers that read a document and later act on it can add
`--if-update-stamp N` to any selected-document command. The daemon compares the
native stamp immediately before the operation and returns
`DocumentUpdateConflict` without entering the COM operation if the document has
changed. Omitting the option preserves the normal permissive behavior:

```powershell
swcli document inspect --json
swcli document rebuild --if-update-stamp 106 --json
```

Longer multi-step clients can acquire a short-lived document lease. While the
lease is active, modeling, close, save, save-as, rebuild, render, and export reject requests that
do not carry its token. Inspection and diagnosis remain available to other
sessions. The default TTL is 60 seconds and may be set from 1 to 3600 seconds:

```powershell
$lease = swcli --session agent-a document lease acquire --ttl-seconds 120 --json |
    ConvertFrom-Json
swcli --session agent-a document rebuild --lease $lease.lease.lease_id
swcli --session agent-a document lease release $lease.lease.lease_id
```

`lease status` reports ownership and remaining time; `lease renew` extends an
owned lease. Leases expire automatically, disappear when the document closes,
and coordinate clients rather than authenticate them.

Lease boundaries are deliberately narrow:

- A lease belongs to one daemon/worker process. Separate SWCLI daemon or
  container instances do not coordinate even if they mount and open the same
  file; this is not a distributed filesystem lock.
- If a holder exits without releasing, the document remains protected until
  its TTL expires. CI clients should choose a short practical TTL and renew it
  during longer operations.
- Leases guard mutations and view/artifact operations, not reads. Other
  sessions may still open the same path, inspect, and diagnose the document.
- `lease status` hides the token from other sessions but reports the owning
  `session_id` for coordination. It is not a multi-tenant privacy boundary.

`document image-quality` reads the part display-quality snapshot, including raw
values and the native deviation range. `document image-quality-set` requires a
complete `--if-quality` snapshot, `--if-update-stamp` and `--lease`. Writes are
scoped to SOLIDWORKS 33.5.0 on native Windows with CPython 3.12.10 x64. Presets
accept `coarse` and `fine`, edge optimization accepts booleans, and changed
custom deviations require a verified native profile. See the
[calibrated profiles and evidence](docs/image-quality-calibration.md). GLB
format options and tessellation control remain unsupported.

`document close` refuses to close a modified document unless `--discard` is
explicitly supplied, matching the CLI's conservative lifecycle policy.

The isolated document-properties batch adds `document.annotation-font[-set]`,
`document.display-options` / `document.display-option-set`, and
`document.drafting-standard[-set]`. Bounded public acceptance passed on native Windows 2025 SP5 (33.5.0);
this batch is not yet released and
these bounded defaults do not complete the entire Document Properties page.
See [the batch contract](docs/design/document-preferences-batch.md) for exact
fields, mandatory lease/stamp/CAS guards and remaining limits.

Structural inspection adds the active configuration and all configuration
names, explicit document units, a bounded top-level feature traversal in model
definition order, and part-body topology summaries. Feature names are reported
for humans but feature type is the machine-facing discriminator; callers must
not assume names or positions remain stable after edits.

`document diagnose` is read-only and reports `NeedsRebuild2` plus non-zero
per-feature `GetErrorCode2` results. `document rebuild` rebuilds only outdated
features by default; `--force` invokes a full rebuild. Both return the same
bounded diagnostic structure so agents can compare pre- and post-action state.

`document save` saves the selected native document in place with `Save3`. Its
response includes the raw SOLIDWORKS save error/warning bitmasks, stable names
for every set bit, and the document state before and after saving. Success
requires both a successful API result and a clean post-save document.

`document measure --json` (since v0.1.0a4) reads kernel-derived geometry for
all solid bodies in the selected part, including hidden bodies. It reports
volume in mm³, surface area in mm² and the volume-weighted centroid in part-model
millimeters, plus per-body evidence. It neither changes selection nor activates,
rebuilds or saves the document; another session's lease does not block this read.
`--max-bodies` defaults to 1000 and rejects larger sets rather than silently
measuring a subset. Totals are **sums of individual bodies**, not a geometric
union: overlapping volumes and contacting/internal faces are counted per body.
No material-derived mass is reported. Assembly/drawing measurement is not yet
supported, and these numeric kernel properties are not a proof of design intent.

Since `v0.1.0a4`, `document save-as new-part.SLDPRT` names the
selected part and saves it to a **new target only**. Existing targets (including
its current filename) are rejected; use `document save` for an in-place save.
The current source additionally accepts `new-assembly.SLDASM` for assemblies
and `new-drawing.SLDDRW` for drawings;
the output extension must match the document type. This is an increment after
the published a8 package. Copy-without-renaming is not implemented. Assembly
and drawing save-as do not copy or request saving referenced models:
their original files must remain available (this is not Pack and Go). The
same document ID, session current, lease and live sketch handles survive the
name change. The response checks native save status, adopted path, clean state
and minimum file size, not a proprietary file-format signature or complete
geometric validity. Saves and neutral exports use the SOLIDWORKS 2025
`IModelDocExtension.SaveAs3` interface. `api_saved` is its actual boolean return,
and `save_errors` and `save_warnings` are its integer output codes.
`save_attempted` records whether the call was entered. For stronger evidence, close, reopen and inspect
the saved document. Unlike neutral export, native save-as changes the COM document's
filename and cannot use export's temporary-file rename strategy. Failures may
leave a renamed live document; inspect its returned state and cleanup warnings.

`document render` fits the selected model in its view and exports a BMP
at explicit pixel dimensions. It refuses to overwrite by default and verifies
the generated bitmap header and dimensions before returning an image artifact.
Rendering always uses a temporary file in the destination directory and only
replaces the requested output after verification succeeds.
Use `--view` with `front`, `back`, `left`, `right`, `top`, `bottom`,
`isometric`, `trimetric`, or `dimetric` for locale-independent deterministic
orientation; the default `current` preserves the active UI orientation.

`document export` converts the selected part or assembly to STEP, GLB, STL,
3MF or AMF, or the selected drawing to PDF or DWG. Part GLB and the three print
formats are a9 additions, not features of the published a8 wheel.
It clears selections so
the whole document is exported, refuses overwrite by default, and verifies the
resulting file signature and non-empty content. The default mode is permissive:
it completes the export but reports structured warnings only when the source
needs saving, needs rebuilding, or its state changes during export. `--strict`
rejects a source that needs saving or rebuilding before invoking SOLIDWORKS and
fails if export changes the source state. Both modes write to a temporary file
in the destination directory and replace the requested output only after file
verification and any strict checks pass. This core operation selects format
only from the explicit output extension and does not interpret source naming
conventions.

For PDF export of multilingual drawings, check that SOLIDWORKS has access to
Arial Unicode MS (`ARIALUNI.TTF`) before it starts. On Wine, install a licensed
copy in the same prefix's `drive_c/windows/Fonts` before launching SOLIDWORKS.
Missing glyphs can cause `SaveAs3` to return generic error 1 even when the
temporary PDF has every page. Tables or labels may be missing. SWCLI rejects
that output. Error 1 can also have other causes.

GLB export defaults to the native SOLIDWORKS GLB translator. Container
verification rejects missing or short embedded BIN data.

For a saved, clean standalone part, `document export out.glb --glb-mode gltf-repack`
explicitly selects native glTF export followed by GLB packing. The supported
profile uses one local BIN, untextured materials, and indexed triangles
reachable from the default scene. It accepts the native single-level `mesh/`
layout and the flat `mesh.gltf` / `mesh.bin` pair. The destination is published
after geometry, container and source-state verification.

The single-level layout also supports the verified Chinese source basename
`零件1.SLDPRT` and similarly bounded names. The BIN basename can combine
CP936-encodable CJK Unified Ideographs (U+4E00–U+9FFF) with ASCII letters,
digits, hyphens and underscores. SWCLI selects the BIN from the staging
directory and converts only the exact CP936 token for its basename in
`buffers[0].uri`. The rest of the JSON must be UTF-8. See the
[native acceptance evidence and scope](docs/evidence/glb-part-repack-native-20261130.md).

Mesh exports use bounded container/basic-geometry checks, not a guarantee of
watertightness, tessellation accuracy, materials or geometric equivalence.
Native translator availability and tessellation settings belong to the host;
STL carries no unit declaration. Assembly STL temporarily enables single-file
output and restores that preference before publishing the artifact. Restoration
failure fails the export and preserves an existing target.

## Sketch operations (since v0.1.0a4)

```powershell
swcli document create --json
swcli sketch rectangle --plane front --width-mm 100 --height-mm 50 --json
swcli document inspect --detail structure --json
swcli document close --discard
```

`sketch rectangle` creates a fresh 2D sketch on the `front`, `top` or `right`
origin plane of a part, without relying on translated plane names. Width,
height and the optional `--center-x-mm` / `--center-y-mm` (default zero) use
millimeters in **sketch-local coordinates**. The response includes the native
`model_to_sketch_transform` (translation components use meters), the verified
four-edge bounds, native constraint status and a short `s-ab12cd` sketch ID.
IDs identify exact sketch feature handles within their document and worker;
they expire on document close or worker restart and are not persistent
references across saving, reopening or topology changes.

Creation verifies a real center point attached to both construction diagonals.
If the native hidden-mode tool omits it, SWCLI explicitly creates that point and
its two relations in the fresh sketch; it does not weaken center-constraint
checks or repair imported sketches with extra origin relations.

The command exits sketch editing before verifying the final geometry. It does
not add driving dimensions or promise a fully defined sketch. An existing
sketch edit is rejected rather than taken over. `--document`, `--lease` and
`--if-update-stamp` use the same guards as document writes; temporarily
activating a background document does not change the session current. On
failure, cleanup attempts to exit only the edit started by this operation;
partial geometry is not rolled back, and cleanup failures produce warnings.

`sketch circle --plane front --radius-mm 8` creates a fresh full-circle sketch
using the same document guards and closed-edit lifecycle as rectangles.
Optional `--center-x-mm` and `--center-y-mm` default to zero in sketch-local
coordinates. The radius is not a diameter. Verification reads the final native
arc's complete-circle flag, radius and center, rejects partial arcs or extra
profile segments, and returns a document-scoped sketch ID for extrusion. It
does not add driving dimensions or guarantee full definition.
Development a13 adds `sketch polygon --plane front --vertices-mm '[[0,0],[20,0],[0,15]]'`.
Supply 3–64 ordered sketch-local millimeter points; closure is implicit. Simple
clockwise/counterclockwise and concave polygons are supported. Repeating the
first vertex, redundant collinear points, self crossings/touching, ambiguous
short edges and nonfinite coordinates are rejected before CAD access. There
are no holes, arcs, automatic repair or driving dimensions. The result verifies
one closed native straight-edge cycle and returns an exact document-scoped
sketch ID, including a surviving partial sketch on creation failure. Use that
ID with existing blind `feature extrude` / `feature cut-extrude --depth-mm`.
The a14 development branch supports blind depth edits for simple triangles
and axis-aligned concave L profiles. Through-all cuts use the separate circle
and rectangle scope.
This development capability awaits separate public Windows/Wine acceptance.

**[Horizontal capsule](docs/verification/public-modeling-sheets-2026-12-12.md).** On a host advertising `sketch.contour`, create one new front-plane
sketch in a writable part. In session `modeler`, set `DOC` to the document ID,
`LEASE` to the acquired lease ID and `STAMP` to the latest inspected update
stamp. This example uses a 20 mm straight span and 5 mm radius in sketch-local XY.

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

Start at the lower left tangent point. Follow the bottom line, right CCW
semicircle, top line and left CCW semicircle back to the exact start.
After success, set `SKETCH` to `sketch.sketch_id` and replace `STAMP` with
`document.update_stamp`. Choose one feature for the unused sketch.
For a 10 mm boss, run

```bash
swcli --session modeler feature extrude "$SKETCH" --depth-mm 10 \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

For a 5 mm blind cut into an existing intersecting solid, use this instead.

```bash
swcli --session modeler feature cut-extrude "$SKETCH" --depth-mm 5 \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

The depth-edit candidate accepts only the centered sample above as a
forward merged first and final boss, from 10 to 15 mm. Use its exact feature
ID, explicit document, lease and refreshed stamp. See the
[depth check](docs/design/contour-depth-check.md) for commands and evidence.
Through-all cuts remain unsupported for this profile. On failure, inspect
the document and any surviving sketch before retrying. See the
[contour guide](docs/design/mixed-contour-sketch.md) for SDK, MCP and the
broader offline preview.

`sketch inspect SKETCH_ID --json` reads a registered 2D sketch without entering
edit mode, selecting geometry, rebuilding, saving or activating its document.
It works even if the sketch was subsequently absorbed by a boss/cut and reports
the current native `swConstrainedStatus_e` code, editing/absorption state and
owner name/type. Lines and arcs/full circles include native sketch-local
millimeter coordinates/radii; construction segments are included and flagged.
The native model-to-sketch transform still uses meters for translation.
Other segment types retain type metadata but have null geometry, with
`geometry_complete: false` and a warning. This is an observation, not a geometry
or full-definition certification. `--max-segments` (default 1000) rejects an
oversized inspection instead of silently returning a partial list. It accepts
document/stamp selectors but not a write lease, and leaves session current and
foreground unchanged. It only accepts live IDs registered by this worker, not
names, segment indices, or expired IDs from a reopened file.

Since `v0.1.0a5`,
`swcli sketch list --document DOCUMENT_ID --json` discovers live 2D profiles,
including absorbed sketches, after opening or reopening a part. It returns
fresh document/worker-local IDs and native constraint/owner metadata. Repeated
listing reuses the ID of the same live native sketch; it never resurrects an
expired ID or guesses by name. Use a returned ID with `sketch inspect`.
Listing is read-only, accepts a document/update-stamp context but no lease,
and preserves foreground and session current. `--max-sketches` defaults to
1000; a limit or traversal failure is an error, not a partial successful list.
Listing itself does not discover dimensions or cover 3D sketches.

## Driving diameter (since v0.1.0a5)

Check the running daemon's capabilities before using these commands; older
a4 hosts do not provide them:

```powershell
swcli document create --json
$circle = swcli sketch circle --plane front --radius-mm 5 --json | ConvertFrom-Json
$diameter = swcli sketch dimension-diameter $circle.sketch.sketch_id --diameter-mm 16 --json | ConvertFrom-Json
swcli dimension inspect $diameter.dimension.dimension_id --json
swcli feature extrude $circle.sketch.sketch_id --depth-mm 10 --json
swcli dimension set $diameter.dimension.dimension_id --value-mm 20 --json
```

Creation requires one unabsorbed complete circle without existing dimensions.
The returned `m-xxxxxx` identifies the exact native diameter and owning sketch
within the document/worker; close/reopen invalidates it. Inspect is read-only.
Set changes **only the current configuration**, including after absorption by
a feature. It refuses driven/read-only, equation-controlled or design-table
dimensions and existing sketch edits; it does not override their ownership.
Writes use the usual document/session/lease/stamp guards. Verification covers
native value, unchanged circle center, radius, rebuild diagnostics and downstream
body metrics, not arbitrary design intent or full definition. Failure may leave
partial mutation and a handle. Foreground restoration failure reports a failed
operation with preserved mutation evidence rather than claiming success.

For a saved/reopened part, discover a fresh sketch ID with `sketch list`, then
recover its observable single-circle diameter without editing:

```powershell
$found = swcli dimension discover-diameter SKETCH_ID --document DOCUMENT_ID --json | ConvertFrom-Json
swcli dimension inspect $found.dimension.dimension_id --document DOCUMENT_ID --json
```

This read-only discovery works with absorbed profiles and reuses the same live
dimension ID on repeated observations. It preserves foreground, session current,
configuration, edit state and update stamp; it neither creates dimensions nor
enables their display. An empty display chain means observation is unavailable,
not that the file has no dimensions. Ambiguous, incomplete or inconsistent native
observations fail without publishing a handle. Only the current configuration's
single full-circle diameter is supported, not arbitrary dimensions or persistent
IDs. Discovering a handle does not grant authority to edit or save the source;
`dimension set` retains all ownership and write guards.

Windows installed-wheel and fresh hosted visible/hidden verification, plus the
independent DockerSW hidden Wine delivery pass, are recorded in the
[a5 verification notes](docs/verification/a5-2026-10-07.md). The
[a5 release notes](docs/releases/v0.1.0a5.md) distinguish development proofs
from final-version verification. Neither claims MacSW runtime proof.

## Driving a through-hole center

Check capabilities for all three operations in the [circle position guide](docs/verification/circle-position.md).
Use a daemon-owned hidden SOLIDWORKS 2025 SP5 (33.5.0) instance with one active,
single-configuration part. Start with a new unsaved 40 × 30 × 10 mm plate
centered in X/Y on the Front plane. Create a full circle there at (4, 5) mm
with radius 3 mm and drive its diameter to 6 mm using `sketch dimension-diameter`.
Use that sketch and diameter ID. Replace each stamp below with the preceding
result's `document.update_stamp` and stop at the first error.

```powershell
swcli sketch dimension-circle-position SKETCH_ID --diameter-id DIAMETER_ID --document DOC_ID --if-update-stamp DIAMETER_STAMP --json
swcli feature cut-extrude SKETCH_ID --through-all --document DOC_ID --json
swcli document rebuild --document DOC_ID --json
swcli dimension set-circle-position SKETCH_ID --axis x --value-mm 8 --document DOC_ID --if-update-stamp REBUILD_STAMP --json
swcli dimension set-circle-position SKETCH_ID --axis y --value-mm 7 --document DOC_ID --if-update-stamp X_STAMP --json
```

The first command creates both driving offsets before the cut. After the cut,
change one axis at a time, keeping the circle inside the plate in the positive
quadrant. After saving, closing and reopening read-only, use `sketch list` and
`sketch inspect` to identify the absorbed circle again. Run
`swcli dimension discover-circle-position NEW_SKETCH_ID --document NEW_DOC_ID --if-update-stamp OPEN_STAMP --json`
to read the diameter and both offsets. Discovery grants no edit handle.

## Rectangle positioning and driving sizes (since v0.1.0a6)

These commands require a matching daemon advertising the a6 operations; the a5
wheel does not contain them. Formal-version Windows visible/hidden and DockerSW
hidden Wine gates passed. Host-specific evidence and limitations are tracked in
the [a6 release notes](docs/releases/v0.1.0a6.md).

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

Positioning is explicit: `fix-center` fixes the verified current native center
of a supported unabsorbed center rectangle. Size creation does **not** invoke it
implicitly. An exact existing fix is a verified no-op; extra/suppressed/origin
relations are refused rather than removed. Being centered at (0,0) alone does
not prove an origin relation. Verified width/height does not mean arbitrary
constraint support or mechanical-design approval.

The returned `.dimensions.width` and `.dimensions.height` are exact live axis
handles. Inspection is read-only; editing changes only the current configuration,
preserving the other size and center and checking native/rebuild/downstream
evidence. Driven/read-only/equation/design-table controls are not overridden.
Writes retain document/session/lease/update-stamp guards. Failure may leave
partial native dimensions without a public pair; it is not a rollback guarantee.

After authorized native save/close/reopen, use `sketch list` for a fresh profile:

```powershell
$found = swcli dimension discover-rectangle --document DOCUMENT_ID SKETCH_ID --json | ConvertFrom-Json
swcli dimension inspect --document DOCUMENT_ID $found.dimensions.width.dimension_id --json
swcli dimension inspect --document DOCUMENT_ID $found.dimensions.height.dimension_id --json
```

Replace the placeholders with returned IDs. Discovery requires one observable,
unambiguous native width/height pair agreeing with independent geometry and
unchanged configuration/edit/stamp state. It preserves foreground and session
current, does not select/activate or change display, and reuses IDs on repeated
live discovery. An empty display chain means unavailable observation, not absent
dimensions. Partial/ambiguous reads publish no IDs; closed-document IDs remain
expired. A discovered handle is not permission to modify or save the source.
Exact formal-version evidence is in the
[a6 verification record](docs/verification/a6-2026-10-10.md).

## Feature operations (since v0.1.0a4)

For [one-direction linear patterns](docs/design/fixed-linear-pattern.md),
use `feature linear-pattern CUT_ID EDGE_ID --pitch-mm 8 --total-instances 3`
with document, update stamp and lease. The only other pitch is 10 mm. Both
require the central Ø4 mm blind Cut, depth 4 mm, on the 60 × 30 × 10 mm plate
and its +X direction edge at Y=15, Z=0. The same limits apply to SDK
`client.feature.linear_pattern` and MCP `execute` with `feature.linear-pattern`.

The current Windows daemon supports `feature circular-pattern` for the verified
4 mm diameter, 4 mm deep blind cut centered at (−19, −12) mm in the
single-solid 60 × 30 × 10 mm fixture.
Use the registered cut feature ID and the registered vertical axis edge at
X = −30 mm, Y = −15 mm. The existing pitch/count pairs are **30° with 3 total
instances** and **45° with 2 total instances**. The Windows SDK also created and saved **25° with 3 total instances**. A fresh process verified the geometry. Axis identity across processes remains unverified.
Only these exact pairs are accepted; the total includes the seed. Instances are
counterclockwise about global +Z. The request requires an explicit document ID,
its active lease token, and its current update stamp. See the [C16 candidate boundaries
and targeted gate](docs/design/circular-pattern-c16.md); portable tests are not native proof.

```powershell
swcli feature circular-pattern $seedId $axisEdgeId --pitch-deg 45 --total-instances 2 --document $documentId --if-update-stamp $stamp --lease $lease --json
```

The Python SDK exposes `client.feature.circular_pattern(...)`. MCP uses
`execute` with operation `feature.circular-pattern` and
`parameters: {"feature_id": "f-…", "entity_id": "e-…", "pitch_deg": 45, "total_instances": 2}`.
Send the document, update stamp, and lease in the normal request context.
Use `capabilities` to inspect the three exact combinations and candidate notice. On success, the
receipt echoes the pair and verifies the axis, seed, and hole centers.
Reusing a request ID with identical inputs replays the original receipt. If a
write fails, inspect `mutation.may_have_changed` before retrying.


```powershell
swcli document create --json
$rectangle = swcli sketch rectangle --plane front --width-mm 100 --height-mm 50 --json | ConvertFrom-Json
swcli feature extrude $rectangle.sketch.sketch_id --depth-mm 20 --json
swcli document inspect --detail structure --json
swcli document save-as new-part.SLDPRT --json
swcli document close --json
swcli document open new-part.SLDPRT --read-only --json
swcli document diagnose --json
```

`feature extrude SKETCH_ID` creates a one-direction blind solid extrusion from
a registered, unabsorbed 2D sketch in the selected part. Depth uses millimeters;
`--reverse` reverses the sketch-normal direction and `--no-merge` keeps new
bodies separate. It resolves the exact native sketch, rejects missing/deleted/
absorbed sketches and existing sketch edits, then rebuilds and diagnoses the
model. The response verifies native depth, direction, merge and end conditions
and reports solid-body evidence, not just echoed inputs. It does not verify all
design dimensions or save the native document. Selection cleanup and foreground
restoration follow the document guards; partial feature creation is not rolled
back on failure.

### Single-body simple hole

Use `feature simple-hole` on the [fixed 40 × 30 × 10 mm part](docs/design/simple-hole-candidate.md) for a 6 mm through hole at (7, −4, 0) mm. If passive inspection cannot resolve the scope, reopen the clean part read-only and use `feature simple-hole-verify-scope` with a lease. This changes the update stamp. Use the returned stamp and reacquire entity IDs.

### Read-only feature discovery (since a7)

With a matching client/daemon advertising these operations:

```powershell
$features = swcli feature list --document DOCUMENT_ID --json | ConvertFrom-Json
swcli feature inspect $features.features[0].feature_id --document DOCUMENT_ID --json
```

Replace `DOCUMENT_ID` with the selected part's ID. By default, listing returns
supported solid boss and cut extrusions. To list another family, choose one of
`--revolves`, `--chamfers`, `--fillets`, `--circular-patterns` or `--reference-axes`.
The request fails if that list exceeds `--max-features`. IDs refer to exact native
features, survive rename/repeated live observations, and expire on close/reopen.
Reads do not activate, select, roll back or rebuild, and may observe leased or
read-only parts without a write token. `--if-update-stamp` remains available.
Inspection reports native definition flags and the forward depth parameter in
mm, not edit eligibility, actual material thickness or nonblind travel distance.
Native cut `reverse_direction` is not creation's normalized `--reverse`.

Creation results can be inspected directly without a name lookup:

```powershell
$boss = swcli feature extrude SKETCH_ID --depth-mm 20 --json | ConvertFrom-Json
swcli feature inspect $boss.feature.feature_id --json
```

Use the same selected document/session and required write lease as for creation.
A failed post-creation rebuild/verification may still report the created handle;
this identifies a partial mutation, not a successful model or an automatic rollback.

### Guarded feature depth editing (since a7)

```powershell
swcli --request-timeout 600 feature set-depth FEATURE_ID --depth-mm 25 `
  --document DOCUMENT_ID --lease LEASE_ID --if-update-stamp UPDATE_STAMP --json
```

Replace the IDs/stamp with fresh observations and your selected document's
lease. It edits only the forward blind depth of an exact supported boss/cut,
not general feature parameters. The first slice requires one writable,
single-configuration, non-sheet-metal solid and an exact absorbed circle or
axis-aligned rectangle profile. The a14 development branch also accepts
a triangle or six-edge axis-aligned concave L with one closed native contour
and no construction segments. Equations/design tables, protected features,
existing edits/commands, contours and explicit direction references are refused.
It temporarily activates a background target and restores the prior foreground
without changing the session's remembered document. It never saves the part.

`depth_changed: false` means the depth was already equal within 1e-6 mm: no
setter, commit or rebuild was performed, but required selection access may
advance `update_stamp`. Refresh the stamp before your next conditional write.
Failures retain `mutation` and `selection_checks` evidence; staging/commit can
have happened even though `ok` is false. There is no implicit retry or rollback.
See the [depth-edit design](docs/design/feature-depth-editing.md) for the narrow
scope and [runtime record](docs/verification/a7-depth-runtime-2026-10-10.md)
for exact Windows/Linux Wine proof. MacSW verification is independent.

## Part modeling

For a readable end-to-end Windows example, see
[`examples/model-plate.ps1`](examples/model-plate.ps1). With a running a4 daemon
and matching client, run it against a new, existing local output directory:

```powershell
swcli daemon start --visible --json
.\examples\model-plate.ps1 -OutputDirectory C:\Models\NewPlate
```

It builds a 100×60×8 mm plate with four radius-4 mm holes using only typed CLI
commands, checks analytic volume/surface area and rebuild diagnosis, saves a
new SLDPRT, strictly exports STEP, renders BMP and verifies geometry after
reopening. It refuses existing outputs. Failure stops the script and releases
its lease but does not silently discard/save partial geometry or restart the
daemon. The sketches are native and editable, but not dimension-driven or
guaranteed fully constrained. This example is for a local Windows execution
host, not a remote file-transfer or Docker launch script.

SWCLI JSON stdout is UTF-8. In Windows PowerShell 5.1, set the native-pipeline
decoder before piping CLI JSON into `ConvertFrom-Json`:

```powershell
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
swcli document inspect --json | ConvertFrom-Json
```

The example scopes that setting to each CLI call and restores the caller's
encoding, including on failure. PowerShell 7 normally already uses UTF-8.

`feature cut-extrude SKETCH_ID --depth-mm 20` (since v0.1.0a4) removes material
inside an unused 2D profile with a one-direction blind cut. Like `feature extrude`,
the CLI's default direction is **along the sketch normal**; `--reverse` means
against it. The adapter accounts for SOLIDWORKS's opposite native cut default.
The cut affects all intersected solid bodies; it does not infer a selected-body
scope or support draft/thin/sheet-metal-normal options. It rebuilds,
checks native depth/direction/end condition, and requires a measurable decrease
in summed solid volume (above `max(1e-6 mm³, prior volume × 1e-12)`). A part with
no measurable solids, or a cut leaving no measurable solids, cannot pass this
initial verification contract. It reports before/after geometry, not automatic
rollback or a proof of the intended hole shape. A failed cut may already exist.

```powershell
$hole = swcli sketch circle --plane front --radius-mm 4 --json | ConvertFrom-Json
swcli feature cut-extrude $hole.sketch.sketch_id --depth-mm 20 --json
swcli document measure --json
```

Run this against a part whose solid intersects that profile/depth, not an empty
document. All selected-document, lease and update-stamp guards apply.

The **a12 development build** adds `feature cut-extrude SKETCH_ID --through-all`
using one exact unused full-circle or axis-aligned rectangle sketch in a part
with exactly one solid and no other bodies. Choose either `--depth-mm` or
`--through-all`; a through-all protocol request uses `end_condition: "through-all"`
and rejects any supplied `depth_mm`. Default and `--reverse` directions retain
the same convention. An existing selection is refused before creating the cut.
Success requires native through-all/single-sided/solid/start-plane/all-body
settings, complete healthy diagnostics, rebuild completion and measurable
material removal with one remaining solid. The result sets `depth_mm`,
`geometry_verification.actual_depth_mm` and its depth tolerance to `null`;
the native API's unused length is never reported as travel. `feature set-depth`
continues to reject through-all features. This development capability is not
available in the published a11 package; installed Windows/Wine acceptance and
release are tracked separately.


`part create-box` is the first typed modeling operation. It creates a centered
rectangle sketch, extrudes it, rebuilds and diagnoses the result, saves a native
part, and returns body topology plus an axis-aligned approximate bounding box.
It creates the document with an explicit `.PRTDOT` path instead of invoking the
interactive `NewPart` command: `--template` takes precedence, followed by the
configured default and deterministic discovery below the installed SOLIDWORKS
roots. If no usable template exists, it returns a structured error without
waiting on a hidden template-selection dialog.
The requested dimensions are checked against that box with a small smoke-test
tolerance before the file is saved. CLI dimensions are explicit millimeters
and are converted to SOLIDWORKS system units internally. SOLIDWORKS documents
body boxes as approximate, so this evidence is not a precision measurement.

See [Architecture](docs/architecture.md) for the implemented boundary and
longer-term execution model.

## Use with AI agents

The project ships a portable [SWCLI skill](src/swcli/skills/swcli/SKILL.md) and
an [agent usage guide](src/swcli/skills/swcli/references/usage.md). They describe
capability discovery, document/session selection, concurrency guards, units,
export checks and failure recovery for agents **using** the product; they are
not repository-maintenance instructions. Load or install the complete `swcli`
skill folder using your agent tool's own skill mechanism. Installing the Python
package includes these files but does not alter your agent's configuration.
Installed resources are available through `importlib.resources.files("swcli")`
(Python 3.9+) beneath `skills/swcli`.

## Development

The source distribution includes both READMEs, architecture/roadmap/release
documents, executable examples and verification scripts. Wheels contain the
runtime, schemas and portable product skill, not the checkout's CI/examples.

See the [product roadmap](docs/roadmap.md) for completed development capabilities,
remaining modeling/protocol work and the release proof boundaries.

```bash
python -m unittest discover -s tests -v
```

Run directly from a checkout without installing by setting the source directory
on the module path:

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

CI runs the unit suite on Windows 2025 with Python 3.9 and 3.14, checks the
installed CLI, and builds and verifies distributions on Linux. Native API
calibration runs on the local Windows VM under `C:\Workspace`. Complete
SOLIDWORKS verification runs in CI when manually selecting `native_full=true`.
Wine integration remains the responsibility of DockerSW
and MacSW. See [Windows testing](docs/windows-ci.md) and
[shared runtime tests](docs/runtime-tests.md) for the native test scripts and
their evidence requirements.

## License

SWCLI is available under the [MIT License](LICENSE).
