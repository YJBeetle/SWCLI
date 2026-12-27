# Batch progress and cooperative cancellation

This helper is in development after v0.6.0.

## Command line

Choose a fresh, local cancellation path for each run. With `--progress`, each
completed request produces one line of JSON on standard error. The final
`--json` result on standard output still contains the full receipts. Both
options work independently.

```sh
swcli batch plan.json --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" \
  --progress --cancel-file ./stop-this-run --json > receipts.json 2> progress.jsonl
```

Create `./stop-this-run` on the client to prevent the next dispatch. SWCLI
checks the path itself and leaves it intact. An existing entry, including a
directory or dangling link, requests cancellation. A lookup error other than
a missing entry stops dispatch with a callback error. An invalid plan still
fails validation first. There is no interruption of a request in flight.
A saved part stays saved if the next step would have reopened it.

Cancellation returns exit code 1. Inspect the first skipped step for
`BatchCancelled`. A failed progress write also exits 1 and records
`progress_error` separately. The native result keeps its original status and
any native failure takes precedence. Do not replay a save on the basis of a
nonzero exit code.

## Python SDK

Use the synchronous hooks on `Client.execute_batch` for ordinary steps, dynamic
references and a final independent `batch.verify-reopen`. This example assumes
the caller already holds the writer lease and has captured the document stamp.
Supply `reader=...` when the plan ends in independent verification.

```python
import json
import sys
from pathlib import Path
from threading import Event

from swcli.sdk import BatchCancelled, BatchProgress, check_batch, parse_batch_json

steps = parse_batch_json(Path("plan.json").read_bytes())
check_batch(steps)
stop = Event()  # A UI thread can call stop.set() during execution.

def progress(event: BatchProgress) -> None:
    print(json.dumps(event.to_dict()), file=sys.stderr, flush=True)

receipts = client.execute_batch(
    steps, document_id=document_id, lease_id=lease_id,
    expected_update_stamp=stamp, progress=progress, cancelled=stop.is_set,
)
for item in receipts:
    if isinstance(item.error, BatchCancelled):
        print("Cancelled before", item.operation, file=sys.stderr)
    if item.progress_error is not None:
        print("Observer failed after", item.operation, file=sys.stderr)
```

The [JSON plan limits](batch-check.md) remain 1–256 steps and 1 MiB.
The hooks add no daemon calls or stored event history. There is at most one
poll and one progress event per step. Hooks run synchronously on the caller's
thread. Keep them short and avoid modifying clients or issuing nested requests.

- Validation and any independent reader preflight still run. Immediately before
  dispatch the SDK checks `cancelled()`. A true result sets `BatchCancelled`
  on the first skipped receipt. Exceptions and non-boolean returns stop the
  plan with `BatchCallbackError`. All remaining steps stay `not_executed`.
- Each dispatched step emits a frozen `BatchProgress` on completion, including
  failures. Steps start at 1. The total includes any final reader step.
  `to_dict()` contains only step, total, operation, request_id, status,
  may_have_changed and api_saved. Missing flags remain null. An unknown
  outcome conservatively reports possible change. For exact write, save and
  verification details inspect the original response and verification fields.
- A progress exception sets `progress_error` on the completed receipt. Its
  original status, response and business error survive. The next step, if any,
  stays unexecuted. Both callback errors retain their cause locally.
- A cancellation during a call takes effect at the next dispatch boundary.
  Independent verification, including reader cleanup, is a single step.
  A completed save survives cancellation before verification. There is no
  interruption of COM, automatic retry, rollback or implicit save.
