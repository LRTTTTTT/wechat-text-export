param([ValidateSet('Install', 'Stop', 'Remove')][string]$Action = 'Install')

$ErrorActionPreference = 'Stop'
$taskName = 'WeChatTextExportSync'
$root = Join-Path $env:LOCALAPPDATA 'WeChatTextExport'
$program = Join-Path $root 'syncthing\bin\syncthing.exe'
$homeDir = Join-Path $root 'syncthing\home'
$logPath = Join-Path $root 'syncthing.log'
trap {
    try {
        New-Item -ItemType Directory -Path $root -Force | Out-Null
        Add-Content -LiteralPath (Join-Path $root 'install.log') -Encoding UTF8 -Value `
            ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' sync_task_failed error=' + $_.Exception.GetType().Name)
    } catch { }
    exit 1
}

function Stop-OwnedSync {
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($task) {
        $taskExe = [IO.Path]::GetFullPath($task.Actions[0].Execute)
        if (-not $taskExe.Equals($program, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Refusing to stop an unrelated sync task'
        }
        Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    }
    for ($i = 0; $i -lt 30; $i++) {
        $owned = @(Get-CimInstance Win32_Process -Filter "Name='syncthing.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.ExecutablePath -and $_.ExecutablePath.Equals($program, [StringComparison]::OrdinalIgnoreCase) })
        if ($owned.Count -eq 0) { return }
        foreach ($process in $owned) { Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Milliseconds 250
    }
    throw 'Bundled Syncthing did not stop'
}

if ($Action -eq 'Stop' -or $Action -eq 'Remove') {
    Stop-OwnedSync
    if ($Action -eq 'Remove' -and (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)) {
        Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $program -PathType Leaf)) { throw 'Bundled Syncthing is missing' }
if (-not (Test-Path -LiteralPath (Join-Path $homeDir 'config.xml') -PathType Leaf)) {
    throw 'Bundled Syncthing is not configured'
}
Stop-OwnedSync
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$arguments = 'serve --home "' + $homeDir + '" --no-console --no-browser --no-upgrade --log-file "' +
    $logPath + '" --log-level WARN --log-max-size 1048576 --log-max-old-files 3'
$taskAction = New-ScheduledTaskAction -Execute $program -Argument $arguments -WorkingDirectory (Split-Path -Parent $program)
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $taskName -Action $taskAction -Trigger $trigger `
    -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
[xml]$config = Get-Content -LiteralPath (Join-Path $homeDir 'config.xml') -Raw -Encoding UTF8
$guiAddress = [string]$config.configuration.gui.address
$apiKey = [string]$config.configuration.gui.apikey
if (-not $guiAddress.StartsWith('127.0.0.1:') -or -not $apiKey) { throw 'Unsafe management address' }
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    $owned = @(Get-CimInstance Win32_Process -Filter "Name='syncthing.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.ExecutablePath -and $_.ExecutablePath.Equals($program, [StringComparison]::OrdinalIgnoreCase) })
    if ($owned.Count -gt 0 -and (Get-ScheduledTask -TaskName $taskName).State -eq 'Running') {
        try {
            $status = Invoke-RestMethod -Uri ('http://' + $guiAddress + '/rest/system/status') `
                -Headers @{ 'X-API-Key' = $apiKey } -TimeoutSec 2
            if ($status.myID) { exit 0 }
        } catch { }
    }
}
throw 'Bundled Syncthing did not start'
