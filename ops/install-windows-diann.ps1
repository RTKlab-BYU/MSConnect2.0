param(
    [ValidateSet("2.7.0")]
    [string]$Version = "2.7.0"
)

$ErrorActionPreference = "Stop"
$assetUrl = "https://github.com/vdemichev/DiaNN/releases/download/2.0/DIA-NN-2.7.0-Academia.msi"
$expectedSha256 = "649b064713b009d5cf8c6bc7f8052729c89cf635130bd1fd1e7e4acc139dcddf"
$downloadPath = Join-Path $env:TEMP "DIA-NN-2.7.0-Academia.msi"

Write-Host "Downloading the official DIA-NN $Version Academia Windows installer."
Invoke-WebRequest -Uri $assetUrl -OutFile $downloadPath -UseBasicParsing
$actualSha256 = (Get-FileHash -LiteralPath $downloadPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actualSha256 -ne $expectedSha256) {
    Remove-Item -LiteralPath $downloadPath -Force -ErrorAction SilentlyContinue
    throw "DIA-NN installer checksum mismatch. Expected $expectedSha256; received $actualSha256."
}

Write-Host "Checksum verified. Windows may ask an administrator to approve the install."
$arguments = "/i `"$downloadPath`" /qn /norestart"
$installer = Start-Process -FilePath "msiexec.exe" -ArgumentList $arguments -Verb RunAs -Wait -PassThru
Remove-Item -LiteralPath $downloadPath -Force -ErrorAction SilentlyContinue
if ($installer.ExitCode -notin @(0, 3010)) {
    throw "DIA-NN MSI installation failed with exit code $($installer.ExitCode)."
}
Write-Host "DIA-NN $Version Academia installed. The processor setup will now discover its command-line executable."
