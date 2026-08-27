$ErrorActionPreference = "Stop"
$StartupFolder = [Environment]::GetFolderPath("Startup")
$ShortcutPath = Join-Path $StartupFolder "SBMD RGB Stack.lnk"

if (Test-Path -LiteralPath $ShortcutPath) {
    Remove-Item -LiteralPath $ShortcutPath -Force
    Write-Host "Automatic RGB startup was removed." -ForegroundColor Green
} else {
    Write-Host "Automatic RGB startup was not installed; nothing was removed."
}
