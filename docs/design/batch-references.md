# Offline batch result references

The private module `swcli.sdk._batch_references` is a design experiment. Existing CLI,
SDK and daemon contracts remain unchanged. This example is parser input for a future
adapter and cannot be submitted to today's CLI.

```json
[
  {"operation": "document.property-add", "parameters": {"name": "Source", "value": "A"}},
  {"operation": "document.property-set", "parameters": {
    "name": "Label", "expected_value": "old",
    "value": {"$ref": {"step": 1, "field": "property.evaluated_value"}}
  }}
]
```

Only text property add/set steps participate. A set always requires a literal
`expected_value`. The entire `value` slot can copy one earlier step's resolved,
unlinked text in the same property scope. Step numbers start at one. There are
no selectors, fallbacks, merges, interpolation or recursive substitutions.
A string that looks like a reference stays a string.

## Integration boundary

1. Keep strict JSON parsing, duplicate-key rejection, plan size and context checks.
   Generate distinct request IDs inside the dispatcher. Before sending anything,
   pass the parsed `BatchStep` sequence, those IDs, document ID and session ID to
   `prepare_references`. Preserve the existing literal-only path separately.
2. Call `plan.resolve_next(receipts)` with the dispatcher's complete ordered prefix
   from this batch, initially empty. Never accept user-provided receipts. Each
   prior step must match its request ID, operation, session, document, property
   scope, name and readback. A cached, failed, ambiguous or malformed result
   blocks further steps. The copied value is the observation at that step.
3. Pass the concrete step through normal SDK request validation with its original
   request ID, batch lease and existing stamp rules. References never choose or
   refresh those credentials. On resolution failure keep previous receipts and
   mark pending steps unexecuted. No retries or rollback.

This only validates a plan and derives the next request parameters. Native
property types on existing targets, authorization, actual mutation and lifecycle
outcomes still require normal execution and native verification.
