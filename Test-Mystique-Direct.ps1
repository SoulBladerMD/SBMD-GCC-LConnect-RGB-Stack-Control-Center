param(
    [ValidateRange(5, 120)]
    [int]$Seconds = 30,
    [ValidateSet("preserve", "0", "90", "180", "270")]
    [string]$Rotation = "preserve",
    [switch]$KeepHelperService,
    [switch]$KeepDisplayService,
    [switch]$SkipInit,
    [ValidateSet("telemetry", "fan-pump-map", "live-sensors")]
    [string]$Pattern = "telemetry"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$StateDir = Join-Path $env:LOCALAPPDATA "SBMD-GCC-LConnect-Bridge"
$LogPath = Join-Path $StateDir "mystique-direct-test.log"
$DeepCoolExe = "C:\DeepCool\DeepCool.exe"
$AllServiceNames = @("Deep Cool Display Service", "Deep Cool Helper Service")
$ServiceNamesToStop = @()
if (-not $KeepDisplayService) {
    $ServiceNamesToStop += "Deep Cool Display Service"
}
if (-not $KeepHelperService) {
    $ServiceNamesToStop += "Deep Cool Helper Service"
}
New-Item -ItemType Directory -Path $StateDir -Force | Out-Null

function Test-Administrator {
    $Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $Principal = New-Object Security.Principal.WindowsPrincipal($Identity)
    return $Principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not (Test-Administrator)) {
    Write-Host "Requesting administrator rights to stop and restore only the DeepCool services..."
    $PowerShellPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Seconds $Seconds -Rotation `"$Rotation`""
    if ($KeepHelperService) { $Arguments += " -KeepHelperService" }
    if ($KeepDisplayService) { $Arguments += " -KeepDisplayService" }
    if ($SkipInit) { $Arguments += " -SkipInit" }
    $Arguments += " -Pattern `"$Pattern`""
    $Elevated = Start-Process -FilePath $PowerShellPath -ArgumentList $Arguments `
        -Verb RunAs -Wait -PassThru
    exit ([int]$Elevated.ExitCode)
}

function Write-TestLog {
    param([string]$Message, [string]$Level = "INFO")
    $Line = "{0} {1} {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss,fff"), $Level, $Message
    Add-Content -LiteralPath $LogPath -Value $Line -Encoding UTF8
    Write-Host $Line
}

function Wait-ServiceState {
    param([string]$Name, [string]$State, [int]$TimeoutSeconds = 45)
    $Service = Get-Service -Name $Name -ErrorAction Stop
    $Service.WaitForStatus($State, [TimeSpan]::FromSeconds($TimeoutSeconds))
}

$OriginalServices = @{}
foreach ($Name in $AllServiceNames) {
    $Service = Get-Service -Name $Name -ErrorAction SilentlyContinue
    if ($Service) { $OriginalServices[$Name] = [string]$Service.Status }
}
$UiWasRunning = [bool](Get-Process -Name "DeepCool" -ErrorAction SilentlyContinue)
$DirectExitCode = 2

Write-Host ""
Write-Host "SBMD MYSTIQUE direct WinUSB test v0.3.9" -ForegroundColor Cyan
Write-Host ""
Write-Host "The test will:"
if ($KeepHelperService -and $KeepDisplayService) {
    Write-Host "  - stop only DeepCool.exe;"
    Write-Host "  - leave both DeepCool services running for the RGB/service coexistence test;"
} elseif ($KeepHelperService) {
    Write-Host "  - stop DeepCool.exe and only the Deep Cool Display Service;"
    Write-Host "  - leave the Deep Cool Helper Service running for the sensor coexistence test;"
} elseif ($KeepDisplayService) {
    Write-Host "  - stop DeepCool.exe and only the Deep Cool Helper Service;"
    Write-Host "  - leave the Deep Cool Display Service running for the coexistence test;"
} else {
    Write-Host "  - stop only DeepCool.exe and its two services;"
}
Write-Host "  - leave GCC, iCUE, L-Connect, RGB, PWM and fan control untouched;"
if ($SkipInit) {
    Write-Host "  - preserve the current LCD layout, rotation and RGB flags;"
    Write-Host "  - send no configuration/init command, only changing display values for $Seconds seconds;"
} else {
    Write-Host "  - initialize MYSTIQUE at rotation '$Rotation' and send changing values for $Seconds seconds;"
}
if ($Pattern -eq "fan-pump-map") {
    Write-Host "  - change only two synthetic on-screen RPM candidates;"
    Write-Host "  - never change the physical fan or pump speed."
}
if ($Pattern -eq "live-sensors") {
    Write-Host "  - read CPU/RAM/voltage/Fan/Pump data from DeepCool SensorBridge JSON;"
    Write-Host "  - fill the complete Machine Info packet without changing the selected layout."
}
Write-Host "  - restore the original DeepCool service/UI state after observation."
Write-Host ""
Write-Host "It does not replace a driver, re-enumerate USB, erase the media gallery or change firmware."
Read-Host "Press Enter to begin, or close this window to cancel"

try {
    Write-TestLog "MYSTIQUE direct test started; seconds=$Seconds; rotation=$Rotation; keep_helper=$([bool]$KeepHelperService); keep_display=$([bool]$KeepDisplayService); skip_init=$([bool]$SkipInit); pattern=$Pattern"
    foreach ($Process in @(Get-Process -Name "DeepCool" -ErrorAction SilentlyContinue)) {
        Write-TestLog ("Stopping DeepCool.exe PID {0}" -f $Process.Id)
        Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
    }

    foreach ($Name in $ServiceNamesToStop) {
        $Service = Get-Service -Name $Name -ErrorAction SilentlyContinue
        if ($Service -and $Service.Status -ne "Stopped") {
            Write-TestLog ("Stopping service: {0}" -f $Name)
            Stop-Service -Name $Name -Force -ErrorAction Stop
            Wait-ServiceState -Name $Name -State "Stopped"
        }
    }
    Start-Sleep -Seconds 2

    $env:PYTHONPATH = Join-Path $Root "src"
    $PyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($PyLauncher) {
        $PythonExe = $PyLauncher.Source
        $PythonArgs = @("-3", "-m", "gcc_lconnect_bridge.mystique_usb", "--direct-test", "--seconds", $Seconds, "--rotation", $Rotation)
    } else {
        $PythonCommand = Get-Command python -ErrorAction Stop
        $PythonExe = $PythonCommand.Source
        $PythonArgs = @("-m", "gcc_lconnect_bridge.mystique_usb", "--direct-test", "--seconds", $Seconds, "--rotation", $Rotation)
    }
    if ($SkipInit) { $PythonArgs += "--skip-init" }
    $PythonArgs += @("--pattern", $Pattern)

    Write-TestLog ("Starting direct WinUSB test with {0}" -f $PythonExe)
    & $PythonExe @PythonArgs 2>&1 | ForEach-Object {
        $Line = $_.ToString()
        Write-Host $Line
        Add-Content -LiteralPath $LogPath -Value $Line -Encoding UTF8
    }
    $DirectExitCode = [int]$LASTEXITCODE
    $ExitLevel = if ($DirectExitCode -eq 0) { "INFO" } else { "ERROR" }
    Write-TestLog -Message ("Direct WinUSB test exit code: {0}" -f $DirectExitCode) `
        -Level $ExitLevel

    Write-Host ""
    Write-Host "Observe the MYSTIQUE screen now." -ForegroundColor Yellow
    if ($Pattern -eq "fan-pump-map") {
        Write-Host "Success means the two Fan+Pump numbers follow field A and field B as logged."
    } elseif ($Pattern -eq "live-sensors") {
        Write-Host "Success means all visible values stay live and sensor_age remains near zero."
    } else {
        Write-Host "Success means the CPU/GPU/RAM values changed once per second for the whole test."
    }
    Read-Host "Press Enter after observation to restore the original DeepCool state"
} catch {
    Write-TestLog ("Direct test failed: {0}" -f $_.Exception.Message) "ERROR"
    $DirectExitCode = 2
} finally {
    foreach ($Name in @("Deep Cool Helper Service", "Deep Cool Display Service")) {
        if ($OriginalServices.ContainsKey($Name) -and $OriginalServices[$Name] -eq "Running") {
            $Service = Get-Service -Name $Name -ErrorAction SilentlyContinue
            if ($Service -and $Service.Status -ne "Running") {
                try {
                    Write-TestLog ("Restoring service: {0}" -f $Name)
                    Start-Service -Name $Name -ErrorAction Stop
                    Wait-ServiceState -Name $Name -State "Running" -TimeoutSeconds 120
                } catch {
                    Write-TestLog ("Could not restore service '{0}': {1}" -f $Name, $_.Exception.Message) "ERROR"
                }
            }
        }
    }

    if ($UiWasRunning) {
        if (Test-Path -LiteralPath $DeepCoolExe) {
            try {
                Write-TestLog ("Restoring DeepCool UI: {0}" -f $DeepCoolExe)
                Start-Process -FilePath $DeepCoolExe -WorkingDirectory (Split-Path -Parent $DeepCoolExe)
            } catch {
                Write-TestLog ("Could not restore DeepCool UI: {0}" -f $_.Exception.Message) "ERROR"
            }
        } else {
            Write-TestLog ("DeepCool executable was not found for restore: {0}" -f $DeepCoolExe) "ERROR"
        }
    }
    Write-TestLog "Original DeepCool service/UI state restore completed"
}

Write-Host ""
Write-Host "Log: $LogPath"
exit $DirectExitCode
