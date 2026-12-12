# Private Windows line constraints, 2026-12-12

The [generated two-line trial](../design/line-constraints.md) passed once on
SOLIDWORKS 2025 SP5 (33.5.0) in Console 1. The guest was Windows ARM64.
Both Python and CAD had AMD64 process machine information and PE images.
IsWow64Process2 recorded 0/0xAA64. No public sketch-constraint write was
registered. This result covers only the isolated front sketch in a generated
part and a same-process close and reopen.

## Pinned evidence

The original and frozen packet reside outside the repository in the private
staging directory `vm-stage/constraints/`. The offline audit reads both ZIPs
as data and never executes the archived code. Supply their directory as
`$evidence` from a shell in this checkout.

```sh
python -I -B scripts/ci/audit-line-constraints.py \
  "$evidence/v03-constraints-fd472ec9dd5c-01-original.zip" \
  "$evidence/v03-constraints-fd472ec9dd5c.zip"
```

| Item | Identity |
| --- | --- |
| Executed Git commit | `fd472ec9dd5cab9afb2f5e48947e85cb94b02e8a` |
| Original ZIP SHA-256 | `6d865abbd9719192a12a992155b6dea93ff3a0edfc0cbcc0dfef634044024f77` |
| Packet ZIP SHA-256 | `7d0a5669f1c20a252d67ec92cf4c7740f8d1f0f4585bef675e47b47601f2f22c` |
| Packet manifest SHA-256 | `8bf8b0d5d7c2f8cd921704ae13be15f51e9e6cdcc4f67481ca380441eae94abd` |
| swcli-0.2.10-py3-none-any.whl SHA-256 | `5934bef29b07726a7a12317ffb2355ad4ef30bceaaf0ad81d90f6275e8038e72` |
| LineConstraints.SLDPRT SHA-256 | `792050d180e4a4133e353b9a2104ba82d01f132f01a47388e7732b87c0e60cf3` |

The initial review matched all 473 packet files under `scripts/` and `src/`
against the executed Git tree. The replay verifies the manifest's 477 hashes
and compares all 210 wheel package files with the packet sources. The original
has 26 members, including `receipt/output/report.json`, `trace.jsonl`,
`native-call.jsonl`, the 44,359-byte part, and process evidence.

## Observations and limits

| Relation | Seed in mm | Solved, saved and reopened endpoints in mm |
| --- | --- | --- |
| Horizontal (4) | (2,3) → (12,4) | (2,3) → (12.0498756211,3) |
| Vertical (5) | (22,13) → (23,24) | (22,13) → (22,24.0453610172) |

The two independently solved directions left the sketch underconstrained (2).
The relation census progressed from zero to one to two with zero external,
dangling or overdefining relations. The native gate compared actual and definition
entities with the intended sketch-local line. The offline audit checks the
recorded geometry, relation summaries and call boundaries. Raw COM entity
objects are unavailable offline. Preserving the start points and lengths is
specific to this observation.

The trial trace contains 19 paired calls, including one AddRelation per
direction. The native trace contains 1,149 paired calls including one SaveAs3
and one OpenDoc6. Both returned success with zero errors and warnings.
The reopened part was actually read-only, clean and non-view-only. The
configuration, sketch transform and solved geometry persisted and all three
recorded file digests agree with the archived part.

No first failure or cleanup error was recorded. CAD PID 9480 exited naturally
with status 0 on both retained observations. The harness, worker PID 6980,
launcher PID 7864 and scheduled task each returned 0. No forced exit occurred.
Negative controls run offline only. No arbitrary existing sketch, external
reference, other plane or public CLI, SDK or MCP write was exercised.
