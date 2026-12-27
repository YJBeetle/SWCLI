# MCP connection and lifecycle

Use this guide when an AI client needs SWCLI tools through MCP. The adapter
uses the official Python MCP SDK over **stdio**. All CAD requests still go
through the existing swclid TCP protocol and its single STA COM worker.

## Install and connect

MCP requires Python 3.10 or newer. Install the matching SWCLI version with its
optional `mcp` extra (`python -m pip install "swcli[mcp]"` for a published
version, or `python -m pip install ".[mcp]"` from its source checkout).
The base CLI still supports Python 3.9. Use an absolute path to the installed
`swcli` when the AI client's PATH differs from your terminal.

A client supporting the common `mcpServers` JSON format can use:

```json
{
  "mcpServers": {
    "swcli": {
      "command": "swcli",
      "args": ["mcp", "serve"]
    }
  }
}
```

This is a stdio subprocess configuration, **not an HTTP URL**. The AI client
starts the adapter and manages its stdin/stdout. Do not pipe interactive logs
or shell banners into it. SWCLI protocol output stays on stdout; diagnostics
use stderr.

For offline plan review, call [`batch_check`](#check-a-batch-offline) directly.
Skip `status`, `daemon_start` and `capabilities` for this check.

Initialization, tool discovery, status, capability queries and CAD calls never
start SOLIDWORKS implicitly. For live CAD work, call `status`, explicitly call
`daemon_start` if the task needs a host, then discover and execute CAD
operations. There is no lazy startup or `--auto-start` option.

Starting **both swclid and SOLIDWORKS** can take tens of seconds to several
minutes. The start tool waits for readiness (default 120 seconds, configurable
up to 600) and provides progress when the client requests it. Set the client's
tool timeout to cover that startup budget plus transport overhead. Do not
submit another start while one is pending. After a timeout, inspect status;
the host may have started even if its reply was lost.

### Daemon utilities selection

The shared manager uses an explicit global `--daemon-utils PATH` first, then
`SWCLI_DAEMON_UTILS`, then the built-in native Windows launcher. A configured
utility must be an existing absolute executable path; it is process
configuration, never an AI-supplied tool argument. A configured utility failure
is reported without falling back to a different runtime. On Linux/macOS,
missing utilities configuration is an error: the MCP client's Python is not the Wine
Windows Python that runs swclid. SWCLI does not search PATH for Wine, prefixes,
SOLIDWORKS or a different Python.

The DockerSW and MacSW `swcli` entry scripts only set the native client
environment and forward **all** public arguments unchanged. They provide
`SWCLI_DAEMON_UTILS` pointing to a separate shell script:

- DockerSW: `/usr/local/bin/swcli-daemon-utils` inside the container.
- MacSW: the actual App's `Contents/Resources/SWCLI/bin/swcli-daemon-utils`.

The utilities execute the real Windows daemon with the host-selected Wine,
prefix and Windows Python. They do not open another service, maintain daemon
state or parse the public CLI. The manager invokes literal `[utils, "start",
"--endpoint", ..., "--startup-timeout", ..., "--json"]` arguments. Host-only
CLI `serve`, `restart` and `doctor` are likewise parsed in Python and forwarded
as explicit utility actions. Status and stop use the existing native TCP client
without launching Wine. A delegation marker prevents recursive dispatch in the
Windows backend. POSIX startup runs in a separate OS session so closing MCP
does not kill the resident host.

For example, with an App installed in `/Applications`:

```json
{
  "mcpServers": {
    "swcli": {
      "command": "/Applications/MacSW.app/Contents/MacOS/swcli",
      "args": ["mcp", "serve"]
    }
  }
}
```

Adjust the App path to its actual location. To override its utilities, set
`SWCLI_DAEMON_UTILS` to an absolute executable script path in the MCP process
environment, or pass the global `--daemon-utils PATH` option before `mcp serve`.
It is a path, not a shell command string. The App/container native client must
contain this SWCLI version and its optional MCP dependencies; installing the
extra in an unrelated terminal Python does not update the packaged runtime.

An already-ready daemon is reused without changing visibility. Remote endpoints
are connection-only for startup: start the daemon on its host. A loopback
address may be a tunnel; configure the intended local launcher only when it
really manages that endpoint. For certificate-verified TLS, token authentication
and optional `upload_file` / `download_file` tools, read the
[remote/workspace guide](remote-files.md). Endpoint selection alone does not
configure those features; client and daemon roots remain distinct.

If the user has a visible SOLIDWORKS instance, default startup currently refuses
to create another host. `attach_existing:true` explicitly shares that instance
and preserves its window and ownership. Independent visible/hidden startup has
not passed both-host acceptance; do not bypass this guard with direct COM or
a different endpoint.

When `tools/list` offers `attach_pid`, use `daemon_start` to share a specific
SOLIDWORKS instance with explicit permission. This requires `127.0.0.1`,
the same native Windows desktop session and no host launcher. Check `status`
and replace the example PID before calling the tool.

```json
{"attach_existing":true,"attach_pid":1234}
```

Check the returned PID. A conflicting endpoint is a refusal. Never drop the
PID or stop the other daemon as a fallback. Use one daemon per instance.
Leases and document IDs are local to their daemon.

Native Windows MCP clients may put subprocesses in a kill-on-close Job Object.
The built-in launcher uses a demand-only, non-elevated current-user interactive
task to keep a requested resident daemon outside that job, removing its task
definition after startup. No password, boot/logon trigger or service is added.
If this path is unavailable, report the error and start explicitly from the
host terminal instead of repeatedly creating hosts.

At task completion, the agent can choose to keep the host ready or explicitly
stop it, based on the user's stated preferences, resource needs and expected
follow-up work. There is no rule requiring the agent to leave it running.
MCP disconnect **does not stop swclid or SOLIDWORKS**. `daemon_stop` and `swcli daemon stop` send the same
`daemon.shutdown` request and use the same protections. The tool returns its
structured result while keeping the MCP connection open; the CLI returns
text/JSON plus an exit code and finishes. Shutdown is explicit, affects all clients on the endpoint, and keeps MCP connected. It
uses the existing shutdown guard: an owned host with any open document refuses
shutdown; save/close only as authorized. An attached user's SW is preserved.
No native-operation retry, implicit restart or rollback is added.

### Runtime observations

`status` and `swcli daemon status --details --json` use the same read-only
snapshot. It reports daemon running/reachable/state, SW running, known ownership,
SW PID and window visibility, other processes, observation scope and probe errors.
`user_sw_running:null` means process origin cannot be established; a visible
unmanaged process is not automatically claimed as user-owned. Missing process
or window access stays unknown, not an empty list or hidden=false observation.
`visibility_current:false` labels startup-cached information. Remote process
observations come from the daemon host, never the client's PID namespace.
Older daemons fall back to health with that limitation stated. Basic
`daemon status --json` keeps its existing health response. This observes SW
windows; the notification icon is controlled independently through `tray`.

### Windows notification icon

`swcli daemon start`, `serve` and `restart` accept `--tray auto|on|off`.
Omitting it means `auto`: show the icon on native Windows and keep it off under
Wine. MCP `daemon_start` accepts the same `tray` values. This selects the
daemon's notification icon, independently of `visible` for the SW window.
An already-running daemon is reused without changing either setting.
Windows chooses whether the registered icon appears directly on the taskbar or
under **Show hidden icons**. `on` does not override the user's icon placement
settings; open the notification overflow area if the icon is not visible.

```powershell
swcli daemon start --tray off --json
```

```json
{"tray":"off"}
```

The separate native Windows desktop launcher `swcli-tray.exe` prompts before
sharing a unique existing instance. After a confirmed host disconnect, local
users can reconnect through **重新连接 SOLIDWORKS…**. Refresh document IDs
afterwards. MCP cannot confirm the prompt or request a tray reconnect.

Right-click the icon and select **查看状态** to open runtime status; left-click
does not open a dialog. The menu also offers confirmed daemon stop and hide-icon. Hiding the icon keeps the daemon, SW and documents running. The
stop action uses the same open-document and attached-user-host protections as
`daemon_stop`; it never force-closes documents or processes. A pending
request blocks duplicate clicks. After a timeout the result remains unknown;
inspect status before another stop.

If the notification area is unavailable (for example, in a noninteractive
service session), `auto` records a diagnostic on stderr and keeps the daemon
available. Explicit `on` reports `TrayUnavailable` before starting SW. MacSW
and DockerSW can pass `off`; their existing host UI remains responsible for
lifecycle presentation. No tray interaction starts or restarts SW implicitly.

## Check a batch offline

Pass a JSON array of 1–256 steps in the `plan` argument of `batch_check`.
The SDK limits the normalized plan to 1 MiB. It checks text property
add/set plans and front-plane extrusions of a centered rectangle, a
simple polygon, a [horizontal capsule](usage.md#horizontal-capsule) or a
[mixed contour](usage.md#mixed-loop).
Each plan permits an optional final save. The polygon uses 3–64 ordered
`{"x": …, "y": …}` vertices in millimeters with implicit closure. Only
rectangle plans may also inspect the referenced boss. This tool covers
a subset of the operations you can execute with the CLI.

If `tools/list` advertises saved-profile checking, `batch_check` can also
check a [selected profile plan](usage.md#verify-a-saved-profile) offline.
The final `batch.verify-reopen` step runs through the SDK or CLI with a
second local daemon. Never send it to the MCP `execute` tool.

This example checks whether a front rectangle can supply a sketch ID to
the next extrusion under the installed SDK's [batch rules](sdk.md#ordered-batches).

```json
{
  "plan": [
    {"operation": "sketch.rectangle", "parameters": {"plane": "front", "width_mm": 40, "height_mm": 30}},
    {"operation": "feature.extrude", "parameters": {
      "sketch_id": {"$ref": {"step": 1, "field": "sketch.sketch_id"}}, "depth_mm": 10
    }},
    {"operation": "document.save"}
  ]
}
```

The tool accepts inline data only. It never reads a plan file, translates
paths, contacts swclid or executes any step, including `document.save`.
On success, `structuredContent.result` reports the step order, update stamp
sources and one-based bindings, with `offline: true`, `executed: false` and
`live_state_checked: false`. For example, the second step binds `sketch_id`
to step 1's `sketch.sketch_id`. If `isError` is true, correct the plan before
proceeding. A valid plan grants no authority to write. Live support, document
state, lease ownership, actual stamps and resulting geometry remain unchecked.
Use [the CLI or SDK](usage.md#run-an-ordered-batch) for authorized batch execution.

## Discover, execute and check results

MCP exposes these tools by default.

| Tool | Arguments and result |
| --- | --- |
| `status` | `{}`; read-only runtime snapshot, including unknown/stale fields. |
| `daemon_start` | Optional `visible`, `tray`, `attach_existing`, `attach_pid`, `startup_timeout_seconds`; explicit start or reuse of the configured local host. |
| `daemon_stop` | Optional stable `request_id`; explicit shared-endpoint shutdown with existing document/ownership guards. |
| `capabilities` | `{}` for the small live operation/export summary; `{"operation":"document.properties"}` for that operation's exact input/result schemas and `x-swcli-context`. |
| `batch_check` | `plan` array for local validation only. Returns an offline step and binding report. |
| `execute` | `operation`, `parameters`, plus the existing optional `session_id`, `document_id`, `expected_update_stamp`, `lease_id`, `request_id` context. |

Read the live operation schema before executing. Do not load all schemas by
default or infer support from this client's version. For example, after
obtaining the actual document ID:

```json
{
  "operation": "document.properties",
  "parameters": {},
  "document_id": "d-ab12cd"
}
```

`parameters` must match the selected operation schema. Context fields stay
outside `parameters`. Zero is a valid update stamp. IDs shown here are examples;
use fresh IDs returned by the daemon. There is no arbitrary COM/Python tool.
`daemon.shutdown` is reserved for the explicit lifecycle tool or CLI command.

Forwarded CAD tools return the SWCLI protocol response in `structuredContent`,
and the same metadata JSON in a text content block. Inline binary content is
placed in MCP content blocks instead of being duplicated in that JSON. Manager lifecycle/status tools use
the same `success` and `result`/`error` fields with a request ID, without claiming
a daemon protocol envelope when no daemon is available. Check `isError` and
`structuredContent.success`; the operation payload is under `.result`, and
native refusal details are under `.error`. This differs from the CLI's flattened
`.ok` envelope. Invalid MCP arguments are rejected before forwarding.
Adapter/transport failures also return `success:false`, an error and request ID;
`outcome_unknown:true` means the operation may have executed. Preserve that ID,
inspect native state, and do not blindly retry or assume rollback.

Each MCP process generates a separate stable default session. Multiple MCP
processes can share a daemon, but this does **not** create independent models
or SW instances. Use explicit document IDs plus leases and fresh CAS stamps for
writes. `session_id` or `SWCLI_SESSION_ID` can deliberately select a shared
session when coordinating clients. One adapter's disconnection does not close
another's documents. Concurrent daemon startup is arbitrated by the existing
endpoint binding before a COM worker is acquired.

After modeling, verify native state/geometry and inspect an authorized render
or export through the usage guide. MCP attachment behavior is described below.


## Rendered images and exported file content

For `document.render` and `document.export`, `execute` negotiates the live
operation schema and requests `parameters.include_content=true` when supported.
The daemon captures the verified temporary output before publishing the file;
the MCP client does not open `artifact.path`. This works across separate host
filesystems and runtimes through the existing daemon connection. There is no
arbitrary-file read tool or new transport/listener.

- Rendering still writes a verified BMP on the daemon host. MCP returns a PNG
  `ImageContent` preview; `artifact.media_type` describes the original BMP and
  `artifact.content.preview_media_type` describes the preview.
- CAD exports return the original bytes in an `EmbeddedResource` with
  `BlobResourceContents`. The opaque `swcli-artifact://…/filename` URI labels
  that embedded content; it is not a host path or a separate download endpoint.
- Check `artifact.content.status`: `attached` means the MCP content block is
  present; `too_large` means the original file was saved but exceeds the 8 MiB
  raw-byte limit; `unavailable` includes a delivery error; `unsupported` means
  the daemon supplied metadata only. Original size and SHA-256 identify the
  daemon's file bytes; PNG previews have a separate preview size/hash. Base64
  is omitted from JSON/text metadata.

CAD success and delivery status are separate. If the export succeeded but its
attachment is unavailable or too large, retain the successful result and host
path; do not repeat the export just to recover a missing attachment. General
workspace transfer and authenticated remote connections use the separately
configured [workspace file tools](remote-files.md). Use `parameters.include_content=false` for metadata-only
render/export results.
Document/session/lease/CAS requirements still come from the live schema.

Example `execute` arguments (replace example context with current daemon IDs):

```json
{
  "operation": "document.render",
  "parameters": {
    "output": "C:\\Workspace\\preview.bmp",
    "width": 1024,
    "height": 768,
    "view": "isometric"
  },
  "document_id": "d-ab12cd"
}
```

## Navigate drawing sheets

Use the existing `execute` tool with `drawing.sheet.list` or
`drawing.sheet.current`, empty `parameters`, an explicit `document_id` and
`expected_update_stamp`. On the active, clean read-only drawing, use exact
names and a writer lease from the same session for a switch. Substitute live
values for all example fields.

```json
{
  "operation": "drawing.sheet.activate",
  "parameters": {"sheet": "Review-3", "expected_current_sheet": "定位-2"},
  "document_id": "d-ab12cd",
  "expected_update_stamp": 7,
  "lease_id": "l-123456789abc"
}
```

Check `result.ok` and `result.current_sheet`. Follow the
[navigation guards](usage.md#navigate-drawing-sheets) on failure.
