$ErrorActionPreference = "Stop"

$BridgeProcesses = Get-CimInstance Win32_Process -ErrorAction Stop |
    Where-Object {
        $_.Name -in @("python.exe", "pythonw.exe", "py.exe", "pyw.exe") -and
        $_.CommandLine -match "gcc_lconnect_bridge\.bridge"
    }

if (-not $BridgeProcesses) {
    Write-Host "No running SBMD bridge process was found."
    exit 0
}

foreach ($BridgeProcess in $BridgeProcesses) {
    Stop-Process -Id $BridgeProcess.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped SBMD bridge PID $($BridgeProcess.ProcessId)." -ForegroundColor Green
}
