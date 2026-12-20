[CmdletBinding()]
param(
    [Parameter(Mandatory)][Diagnostics.Process]$Process,
    [Parameter(Mandatory)][string]$Name,
    [ValidateRange(1, 60000)][int]$TimeoutMs = 30000
)

# Check both events in the same namespace without consuming a signal.
$timer = [Diagnostics.Stopwatch]::StartNew()
do {
    $Process.Refresh()
    if ($Process.HasExited) {
        throw "devio exited before ImDisk attached, code $($Process.ExitCode)"
    }
    foreach ($prefix in @("Global\", "")) {
        $request = $response = $null
        try {
            if ([Threading.EventWaitHandle]::TryOpenExisting("$prefix$($Name)_Response", [ref]$response) -and
                [Threading.EventWaitHandle]::TryOpenExisting("$prefix$($Name)_Request", [ref]$request)) {
                $Process.Refresh()
                if ($Process.HasExited) { throw "devio exited while waiting for shared memory" }
                return
            }
        } finally {
            if ($request) { $request.Dispose() }
            if ($response) { $response.Dispose() }
        }
    }
    Start-Sleep -Milliseconds 100
} while ($timer.ElapsedMilliseconds -lt $TimeoutMs)
throw "devio shared-memory events unavailable after $TimeoutMs ms"
