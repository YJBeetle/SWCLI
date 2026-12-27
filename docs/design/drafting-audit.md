# Compare drafting settings in open documents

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
covers the underlying operation. The new helper has portable test coverage.
Background reading depends on the host's foreground safeguards and still
needs a multi-document Windows check. Use two disposable same-kind parts
with one known font difference plus a different-kind document. Check the
foreground, stamps and modified flags before and after the audit, then
supply one intentionally stale stamp and confirm the next item is read.
