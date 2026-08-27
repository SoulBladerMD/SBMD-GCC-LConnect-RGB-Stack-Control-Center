$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Orchestrator = Join-Path $Root "Start-RGB-Stack.ps1"
$StartupFolder = [Environment]::GetFolderPath("Startup")
$ShortcutPath = Join-Path $StartupFolder "SBMD RGB Stack.lnk"
$PowerShellPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"

if (-not (Test-Path -LiteralPath $Orchestrator)) {
    throw "Start-RGB-Stack.ps1 was not found in $Root"
}

$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $PowerShellPath
$Shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Orchestrator`""
$Shortcut.WorkingDirectory = $Root
$Shortcut.WindowStyle = 7
$Shortcut.Description = "Start L-Connect, iCUE, GCC, DeepCool and the SBMD RGB bridge in order"
$Shortcut.Save()

Write-Host "Automatic RGB startup was installed for this Windows user." -ForegroundColor Green
Write-Host "Shortcut: $ShortcutPath"
Write-Host "Keep this extracted folder at its current location: $Root"
