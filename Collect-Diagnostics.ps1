$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Work = Join-Path $env:TEMP "SBMD-Bridge-v0.3.7-$Stamp"
$Zip = Join-Path $Root "SBMD-Bridge-v0.3.7-Diagnostics-$Stamp.zip"
New-Item -ItemType Directory -Path $Work -Force | Out-Null

try {
    $env:PYTHONPATH = Join-Path $Root "src"
    $Python = Get-Command py -ErrorAction SilentlyContinue
    if ($Python) {
        & py -3 -m gcc_lconnect_bridge.bridge --config (Join-Path $Root "config.json") --self-test *>&1 |
            Out-File -FilePath (Join-Path $Work "self-test.txt") -Encoding utf8
        & py -3 -m gcc_lconnect_bridge.mystique_usb --probe *>&1 |
            Out-File -FilePath (Join-Path $Work "mystique-winusb-probe.txt") -Encoding utf8
    } else {
        & python -m gcc_lconnect_bridge.bridge --config (Join-Path $Root "config.json") --self-test *>&1 |
            Out-File -FilePath (Join-Path $Work "self-test.txt") -Encoding utf8
        & python -m gcc_lconnect_bridge.mystique_usb --probe *>&1 |
            Out-File -FilePath (Join-Path $Work "mystique-winusb-probe.txt") -Encoding utf8
    }

    try {
        $Response = Invoke-WebRequest -UseBasicParsing -Method Post -Uri "http://127.0.0.1:11021/?action=SyncControllerList" -Body "" -TimeoutSec 5
        $Response.Content | Out-File -FilePath (Join-Path $Work "controller-list.json") -Encoding utf8
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "controller-list-error.txt") -Encoding utf8
    }

    $GccPath = "C:\Program Files\GIGABYTE\Control Center\usdata2.xml"
    try {
        [xml]$Xml = Get-Content -LiteralPath $GccPath -Raw
        $Xml.html.sync_setting.OuterXml |
            Out-File -FilePath (Join-Path $Work "gcc-sync-setting.xml") -Encoding utf8
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "gcc-state-error.txt") -Encoding utf8
    }

    Copy-Item -LiteralPath (Join-Path $Root "config.json") -Destination $Work -Force
    $Log = Join-Path $env:LOCALAPPDATA "SBMD-GCC-LConnect-Bridge\bridge.log"
    if (Test-Path -LiteralPath $Log) {
        Copy-Item -LiteralPath $Log -Destination $Work -Force
    }

    $StartupLog = Join-Path $env:LOCALAPPDATA "SBMD-GCC-LConnect-Bridge\startup.log"
    if (Test-Path -LiteralPath $StartupLog) {
        Copy-Item -LiteralPath $StartupLog -Destination $Work -Force
    }
    $RepairLog = Join-Path $env:LOCALAPPDATA "SBMD-GCC-LConnect-Bridge\deepcool-repair.log"
    if (Test-Path -LiteralPath $RepairLog) {
        Copy-Item -LiteralPath $RepairLog -Destination $Work -Force
    }
    $MystiqueTestLog = Join-Path $env:LOCALAPPDATA "SBMD-GCC-LConnect-Bridge\mystique-direct-test.log"
    if (Test-Path -LiteralPath $MystiqueTestLog) {
        Copy-Item -LiteralPath $MystiqueTestLog -Destination $Work -Force
    }
    $StartupConfig = Join-Path $Root "startup-config.json"
    if (Test-Path -LiteralPath $StartupConfig) {
        Copy-Item -LiteralPath $StartupConfig -Destination $Work -Force
    }

    try {
        $InterestingProcesses = Get-CimInstance Win32_Process -ErrorAction Stop |
            Where-Object {
                $_.Name -in @(
                    "L-Connect 3.exe", "iCUE.exe", "GCC.exe", "DeepCool.exe",
                    "DeepCoolDisplayService.exe", "SensorBridgeServer.exe",
                    "python.exe", "pythonw.exe", "py.exe", "pyw.exe"
                )
            } |
            Select-Object Name, ProcessId, ParentProcessId, CreationDate, ExecutablePath, CommandLine
        $InterestingProcesses | Format-List | Out-File `
            -FilePath (Join-Path $Work "rgb-processes.txt") -Encoding utf8 -Width 4096
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "rgb-processes-error.txt") -Encoding utf8
    }

    try {
        $ServiceNames = @(
            "LConnectService", "LConnectServiceWatcher",
            "CorsairCpuIdService", "CorsairDeviceControlService",
            "CorsairDeviceListerService", "iCUEUpdateService",
            "Deep Cool Display Service", "Deep Cool Helper Service"
        )
        Get-CimInstance Win32_Service -ErrorAction Stop |
            Where-Object { $_.Name -in $ServiceNames -or $_.DisplayName -in $ServiceNames } |
            Select-Object Name, DisplayName, State, StartMode, StartName, ProcessId, PathName, ExitCode |
            Format-List | Out-File -FilePath (Join-Path $Work "rgb-services.txt") `
                -Encoding utf8 -Width 4096
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "rgb-services-error.txt") -Encoding utf8
    }

    try {
        $ServiceConfigPath = Join-Path $Work "deepcool-service-config.txt"
        foreach ($ServiceName in @("Deep Cool Helper Service", "Deep Cool Display Service")) {
            "===== sc.exe qc $ServiceName =====" |
                Add-Content -LiteralPath $ServiceConfigPath -Encoding utf8
            & sc.exe qc $ServiceName 2>&1 |
                Add-Content -LiteralPath $ServiceConfigPath -Encoding utf8
            "===== sc.exe qfailure $ServiceName =====" |
                Add-Content -LiteralPath $ServiceConfigPath -Encoding utf8
            & sc.exe qfailure $ServiceName 2>&1 |
                Add-Content -LiteralPath $ServiceConfigPath -Encoding utf8
        }
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "deepcool-service-config-error.txt") -Encoding utf8
    }

    try {
        $StartupFolder = [Environment]::GetFolderPath("Startup")
        $ShortcutPath = Join-Path $StartupFolder "SBMD RGB Stack.lnk"
        @(
            "Startup folder: $StartupFolder",
            "SBMD shortcut exists: $(Test-Path -LiteralPath $ShortcutPath)",
            "Package root: $Root"
        ) | Out-File -FilePath (Join-Path $Work "startup-registration.txt") -Encoding utf8
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "startup-registration-error.txt") -Encoding utf8
    }

    try {
        Get-CimInstance Win32_PnPEntity -ErrorAction Stop |
            Where-Object {
                $_.PNPClass -in @("USB", "HIDClass") -or
                $_.Name -match "DeepCool|MYSTIQUE" -or
                $_.Manufacturer -match "DeepCool"
            } |
            Select-Object Status, PNPClass, Name, Manufacturer, DeviceID, Service |
            Sort-Object PNPClass, Name |
            Format-Table -AutoSize | Out-File -FilePath (Join-Path $Work "usb-hid-devices.txt") `
                -Encoding utf8 -Width 4096
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "usb-hid-devices-error.txt") -Encoding utf8
    }

    try {
        $MystiqueDevices = @(Get-PnpDevice -PresentOnly -ErrorAction Stop |
            Where-Object { $_.InstanceId -like "USB\VID_3633&PID_0009\*" })
        if ($MystiqueDevices.Count -eq 1) {
            $MystiqueId = [string]$MystiqueDevices[0].InstanceId
            $PnpSnapshotPath = Join-Path $Work "mystique-pnputil-snapshot.txt"
            & pnputil.exe /enum-devices /instanceid $MystiqueId /relations /services `
                /stack /drivers /interfaces /properties /resources 2>&1 |
                Out-File -FilePath $PnpSnapshotPath -Encoding utf8 -Width 4096

            Get-PnpDeviceProperty -InstanceId $MystiqueId -ErrorAction SilentlyContinue |
                Select-Object KeyName, Type, Data |
                Format-List | Out-File -FilePath (Join-Path $Work "mystique-pnp-properties.txt") `
                    -Encoding utf8 -Width 4096

            Get-CimInstance Win32_PnPSignedDriver -ErrorAction SilentlyContinue |
                Where-Object { $_.DeviceID -eq $MystiqueId } |
                Select-Object DeviceName, DeviceID, DriverProviderName, DriverVersion,
                    DriverDate, InfName, IsSigned, Manufacturer |
                Format-List | Out-File -FilePath (Join-Path $Work "mystique-driver.txt") `
                    -Encoding utf8 -Width 4096

            $ParentRows = @()
            $CurrentId = $MystiqueId
            for ($Depth = 0; $Depth -lt 10 -and $CurrentId; $Depth++) {
                $CurrentDevice = Get-PnpDevice -InstanceId $CurrentId -ErrorAction SilentlyContinue
                $ParentRows += [pscustomobject]@{
                    Depth = $Depth
                    Status = $CurrentDevice.Status
                    Class = $CurrentDevice.Class
                    FriendlyName = $CurrentDevice.FriendlyName
                    InstanceId = $CurrentId
                }
                $ParentProperty = Get-PnpDeviceProperty -InstanceId $CurrentId `
                    -KeyName "DEVPKEY_Device_Parent" -ErrorAction SilentlyContinue
                $NextParent = [string]$ParentProperty.Data
                if ([string]::IsNullOrWhiteSpace($NextParent) -or $NextParent -eq $CurrentId) {
                    break
                }
                $CurrentId = $NextParent
            }
            $ParentRows | Format-List |
                Out-File -FilePath (Join-Path $Work "mystique-parent-chain.txt") `
                    -Encoding utf8 -Width 4096
        } else {
            "Expected one present MYSTIQUE device, found $($MystiqueDevices.Count)." |
                Out-File -FilePath (Join-Path $Work "mystique-pnp-error.txt") -Encoding utf8
        }
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "mystique-pnp-error.txt") -Encoding utf8
    }

    try {
        $DeepCoolPids = @(Get-Process -Name "DeepCool", "DeepCoolDisplayService", "SensorBridgeServer" `
            -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
        if ($DeepCoolPids.Count -gt 0) {
            Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
                Where-Object { $_.OwningProcess -in $DeepCoolPids } |
                Select-Object LocalAddress, LocalPort, State, OwningProcess |
                Format-Table -AutoSize | Out-File `
                    -FilePath (Join-Path $Work "deepcool-listening-ports.txt") -Encoding utf8
        }
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "deepcool-listening-ports-error.txt") -Encoding utf8
    }

    try {
        $Since = (Get-Date).AddHours(-6)
        Get-WinEvent -FilterHashtable @{ LogName = "System"; StartTime = $Since } -ErrorAction Stop |
            Where-Object {
                $_.ProviderName -eq "Service Control Manager" -and
                $_.Message -match "Deep Cool|DeepCool|SensorBridge"
            } |
            Select-Object TimeCreated, Id, LevelDisplayName, ProviderName, Message |
            Format-List | Out-File -FilePath (Join-Path $Work "deepcool-system-events.txt") `
                -Encoding utf8 -Width 4096
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "deepcool-system-events-error.txt") -Encoding utf8
    }

    try {
        $UsbEventPath = Join-Path $Work "mystique-usb-events.txt"
        $UsbLogs = @(
            "System",
            "Microsoft-Windows-DriverFrameworks-UserMode/Operational",
            "Microsoft-Windows-USB-USBHUB3/Operational",
            "Microsoft-Windows-Kernel-PnP/Configuration"
        )
        $UsbSince = (Get-Date).AddHours(-12)
        foreach ($UsbLog in $UsbLogs) {
            $LogInfo = Get-WinEvent -ListLog $UsbLog -ErrorAction SilentlyContinue
            if (-not $LogInfo -or -not $LogInfo.IsEnabled) { continue }
            Get-WinEvent -FilterHashtable @{ LogName = $UsbLog; StartTime = $UsbSince } `
                -ErrorAction SilentlyContinue |
                Where-Object {
                    $_.Message -match "VID_3633|PID_0009|MYSTIQUE|00730045383730005031514E"
                } |
                Select-Object TimeCreated, LogName, Id, LevelDisplayName, ProviderName, Message |
                Format-List | Add-Content -LiteralPath $UsbEventPath -Encoding utf8
        }
        if (-not (Test-Path -LiteralPath $UsbEventPath)) {
            "No matching enabled-log USB/PnP events were found in the last 12 hours." |
                Out-File -FilePath $UsbEventPath -Encoding utf8
        }
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "mystique-usb-events-error.txt") -Encoding utf8
    }

    $DeepCoolLogRoots = @(
        (Join-Path $env:APPDATA "DeepCool"),
        (Join-Path $env:LOCALAPPDATA "DeepCool"),
        "C:\ProgramData\DeepCool",
        "C:\DeepCool\logs"
    )
    $DeepCoolTail = Join-Path $Work "deepcool-logs-tail.txt"
    foreach ($LogRoot in $DeepCoolLogRoots) {
        if (-not (Test-Path -LiteralPath $LogRoot)) { continue }
        "===== $LogRoot =====" | Add-Content -LiteralPath $DeepCoolTail -Encoding utf8
        Get-ChildItem -LiteralPath $LogRoot -File -Recurse -ErrorAction SilentlyContinue |
            Where-Object { $_.Extension -in @(".log", ".txt") } |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 8 |
            ForEach-Object {
                "--- $($_.FullName) [$($_.LastWriteTime)] ---" |
                    Add-Content -LiteralPath $DeepCoolTail -Encoding utf8
                Get-Content -LiteralPath $_.FullName -Tail 400 -ErrorAction SilentlyContinue |
                    Add-Content -LiteralPath $DeepCoolTail -Encoding utf8
            }
    }

    try {
        $DeepCoolMainLog = Join-Path $env:APPDATA "DeepCool\logs\main.log"
        $HealthSummary = Join-Path $Work "deepcool-health-summary.txt"
        if (Test-Path -LiteralPath $DeepCoolMainLog) {
            $RecentMainLog = @(Get-Content -LiteralPath $DeepCoolMainLog -Tail 5000 `
                -ErrorAction Stop)
            $UpdateFailures = @($RecentMainLog | Where-Object {
                $_ -match "winusb device update fail"
            })
            $InitFailures = @($RecentMainLog | Where-Object {
                $_ -match "winusb device\[MYSTIQUE\] init failed"
            })
            @(
                "DeepCool main.log: $DeepCoolMainLog",
                "Last write: $((Get-Item -LiteralPath $DeepCoolMainLog).LastWriteTime)",
                "Recent lines analyzed: $($RecentMainLog.Count)",
                "Recent WinUSB update failures: $($UpdateFailures.Count)",
                "Recent MYSTIQUE init failures: $($InitFailures.Count)",
                "",
                "Last 40 USB-related lines:"
            ) | Out-File -FilePath $HealthSummary -Encoding utf8
            $RecentMainLog | Where-Object {
                $_ -match "winusb|MYSTIQUE|service-ready|NamedPipe init|Connection established"
            } | Select-Object -Last 40 | Add-Content -LiteralPath $HealthSummary -Encoding utf8
        } else {
            "DeepCool main.log was not found." |
                Out-File -FilePath $HealthSummary -Encoding utf8
        }
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "deepcool-health-summary-error.txt") -Encoding utf8
    }

    try {
        $DeepCoolBinaries = @(
            "C:\DeepCool\DeepCool.exe",
            "C:\DeepCool\resources\service\x64\DeepCoolDisplayService.exe",
            "C:\DeepCool\resources\service\x64\SensorBridgeServer.exe"
        )
        $DeepCoolVersionRows = foreach ($Binary in $DeepCoolBinaries) {
            if (-not (Test-Path -LiteralPath $Binary)) { continue }
            $Item = Get-Item -LiteralPath $Binary
            [pscustomobject]@{
                Path = $Binary
                FileVersion = $Item.VersionInfo.FileVersion
                ProductVersion = $Item.VersionInfo.ProductVersion
                LastWriteTime = $Item.LastWriteTime
                Length = $Item.Length
            }
        }
        $DeepCoolVersionRows | Format-List |
            Out-File -FilePath (Join-Path $Work "deepcool-binary-versions.txt") `
            -Encoding utf8 -Width 4096
    } catch {
        $_ | Out-String | Out-File -FilePath (Join-Path $Work "deepcool-binary-versions-error.txt") -Encoding utf8
    }

    $CaptureDir = Join-Path $env:LOCALAPPDATA "SBMD-GCC-LConnect-Bridge\captures"
    if (Test-Path -LiteralPath $CaptureDir) {
        $Captures = Get-ChildItem -LiteralPath $CaptureDir -File -Filter "icue-gcc-sync-*.jsonl" |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 2
        foreach ($Capture in $Captures) {
            Copy-Item -LiteralPath $Capture.FullName -Destination $Work -Force
            $Summary = Join-Path $Capture.DirectoryName ($Capture.BaseName + ".summary.json")
            if (Test-Path -LiteralPath $Summary) {
                Copy-Item -LiteralPath $Summary -Destination $Work -Force
            }
        }
        Get-ChildItem -LiteralPath $CaptureDir -File -Filter "icue-gcc-sync-*.summary.json" |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 2 |
            Copy-Item -Destination $Work -Force
    }

    $VendorLogDir = "C:\ProgramData\Lian-Li\L-Connect 3\logs"
    if (Test-Path -LiteralPath $VendorLogDir) {
        $ServiceLogs = Get-ChildItem -LiteralPath $VendorLogDir -File -Filter "L-Connect-Service-*.log" |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 3
        $LWirelessMatches = foreach ($ServiceLog in $ServiceLogs) {
            Select-String -LiteralPath $ServiceLog.FullName -Pattern @(
                "[LWireless]",
                "handleFanLightingSetting",
                "handleFanMergeLightingSetting",
                "setFanLightingConfig",
                "Set lighting#",
                "SetLightEffect",
                "SetOpenRgbUIEffect"
            ) -SimpleMatch -ErrorAction SilentlyContinue
        }
        $LWirelessMatches | ForEach-Object { $_.Line } |
            Out-File -FilePath (Join-Path $Work "lconnect-service-lwireless.log") -Encoding utf8

        $Slv3Log = Join-Path $VendorLogDir "Slv3.log"
        if (Test-Path -LiteralPath $Slv3Log) {
            Get-Content -LiteralPath $Slv3Log -Tail 500 -ErrorAction SilentlyContinue |
                Out-File -FilePath (Join-Path $Work "slv3-tail.log") -Encoding utf8
        }
    }

    Compress-Archive -Path (Join-Path $Work "*") -DestinationPath $Zip -Force
    Write-Host "Created: $Zip" -ForegroundColor Green
} finally {
    if (Test-Path -LiteralPath $Work) {
        Remove-Item -LiteralPath $Work -Recurse -Force
    }
}
