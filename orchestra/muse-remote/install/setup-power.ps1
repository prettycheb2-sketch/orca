# Run once as administrator. Lets the remote answer after a cold boot, before anyone signs in:
# keeps Tailscale connected without a session and starts the remote at boot as the current user.
# Undo: run with -Remove.
param([Parameter(Mandatory)][string]$Python, [switch]$Remove)
#Requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'
$tailscale = "$env:ProgramFiles\Tailscale\tailscale.exe"
if ($Remove) {
  & $tailscale set --unattended=false
  Unregister-ScheduledTask -TaskName MuseRemoteBoot -Confirm:$false
  exit
}
if (-not (Test-Path -LiteralPath $Python)) { throw "Python not found: $Python" }
$app = Split-Path -Parent $PSScriptRoot
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
& $tailscale set --unattended=true
if ($LASTEXITCODE) { throw 'tailscale set failed' }
$action = New-ScheduledTaskAction -Execute $Python -Argument "-X utf8 `"$app\muse_remote.py`"" -WorkingDirectory $app
$trigger = New-ScheduledTaskTrigger -AtStartup
# S4U: runs as this user without storing a password. Limited: no administrator rights.
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName MuseRemoteBoot -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
