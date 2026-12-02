[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string] $OutputJson
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$queueName = 'Microsoft Print to PDF'
$driverName = 'Microsoft Print To PDF'
$portName = 'PORTPROMPT:'
$featureName = 'Printing-PrintToPDFServices-Features'
$report = [ordered]@{
    status = 'started'
    host = [ordered]@{}
    before = $null
    complete = $null
    observation_errors = [ordered]@{}
    first_error = $null
}
$exitCode = 1

function Read-Observation([string] $name, [scriptblock] $read) {
    try {
        & $read
    } catch {
        $report.observation_errors[$name] = [ordered]@{
            type = $_.Exception.GetType().FullName
            message = $_.Exception.Message
            fully_qualified_error_id = $_.FullyQualifiedErrorId
        }
    }
}

function Get-InboxPrintState {
    $service = Read-Observation Spooler { Get-CimInstance -ClassName Win32_Service -Filter "Name='Spooler'" }
    $feature = Read-Observation Feature { Get-WindowsOptionalFeature -Online -FeatureName $featureName }
    $wmi = @(Read-Observation PrinterWmi { Get-CimInstance -ClassName Win32_Printer })
    $queue = @(Read-Observation PrinterQueue { Get-Printer | Where-Object Name -CEQ $queueName })
    $virtualWmi = @($wmi | Where-Object Name -CEQ $queueName)
    $driver = @(Read-Observation Driver { Get-PrinterDriver | Where-Object Name -CEQ $driverName })
    $ports = @(Read-Observation Port { Get-PrinterPort | Where-Object Name -CEQ $portName })
    $jobs = @()
    if ($queue.Count -eq 1) {
        $jobs = @(Read-Observation Jobs {
            Get-PrintJob -PrinterName $queueName | ForEach-Object {
                [ordered]@{ id = $_.ID; status = [string]$_.JobStatus }
            }
        })
    }
    return [ordered]@{
        feature = if ($null -ne $feature) { [string]$feature.State } else { $null }
        spooler = if ($null -ne $service) {
            [ordered]@{ state = $service.State; start_mode = $service.StartMode }
        } else { $null }
        defaults = @($wmi | Where-Object Default | ForEach-Object Name)
        queues = @($queue | Select-Object Name, DriverName, PortName, Type, Shared, PrinterStatus)
        queue_wmi = @($virtualWmi | Select-Object Name, Local, Network, Shared, WorkOffline, PortName, DriverName)
        drivers = @($driver | Select-Object Name, PrinterEnvironment, Manufacturer, DriverPath, InfPath)
        ports = @($ports | Select-Object Name, Description, PortMonitor)
        queue_jobs = @($jobs)
    }
}

function Confirm-MicrosoftInboxDriver($state) {
    if ($state.drivers.Count -ne 1 -or $state.ports.Count -ne 1) {
        throw 'Expected exactly one inbox driver and one existing PORTPROMPT port.'
    }
    $driver = $state.drivers[0]
    if ($driver.PrinterEnvironment -cne 'Windows x64' -or $driver.Manufacturer -notmatch '^Microsoft( Corporation)?$') {
        throw 'PDF driver must be the Microsoft native x64 driver.'
    }
    $infPath = [IO.Path]::GetFullPath($driver.InfPath)
    $driverPath = [IO.Path]::GetFullPath($driver.DriverPath)
    $systemDir = [IO.Path]::GetFullPath((Join-Path $env:SystemRoot 'System32')) + [IO.Path]::DirectorySeparatorChar
    if (-not $infPath.StartsWith($systemDir, [StringComparison]::OrdinalIgnoreCase) -or
        -not $driverPath.StartsWith($systemDir, [StringComparison]::OrdinalIgnoreCase) -or
        -not (Test-Path -LiteralPath $infPath -PathType Leaf) -or -not (Test-Path -LiteralPath $driverPath -PathType Leaf)) {
        throw 'PDF driver INF and DLL must come from the local Windows system store.'
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $driverPath
    if ($signature.Status -ne 'Valid' -or $null -eq $signature.SignerCertificate -or
        $signature.SignerCertificate.Subject -notmatch 'Microsoft') {
        throw 'The local Microsoft PDF driver DLL signature is unverified.'
    }
    return [ordered]@{
        driver_sha256 = (Get-FileHash -LiteralPath $driverPath -Algorithm SHA256).Hash.ToLowerInvariant()
        inf_sha256 = (Get-FileHash -LiteralPath $infPath -Algorithm SHA256).Hash.ToLowerInvariant()
        signer = $signature.SignerCertificate.Subject
        signature_status = [string]$signature.Status
    }
}

try {
    $os = Get-CimInstance -ClassName Win32_OperatingSystem
    $cpus = @(Get-CimInstance -ClassName Win32_Processor)
    $report.host = [ordered]@{
        build = [string]$os.BuildNumber
        caption = [string]$os.Caption
        cpu_architectures = @($cpus | ForEach-Object { [int]$_.Architecture })
        process_architecture = [string][System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture
        hosted_image = [string]$env:ImageOS
        runner_environment = [string]$env:RUNNER_ENVIRONMENT
        session = [System.Diagnostics.Process]::GetCurrentProcess().SessionId
    }
    if ($cpus.Count -eq 0 -or @($cpus | Where-Object Architecture -NE 9).Count -ne 0 -or
        $report.host.process_architecture -cne 'X64' -or $report.host.build -notin @('20348','26100')) {
        throw 'This probe requires actual x64 Windows Server 2022 or 2025.'
    }
    $report.before = Get-InboxPrintState
    $state = $report.before
    if ($report.observation_errors.Count -gt 0) {
        throw 'One or more stock queue observations failed; see observation_errors.'
    }
    if ($state.feature -ne 'Enabled' -or $state.spooler.state -ne 'Running') {
        throw 'Inbox feature and print spooler must both be active before CAD media admission.'
    }
    $report.driver_proof = Confirm-MicrosoftInboxDriver $state
    $report.complete = $state
    if ($state.queues.Count -ne 1 -or $state.queue_wmi.Count -ne 1 -or $state.queue_jobs.Count -ne 0) {
        throw 'Exact named Microsoft Print to PDF queue is absent, ambiguous or occupied.'
    }
    $registered = $state.queues[0]
    $actual = $state.queue_wmi[0]
    if ($registered.DriverName -cne $driverName -or $registered.PortName -cne $portName -or
        $actual.DriverName -cne $driverName -or $actual.PortName -cne $portName -or
        $actual.Local -ne $true -or $actual.Network -eq $true -or $actual.Shared -eq $true -or
        $actual.WorkOffline -ne $false -or [string]$registered.PrinterStatus -ne 'Normal') {
        throw 'Virtual printer does not have exact local, unshared, online identity.'
    }
    $report.status = 'queue_available'
    $exitCode = 0
}
catch {
    $report.first_error = [ordered]@{
        type = $_.Exception.GetType().FullName
        message = $_.Exception.Message
        fully_qualified_error_id = $_.FullyQualifiedErrorId
    }
    $report.status = 'preflight_failed'
}
finally {
    $logPath = [IO.Path]::GetFullPath($OutputJson)
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($logPath)) | Out-Null
    $stream = [IO.File]::Open($logPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::Read)
    try {
        $payload = ($report | ConvertTo-Json -Depth 12)
        $bytes = [Text.UTF8Encoding]::new($false).GetBytes($payload)
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    } finally { $stream.Dispose() }
    $report | ConvertTo-Json -Depth 12
}
exit $exitCode
