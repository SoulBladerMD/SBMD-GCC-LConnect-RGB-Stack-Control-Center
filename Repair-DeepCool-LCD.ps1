param(
    [switch]$Reenumerate
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$StateDir = Join-Path $env:LOCALAPPDATA "SBMD-GCC-LConnect-Bridge"
$LogPath = Join-Path $StateDir "deepcool-repair.log"
$DeepCoolExe = "C:\DeepCool\DeepCool.exe"
$HelperServiceName = "Deep Cool Helper Service"
$DisplayServiceName = "Deep Cool Display Service"
$MystiqueDeviceId = "USB\VID_3633&PID_0009"
New-Item -ItemType Directory -Path $StateDir -Force | Out-Null

function Write-RepairLog {
    param([string]$Message, [string]$Level = "INFO")
    $Line = "{0} {1} {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss,fff"), $Level, $Message
    Add-Content -LiteralPath $LogPath -Value $Line -Encoding UTF8
    Write-Host $Line
}

function Test-Administrator {
    $Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $Principal = New-Object Security.Principal.WindowsPrincipal($Identity)
    return $Principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not (Test-Administrator)) {
    Write-Host "Requesting administrator rights for the DeepCool service and USB restart..."
    $PowerShellPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    if ($Reenumerate) { $Arguments += " -Reenumerate" }
    $Elevated = Start-Process -FilePath $PowerShellPath -ArgumentList $Arguments `
        -Verb RunAs -Wait -PassThru
    exit ([int]$Elevated.ExitCode)
}

function Stop-DeepCoolUi {
    $Processes = @(Get-Process -Name "DeepCool" -ErrorAction SilentlyContinue)
    foreach ($Process in $Processes) {
        Write-RepairLog ("Stopping DeepCool.exe PID {0}" -f $Process.Id)
        Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
    }
    $Deadline = (Get-Date).AddSeconds(20)
    do {
        if (-not (Get-Process -Name "DeepCool" -ErrorAction SilentlyContinue)) { return }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $Deadline)
    throw "Some DeepCool.exe processes did not stop"
}

function Stop-ServiceAndWait {
    param([string]$Name)
    $Service = Get-Service -Name $Name -ErrorAction Stop
    if ($Service.Status -ne "Stopped") {
        Write-RepairLog ("Stopping service: {0}" -f $Name)
        Stop-Service -Name $Name -Force -ErrorAction Stop
        $Service.WaitForStatus("Stopped", [TimeSpan]::FromSeconds(45))
    }
}

function Start-ServiceAndWait {
    param([string]$Name)
    $Service = Get-Service -Name $Name -ErrorAction Stop
    if ($Service.Status -ne "Running") {
        Write-RepairLog ("Starting service: {0}" -f $Name)
        Start-Service -Name $Name -ErrorAction Stop
        $Service.WaitForStatus("Running", [TimeSpan]::FromSeconds(120))
    }
    Write-RepairLog ("Service is running: {0}" -f $Name)
}

function Get-MystiqueDevice {
    $Devices = @(Get-PnpDevice -PresentOnly -ErrorAction Stop |
        Where-Object {
            $_.InstanceId -like ("{0}\*" -f $MystiqueDeviceId) -and
            $_.FriendlyName -eq "MYSTIQUE"
        })
    if ($Devices.Count -eq 0) {
        $Devices = @(Get-PnpDevice -PresentOnly -ErrorAction Stop |
            Where-Object { $_.InstanceId -like ("{0}\*" -f $MystiqueDeviceId) })
    }
    if ($Devices.Count -ne 1) {
        throw ("Expected one MYSTIQUE USB device but found {0}" -f $Devices.Count)
    }
    return $Devices[0]
}

function Wait-MystiqueDevice {
    param([int]$TimeoutSeconds = 45)
    $Deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        try {
            $Device = Get-MystiqueDevice
            if ($Device.Status -eq "OK") { return $Device }
        } catch {
            # The devnode is expected to disappear briefly during re-enumeration.
        }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $Deadline)
    throw "MYSTIQUE did not return with PnP status OK within $TimeoutSeconds seconds"
}

function Invoke-PnpUtilLogged {
    param([string[]]$Arguments, [string]$Operation)
    $PnpUtil = Join-Path $env:SystemRoot "System32\pnputil.exe"
    Write-RepairLog $Operation
    $PnpOutput = & $PnpUtil @Arguments 2>&1
    $PnpOutput | ForEach-Object { Write-RepairLog ($_.ToString()) }
    if ($LASTEXITCODE -ne 0) {
        throw ("PnPUtil failed with exit code {0} during: {1}" -f $LASTEXITCODE, $Operation)
    }
}

function Get-DeepCoolLogOffset {
    $MainLog = Join-Path $env:APPDATA "DeepCool\logs\main.log"
    if (-not (Test-Path -LiteralPath $MainLog)) { return 0L }
    return [long](Get-Item -LiteralPath $MainLog).Length
}

function Get-DeepCoolLogDelta {
    param([long]$Offset)
    $MainLog = Join-Path $env:APPDATA "DeepCool\logs\main.log"
    if (-not (Test-Path -LiteralPath $MainLog)) { return "" }
    $Stream = $null
    $Reader = $null
    try {
        $Stream = [System.IO.File]::Open(
            $MainLog,
            [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read,
            [System.IO.FileShare]::ReadWrite
        )
        if ($Offset -lt 0 -or $Offset -gt $Stream.Length) { $Offset = 0 }
        [void]$Stream.Seek($Offset, [System.IO.SeekOrigin]::Begin)
        $Reader = New-Object System.IO.StreamReader($Stream)
        return $Reader.ReadToEnd()
    } finally {
        if ($Reader) { $Reader.Dispose() }
        if ($Stream) { $Stream.Dispose() }
    }
}

try {
    $RecoveryMode = if ($Reenumerate) { "targeted remove/rescan" } else { "device restart" }
    Write-RepairLog ("DeepCool LCD recovery started; mode={0}" -f $RecoveryMode)
    Stop-DeepCoolUi
    Stop-ServiceAndWait -Name $DisplayServiceName
    Stop-ServiceAndWait -Name $HelperServiceName

    $Device = Get-MystiqueDevice
    $DeviceInstanceId = [string]$Device.InstanceId
    if ($Reenumerate) {
        Write-RepairLog ("Removing only the MYSTIQUE PnP devnode: {0}" -f $DeviceInstanceId) "WARNING"
        Invoke-PnpUtilLogged -Arguments @("/remove-device", $DeviceInstanceId) `
            -Operation "Removing the MYSTIQUE device instance"
        Start-Sleep -Seconds 3
        Invoke-PnpUtilLogged -Arguments @("/scan-devices") `
            -Operation "Scanning Windows for hardware changes"
        $Device = Wait-MystiqueDevice -TimeoutSeconds 45
        $DeviceInstanceId = [string]$Device.InstanceId
        Write-RepairLog ("MYSTIQUE was re-enumerated successfully: {0}" -f $DeviceInstanceId)
    } else {
        Invoke-PnpUtilLogged -Arguments @("/restart-device", $DeviceInstanceId) `
            -Operation ("Restarting MYSTIQUE USB device: {0}" -f $DeviceInstanceId)
        $Device = Wait-MystiqueDevice -TimeoutSeconds 45
    }

    Start-Sleep -Seconds 5
    Start-ServiceAndWait -Name $HelperServiceName
    Start-ServiceAndWait -Name $DisplayServiceName
    Start-Sleep -Seconds 3

    if (-not (Test-Path -LiteralPath $DeepCoolExe)) {
        throw ("DeepCool executable was not found: {0}" -f $DeepCoolExe)
    }
    $LogOffset = Get-DeepCoolLogOffset
    Write-RepairLog ("Starting DeepCool: {0}" -f $DeepCoolExe)
    Start-Process -FilePath $DeepCoolExe -WorkingDirectory (Split-Path -Parent $DeepCoolExe)
    Start-Sleep -Seconds 20

    $Delta = Get-DeepCoolLogDelta -Offset $LogOffset
    $Pattern = "winusb device update fail|winusb device\[MYSTIQUE\] init failed"
    $FailureCount = [regex]::Matches($Delta, $Pattern).Count
    if ($FailureCount -gt 0) {
        Write-RepairLog ("Recovery completed, but DeepCool logged {0} new WinUSB error(s)" -f $FailureCount) "WARNING"
        if ($Reenumerate) {
            Write-RepairLog "Targeted remove/rescan also failed; do not repeat it. Capture diagnostics, then perform a full PSU power-off before the next test." "ERROR"
        } else {
            Write-RepairLog "The normal restart was insufficient. Capture diagnostics, then use 21-Reenumerate-DeepCool-USB.cmd once." "WARNING"
        }
        exit 2
    }

    Write-RepairLog "DeepCool LCD recovery completed without new WinUSB errors"
    exit 0
} catch {
    Write-RepairLog ("DeepCool LCD recovery failed: {0}" -f $_.Exception.Message) "ERROR"
    exit 1
}
