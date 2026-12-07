param([Parameter(Mandatory = $true)][string]$LocalRoot)

$ErrorActionPreference = 'Stop'
$expected = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'WeChatTextExport'))
$target = [IO.Path]::GetFullPath($LocalRoot)
if (-not $target.Equals($expected, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Refusing to remove an unexpected directory'
}
Start-Sleep -Seconds 3
for ($i = 0; $i -lt 20; $i++) {
    if (-not (Test-Path -LiteralPath $target)) { exit 0 }
    $item = Get-Item -LiteralPath $target -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Application root is a link'
    }
    try {
        Remove-Item -LiteralPath $target -Recurse -Force -ErrorAction Stop
        exit 0
    } catch {
        Start-Sleep -Seconds 1
    }
}
throw 'Application directory could not be removed'
