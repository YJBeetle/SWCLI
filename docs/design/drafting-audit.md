# Compare drafting settings in open documents

This helper is in development after v0.6.0.

Use one open part, assembly or drawing as a reference for other documents
of the same type. The SDK reads each explicit target once with
`document.drafting-standard`. It does not issue activation, selection,
write, save or retry requests.

```python
import json
from swcli.sdk.drafting_audit import DraftingTarget, audit_drafting

# client is an existing SWCLI client. Choose IDs from this same session.
inventory = client.document.list().require_result()["documents"]
stamps = {d["document_id"]: d["update_stamp"] for d in inventory}
targets = [DraftingTarget(key, stamps[key]) for key in (reference_id, candidate_id)]
audit = audit_drafting(client, targets)
print(json.dumps(audit.to_dict(), ensure_ascii=False, indent=2))
for row in audit.receipts:
    if row.error is not None:
        print(row.target.document_id, row.request_id, row.error)
```

Pass 2–32 distinct document IDs in order. Missing, negative or boolean
stamps, duplicates and the moving selector `active` fail before any request.
There is no automatic discovery of the baseline. The first item is always
the reference. A refusal there leaves subsequent valid reads marked
`no_baseline`. A failed target retains its error and request ID while other
reads continue. A changed client endpoint or session stops remaining reads
as `not_executed`. Each item is a point-in-time observation. Changes between
reads are possible even if every stamp matched at dispatch.

The compact report includes source, operation, profile, baseline ID,
requested and observed document state, status and leaf differences.
`row.response` retains the SDK response when available. Protocol failures
carry the original data on `row.error.raw`. For example, the path
`["observed_defaults", "display", "grid.display", "value"]` addresses
a single setting. Literal dots are part of the key. The SDK compares
native and interpreted values independently with exact JSON semantics.

- `baseline` records the reference. `match` covers the fixed profile only.
- `different` includes both values for each changed field. Unknown or
  custom enum values have explicit paths in `unknown`. Otherwise equal
  snapshots with such values are `indeterminate`.
- `incompatible` separates different document kinds or field sets.
  Invalid coverage, missing evidence, stale stamps and replayed responses
  are `failed`. The SDK never substitutes an empty snapshot.

The profile covers the overall standard, selected base standards,
annotations, annotation font, length units and display settings. It
does not enumerate file custom properties, all document preferences or
object-level overrides. Prior [single-document verification](../verification/docprops-batch-public-2026-11-08.md)
covers the underlying operation.

## Windows SDK check

On 2026-12-27, development commit `7a1d7d5d` ran on Windows x64 with
SOLIDWORKS 2025 SP5 (33.5.0). An owned, hidden host opened four synthetic
parts read-only. The foreground part served as the baseline. In order,
the audit returned `baseline`, `match` for a byte-identical background
copy, `failed` with `DocumentUpdateConflict` for a target supplied with
stamp 145 instead of 144, and `different` for the last background part.
The 16 differences included annotation typeface, height mode and bold.
The four reads used distinct request IDs.

The active document, document IDs, stamps, modified flags and file digests
were unchanged. CAD, worker and task exited normally with code 0. Mixed
document types and rejection of more than 32 items have portable coverage only. The
private receipt archive has SHA-256
`8ea0822e8fdf4dbb508a372e339b42b8c34f6549c542a88c80300fb8f0514e9d`.
