param(
    [Parameter(Mandatory = $true)] [string]$ProjectDir,
    [Parameter(Mandatory = $true)] [string]$EnvFile,
    [Parameter(Mandatory = $true)] [string]$WslProjectDir,
    [string]$Distro = "Ubuntu",
    [string]$TaskName = "MSConnect DIA-NN Processor"
)

$ErrorActionPreference = "Stop"
$installer = Join-Path $ProjectDir "ops\install-msconnect-diann-processor.ps1"
if (-not (Test-Path -LiteralPath $installer)) { throw "Processor installer not found: $installer" }
& $installer -ProjectDir $ProjectDir -EnvFile $EnvFile -WslProjectDir $WslProjectDir -Distro $Distro -TaskName $TaskName
exit $LASTEXITCODE
