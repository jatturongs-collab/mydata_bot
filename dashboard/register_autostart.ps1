# Registers the dashboard to start at logon, hidden (no PowerShell window), restart on failure.
# Run once:   powershell -ExecutionPolicy Bypass -File D:\.AI\mydata_bot\dashboard\register_autostart.ps1
# Remove:     Unregister-ScheduledTask -TaskName MyDataDashboard -Confirm:$false
$py  = (Get-Command pythonw.exe).Source
$dir = 'D:\.AI\mydata_bot\dashboard'
$act = New-ScheduledTaskAction -Execute $py -WorkingDirectory $dir `
  -Argument '-X utf8 -m streamlit run streamlit_app.py --server.port=8888 --server.address=127.0.0.1 --server.headless=true'
$trg = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$set = New-ScheduledTaskSettingsSet -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) `
  -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName 'MyDataDashboard' -Action $act -Trigger $trg -Settings $set `
  -Description 'MyData control center on http://127.0.0.1:8888' -Force | Out-Null
Start-ScheduledTask -TaskName 'MyDataDashboard'
Write-Host 'Registered and started. Open http://127.0.0.1:8888'
