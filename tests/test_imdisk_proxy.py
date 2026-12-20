"""Run the mount script against fake processes and disks only."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

SHELL = shutil.which("powershell.exe") or shutil.which("pwsh")
ROOT = Path(__file__).resolve().parents[1] / "scripts/ci/windows"


@unittest.skipUnless(SHELL, "PowerShell required")
class ProxyFailureTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows named events required")
    def test_both_events_required_without_consuming_signals(self):
        with tempfile.TemporaryDirectory() as tmp:
            wrapper = Path(tmp) / "events.ps1"
            wrapper.write_text(r"""
param($Helper)
$ErrorActionPreference = 'Stop'
$name = [guid]::NewGuid().ToString('N')
$process = [Diagnostics.Process]::GetCurrentProcess()
$response = [Threading.EventWaitHandle]::new($true, 'AutoReset', "${name}_Response")
$request = $null
try {
    try {
        & $Helper -Process $process -Name $name -TimeoutMs 100
        throw 'response alone accepted'
    } catch {
        if ($_.Exception.Message -notlike 'devio shared-memory events unavailable*') { throw }
    }
    $request = [Threading.EventWaitHandle]::new($true, 'AutoReset', "${name}_Request")
    & $Helper -Process $process -Name $name -TimeoutMs 500
    if (-not $request.WaitOne(0) -or -not $response.WaitOne(0)) { throw 'signal consumed' }
} finally {
    if ($request) { $request.Dispose() }
    $response.Dispose()
    $process.Dispose()
}
""", encoding="utf-8")
            run = subprocess.run(
                [SHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-File", str(wrapper), str(ROOT / "wait-imdisk-proxy.ps1")],
                capture_output=True, timeout=30,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_first_error_and_cleanup_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copyfile(ROOT / "probe-imdisk.ps1", root / "probe.ps1")
            (root / "wait-imdisk-proxy.ps1").write_text("""
param($Process, $Name)
if ($global:scenario -eq 'timeout') { throw 'proxy timeout' }
""", encoding="utf-8")
            wrapper = root / "check.ps1"
            wrapper.write_text(r"""
$ErrorActionPreference = 'Stop'
Import-Module Microsoft.PowerShell.Utility
Import-Module Microsoft.PowerShell.Management
$PSModuleAutoLoadingPreference = "None"
function global:Test-Path { return ($args -contains 'fixture.iso') }
function global:Get-Command { return 'imdisk.exe' }
function global:Invoke-WebRequest {}
function global:Get-FileHash {
    return @{ Hash='c99f78ef1896d016bc05e9f08f10122f36c2cc33f99d3f816961579d08185902' }
}
function global:Start-Process {
    $p = [pscustomobject]@{ Id=123; HasExited=$false }
    $p | Add-Member ScriptMethod Refresh {}
    $p | Add-Member ScriptMethod WaitForExit { return $true }
    return $p
}
function global:Stop-Process { $global:stops++ }
function global:Start-Sleep {}
function global:imdisk.exe {
    $global:calls += $args[0]
    if ($args[0] -eq '-d') { throw 'No such device' }
    $global:LASTEXITCODE = if ($global:scenario -eq 'attach') { 17 } else { 0 }
}
foreach ($case in @(
    @{Name='timeout'; Error='proxy timeout'; Calls=''},
    @{Name='attach'; Error='imdisk attach failed with exit code 17'; Calls='-a'},
    @{Name='read'; Error='ImDisk optical volume did not expose*'; Calls='-a-d'}
)) {
    $global:scenario = $case.Name
    $global:stops = 0
    $global:calls = ''
    $state = Join-Path $PSScriptRoot $case.Name
    $failure = ''
    try { & "$PSScriptRoot/probe.ps1" -ImagePath fixture.iso -StateDirectory $state }
    catch { $failure = $_.Exception.Message }
    if ($failure -notlike $case.Error -or $global:calls -ne $case.Calls -or $global:stops -ne 1) {
        throw "$global:scenario calls=$global:calls stops=$global:stops error=$failure"
    }
    if ([IO.File]::Exists((Join-Path $state 'devio.pid'))) { throw 'stale process marker' }
    if ([IO.File]::Exists((Join-Path $state 'mount-point.txt')) -ne ($global:scenario -eq 'read')) {
        throw 'unexpected retry marker'
    }
}
Write-Output 'three scenarios passed'
""", encoding="utf-8")
            run = subprocess.run([SHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(wrapper)],
                                 capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn(b"three scenarios passed", run.stdout)


if __name__ == "__main__":
    unittest.main()
