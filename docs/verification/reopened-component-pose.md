# Private study of a saved, reopened assembly

Status at introduction: portable tests only. This script does not enable
public pose writes on reopened documents. The existing public move still
requires its newly generated pair. A previous private study with a second
mated control cannot substitute for this run.

Use the coordinator-approved temporary branch's first manual full run in
the official repository. The workflow must restrict that exact branch.
Use the installed job wheel on idle Windows AMD64 with Python 3.14 and
SOLIDWORKS 33.5.0. Run after installation, sequentially with other CAD
tests. Do not pre-create the evidence directory or redirect output into it.

```powershell
$wheels = @(Get-ChildItem -LiteralPath "$env:RUNNER_TEMP\swcli-dist" -Filter *.whl -File)
if ($wheels.Count -ne 1) { throw "Expected one package wheel" }
$out = "$env:RUNNER_TEMP\v03-reopened-pose"
python -IB scripts/ci/verify-reopened-pose.py --generate --move-once --wheel $wheels[0].FullName --output $out
if ($LASTEXITCODE -ne 0) { throw "Retain failed pose study without retry" }
python -IB scripts/ci/verify-reopened-pose.py --audit --output $out
if ($LASTEXITCODE -ne 0) { throw "Pose evidence mismatch" }
```

Retain the entire directory on failure and success, including CAD files,
stderr, identity captures, first errors, and both trace logs. To replay
elsewhere, run the final command with the extracted directory as output.
Independently compare the artifact digest and the recorded head, workflow,
run ID and wheel SHA-256 with the approved run. The command checks internal
consistency, not the provenance of an untrusted archive.

The only inputs are the installed runtime, its package and the empty new
directory. The study creates one cylinder of radius 4 mm and length 10 mm.
Two instances have centers at Z = 0 and 30 mm. It saves the free assembly,
closes it and opens it twice read-only. Component references are resolved
against actual objects on the second open. The script then closes both
documents and opens the source read-only and assembly writable. It
resolves the references again, checks both cylinders, configuration,
fixed/free ordering, absence of mates, native identities, selection,
update stamp, input hashes and placement. A fresh in-memory ticket binds
that writable opening. Missing, superseded and replayed tickets must fail.
The ticket is spent before the only setter, even if the native result is
unknown. No authorized path accepts an external model or a caller's pose.

The floating cylinder rotates +90 degrees around root Z through its own
origin and translates by (5, −2, 1) mm in the root frame. The original
anchor stays fixed. A single rebuild must advance the stamp and dirty the
assembly. Save As writes a new moved assembly and refreshes references.
The final read-only open resolves those references and checks both actual
poses and mapped basis points. All three files must retain their expected
digests. Traces must show one setter, three saves and no mate creation.

Worker launch uses an inherited pipe. The supervisor and worker retain
independent handles to the same new CAD instance before generation. A
missing or mismatched identity, wrong session, timeout, forced cleanup,
nonzero or unknown exit, or remaining CAD process fails the study.
Only the retained, verified CAD handle is eligible for timeout cleanup.
A business observation alone cannot establish acceptance.
