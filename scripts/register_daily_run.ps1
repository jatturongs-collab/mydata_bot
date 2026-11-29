# Registers the scheduled fetch: daily_run.py every day at 09:00 and 18:00, hidden, actor SCHEDULED, log in logs\daily_run\.
# A missed run (PC asleep) starts as soon as possible (-StartWhenAvailable); a run that hangs is stopped after 6 hours.
# Run once:   powershell -ExecutionPolicy Bypass -File D:\.AI\mydata_bot\scripts\register_daily_run.ps1
# Remove:     Unregister-ScheduledTask -TaskName 'MyData daily 0900','MyData daily 1800' -Confirm:$false
$py  = (Get-Command pythonw.exe).Source
$dir = 'D:\.AI\mydata_bot\scripts'
$act = New-ScheduledTaskAction -Execute $py -WorkingDirectory $dir -Argument '-X utf8 daily_run.py --log --actor SCHEDULED'
$set = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Hours 6) -StartWhenAvailable `
  -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
foreach ($t in @(@{Name = 'MyData daily 0900'; At = '09:00'}, @{Name = 'MyData daily 1800'; At = '18:00'})) {
  $trg = New-ScheduledTaskTrigger -Daily -At $t.At
  Register-ScheduledTask -TaskName $t.Name -Action $act -Trigger $trg -Settings $set `
    -Description "MyData scheduled fetch ($($t.At)): fetch_sync, SET news, ThaiVI, broker consensus, IR dry run, index" -Force | Out-Null
}
Get-ScheduledTask -TaskName 'MyData daily*' | ForEach-Object { "{0}  next run {1}" -f $_.TaskName, ($_ | Get-ScheduledTaskInfo).NextRunTime }
