# Start the live Deadlock bot when you log in to Windows, with no window.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1            # install
#   powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 -Remove    # uninstall
#
# Runs as you (no admin rights needed), uses pythonw.exe so nothing pops up,
# restarts it if it crashes, and never runs two copies (the bot also refuses
# to start twice). Logs: logs\live.log

param([switch]$Remove)

$ErrorActionPreference = "Stop"
$TaskName = "Deadlock Tracker (live bot)"
$Root = Split-Path -Parent $PSScriptRoot
$Pythonw = Join-Path $Root ".venv\Scripts\pythonw.exe"

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Removed '$TaskName'."
    exit 0
}

if (-not (Test-Path $Pythonw)) { throw "Not found: $Pythonw (create the .venv first, see README)" }
if (-not (Test-Path (Join-Path $Root ".env"))) { throw "No .env with DISCORD_TOKEN in $Root" }

$action = New-ScheduledTaskAction -Execute $Pythonw -Argument "-m deadtrack live" -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 5) `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
    -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "Deadlock patch and meta tracker: live Discord bot" -Force | Out-Null
Write-Output "Installed '$TaskName'. It starts at your next log-in; to start it now:"
Write-Output "  Start-ScheduledTask -TaskName '$TaskName'"
