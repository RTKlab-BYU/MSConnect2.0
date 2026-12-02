param([string]$SearchRoots = "")

$ErrorActionPreference = "SilentlyContinue"
$candidates = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)

foreach ($key in @(
    'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
    'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
    'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*'
)) {
    Get-ItemProperty $key | Where-Object { $_.DisplayName -match 'DIA[- ]?NN' } | ForEach-Object {
        if ($_.InstallLocation) {
            $candidate = Join-Path $_.InstallLocation 'diann.exe'
            if (Test-Path -LiteralPath $candidate) { [void]$candidates.Add((Resolve-Path -LiteralPath $candidate).Path) }
        }
        if ($_.DisplayIcon) {
            $icon = ($_.DisplayIcon -replace ',\s*\d+$', '').Trim('"')
            $cli = Join-Path (Split-Path -Parent $icon) 'diann.exe'
            if (Test-Path -LiteralPath $cli -PathType Leaf) { [void]$candidates.Add((Resolve-Path -LiteralPath $cli).Path) }
        }
    }
}

Get-Command -Name 'diann.exe' -CommandType Application -All | ForEach-Object {
    if ($_.Source -and (Test-Path -LiteralPath $_.Source -PathType Leaf)) {
        [void]$candidates.Add((Resolve-Path -LiteralPath $_.Source).Path)
    }
}

$localPrograms = if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'Programs' } else { $null }
foreach ($root in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $localPrograms, ($SearchRoots -split ';'))) {
    if (-not $root -or -not (Test-Path -LiteralPath $root)) { continue }
    Get-ChildItem -LiteralPath $root -Filter 'diann.exe' -File -Recurse -ErrorAction SilentlyContinue |
        ForEach-Object { [void]$candidates.Add($_.FullName) }
}

$found = foreach ($path in $candidates) {
    $item = Get-Item -LiteralPath $path
    $version = [string]$item.VersionInfo.ProductVersion
    if (-not $version) { $version = [string]$item.VersionInfo.FileVersion }
    if (-not $version) { $version = [string]$item.Directory.Name }
    if ($version -match '(\d+\.\d+(?:\.\d+)?)') {
        [pscustomobject]@{ version = $Matches[1]; executable = $path }
    }
}
$found | ConvertTo-Json -Compress
