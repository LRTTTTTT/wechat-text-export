param([Parameter(Mandatory = $true)][string]$Program)

$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'WeChatTextExport'))
$versions = [IO.Path]::GetFullPath((Join-Path $root 'versions'))
$programPath = [IO.Path]::GetFullPath($Program)
if (-not $programPath.StartsWith($versions + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Uninstaller executable is outside the owned versions directory'
}
$taskName = 'WeChatTextExport'
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task) {
    $taskExe = [IO.Path]::GetFullPath($task.Actions[0].Execute)
    if (-not $taskExe.StartsWith($versions + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Refusing to remove an unrelated scheduled task'
    }
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
}
$syncHelper = Join-Path (Split-Path -Parent $programPath) 'sync_task.ps1'
& powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File $syncHelper -Action Remove
if ($LASTEXITCODE -ne 0) { throw 'Bundled Syncthing could not be stopped' }

for ($i = 0; $i -lt 30; $i++) {
    $owned = @(Get-CimInstance Win32_Process -Filter "Name='WeChatTextExport.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($versions + '\', [StringComparison]::OrdinalIgnoreCase) })
    if ($owned.Count -eq 0) { break }
    foreach ($process in $owned) { Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 250
}
if ($owned.Count -gt 0) { throw 'Exporter did not stop' }

$purge = Start-Process -FilePath $programPath -ArgumentList 'purge-keys' -Wait -PassThru -WindowStyle Hidden
if ($purge.ExitCode -ne 0) { throw 'New account key caches could not be removed' }
exit 0
