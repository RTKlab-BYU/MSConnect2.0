param([Parameter(ValueFromRemainingArguments = $true)][string[]]$ForwardedArgs)

& (Join-Path $PSScriptRoot "run-msconnect-acquisition-agent.ps1") @ForwardedArgs
exit $LASTEXITCODE
