# The install area on Windows (dot-sourced by run-windows.ps1, on steps.ps1): uv, the core, `hiro service install`,
# Hello's install, its three upgrades and its removal, WhatsApp's install, upgrade and removal, the phones' channel
# refused, a standard user's command, the core's LAN name, and the service's own log read for problems. Each step has
# its time limit; the steps every other one needs (uv, the core, the service) skip the rest of the area when they fail.
# The Sandbox's account is an administrator, so no prompt is asked (the prompt itself is proven on the PC).
$Name = $env:HIRO_FRESH_NAME  # the core's own name, the machine's (machines.py): <name>.local
$hello = 'C:\hiro-test\hello'
$serviceLogs = 'C:\ProgramData\HiroLeague\data\service-logs'
$channels = 'C:\ProgramData\HiroLeague\channels'
$profileTool = 'C:\Windows\ServiceProfiles\hiro\AppData\Roaming\uv\tools\hiro-channel-whatsapp'

function Test-Hello([string]$Want) {
    $json = & hiro extension list --json | Out-String
    $json
    $rows = @((ConvertFrom-Json $json).installs | Where-Object { $_.key -eq 'example.hello' })
    if ($Want -eq 'gone') { return ($rows.Count -eq 0) }
    return ($rows.Count -eq 1 -and $rows[0].version -eq $Want -and $rows[0].running -eq $true)
}
# What the checks read: each runs in a PowerShell of its own (steps.ps1)
$script:CheckVars['Name'] = $Name
$script:CheckVars['serviceLogs'] = $serviceLogs
$script:CheckVars['channels'] = $channels
$script:CheckVars['profileTool'] = $profileTool
$script:CheckFunctions += 'Test-Hello'

# No progress bar: the installer's Expand-Archive draws one in PowerShell 5.1, and with no console under SSH it fails
# ("Access is denied"); the installer then tries its second address, which hung past the limit once. A person's
# terminal has a console, so this is the lab's own setting
Set-Group 'The core'
if (-not (Invoke-Step 'uv' ok '' 600 'powershell -ExecutionPolicy ByPass -c "$ProgressPreference=''SilentlyContinue''; irm https://astral.sh/uv/install.ps1 | iex"')) {
    Skip-Rest "uv didn't install"
}
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"  # every step's process takes it
if (-not (Invoke-Step 'core (uv tool install)' ok '' 3600 "uv tool install --python 3.12 $CoreInstall")) { Skip-Rest "the core didn't install" }
$script:CheckVars['coreVersion'] = $CoreVersion
Test-Check "the core says its packages' version" 60 {
    $tools = (& uv tool dir).Trim()
    (& (Join-Path $tools 'hiroleague\Scripts\python.exe') -c 'import hirocli; print(hirocli.__version__)').Trim() -eq $coreVersion
} | Out-Null
if (-not (Invoke-Step 'service install' ok '' 900 "hiro service install --from `"$CoreWheel`" --name $Name")) {
    Skip-Rest "the service didn't install"
}
if (-not $script:SkipWhy) { Start-Sleep -Seconds 60 }  # a service that fails at start restarts every few seconds in this time
Test-Check 'service still runs after 60 s' 60 {
    $state = (Get-Service hiro).Status
    "state: $state"
    Get-ChildItem $serviceLogs | Select-Object Name, Length | Out-String
    $err = Get-Content (Join-Path $serviceLogs 'hiro.err.log') -ErrorAction SilentlyContinue | Out-String
    $err
    ($state -eq 'Running') -and -not ($err -match 'Traceback|DLL load failed')
} | Out-Null

$env:HIRO_DATA_DIR = 'C:\ProgramData\HiroLeague\data'  # as the steps say: the service's data
Set-Group 'Hello'
Invoke-Step 'Hello 0.1.0 install' ok 'it runs and is paired' 900 "hiro extension install $hello\example_hello-0.1.0-py3-none-any.whl --approve" | Out-Null
Test-Check 'Hello runs 0.1.0' 120 { Test-Hello '0.1.0' } | Out-Null
Invoke-Step 'Hello 0.1.3 (goes back)' fails '' 900 "hiro extension upgrade example.hello $hello\example_hello-0.1.3-py3-none-any.whl" | Out-Null
Test-Check 'Hello back on 0.1.0' 120 { Test-Hello '0.1.0' } | Out-Null
Invoke-Step 'Hello 0.1.2 (stays)' fails '' 900 "hiro extension upgrade example.hello $hello\example_hello-0.1.2-py3-none-any.whl" | Out-Null
Test-Check 'Hello still on 0.1.0' 120 { Test-Hello '0.1.0' } | Out-Null
Invoke-Step 'Hello 0.1.1 (upgrades)' ok '' 900 "hiro extension upgrade example.hello $hello\example_hello-0.1.1-py3-none-any.whl" | Out-Null
Test-Check 'Hello runs 0.1.1' 120 { Test-Hello '0.1.1' } | Out-Null
Invoke-Step 'Hello remove --purge' ok 'Removed' 600 'hiro extension remove example.hello --purge --yes' | Out-Null
Test-Check 'Hello gone' 120 { Test-Hello 'gone' } | Out-Null

Set-Group 'The channels'
Invoke-Step 'WhatsApp install' ok 'Installed' 1800 'hiro extension install whatsapp' | Out-Null
# The service's channels live in the Hiro home, never in its account's profile (ServiceProfiles), on its own Python
Test-Check 'WhatsApp is in the Hiro home' 60 {
    Get-ChildItem (Join-Path $channels 'bin') -ErrorAction SilentlyContinue | Select-Object Name | Out-String
    $cfg = Get-Content (Join-Path $channels 'tools\hiro-channel-whatsapp\pyvenv.cfg') -ErrorAction SilentlyContinue | Out-String
    $cfg
    (Test-Path (Join-Path $channels 'bin\hiro-channel-whatsapp.exe')) -and -not (Test-Path $profileTool) -and
        ($cfg -match [regex]::Escape('home = C:\ProgramData\HiroLeague\python'))
} | Out-Null
Invoke-Step 'WhatsApp upgrade' ok 'Upgraded' 1800 'hiro extension upgrade whatsapp' | Out-Null
Invoke-Step 'WhatsApp remove' ok 'Removed' 600 'hiro extension remove whatsapp' | Out-Null
Test-Check 'WhatsApp left the Hiro home' 60 { -not (Test-Path (Join-Path $channels 'tools\hiro-channel-whatsapp')) } | Out-Null
Invoke-Step 'devices refused' fails 'comes with the core' 300 'hiro extension install devices' | Out-Null

# A standard user's terminal on the service's data: told to run as an administrator (a test account of this
# throwaway machine, its password made here and never kept)
Set-Group 'A standard user'
Test-Check 'a standard user is told to be an administrator' 300 {
    $release = Get-ChildItem 'C:\ProgramData\HiroLeague\releases' | Sort-Object Name | Select-Object -Last 1
    $plain = [Guid]::NewGuid().ToString('N') + 'Aa1!'
    # New-LocalUser asks nothing: `net user /add` asks yes or no for a password past 14 characters, the answer
    # defaulted to no, and the account was never made ("The user name or password is incorrect")
    New-LocalUser -Name freshperson -Password (ConvertTo-SecureString $plain -AsPlainText -Force) -AccountNeverExpires | Out-Null
    Add-LocalGroupMember -SID 'S-1-5-32-545' -Member freshperson  # Users: a standard person, who may sign in
    # Its output goes to a folder the standard user may write (not the results folder)
    $userOut = 'C:\Users\Public\fresh-user.out'
    $userLine = "set HIRO_DATA_DIR=C:\ProgramData\HiroLeague\data&& `"$($release.FullName)\bin\hiro.exe`" extension list > $userOut 2>&1"
    "> (as freshperson) $userLine"
    # Started by the Task Scheduler as that user: Start-Process -Credential from an SSH session dies before it
    # starts (0xC0000142, no desktop of its own). A task logs on as a batch job, a right a standard user lacks:
    # given to this account alone; it is no administrator's right
    $sid = (Get-LocalUser freshperson).SID.Value
    $inf = Join-Path $env:TEMP 'fresh-batch.inf'
    secedit.exe /export /cfg $inf /areas USER_RIGHTS | Out-Null
    $rights = Get-Content $inf
    if ($rights -match '^SeBatchLogonRight = ') {
        $rights = $rights -replace '^SeBatchLogonRight = (.*)$', "SeBatchLogonRight = `$1,*$sid"
    } else {
        $rights = $rights -replace '^\[Privilege Rights\]$', "[Privilege Rights]`r`nSeBatchLogonRight = *$sid"
    }
    Set-Content $inf $rights -Encoding Unicode
    secedit.exe /configure /db (Join-Path $env:TEMP 'fresh-batch.sdb') /cfg $inf /areas USER_RIGHTS /quiet | Out-Null
    $action = New-ScheduledTaskAction -Execute $env:ComSpec -Argument "/d /s /c `"$userLine`"" -WorkingDirectory C:\
    Register-ScheduledTask -TaskName fresh-user -Action $action -User freshperson -Password $plain -RunLevel Limited | Out-Null
    Start-ScheduledTask -TaskName fresh-user
    # 267011: not run yet. The exit code goes in the log too: a run that said nothing left an empty log
    $deadline = (Get-Date).AddSeconds(120)
    do {
        Start-Sleep 1
        $info = Get-ScheduledTaskInfo -TaskName fresh-user
    } while (($info.LastTaskResult -eq 267011 -or (Get-ScheduledTask -TaskName fresh-user).State -ne 'Ready') -and
        (Get-Date) -lt $deadline)
    "exit $($info.LastTaskResult)"
    Unregister-ScheduledTask -TaskName fresh-user -Confirm:$false
    $text = Get-Content $userOut -ErrorAction SilentlyContinue | Out-String
    $text
    # Its words wrap at the console's width ("administrator" and "terminal" on two lines): matched with the lines joined
    (($text -replace '\s+', ' ') -match 'administrator terminal')
} | Out-Null

Set-Group 'The LAN name'
Test-Check 'core announces its address' 120 { $out = & hiro logs search 'announcing on' --json | Out-String; $out; $out -match 'announcing on' } | Out-Null
Test-Check "$Name.local resolves" 60 { $a = Resolve-DnsName "$Name.local" -Type A -ErrorAction Stop; $a | Out-String; [bool]$a } | Out-Null
Test-Check "front door answers $Name.local" 60 {
    try {
        $r = Invoke-WebRequest "http://127.0.0.1/" -Headers @{ Host = "$Name.local" } -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 20
        $code = [int]$r.StatusCode
    } catch [System.Net.WebException] {
        $code = [int]$_.Exception.Response.StatusCode
    }
    "HTTP $code"
    ($code -ge 200 -and $code -lt 400)
} | Out-Null
Set-Group 'The logs'
# read_logs.py judges both: anything the run didn't cause on purpose fails (uv's Python, the one the core runs on)
$readLogs = 'uv run --no-project --python 3.12 python C:\hiro-test\read_logs.py'
Invoke-Step 'problems in the logs' ok '' 300 "hiro logs problems --since 2h --json | $readLogs problems" | Out-Null
Invoke-Step 'service log has no error' ok '' 300 "type `"$serviceLogs\hiro.err.log`" | $readLogs service" | Out-Null
