# The install area on Windows (dot-sourced by run-windows.ps1, on steps.ps1): uv, the core, `hiro service install`,
# Hello's install, its three upgrades and its removal, WhatsApp's install, upgrade and removal, the phones' channel
# refused, a standard user's commands, the core's LAN name, the service's own log read for problems, then what every
# system checks once the service runs (as checks.sh on Linux and the Mac: the control port, changes through the core
# and by themselves, a setting kept, a part that keeps stopping). Each step has its time limit; the steps every other
# one needs (uv, the core, the service) skip the rest of the area when they fail.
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
    # The service manager's own word, with its exit code (1067: a crash, and a restart due): a check that read
    # "running": false once kept nothing to say why
    & sc.exe queryex hiro-example-hello | Out-String
    return ($rows.Count -eq 1 -and $rows[0].version -eq $Want -and $rows[0].running -eq $true)
}
# What the checks read: each runs in a PowerShell of its own (steps.ps1)
$script:CheckVars['Name'] = $Name
$script:CheckVars['serviceLogs'] = $serviceLogs
$script:CheckVars['channels'] = $channels
$script:CheckVars['profileTool'] = $profileTool
$script:CheckFunctions += 'Test-Hello'

# What the checks read of the install: state.py, with the core's own Python (the token read and sent there, never a
# command's argument). Its words go to the log; the last output is whether it held
function Invoke-State {
    $py = Join-Path (& uv tool dir | Out-String).Trim() 'hiroleague\Scripts\python.exe'
    $out = & $py $statePy @args 2>&1 | Out-String
    Write-Host "> state.py $($args -join ' ')"
    Write-Host $out
    ($LASTEXITCODE -eq 0)
}
# An AI profile the install has, for a use to point at; empty when it has none
function Get-Profile {
    $py = Join-Path (& uv tool dir | Out-String).Trim() 'hiroleague\Scripts\python.exe'
    (& $py $statePy profile | Out-String).Trim()
}
function Test-UsesKept {
    $p = Get-Profile
    if (-not $p) { $p = '-' }
    Invoke-State uses $p @args
}
# `hiro <args>` (no quotes inside: cmd runs it): the running core made the change (its one writer), or, with the core
# stopped, the command made it in its own process
function Invoke-Hiro([string]$HiroArgs) {
    $out = & cmd.exe /d /c "hiro $HiroArgs 2>&1" | Out-String
    $code = $LASTEXITCODE
    Write-Host "> hiro $HiroArgs"
    Write-Host $out
    Write-Host "exit $code"
    @{ Code = $code; Words = ($out -replace '\s+', ' ') }
}
# The running core's sign is the command's own line, matched on "by the running core" (as checks.sh's through_core)
function Test-Through([string]$HiroArgs) {
    $r = Invoke-Hiro $HiroArgs
    ($r.Code -eq 0) -and ($r.Words -match 'by the running core')
}
function Test-ByItself([string]$HiroArgs) {
    $r = Invoke-Hiro $HiroArgs
    ($r.Code -eq 0) -and -not ($r.Words -match 'running core')
}
# The command refused what it was asked, saying $Words, and exited non-zero, run by the running core or in its own
# process (as checks.sh's refused_through_core and refused_by_itself)
function Test-ThroughRefused([string]$Words, [string]$HiroArgs) {
    $r = Invoke-Hiro $HiroArgs
    ($r.Code -ne 0) -and $r.Words.Contains($Words) -and ($r.Words -match 'by the running core')
}
function Test-ByItselfRefused([string]$Words, [string]$HiroArgs) {
    $r = Invoke-Hiro $HiroArgs
    ($r.Code -ne 0) -and $r.Words.Contains($Words) -and -not ($r.Words -match 'running core')
}
# Https on the core's name, asked as a device set up for it asks (https.py)
function Test-Https {
    $py = Join-Path (& uv tool dir | Out-String).Trim() 'hiroleague\Scripts\python.exe'
    $out = & $py $httpsPy $Name @args 2>&1 | Out-String
    Write-Host "> https.py $Name $($args -join ' ')"
    Write-Host $out
    ($LASTEXITCODE -eq 0)
}
function Test-PeopleHas([string]$Who) { (Invoke-Hiro 'people list').Words -match $Who }
# The service stopped and started by Windows, as a person does
function Stop-Core {
    Stop-Service hiro -ErrorAction Stop
    $state = (Get-Service hiro).Status
    "state: $state"
    $state -eq 'Stopped'
}
function Start-Core {
    Start-Service hiro -ErrorAction Stop
    Invoke-State ready 120
}
# The devices part's processes the core started (one whose parent is another of them is its child: a launcher's)
function Get-DevicesPids {
    $all = @(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'hiro[-_]channel[-_]devices' })
    $ids = @($all | ForEach-Object { $_.ProcessId })
    @($all | Where-Object { $ids -notcontains $_.ParentProcessId } | ForEach-Object { [int]$_.ProcessId })
}
# The devices part's one process, once there is exactly one and it isn't $Not; 0 when none came within the limit
function Wait-DevicesOne([int]$Not, [int]$Limit) {
    $deadline = (Get-Date).AddSeconds($Limit)
    do {
        $p = @(Get-DevicesPids)
        if ($p.Count -eq 1 -and $p[0] -ne $Not) { return $p[0] }
        Start-Sleep 1
    } while ((Get-Date) -lt $deadline)
    Write-Host "devices processes: $($p -join ', ')"
    return 0
}
# Killed six times in a row: each time one new process, after a wait that doubles from 1 s; after the sixth it is down:
# `hiro status` says so, no devices process runs before its next try, and the owner is told (the core.part_state
# story). As checks.sh's devices_killed_six: the core never gives a part up, and no longer says "gave up after"
function Test-DevicesKilledSix {
    $since = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    for ($i = 1; $i -le 6; $i++) {
        $p = Wait-DevicesOne 0 60
        if (-not $p) { Write-Host "no single devices process before kill $i"; return $false }
        Write-Host "kill ${i}: devices process $p"
        & taskkill.exe /PID $p /T /F | Out-Host
        if ($i -eq 6) { break }
        $new = Wait-DevicesOne $p ([int][Math]::Pow(2, $i - 1) + 30)
        if (-not $new) { Write-Host "no single new devices process after kill $i"; return $false }
        Write-Host "  started again: $new"
    }
    $deadline = (Get-Date).AddSeconds(30)
    $down = $false
    do {
        $r = Invoke-Hiro 'status'
        if ($r.Words -match 'devices down') { $down = $true; break }
        Start-Sleep 2
    } while ((Get-Date) -lt $deadline)
    if (-not $down) { Write-Host 'hiro status never said the devices part is down'; return $false }
    $left = @(Get-DevicesPids)
    if ($left.Count -ne 0) { Write-Host "a devices process runs while it is down: $($left -join ', ')"; return $false }
    $deadline = (Get-Date).AddSeconds(30)
    do {
        $r = Invoke-Hiro "logs stories --since $since --name core.part_state --json"
        if ($r.Words -match '"name": *"core\.part_state"') { return $true }
        Start-Sleep 2
    } while ((Get-Date) -lt $deadline)
    Write-Host "the owner wasn't told: no part-state story"
    return $false
}
$script:CheckVars['statePy'] = 'C:\hiro-test\areas\install\state.py'
$script:CheckVars['httpsPy'] = 'C:\hiro-test\areas\install\https.py'
$script:CheckVars['firstCert'] = Join-Path $Results 'hiro-first.crt'
$script:CheckFunctions += 'Test-Https', 'Invoke-State', 'Get-Profile', 'Test-UsesKept', 'Invoke-Hiro', 'Test-Through', 'Test-ByItself',
    'Test-ThroughRefused', 'Test-ByItselfRefused', 'Test-PeopleHas', 'Stop-Core', 'Start-Core', 'Get-DevicesPids', 'Wait-DevicesOne', 'Test-DevicesKilledSix'

# An install that stops keeps its logs for a look, in results\logs\install-stopped: the service's own log folder
# (WinSW's, and what the server writes before its log file is open), the front door's (hiro-caddy's WinSW log) and
# each workspace's logs folder. It always runs, past the skip. A fix: the lab kept no log when an install stopped.
$script:CheckVars['keptLogs'] = Join-Path $script:Logs 'install-stopped'
function Save-InstallLogs {
    $why = $script:SkipWhy
    $script:SkipWhy = ''
    Test-Check 'the logs kept for a look' 300 {
        $from = [ordered]@{ 'service' = $serviceLogs; 'caddy' = 'C:\ProgramData\HiroLeague\caddy\logs' }
        Get-ChildItem 'C:\ProgramData\HiroLeague\data\workspaces' -Directory -ErrorAction SilentlyContinue |
            ForEach-Object { $from["workspace-$($_.Name)"] = Join-Path $_.FullName 'logs' }
        $kept = 0
        foreach ($k in $from.Keys) {
            if (Test-Path $from[$k]) {
                New-Item -ItemType Directory -Force (Join-Path $keptLogs $k) | Out-Null
                Copy-Item (Join-Path $from[$k] '*') (Join-Path $keptLogs $k) -Recurse -Force
                "kept $($from[$k])"
                $kept++
            } else { "none at $($from[$k])" }
        }
        "kept $kept"
        $kept -gt 0  # a fix: a step that kept nothing passed
    } | Out-Null
    $script:SkipWhy = $why
}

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
if (-not (Invoke-Step 'service install' ok '' $ServiceInstallLimit "hiro service install --from `"$CoreWheel`" --name $Name") -and
        -not $script:SkipWhy) {
    Skip-Rest "the service didn't install"
    Save-InstallLogs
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
Test-Check 'a standard user is told to be an administrator' 600 {
    $release = Get-ChildItem 'C:\ProgramData\HiroLeague\releases' | Sort-Object Name | Select-Object -Last 1
    $plain = [Guid]::NewGuid().ToString('N') + 'Aa1!'
    # New-LocalUser asks nothing: `net user /add` asks yes or no for a password past 14 characters, the answer
    # defaulted to no, and the account was never made ("The user name or password is incorrect")
    New-LocalUser -Name freshperson -Password (ConvertTo-SecureString $plain -AsPlainText -Force) -AccountNeverExpires | Out-Null
    Add-LocalGroupMember -SID 'S-1-5-32-545' -Member freshperson  # Users: a standard person, who may sign in
    # Its output goes to a folder the standard user may write (not the results folder)
    $userOut = 'C:\Users\Public\fresh-user.out'
    $peopleOut = 'C:\Users\Public\fresh-user-people.out'
    $hiroExe = "`"$($release.FullName)\bin\hiro.exe`""
    # Then a change: `hiro people add`, its exit code after its words (Windows has no 0600 token to miss: the service's
    # whole data folder admits only administrators and the service, so the person is told to be an administrator)
    $userLine = "set HIRO_DATA_DIR=C:\ProgramData\HiroLeague\data&& $hiroExe extension list > $userOut 2>&1 & " +
        "($hiroExe people add LabOther --role adult > $peopleOut 2>&1 && echo EXIT-0 >> $peopleOut || echo EXIT-NOT-0 >> $peopleOut)"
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
    # 267011: not run yet. The exit code goes in the log too: a run that said nothing left an empty log.
    # A fix (Dec 10, Windows 11): its two commands took more than the 120 s the wait gave them (30 s on Windows 10),
    # the task was cut while running (267009) and both outputs were empty. The wait is most of the check's limit, and
    # when each command ended goes in the log
    $started = Get-Date
    $deadline = $started.AddSeconds(540)
    do {
        Start-Sleep 1
        $info = Get-ScheduledTaskInfo -TaskName fresh-user
    } while (($info.LastTaskResult -eq 267011 -or (Get-ScheduledTask -TaskName fresh-user).State -ne 'Ready') -and
        (Get-Date) -lt $deadline)
    "exit $($info.LastTaskResult) after $([int]((Get-Date) - $started).TotalSeconds) s"
    foreach ($out in $userOut, $peopleOut) {
        $file = Get-Item $out -ErrorAction SilentlyContinue
        if ($file) { "$out`: $($file.Length) bytes, last written $([int]($file.LastWriteTime - $started).TotalSeconds) s in" }
        else { "$out`: none" }
    }
    if ((Get-ScheduledTask -TaskName fresh-user).State -eq 'Running') { Stop-ScheduledTask -TaskName fresh-user }
    Unregister-ScheduledTask -TaskName fresh-user -Confirm:$false
    $text = Get-Content $userOut -ErrorAction SilentlyContinue | Out-String
    $text
    # Its words wrap at the console's width ("administrator" and "terminal" on two lines): matched with the lines joined
    (($text -replace '\s+', ' ') -match 'administrator terminal')
} | Out-Null
Test-Check "a standard user can't add a person" 120 {
    $text = Get-Content 'C:\Users\Public\fresh-user-people.out' -ErrorAction SilentlyContinue | Out-String
    $text
    $words = $text -replace '\s+', ' '
    $written = Test-PeopleHas 'LabOther'
    "LabOther in the family list: $written"
    ($words -match 'administrator terminal') -and ($words -match 'EXIT-NOT-0') -and -not $written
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

# What every system checks once the service runs (as checks.sh), after the log read: these cause warnings on purpose
Set-Group 'The control port'
Test-Check 'no token: 401' 60 { Invoke-State port 401 none GET /status } | Out-Null
Test-Check 'a wrong token: 401' 60 { Invoke-State port 401 wrong GET /status } | Out-Null
Test-Check 'its token: 200' 60 { Invoke-State port 200 right GET /status } | Out-Null
Test-Check 'setup link refused on the port: 403' 60 { Invoke-State port 403 right POST /invoke tool:setup_link } | Out-Null

Set-Group 'Changes through the running core'
Test-Check 'people add' 120 { Test-Through 'people add LabRunning --role adult' } | Out-Null
Test-Check 'the person is there' 60 { Test-PeopleHas 'LabRunning' } | Out-Null
Test-Check 'people remove' 120 { Test-Through 'people remove LabRunning' } | Out-Null
Test-Check 'the person is gone' 60 { -not (Test-PeopleHas 'LabRunning') } | Out-Null
Test-Check 'device revoke refused' 120 {
    Test-ThroughRefused 'Device not found' 'device revoke lab-no-such-device'
} | Out-Null
Test-Check 'channel enable' 120 { Test-Through 'channel enable devices' } | Out-Null
Test-Check 'AI use set' 120 { Test-Through "ai uses set lab:one $(Get-Profile)" } | Out-Null
Test-Check 'a second AI use set' 120 { Test-Through "ai uses set lab:two $(Get-Profile)" } | Out-Null
Test-Check 'both AI uses kept' 60 { Test-UsesKept 'lab:one' 'lab:two' } | Out-Null

# On, off, on again with the same certificate, removed, and on once more with a new one (as checks.sh's https_checks).
# It ends on: the next area takes this core away, and looks for a key left behind (core.ps1, Clear-Core)
Set-Group 'Https'
Test-Check 'http alone until it is turned on' 60 { Test-Https closed } | Out-Null
Test-Check 'https on' 120 { Test-Through 'https on' } | Out-Null
Test-Check "https answers, Hiro's certificate trusted" 60 { Test-Https serves } | Out-Null
Test-Check "the firewall lets the house in on port 443" 60 {
    $rule = & netsh.exe advfirewall firewall show rule 'name=Hiro League front door (Caddy, TCP 443)' | Out-String
    $rule
    $rule -match '443'
} | Out-Null
Test-Check 'the certificate a device downloads' 60 { Test-Https file $firstCert } | Out-Null
Test-Check 'https off' 120 { Test-Through 'https off' } | Out-Null
Test-Check 'an https link goes on to http' 60 { Test-Https goes-on $firstCert } | Out-Null
Test-Check 'https on again' 120 { Test-Through 'https on' } | Out-Null
Test-Check 'https answers again' 60 { Test-Https serves } | Out-Null
Test-Check 'the devices stay set up: the same certificate' 60 { Test-Https same $firstCert } | Out-Null
Test-Check 'https remove' 120 { Test-Through 'https remove --yes' } | Out-Null
Test-Check 'https is closed, its certificate gone' 60 { Test-Https closed } | Out-Null
Test-Check 'no https folder left' 60 {
    $left = @(Get-Item 'C:\ProgramData\HiroLeague\data\workspaces\*\https' -ErrorAction SilentlyContinue)
    "$($left.Count) left"
    $left.Count -eq 0
} | Out-Null
Test-Check 'https on, with a new certificate' 120 { Test-Through 'https on' } | Out-Null
Test-Check 'https answers with the new one' 60 { Test-Https serves } | Out-Null

Set-Group 'Changes with the core stopped'
if (-not (Test-Check 'stop the core' 120 { Stop-Core })) { Skip-Rest "the core didn't stop" }
Test-Check 'people add, core stopped' 120 { Test-ByItself 'people add LabStopped --role adult' } | Out-Null
Test-Check 'the person is there, core stopped' 60 { Test-PeopleHas 'LabStopped' } | Out-Null
Test-Check 'people remove, core stopped' 120 { Test-ByItself 'people remove LabStopped' } | Out-Null
Test-Check 'the person is gone, core stopped' 60 { -not (Test-PeopleHas 'LabStopped') } | Out-Null
Test-Check 'device revoke refused, core stopped' 120 {
    Test-ByItselfRefused 'Device not found' 'device revoke lab-no-such-device'
} | Out-Null
Test-Check 'channel enable, core stopped' 120 { Test-ByItself 'channel enable devices' } | Out-Null
Test-Check 'AI use set, core stopped' 120 { Test-ByItself "ai uses set lab:three $(Get-Profile)" } | Out-Null
Test-Check 'the three AI uses kept' 60 { Test-UsesKept 'lab:one' 'lab:two' 'lab:three' } | Out-Null
if (-not (Test-Check 'start the core' 300 { Start-Core })) { Skip-Rest "the core didn't start again" }
Test-Check 'the three AI uses kept after the start' 60 { Test-UsesKept 'lab:one' 'lab:two' 'lab:three' } | Out-Null
Test-Check 'the databases in WAL' 60 { Invoke-State wal } | Out-Null

Set-Group 'A part that keeps stopping'
Test-Check 'devices killed six times: restarted, then down and the owner told' 300 { Test-DevicesKilledSix } | Out-Null
Test-Check 'devices back after a restart of Hiro' 300 {
    (Stop-Core | Select-Object -Last 1) -and (Start-Core) -and ((Wait-DevicesOne 0 60) -ne 0)
} | Out-Null
