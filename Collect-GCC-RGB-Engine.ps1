$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Work = Join-Path $env:TEMP "SBMD-GCC-RGB-Engine-$Stamp"
$Zip = Join-Path $Root "SBMD-GCC-RGB-Engine-Diagnostics-$Stamp.zip"
$GccRoot = "C:\Program Files\GIGABYTE\Control Center"
$FilesRoot = Join-Path $Work "selected-gcc-files"

New-Item -ItemType Directory -Path $FilesRoot -Force | Out-Null

function Copy-GccFile {
    param([Parameter(Mandatory = $true)][string]$RelativePath)
    $Source = Join-Path $GccRoot $RelativePath
    if (-not (Test-Path -LiteralPath $Source -PathType Leaf)) {
        "MISSING: $Source" | Add-Content -LiteralPath (Join-Path $Work "missing-files.txt") -Encoding utf8
        return
    }
    $Destination = Join-Path $FilesRoot $RelativePath
    $DestinationDir = Split-Path -Parent $Destination
    New-Item -ItemType Directory -Path $DestinationDir -Force | Out-Null
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
}

try {
    @(
        "Lib\GBT_RGB_Sync_Control\GBT_RGB_Sync_Control.dll",
        "Lib\GBT_RGB_Sync_Control\RGB_Sync_Pattern.dll",
        "Lib\GBT_Dynamic_Lighting_Lib_UC\GBT_Dynamic_Lighting_Lib_UC.dll",
        "Lib\MBStorage\Gigabyte.ULightingEffects.dll",
        "Lib\MBStorage\MB.CPNT.Internal.LED.Generic.Corsair.dll",
        "Lib\MBStorage\RGB.NET.Core.dll",
        "Lib\MBStorage\RGB.NET.Devices.Corsair.dll",
        "Lib\MBStorage\CorsairDeviceControlServiceAPI.dll",
        "Lib\MBStorage\GRgbStorage.dll",
        "Lib\COMMDLL\RgbCommon.dll",
        "Lib\COMMDLL\RGBFI.dll",
        "Lib\Download\GBT_Dynamic_Lighting_Lib_UC.GBT_Dynamic_Lighting_Control_ver2.ini",
        "Lib\Download\GBT_RGB_Sync_Control.RGB_Sync_UI_ver2.ini",
        "Lib\Download\GBT_rgbMotherboard_UC.ucRGB_Motherboard_ver2.ini",
        "rgbcfg.xml"
    ) | ForEach-Object { Copy-GccFile -RelativePath $_ }

    Get-CimInstance Win32_OperatingSystem |
        Select-Object Caption, Version, BuildNumber, OSArchitecture |
        Format-List | Out-File (Join-Path $Work "00-system.txt") -Encoding utf8

    Get-CimInstance Win32_Process |
        Where-Object { $_.Name -match "^(GCC|GbtCloudMatrix|CorsairDeviceControlService|iCUE)" } |
        Select-Object Name, ProcessId, ExecutablePath, CommandLine |
        Format-List | Out-File (Join-Path $Work "01-processes.txt") -Encoding utf8

    try {
        Get-Process -Name GCC -ErrorAction Stop | ForEach-Object {
            $_.Modules | Select-Object ModuleName, FileName, FileVersionInfo
        } | Format-List | Out-File (Join-Path $Work "02-gcc-loaded-modules.txt") -Encoding utf8
    } catch {
        $_ | Out-String | Out-File (Join-Path $Work "02-gcc-loaded-modules-error.txt") -Encoding utf8
    }

    Get-ChildItem -LiteralPath (Join-Path $GccRoot "Lib\GBT_RGB_Sync_Control") -File -ErrorAction SilentlyContinue |
        Select-Object FullName, Length, LastWriteTime, VersionInfo |
        Format-Table -AutoSize | Out-File (Join-Path $Work "03-rgb-sync-folder-inventory.txt") -Encoding utf8

    Get-ChildItem -LiteralPath (Join-Path $GccRoot "Lib\MBStorage") -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match "RGB|Corsair|Lighting|LED" } |
        Select-Object FullName, Length, LastWriteTime, VersionInfo |
        Format-Table -AutoSize | Out-File (Join-Path $Work "04-mbstorage-rgb-inventory.txt") -Encoding utf8

    $Metadata = foreach ($File in Get-ChildItem -LiteralPath $FilesRoot -Recurse -File -Filter "*.dll") {
        try {
            $AssemblyName = [System.Reflection.AssemblyName]::GetAssemblyName($File.FullName)
            [pscustomobject]@{
                RelativePath = $File.FullName.Substring($FilesRoot.Length).TrimStart("\")
                Managed = $true
                Name = $AssemblyName.Name
                Version = $AssemblyName.Version.ToString()
                Runtime = $AssemblyName.ProcessorArchitecture.ToString()
            }
        } catch {
            [pscustomobject]@{
                RelativePath = $File.FullName.Substring($FilesRoot.Length).TrimStart("\")
                Managed = $false
                Name = ""
                Version = ""
                Runtime = "native-or-unreadable"
            }
        }
    }
    $Metadata | ConvertTo-Json -Depth 4 |
        Out-File (Join-Path $Work "05-assembly-metadata.json") -Encoding utf8

    Get-ChildItem -LiteralPath $FilesRoot -Recurse -File | ForEach-Object {
        $Hash = Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256
        [pscustomobject]@{
            RelativePath = $_.FullName.Substring($FilesRoot.Length).TrimStart("\")
            Length = $_.Length
            SHA256 = $Hash.Hash
        }
    } | ConvertTo-Json -Depth 4 |
        Out-File (Join-Path $Work "06-selected-file-hashes.json") -Encoding utf8

    try {
        Get-ItemProperty -Path "HKLM:\SOFTWARE\GIGABYTE\Control Center" |
            Format-List | Out-File (Join-Path $Work "07-gcc-versions.txt") -Encoding utf8
        Get-ItemProperty -Path "HKLM:\SOFTWARE\GIGABYTE\GBT_GCC_Lib" |
            Format-List | Out-File (Join-Path $Work "08-gcc-library-registry.txt") -Encoding utf8
        Get-ItemProperty -Path "HKLM:\SOFTWARE\WOW6432Node\GIGABYTE\AppCenter\ApInfo\RGBFusion" |
            Format-List | Out-File (Join-Path $Work "09-rgb-fusion-registry.txt") -Encoding utf8
    } catch {
        $_ | Out-String | Out-File (Join-Path $Work "registry-error.txt") -Encoding utf8
    }

    try {
        [xml]$Xml = Get-Content -LiteralPath (Join-Path $GccRoot "usdata2.xml") -Raw
        $Xml.html.sync_setting.OuterXml |
            Out-File (Join-Path $Work "10-gcc-sync-setting.xml") -Encoding utf8
    } catch {
        $_ | Out-String | Out-File (Join-Path $Work "10-gcc-sync-setting-error.txt") -Encoding utf8
    }

    try {
        [System.IO.Directory]::GetFiles("\\.\pipe\") |
            Where-Object { $_ -match "GBT|RGB|Corsair|iCUE" } |
            Sort-Object | Out-File (Join-Path $Work "11-rgb-named-pipes.txt") -Encoding utf8
    } catch {
        $_ | Out-String | Out-File (Join-Path $Work "11-rgb-named-pipes-error.txt") -Encoding utf8
    }

    @"
SBMD GCC RGB Engine diagnostics v0.2.6

Read-only collection for interoperability analysis. The script did not load,
execute, modify, register or redistribute the selected vendor modules. It only
copied the listed files from the local GCC installation into this diagnostic ZIP.

No command was sent to GCC, iCUE, L-Connect, RGB, LCD, PWM or firmware.
"@ | Out-File (Join-Path $Work "README.txt") -Encoding utf8

    Compress-Archive -Path (Join-Path $Work "*") -DestinationPath $Zip -Force
    Write-Host "Created: $Zip" -ForegroundColor Green
} finally {
    if (Test-Path -LiteralPath $Work) {
        Remove-Item -LiteralPath $Work -Recurse -Force
    }
}
