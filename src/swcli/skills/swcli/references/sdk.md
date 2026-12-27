# Typed Python SDK

SWCLI has included `swcli.sdk` since 0.2.4. The SDK supports Python 3.9+
without the optional MCP dependencies. Check the installed SDK for newer
helpers. Start swclid explicitly on its execution host, for example with
`swcli daemon start`. Constructing `Client` and discovering its Python methods
never connect, launch SW, select a document or change window visibility.

## Typed methods and results

```python
from swcli.sdk import Client

client = Client(endpoint="127.0.0.1:18495", session_id="my-design-script")
# Small live discovery first; request one operation's schemas when needed.
client.daemon.capabilities(include_schemas=False).require_result()
client.daemon.capabilities(operation="document.inspect").require_result()

opened = client.document.open(
    path=r"C:\Workspace\parts\body.SLDPRT", read_only=True
).require_result()
document_id = opened["document"]["document_id"]
observed = client.document.inspect(document_id=document_id)
state = observed.require_result()["document"]
print(state["title"], state["update_stamp"])
```

All 63 operations in this SDK's catalog have typed, keyword-only methods and
request/result `TypedDict` models generated from the public schemas. For example:

| Protocol operation | Python method |
| --- | --- |
| `document.open` | `client.document.open(path=...)` |
| `document.units-set` | `client.document.units_set(...)` |
| `document.annotation-option-set` | `client.document.annotation_option_set(...)` |
| `document.property-set` | `client.document.property_set(...)` |
| `document.lease.acquire` | `client.document.lease.acquire(...)` |
| `feature.cut-extrude` | `client.feature.cut_extrude(...)` |
| `workspace.download-begin` | `client.workspace.download_begin(path=...)` |

The installed `py.typed` marker makes editor/type-checker information available.
`Response[DocumentInspectResult]` and models such as `DocumentState` are public
under `swcli.sdk` / `swcli.sdk.models`. Models are normal JSON dictionaries at
runtime, not a second set of CAD objects. Conditional fields remain optional:
only read a field when the successful operation contract or observed payload
provides it. Types describe data shapes; shared runtime validation still enforces
ranges, geometry constraints, conditional parameters and context eligibility.

`client.execute(operation, parameters, ...)` is the dynamic dictionary route for
operations known to this SDK. Prefer namespace methods for static checking.
The running daemon may support a smaller catalog or different version; inspect
its live capabilities. Unsupported operations return their actual refusal,
not a fallback to direct COM. An incompatible response raises `ProtocolError`
with the received raw payload; update/check client and host contracts rather
than silently discarding fields.

## Sessions, writes and lifecycle

Each new `Client` gets its own stable default session unless `session_id` or
`SWCLI_SESSION_ID` explicitly selects one. Reuse that Client for a workflow.
A new client/session does not create a new SW instance or independent model.
Paths in CAD parameters belong to the daemon host; the SDK does not reinterpret
Windows/Wine paths as paths on the Python client's machine.

Document IDs, lease IDs and CAS stamps are explicit keyword arguments whenever
the operation supports them. Zero, false, an empty string and an omitted
optional parameter remain distinct. `UNSET` explicitly omits an optional
parameter; `None` is not converted into an empty native value. For an authorized
unit change, use the lease and stamp already observed in the same workflow:

```python
reply = client.document.units_set(
    length_unit="mm", decimal_places=3,
    document_id=document_id,
    expected_update_stamp=observed_stamp,
    lease_id=held_lease_id,
    request_id=stable_write_request_id,
)
```

The SDK does not automatically acquire/renew/release leases, refresh a stamp,
choose a new entity handle, save or close a document. It does not retry native
operations or perform rollback. IDs can become stale after rebuild, close or
configuration changes; follow the same native discovery rules as the CLI.

There is no automatic daemon startup or shutdown, context-manager teardown,
destructor shutdown or ownership transfer. Explicit `client.daemon.shutdown()`
sends the existing global shutdown operation and retains its document/user-host
protections. It affects all clients sharing that endpoint. Start/restart and
Wine/runtime selection remain the existing CLI/MCP host-manager responsibility.

## Inspecting refusals and unknown outcomes

Every namespace call returns a `Response[T]`. `.success` is the protocol status;
`.ok` additionally checks a native result's `ok`. The reply is not turned into
an exception until the caller explicitly calls `.require_result()`.

```python
from swcli.sdk import ProtocolError, RemoteError, TransportError

try:
    reply = client.document.inspect(document_id=document_id,
                                    request_id="inspect-current-state")
    if not reply.ok:
        print(reply.request_id, reply.error, reply.raw)
    else:
        print(reply.require_result()["document"])
except TransportError as error:
    # Before-connect, TLS or authentication failures are known not submitted.
    # A missing/unusable reply after submission may have changed native state.
    print(error.request_id, error.phase, error.outcome_unknown)
except ProtocolError as error:
    print(error.request_id, error.raw, error.outcome_unknown)
```

`.result`, `.raw`, `.error`, `.duration_ms` and `.replayed` retain the daemon's
receipt, including partial-state details. `.require_result()` raises
`RemoteError` on a received protocol/native refusal and retains that same
`response`. An SDK transport exception preserves the original exception as
`__cause__`; no automatic retry or second SW launch occurs. Keep the request ID,
inspect native state before retrying a write, and distinguish delivery failure
from CAD failure. Request replay remains bounded by the daemon's advertised
cache and does not survive daemon restart.

## TLS and workspace files

The SDK uses the same environment configuration as the CLI by default. Optional
`TLSConfig` supplies certificate-verified settings for just one Client, without
changing process environment or affecting another Client:

```python
from swcli.sdk import Client, TLSConfig

remote = Client(
    endpoint="cad.example.internal:18495",
    tls=TLSConfig(ca_file="security/ca.pem", token_file="security/token.txt",
                  server_name="cad.example.internal"),
    client_workspace="client-files",
)
upload = remote.files.upload("parts/body.SLDPRT", "incoming/body.SLDPRT")
download = remote.files.download("exports/body.step", "received/body.step")
print(download["local_path"], download["sha256"])
```

The directories must exist. Per-client TLS snapshots its certificate/token
configuration; create a new Client after rotating them. File transfer reuses
bounded chunks, hashing, atomic publication, explicit overwrite and explicit
upload resume. It does not run a CAD export, embed unlimited bytes in the result,
or read outside the configured roots. A failed transfer raises the existing
`TransferError` with its transfer/session IDs when available. Byte progress is
an optional `progress(done_bytes, total_bytes)` callback. See
[the remote/workspace guide](remote-files.md) for security and recovery limits.

## Maintaining generated types

When operation/result schemas change, run `python scripts/dev/generate-sdk.py`
from the source checkout, then `python scripts/ci/verify-sdk-types.py` with mypy
installed. CI checks generation drift and representative consumer acceptance
and refusal. Generated data shapes do not replace native functional gates.


`client.document.image_quality(...)` reads the part-only display-quality
snapshot. The generated `image_quality_set(field=..., value=...,
expected_quality=..., expected_update_stamp=..., lease_id=...)` method requires
the complete typed snapshot and context. The daemon admits writes only on the
calibrated native Windows runtime and checks changed custom values against the
verified native profiles. MCP uses the same exact operation names
and payload through `execute`, with no automatic host start or write retry.

`client.assembly.targets.list(components=[fixed_name, floating_name],
document_id=..., expected_update_stamp=..., lease_id=...)` issues typed
`assembly-face` targets only for an already-active saved clean readonly ASM and
readonly part sources. `client.assembly.targets.validate(snapshot_id=...,
target_ids=[...], document_id=..., expected_update_stamp=..., lease_id=...)`
requires a live lease and compares the full census, even for a selected subset.
The result grants no write authority and excludes the mate tree. See
[the assembly target contract](assembly-targets.md) for scope, lifetime and the
independent public native acceptance boundary.

`client.assembly.mates.list(document_id=..., expected_update_stamp=..., lease_id=...)`
reads one complete supported mate inventory for the active readonly assembly.
See [the assembly mate contract](assembly-mates.md) for supported mates,
document state and snapshot identifiers.

## Compare drafting settings

When the installed SDK provides `audit_drafting`, choose 2–32 open documents
in the same session. Put the reference first. Select the IDs explicitly and
capture the current stamps. Check that the daemon offers
`document.drafting-standard`.

```python
from swcli.sdk.drafting_audit import DraftingTarget, audit_drafting

docs = client.document.list().require_result()["documents"]
stamps = {row["document_id"]: row["update_stamp"] for row in docs}
targets = [DraftingTarget(key, stamps[key]) for key in (reference_id, candidate_id)]
audit = audit_drafting(client, targets)
for receipt in audit.receipts:
    if receipt.error is not None:
        print(receipt.target.document_id, receipt.request_id, receipt.error)
print(audit.to_dict())
```

Compare only successful results of the same document type. An unreadable
reference leaves the comparison unresolved. Each read is independent.
The helper never activates a document, writes settings or retries.

## Ordered batches

Use `Client.execute_batch` to run catalog operations that support a selected
document and its writer lease. All steps use the client's session, the same
explicit document ID and, for writes, the same lease. The SDK validates the entire plan
before sending its first request.

If the local signature includes `progress` and `cancelled`, supply synchronous
callbacks. The first receives a `BatchProgress` after a request. The second
returns true to stop before the next request. Preserve completed receipts and
check callback errors as well as the native result. See
[batch cancellation](usage.md#run-an-ordered-batch).

For a [saved material profile](usage.md#verify-a-saved-profile), supply a
separate `Client` as `reader` to `execute_batch`. Pass `reader_pid` for a
shared reader. The final verification receipt and the preceding save receipt
answer different questions. Verify both before reporting success.

```python
from swcli.sdk import BatchStep

receipts = client.execute_batch(
    [
        BatchStep("document.property-add", {"name": "Reviewed", "value": "Yes"}),
        BatchStep("document.save"),
    ],
    document_id=document_id,
    lease_id=held_lease_id,
    expected_update_stamp=observed_stamp,
)
```

For a text property copy, use this sequence as the first argument to
`execute_batch`. The second request carries the first property's evaluated
text. The client checks the actual readback before advancing.

```python
steps = [
    BatchStep("document.property-add", {"name": "Source", "value": "Yes"}),
    BatchStep("document.property-add", {
        "name": "Copy",
        "value": {"$ref": {"step": 1, "field": "property.evaluated_value"}},
    }),
    BatchStep("document.save"),
]
```

A property reference plan allows at most 256 steps. It accepts only property add/set
and an optional final save. References must point to an earlier step in the
same scope and configuration. Use text properties and supply a literal
`expected_value` for each set. A local resolution failure preserves previous
receipts and leaves the remaining steps unsent.

For a separate modeling plan, use a writable part under the same lease.
The following example saves all changes to an already named part.

```python
steps = [
    BatchStep("sketch.rectangle", {"plane": "front", "width_mm": 40, "height_mm": 30}),
    BatchStep("feature.extrude", {
        "sketch_id": {"$ref": {"step": 1, "field": "sketch.sketch_id"}},
        "depth_mm": 10,
    }),
    BatchStep("feature.inspect", {
        "feature_id": {"$ref": {"step": 2, "field": "feature.feature_id"}},
    }),
    BatchStep("document.save"),
]
```

Modeling plans bind the path and title from the first sketch receipt.
For an unnamed part, omit the final save. Otherwise the batch stops after
the sketch, which may remain in memory. A save receipt must show the same
part and boss update stamp in its pre-save `document` snapshot. The clean
`document_after` snapshot may have a different stamp.

Keep exactly those operation and parameter names. Use positive literal
dimensions in mm. Either inspection or save, or both, may be omitted. This
plan requires automatic stamp chaining after the first step. The sketch
reference is valid only in the immediately following extrusion. The only
batch read accepts the preceding extrusion's feature ID. It carries the
document and stamp without a lease token. The client checks the same boss,
unchanged state and blind extrusion definition before any final save,
which uses the original lease.

Alternatively, replace step 1 with a front polygon and omit the inspection
step. Keep the same extrusion reference and optional save. For example,
`BatchStep("sketch.polygon", {"plane": "front", "vertices_mm": [{"x": 0, "y": 0}, {"x": 20, "y": 0}, {"x": 0, "y": 15}]})`
defines a triangle. Use 3–64 ordered vertices without repeating the first
point. The client verifies the closed cycle before using its sketch ID.

For a horizontal capsule, use `BatchStep("sketch.contour", parameters)` with
the [front capsule parameters](usage.md#horizontal-capsule) as the first step.
Use the same step 1 sketch ID binding in the extrusion and omit the inspection.
Only an optional save can follow.

The same binding accepts a [mixed loop](usage.md#mixed-loop) with
`plane="front"` and `profile="mixed"`. Optional circular openings belong
to that sketch. Check the ordered receipts before starting another plan.
An unverified sketch blocks its extrusion even if a sketch ID was returned.

The first step defaults to the supplied initial stamp. A later step defaults
to the stamp in the preceding successful receipt's `document` for the same
document ID. Outside the modeling plan, supply `expected_update_stamp` on a step when you already know
the required stamp. A missing or mismatched receipt stamp stops the batch
before the next dependent request is sent.

Each receipt includes the operation, its request ID, its status, and any
received response or local error. An empty plan returns an empty tuple.
Statuses are `succeeded`, `failed`, `outcome_unknown`, and `not_executed`.
A refused operation with a possible native side effect, a worker timeout,
or an unusable reply after sending can produce `outcome_unknown`. Inspect
the affected document before issuing another write. Each operation is a
separate daemon request. The daemon checks the stamp on every step and
the lease on writes. Earlier effects can persist after the batch stops.

## Navigate drawing sheets

For a clean foreground drawing opened read-only, use live document and lease
IDs from this client. Verify the target and current tab before switching.

```python
sheets = client.drawing.sheet
context = dict(document_id=document_id, expected_update_stamp=stamp)
inventory = sheets.list(**context).require_result()
current = sheets.current(**context).require_result()
if "Review-3" in inventory["sheet_names"] and current["current_sheet"] == "定位-2":
    change = sheets.activate(sheet="Review-3", expected_current_sheet="定位-2",
                             lease_id=lease_id, **context).require_result()
    print(change["current_sheet"], change["changed"])
```

See [navigation guards](usage.md#navigate-drawing-sheets) before handling a failed switch.
