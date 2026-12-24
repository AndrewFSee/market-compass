# Register the weekday evening catch-up in Task Scheduler (\MarketCompass\TickerLakeCatchUp).
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_catchup_task.ps1
#
# Reruns only the breadth and events jobs at 7:15 PM Mon-Fri. They read TickerLake stages (listed_ohlcv;
# econ_calendar + prediction_markets) that TickerLake-Daily (5:30 PM) normally finishes by ~6:05, before the
# 6:15 HubRefresh. On a night Yahoo is slow they finish later (2026-12-23: 6:49 PM, batches ~3x slower all
# evening), and the refresh publishes the previous session's breadth and odds. Both jobs together take ~30 s.
# If the evening refresh still holds data\jobs.lock at 7:15, run_jobs.py exits and this run is skipped.
# Same settings as HubRefresh (S4U, wakes the machine, never overlaps). Output goes to data\logs\jobs.log.
# The trigger is stored without a UTC offset so it follows local time across DST.
# Re-running this script replaces the task.

$hub = Split-Path -Parent $PSScriptRoot
$python = Join-Path $hub ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $python)) { throw "No venv at $python; create it first (see README)" }

$action = New-ScheduledTaskAction -Execute $python -Argument "run_jobs.py --only breadth events" `
    -WorkingDirectory $hub
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At "7:15 PM"
# the cmdlet writes the start in UTC; write the local time itself, with no offset
$trigger.StartBoundary = (Get-Date -Hour 19 -Minute 15 -Second 0).ToString("yyyy-MM-ddTHH:mm:ss")
# no catch-up: the next evening refresh covers a missed run
$settings = New-ScheduledTaskSettingsSet -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType S4U -RunLevel Limited

Register-ScheduledTask -TaskPath "\MarketCompass\" -TaskName "TickerLakeCatchUp" -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Force `
    -Description "market-compass: rerun breadth + events after a late TickerLake run (run_jobs.py --only breadth events). Log: data\logs\jobs.log" | Out-Null

$info = Get-ScheduledTaskInfo -TaskPath "\MarketCompass\" -TaskName "TickerLakeCatchUp"
"Registered \MarketCompass\TickerLakeCatchUp - next run $($info.NextRunTime)"
