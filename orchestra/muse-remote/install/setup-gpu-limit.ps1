# Run once as administrator (one UAC prompt). Undo: run with -Remove.
param([switch]$Remove)
#Requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'
$app = "$env:ProgramFiles\MuseRemote"
$data = "$env:ProgramData\MuseRemote"
if ($Remove) {
  Unregister-ScheduledTask -TaskName MuseGpuLimit -Confirm:$false
  Remove-Item -LiteralPath $app, $data -Recurse
  exit
}
New-Item -ItemType Directory -Force $app, $data | Out-Null
Copy-Item -LiteralPath "$PSScriptRoot\gpu-limit.ps1" -Destination $app -Force
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
icacls $data /grant "${user}:(OI)(CI)M" | Out-Null
$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" `
  -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$app\gpu-limit.ps1`""
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName MuseGpuLimit -Action $action -Principal $principal -Settings $settings -Force | Out-Null
