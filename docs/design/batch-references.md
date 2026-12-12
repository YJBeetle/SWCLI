# Batch property references

The development CLI and `Client.execute_batch` resolve these references locally.
For example, the following plan creates Source and copies its evaluated text into
an existing Label whose current raw value must be `old`. The save runs only
after both writes return usable receipts.

```json
[
  {"operation": "document.property-add", "parameters": {"name": "Source", "value": "A"}},
  {"operation": "document.property-set", "parameters": {
    "name": "Label", "expected_value": "old",
    "value": {"$ref": {"step": 1, "field": "property.evaluated_value"}}
  }},
  {"operation": "document.save"}
]
```

Use the same object for `BatchStep.parameters["value"]` in Python. The step
number starts at one and must point strictly backwards. The field name is
fixed. The entire value is replaced once, without interpreting strings as
templates. The daemon receives only normal operation requests.

## Limits and failure behavior

- A reference plan accepts 1–256 property add/set steps including an optional
  final save. Adds use text. A set requires a literal `expected_value`. Check
  the target type before planning a set. The native operation preserves the
  existing type and the client cannot establish it before sending the write.
- The client preflights all static inputs, generates unique request IDs and
  applies the existing session, lease and update stamp checks. Only a free-text
  value slot can be deferred. The resolved request is validated again before
  dispatch. The first explicit stamp must match the batch's initial stamp.
- The SDK pins the endpoint and resolves transport security once for the whole
  reference plan. Changing the selected endpoint or session between steps
  stops the batch before sending the next request.
- The client checks each property receipt, including the last, against the request,
  session, document, scope, property name and raw value. Only resolved, unlinked
  text in the same configuration or document scope can be copied. A later edit
  never refreshes an earlier observation. Adds and changed sets must report
  a mutation. A set with identical raw text must report an unchanged property
  and no mutation attempt.
- A final save must report native success with zero errors and a clean snapshot
  of the same document. Warnings remain visible. A contradictory final success
  receipt is retained with status `outcome_unknown`. Check the document before
  taking further action.
- A local resolution failure leaves previous receipts intact and marks remaining
  steps `not_executed`. An earlier change may persist. The dispatcher never
  retries a request or rolls back. Plans without references retain the existing
  batch behavior.

## Verification

`tests/test_batch_reference_wire.py` exercises the SDK, CLI and wire verifier
against a loopback daemon. The optional Windows check is
`python -I scripts/ci/verify-cli-batch.py --references --output OUTPUT` with the
installed wheel and a new direct child of `RUNNER_TEMP` on the dedicated hosted
x64 machine. It checks two adds, a final save and both values after read-only
reopen. The default check still exercises the intentional stale-value refusal.
