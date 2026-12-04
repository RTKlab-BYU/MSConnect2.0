param([Parameter(ValueFromRemainingArguments = $true)][string[]]$ForwardedArgs)

& (Join-Path $PSScriptRoot "install-msconnect-acquisition-agent.ps1") @ForwardedArgs
exit $LASTEXITCODE
