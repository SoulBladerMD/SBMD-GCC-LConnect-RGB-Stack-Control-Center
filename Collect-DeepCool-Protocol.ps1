$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Work = Join-Path $env:TEMP "SBMD-DeepCool-Protocol-v0.3.8-$Stamp"
$Zip = Join-Path $Root "SBMD-DeepCool-Protocol-Diagnostics-$Stamp.zip"
New-Item -ItemType Directory -Path $Work -Force | Out-Null

Write-Host ""
Write-Host "SBMD DeepCool protocol metadata collector v0.3.8" -ForegroundColor Cyan
Write-Host ""
Write-Host "This read-only collector will:"
Write-Host "  - inventory the DeepCool installation and per-user application data;"
Write-Host "  - extract only bounded text/hex contexts around MYSTIQUE, RPM, rotation and RGB keywords;"
Write-Host "  - record the Electron ASAR file index when available;"
Write-Host "  - map matching contexts to exact first-party ASAR JS/JSC entry paths;"
Write-Host "  - include redacted SensorBridge config/sensor JSON and a bounded matching log tail;"
Write-Host "  - record only SensorBridgeServer's local TCP/UDP endpoints;"
Write-Host "  - leave DeepCool, GCC, L-Connect, iCUE, services and USB devices running."
Write-Host ""
Write-Host "It does not open a USB handle, send a command, stop a service or copy a vendor binary."
Write-Host ""

try {
    $env:PYTHONPATH = Join-Path $Root "src"
    $PyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($PyLauncher) {
        & $PyLauncher.Source -3 -m gcc_lconnect_bridge.deepcool_protocol_collector --output $Work
    } else {
        $Python = Get-Command python -ErrorAction Stop
        & $Python.Source -m gcc_lconnect_bridge.deepcool_protocol_collector --output $Work
    }
    $CollectorExitCode = [int]$LASTEXITCODE

    Get-CimInstance Win32_Service -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like "*Deep Cool*" -or $_.DisplayName -like "*Deep Cool*" } |
        Select-Object Name, DisplayName, State, StartMode, ProcessId, PathName |
        Format-List | Out-File -LiteralPath (Join-Path $Work "deepcool-service-state.txt") `
            -Encoding utf8 -Width 4096

    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -in @("DeepCool.exe", "DeepCoolDisplayService.exe", "SensorBridgeServer.exe") } |
        Select-Object Name, ProcessId, ParentProcessId, CreationDate, ExecutablePath, CommandLine |
        Format-List | Out-File -LiteralPath (Join-Path $Work "deepcool-process-state.txt") `
            -Encoding utf8 -Width 4096

    $SensorBridgeProcesses = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -eq "SensorBridgeServer.exe" })
    $NetworkLines = New-Object System.Collections.Generic.List[string]
    $NetworkLines.Add("SBMD SensorBridge local endpoint snapshot (read-only)")
    if ($SensorBridgeProcesses.Count -eq 0) {
        $NetworkLines.Add("SensorBridgeServer.exe is not running.")
    } else {
        foreach ($SensorProcess in $SensorBridgeProcesses) {
            $PidValue = [int]$SensorProcess.ProcessId
            $NetworkLines.Add("")
            $NetworkLines.Add(("===== PID {0} =====" -f $PidValue))
            $Tcp = @(Get-NetTCPConnection -OwningProcess $PidValue -ErrorAction SilentlyContinue |
                Select-Object State, LocalAddress, LocalPort, RemoteAddress, RemotePort, OwningProcess)
            $Udp = @(Get-NetUDPEndpoint -OwningProcess $PidValue -ErrorAction SilentlyContinue |
                Select-Object LocalAddress, LocalPort, OwningProcess)
            if ($Tcp.Count -gt 0) {
                $NetworkLines.Add("TCP:")
                $NetworkLines.Add(($Tcp | Format-Table -AutoSize | Out-String -Width 4096).TrimEnd())
            }
            if ($Udp.Count -gt 0) {
                $NetworkLines.Add("UDP:")
                $NetworkLines.Add(($Udp | Format-Table -AutoSize | Out-String -Width 4096).TrimEnd())
            }
            if ($Tcp.Count -eq 0 -and $Udp.Count -eq 0) {
                $NetworkLines.Add("No TCP or UDP endpoint is owned by this process.")
            }
        }
    }
    $NetworkLines | Out-File -LiteralPath (Join-Path $Work "sensorbridge-network-state.txt") `
        -Encoding utf8 -Width 4096

    Compress-Archive -Path (Join-Path $Work "*") -DestinationPath $Zip -CompressionLevel Optimal -Force
    Write-Host ""
    Write-Host "Created: $Zip" -ForegroundColor Green
    if ($CollectorExitCode -ne 0) {
        Write-Warning "No standard DeepCool root was found; the ZIP contains the collector summary."
    }
} catch {
    Write-Error $_
    exit 2
} finally {
    if (Test-Path -LiteralPath $Work) {
        Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
    }
}

exit 0
