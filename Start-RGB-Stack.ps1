param(
    [switch]$SkipInitialDelay
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$ConfigPath = Join-Path $Root "startup-config.json"
$BridgeConfigPath = Join-Path $Root "config.json"
$ConfigExamplePath = Join-Path $Root "startup-config.example.json"
$BridgeConfigExamplePath = Join-Path $Root "config.example.json"

if ((-not (Test-Path -LiteralPath $ConfigPath)) -and (Test-Path -LiteralPath $ConfigExamplePath)) {
    Copy-Item -LiteralPath $ConfigExamplePath -Destination $ConfigPath
}
if ((-not (Test-Path -LiteralPath $BridgeConfigPath)) -and (Test-Path -LiteralPath $BridgeConfigExamplePath)) {
    Copy-Item -LiteralPath $BridgeConfigExamplePath -Destination $BridgeConfigPath
}

$StateDir = Join-Path $env:LOCALAPPDATA "SBMD-GCC-LConnect-Bridge"
$LogPath = Join-Path $StateDir "startup.log"
New-Item -ItemType Directory -Path $StateDir -Force | Out-Null

function Write-StartupLog {
    param([string]$Message, [string]$Level = "INFO")
    $Line = "{0} {1} {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss,fff"), $Level, $Message
    Add-Content -LiteralPath $LogPath -Value $Line -Encoding UTF8
    Write-Host $Line
}

function Test-StartupItemEnabled {
    param([string]$Name)
    if ($null -eq $Config.enabled) { return $true }
    $Property = $Config.enabled.PSObject.Properties[$Name]
    if ($null -eq $Property) { return $true }
    return [bool]$Property.Value
}

function Get-ConfigBoolean {
    param([string]$Name, [bool]$Default)
    $Property = $Config.PSObject.Properties[$Name]
    if ($null -eq $Property) { return $Default }
    return [bool]$Property.Value
}

function Get-AppProcess {
    param([string[]]$Names)
    foreach ($Name in $Names) {
        $Process = Get-Process -Name $Name -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($Process) { return $Process }
    }
    return $null
}

function Wait-AppProcess {
    param([string[]]$Names, [int]$TimeoutSeconds = 45)
    $Deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        $Process = Get-AppProcess -Names $Names
        if ($Process) { return $Process }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $Deadline)
    return $null
}

function Start-AppIfNeeded {
    param(
        [string]$Label,
        [string[]]$ProcessNames,
        [string]$Executable,
        [int]$SettleSeconds
    )

    $Executable = [Environment]::ExpandEnvironmentVariables($Executable)
    $Process = Get-AppProcess -Names $ProcessNames
    if ($Process) {
        Write-StartupLog "$Label is already running (PID $($Process.Id))"
    } elseif (-not (Test-Path -LiteralPath $Executable)) {
        Write-StartupLog "$Label executable was not found: $Executable" "ERROR"
        return $false
    } else {
        Write-StartupLog ("Starting {0}: {1}" -f $Label, $Executable)
        Start-Process -FilePath $Executable -WorkingDirectory (Split-Path -Parent $Executable)
        $Process = Wait-AppProcess -Names $ProcessNames
        if (-not $Process) {
            Write-StartupLog "$Label process did not appear within 45 seconds" "ERROR"
            return $false
        }
        Write-StartupLog "$Label process is running (PID $($Process.Id))"
    }

    if ($SettleSeconds -gt 0) {
        Write-StartupLog "Allowing $Label $SettleSeconds seconds to initialize"
        Start-Sleep -Seconds $SettleSeconds
    }
    return $true
}

function Test-LConnectApi {
    try {
        $Response = Invoke-WebRequest -UseBasicParsing -Method Post `
            -Uri "http://127.0.0.1:11021/?action=SyncControllerList" `
            -Body "" -TimeoutSec 3
        return $Response.StatusCode -eq 200
    } catch {
        return $false
    }
}

function Wait-LConnectApi {
    param([int]$TimeoutSeconds)
    $Deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        if (Test-LConnectApi) { return $true }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $Deadline)
    return $false
}

function Write-DeepCoolServiceState {
    foreach ($ServiceName in @("Deep Cool Display Service", "Deep Cool Helper Service")) {
        $Service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
        if ($Service) {
            Write-StartupLog "DeepCool service '$ServiceName': $($Service.Status)"
        } else {
            Write-StartupLog "DeepCool service '$ServiceName' was not found" "WARNING"
        }
    }
}

function Test-DeepCoolServicesReady {
    foreach ($ServiceName in @("Deep Cool Helper Service", "Deep Cool Display Service")) {
        $Service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
        if (-not $Service -or $Service.Status -ne "Running") { return $false }
    }
    return $true
}

function Wait-DeepCoolServicesReady {
    param([int]$TimeoutSeconds)
    $Deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $LastState = ""
    do {
        $StateParts = foreach ($ServiceName in @("Deep Cool Helper Service", "Deep Cool Display Service")) {
            $Service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
            if ($Service) {
                "{0}={1}" -f $ServiceName, $Service.Status
            } else {
                "{0}=Missing" -f $ServiceName
            }
        }
        $CurrentState = $StateParts -join "; "
        if ($CurrentState -ne $LastState) {
            Write-StartupLog ("Waiting for DeepCool services: {0}" -f $CurrentState)
            $LastState = $CurrentState
        }
        if (Test-DeepCoolServicesReady) { return $true }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $Deadline)
    return $false
}

function Stop-DeepCoolUi {
    $Processes = @(Get-Process -Name "DeepCool" -ErrorAction SilentlyContinue)
    foreach ($Process in $Processes) {
        Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
    }
    $Deadline = (Get-Date).AddSeconds(20)
    do {
        if (-not (Get-Process -Name "DeepCool" -ErrorAction SilentlyContinue)) {
            Write-StartupLog "All DeepCool UI processes are stopped"
            return $true
        }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $Deadline)
    Write-StartupLog "Some DeepCool UI processes did not stop within 20 seconds" "WARNING"
    return $false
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
    } catch {
        Write-StartupLog ("Could not read the DeepCool log delta: {0}" -f $_.Exception.Message) "WARNING"
        return ""
    } finally {
        if ($Reader) { $Reader.Dispose() }
        if ($Stream) { $Stream.Dispose() }
    }
}

function Test-DeepCoolUsbHealth {
    param([long]$LogOffset, [int]$ErrorThreshold)
    $Delta = Get-DeepCoolLogDelta -Offset $LogOffset
    if ([string]::IsNullOrWhiteSpace($Delta)) {
        Write-StartupLog "DeepCool USB health is unknown because no new main.log data was available" "WARNING"
        return $true
    }
    $Pattern = "winusb device update fail|winusb device\[MYSTIQUE\] init failed"
    $FailureCount = [regex]::Matches($Delta, $Pattern).Count
    if ($FailureCount -ge $ErrorThreshold) {
        Write-StartupLog ("DeepCool USB health check failed: {0} WinUSB errors after launch; use 20-Repair-DeepCool-LCD.cmd" -f $FailureCount) "ERROR"
        return $false
    }
    Write-StartupLog ("DeepCool USB health check passed: {0} WinUSB error(s) after launch" -f $FailureCount)
    return $true
}

function Get-BridgeProcesses {
    try {
        return @(Get-CimInstance Win32_Process -ErrorAction Stop |
            Where-Object {
                $_.Name -in @("python.exe", "pythonw.exe", "py.exe", "pyw.exe") -and
                $_.CommandLine -match "gcc_lconnect_bridge\.bridge"
            })
    } catch {
        Write-StartupLog "Could not query existing Python command lines: $($_.Exception.Message)" "WARNING"
        return @()
    }
}

function Test-BridgeUsesCurrentConfig {
    param($Process)
    if (-not $Process -or [string]::IsNullOrWhiteSpace([string]$Process.CommandLine)) {
        return $false
    }
    return ([string]$Process.CommandLine).IndexOf(
        $BridgeConfigPath,
        [System.StringComparison]::OrdinalIgnoreCase
    ) -ge 0
}

function Test-CurrentBridgeRunning {
    $Processes = @(Get-BridgeProcesses)
    foreach ($Process in $Processes) {
        if (Test-BridgeUsesCurrentConfig -Process $Process) { return $true }
    }
    return $false
}

function Start-BridgeHidden {
    $BridgeProcesses = @(Get-BridgeProcesses)
    $CurrentProcesses = @($BridgeProcesses | Where-Object {
        Test-BridgeUsesCurrentConfig -Process $_
    })
    if ($CurrentProcesses.Count -gt 0) {
        Write-StartupLog "The bridge for this package is already running; a second instance was not started"
        return $true
    }

    $StaleProcesses = @($BridgeProcesses | Where-Object {
        -not (Test-BridgeUsesCurrentConfig -Process $_)
    })
    foreach ($StaleProcess in $StaleProcesses) {
        Write-StartupLog (
            "Stopping stale bridge PID {0} from a different package: {1}" -f
            $StaleProcess.ProcessId, $StaleProcess.CommandLine
        ) "WARNING"
        Stop-Process -Id $StaleProcess.ProcessId -Force -ErrorAction SilentlyContinue
    }
    if ($StaleProcesses.Count -gt 0) { Start-Sleep -Seconds 2 }

    $SrcPath = Join-Path $Root "src"
    if (-not (Test-Path -LiteralPath $BridgeConfigPath)) {
        Write-StartupLog "Bridge config was not found: $BridgeConfigPath" "ERROR"
        return $false
    }
    $env:PYTHONPATH = $SrcPath

    $Launchers = @(
        @{ Command = "pyw.exe"; Arguments = @("-3", "-m", "gcc_lconnect_bridge.bridge", "--config", ('"{0}"' -f $BridgeConfigPath)) },
        @{ Command = "pythonw.exe"; Arguments = @("-m", "gcc_lconnect_bridge.bridge", "--config", ('"{0}"' -f $BridgeConfigPath)) },
        @{ Command = "py.exe"; Arguments = @("-3", "-m", "gcc_lconnect_bridge.bridge", "--config", ('"{0}"' -f $BridgeConfigPath)) },
        @{ Command = "python.exe"; Arguments = @("-m", "gcc_lconnect_bridge.bridge", "--config", ('"{0}"' -f $BridgeConfigPath)) }
    )

    foreach ($Launcher in $Launchers) {
        $Command = Get-Command $Launcher.Command -ErrorAction SilentlyContinue
        if (-not $Command) { continue }
        Write-StartupLog "Starting bridge hidden with $($Launcher.Command)"
        Start-Process -FilePath $Command.Source -ArgumentList $Launcher.Arguments `
            -WorkingDirectory $Root -WindowStyle Hidden
        Start-Sleep -Seconds 2
        if (Test-CurrentBridgeRunning) {
            Write-StartupLog "Bridge process for the current package is running"
            return $true
        }
        Write-StartupLog "$($Launcher.Command) returned without a detectable current-package bridge process" "WARNING"
    }

    Write-StartupLog "Python 3 launcher was not found or the bridge did not stay running" "ERROR"
    return $false
}

$CreatedNew = $false
$Mutex = [System.Threading.Mutex]::new(
    $true,
    "Local\SBMD-RGB-Startup-Orchestrator",
    [ref]$CreatedNew
)
if (-not $CreatedNew) {
    Write-StartupLog "Another startup orchestrator is already running; exiting"
    $Mutex.Dispose()
    exit 0
}

try {
    Write-StartupLog "RGB startup orchestration started"
    if (-not (Test-Path -LiteralPath $ConfigPath)) {
        throw "Startup config was not found: $ConfigPath"
    }
    $Config = Get-Content -LiteralPath $ConfigPath -Raw | ConvertFrom-Json

    if (-not $SkipInitialDelay -and [int]$Config.initial_delay_seconds -gt 0) {
        Write-StartupLog "Waiting $($Config.initial_delay_seconds) seconds for Windows login startup"
        Start-Sleep -Seconds ([int]$Config.initial_delay_seconds)
    }

    $Pipeline = @($Config.startup_pipeline)
    if ($Pipeline.Count -eq 0) {
        Write-StartupLog "No startup_pipeline was found; using the legacy five-item order" "WARNING"
        $Pipeline = @(
            [pscustomobject]@{ name="L-Connect 3"; kind="lconnect"; enabled=(Test-StartupItemEnabled "lconnect"); path=$Config.paths.lconnect; process_names=@("L-Connect 3"); settle_seconds=0 },
            [pscustomobject]@{ name="Corsair iCUE"; kind="app"; enabled=(Test-StartupItemEnabled "icue"); path=$Config.paths.icue; process_names=@("iCUE"); settle_seconds=[int]$Config.icue_settle_seconds },
            [pscustomobject]@{ name="Gigabyte Control Center"; kind="gcc"; enabled=(Test-StartupItemEnabled "gcc"); path=$Config.paths.gcc; process_names=@("GCC"); settle_seconds=[int]$Config.gcc_settle_seconds },
            [pscustomobject]@{ name="DeepCool"; kind="deepcool"; enabled=(Test-StartupItemEnabled "deepcool"); path=$Config.paths.deepcool; process_names=@("DeepCool"); settle_seconds=[int]$Config.deepcool_settle_seconds },
            [pscustomobject]@{ name="SBMD RGB Bridge"; kind="bridge"; enabled=(Test-StartupItemEnabled "bridge"); path=""; process_names=@(); settle_seconds=0 }
        )
    }

    foreach ($Item in $Pipeline) {
        $Label = [string]$Item.name
        $Kind = ([string]$Item.kind).ToLowerInvariant()
        if (-not [bool]$Item.enabled) {
            Write-StartupLog "$Label startup is disabled"
            continue
        }
        $Executable = [Environment]::ExpandEnvironmentVariables([string]$Item.path)
        $ProcessNames = @($Item.process_names | ForEach-Object { [string]$_ })
        $SettleSeconds = [int]$Item.settle_seconds
        Write-StartupLog "Pipeline item: $Label [$Kind]"

        switch ($Kind) {
            "lconnect" {
                if (Test-LConnectApi) {
                    Write-StartupLog "L-Connect API is already ready"
                } else {
                    $LConnectProcess = Get-AppProcess -Names $ProcessNames
                    if ($LConnectProcess) {
                        Write-StartupLog "L-Connect process is running; waiting for its local API"
                    } elseif (Test-Path -LiteralPath $Executable) {
                        Write-StartupLog "Starting L-Connect: $Executable"
                        Start-Process -FilePath $Executable -WorkingDirectory (Split-Path -Parent $Executable)
                    } else {
                        Write-StartupLog "L-Connect executable was not found: $Executable" "ERROR"
                    }
                    if (Wait-LConnectApi -TimeoutSeconds ([int]$Config.lconnect_ready_timeout_seconds)) {
                        Write-StartupLog "L-Connect API is ready"
                    } else {
                        Write-StartupLog "L-Connect API did not become ready; the bridge will retry later" "ERROR"
                    }
                }
            }
            "deepcool" {
                $ServicesInitiallyReady = Test-DeepCoolServicesReady
                $ServicesReady = Wait-DeepCoolServicesReady -TimeoutSeconds ([int]$Config.deepcool_service_timeout_seconds)
                if ($ServicesReady) {
                    Write-StartupLog "Both DeepCool services are ready"
                    $IsRunningAfterWait = $null -ne (Get-AppProcess -Names $ProcessNames)
                    $RelaunchIfEarly = Get-ConfigBoolean -Name "deepcool_relaunch_if_early" -Default $true
                    if ($RelaunchIfEarly -and -not $ServicesInitiallyReady -and $IsRunningAfterWait) {
                        Write-StartupLog "DeepCool started before its services were ready; performing one clean UI relaunch" "WARNING"
                        [void](Stop-DeepCoolUi)
                    }
                    $DeepCoolLogOffset = Get-DeepCoolLogOffset
                    $Started = Start-AppIfNeeded -Label $Label -ProcessNames $ProcessNames `
                        -Executable $Executable -SettleSeconds $SettleSeconds
                    if ($Started) {
                        [void](Test-DeepCoolUsbHealth -LogOffset $DeepCoolLogOffset `
                            -ErrorThreshold ([int]$Config.deepcool_usb_error_threshold))
                    }
                } else {
                    Write-StartupLog "DeepCool services did not become ready; its UI was not started" "ERROR"
                }
                Write-DeepCoolServiceState
            }
            "bridge" { [void](Start-BridgeHidden) }
            default {
                [void](Start-AppIfNeeded -Label $Label -ProcessNames $ProcessNames `
                    -Executable $Executable -SettleSeconds $SettleSeconds)
                if ($Kind -eq "gcc") {
                    $GccState = "C:\Program Files\GIGABYTE\Control Center\usdata2.xml"
                    if (Test-Path -LiteralPath $GccState) {
                        Write-StartupLog "GCC state file is available"
                    } else {
                        Write-StartupLog "GCC state file is not available yet: $GccState" "WARNING"
                    }
                }
            }
        }
    }
    Write-StartupLog "RGB startup orchestration finished"
} catch {
    Write-StartupLog "Startup orchestration failed: $($_.Exception.Message)" "ERROR"
    exit 1
} finally {
    if ($CreatedNew) { [void]$Mutex.ReleaseMutex() }
    $Mutex.Dispose()
}
