# Runs elevated from the MuseGpuLimit scheduled task. Reads one number (watts) and applies it
# only when it is inside the range the card itself reports. Must live in an admin-only folder.
$ErrorActionPreference = 'Stop'
$smi = "$env:SystemRoot\System32\nvidia-smi.exe"
$raw = (Get-Content -LiteralPath "$env:ProgramData\MuseRemote\limit.txt" -TotalCount 1).Trim()
if ($raw -notmatch '^\d{2,4}$') { exit 2 }
$range = (& $smi --id=0 --query-gpu=power.min_limit,power.max_limit --format=csv,noheader,nounits).Split(',')
$min = [double]::Parse($range[0].Trim(), [Globalization.CultureInfo]::InvariantCulture)
$max = [double]::Parse($range[1].Trim(), [Globalization.CultureInfo]::InvariantCulture)
$watts = [int]$raw
if ($watts -lt $min -or $watts -gt $max) { exit 3 }
& $smi --id=0 --power-limit=$watts
exit $LASTEXITCODE
