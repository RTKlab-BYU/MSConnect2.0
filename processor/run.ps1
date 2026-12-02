param(
    [Parameter(Mandatory = $true)] [string]$ProjectDir,
    [Parameter(Mandatory = $true)] [string]$EnvFile,
    [Parameter(Mandatory = $true)] [string]$WslProjectDir,
    [string]$Distro = "Ubuntu",
    [ValidateSet("check", "run", "once", "discover")] [string]$Action = "run"
)

$ErrorActionPreference = "Stop"
$runner = Join-Path $ProjectDir "ops\run-msconnect-diann-processor.ps1"
if (-not (Test-Path -LiteralPath $runner)) { throw "Processor runner not found: $runner" }
& $runner -ProjectDir $ProjectDir -EnvFile $EnvFile -WslProjectDir $WslProjectDir -Distro $Distro -Action $Action
exit $LASTEXITCODE
