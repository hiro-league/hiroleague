# The step contract inside a machine, on Windows: dot-sourced by run-windows.ps1 (which sets $Results) and used by
# every area's script (areas\<area>\windows.ps1). The same contract as steps.sh on Linux and the Mac.
#
# Every step has a name, the result it expects and a time limit, and writes one line to <results>\steps.txt:
#     area|step|ok|seconds|detail|log|group        ok: yes, no or skip
# The area is the one being run (Set-Area install), or 'machine' for the machine's own steps (the probe): fresh.py
# reads a failed machine step as a machine fault and a failed area step as a product failure, by where it sits,
# never by its words (but for a download that timed out, uv's own words in the step's log: fresh.py reads that as the
# machine's). A step past its time limit is ended (its whole process tree) and fails the same way. Inside an
# area the steps come in groups, for people (Set-Group 'Hello': the steps after it, until the next group or area).
# Each step also says its start and its end on the output, one line each, for the lab's live events (fresh.py reads
# and drops them): ##lab|start|area|group|step and ##lab|end|area|group|step|ok|seconds|detail
#
#     Invoke-Step <name> <expect: ok|fails> <pattern or ''> <limit s> <command line, run by cmd>
#     Test-Check  <name> <limit s> { script block whose last output is $true when it passes }
#     Skip-Rest   <why>       the area's remaining steps are skipped, with why (a step they all need failed)
#     Set-Group   <name>      the steps after it are in this group (for people; no effect on the outcome)
#
# A check runs in a PowerShell of its own, so its time limit can end it: the variables it reads are in
# $script:CheckVars (strings) and the functions it calls in $script:CheckFunctions, both set by the area.
$script:Area = 'machine'
$script:Group = ''
$script:SkipWhy = ''
$script:StepsFile = Join-Path $Results 'steps.txt'
$script:Logs = Join-Path $Results 'logs'
$script:N = 0
$script:CheckVars = @{}
$script:CheckFunctions = @('Test-Clock', 'Test-Answers')
$script:CheckDir = Join-Path $env:TEMP 'fresh-checks'
New-Item -ItemType Directory -Force $script:Logs, $script:CheckDir | Out-Null
$script:Utf8 = New-Object Text.UTF8Encoding($false)

function Set-Area([string]$Name) { $script:Area = $Name; $script:Group = ''; $script:SkipWhy = '' }
function Set-Group([string]$Name) { $script:Group = $Name -replace '\|', '/' }
function Skip-Rest([string]$Why) { $script:SkipWhy = $Why }

# The step's start, for the lab's live events
function Write-Started([string]$StepName) {
    Write-Host ('##lab|start|{0}|{1}|{2}' -f $script:Area, $script:Group, ($StepName -replace '\|', '/'))
}

function Add-Result([string]$StepName, [string]$Ok, [int]$Seconds, [string]$Detail, [string]$Log) {
    $detail = $Detail -replace '\|', '/'
    $line = '{0}|{1}|{2}|{3}|{4}|{5}|{6}' -f $script:Area, $StepName, $Ok, $Seconds, $detail, $Log, $script:Group
    [IO.File]::AppendAllText($script:StepsFile, $line + "`n", $script:Utf8)
    Write-Host ('##lab|end|{0}|{1}|{2}|{3}|{4}|{5}' -f $script:Area, $script:Group, ($StepName -replace '\|', '/'), $Ok,
        $Seconds, $detail)
    $mark = @{ yes = 'PASS'; no = 'FAIL'; skip = 'SKIP' }[$Ok]
    Write-Host ('{0} {1,-34} {2}' -f $mark, $StepName, $Detail)
}

function New-LogPath([string]$StepName) {
    $script:N++
    $file = '{0:D2}-{1}.log' -f $script:N, ($StepName -replace '[^A-Za-z0-9.]+', '-')
    return (Join-Path $script:Logs $file)
}

# A command line run by cmd, its output added to the log, ended with its whole tree at the limit: its exit code, or
# 124 when it was ended. Waits for cmd itself, never Start-Process -Wait: in PowerShell 5.1 -Wait waits for every
# process the step started, and the service's first install opens the admin in a browser, which stays open (the step
# hung on it). The handle is read at once so the exit code is kept. The command finds its own log's path in STEP_LOG,
# to leave files of its own beside it (the tests area's results: suites.py).
function Invoke-Limited([string]$Line, [string]$Log, [int]$Limit) {
    $env:STEP_LOG = $Log
    $p = Start-Process -FilePath $env:ComSpec -ArgumentList "/d /s /c `"$Line >> `"$Log`" 2>&1`"" -PassThru -NoNewWindow
    $null = $p.Handle
    if (-not $p.WaitForExit($Limit * 1000)) {
        & taskkill.exe /PID $p.Id /T /F 2>&1 | Out-Null
        $p.WaitForExit()
        return 124
    }
    return $p.ExitCode
}

# A step of the person's: passes when its exit code is as expected ('ok' or 'fails') and its output holds the pattern
function Invoke-Step([string]$StepName, [string]$Expect, [string]$Pattern, [int]$Limit, [string]$Line) {
    if ($script:SkipWhy) { Add-Result $StepName 'skip' 0 $script:SkipWhy ''; return $false }
    $log = New-LogPath $StepName
    Write-Started $StepName
    [IO.File]::WriteAllText($log, "> $Line`r`n")
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $code = Invoke-Limited $Line $log $Limit
    $took = [int]$clock.Elapsed.TotalSeconds
    $ok = if ($Expect -eq 'ok') { $code -eq 0 } else { $code -ne 0 }
    $detail = "exit $code"
    if ($Pattern -and -not (Select-String -Path $log -Pattern $Pattern -Quiet)) {
        $ok = $false
        $detail += ", no `"$Pattern`" in its output"
    }
    if ($code -eq 124 -and $took -ge $Limit - 1) { $ok = $false; $detail = "ended at its time limit ($Limit s)" }
    Add-Result $StepName $(if ($ok) { 'yes' } else { 'no' }) $took $detail ('logs/' + (Split-Path $log -Leaf))
    return $ok
}

# A check, not a step of the person's: the script block, in a PowerShell of its own (its variables and functions
# given to it), passes when its last output is true; its words go to the log
function Test-Check([string]$StepName, [int]$Limit, [scriptblock]$Check) {
    if ($script:SkipWhy) { Add-Result $StepName 'skip' 0 $script:SkipWhy ''; return $false }
    $log = New-LogPath $StepName
    $script = Join-Path $script:CheckDir ([IO.Path]::GetFileNameWithoutExtension($log) + '.ps1')
    # No progress bar: PowerShell 5.1 draws one while Invoke-WebRequest reads a body, and with no console under SSH
    # drawing it fails ("Win32 internal error 'Access is denied' 0x5 ... reading the console output buffer")
    $lines = @("`$ErrorActionPreference = 'Continue'", "`$ProgressPreference = 'SilentlyContinue'")
    foreach ($k in $script:CheckVars.Keys) {
        $lines += "`$$k = '" + ([string]$script:CheckVars[$k] -replace "'", "''") + "'"
    }
    foreach ($f in $script:CheckFunctions) { $lines += "function $f {" + (Get-Command $f).ScriptBlock.ToString() + "}" }
    $lines += "`$out = & {$Check} 2>&1"
    $lines += '$out | Out-String -Width 200'
    $lines += 'if ([bool]($out | Select-Object -Last 1)) { exit 0 } else { exit 1 }'
    [IO.File]::WriteAllText($script, ($lines -join "`r`n"), $script:Utf8)
    [IO.File]::WriteAllText($log, '')
    Write-Started $StepName
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $code = Invoke-Limited "powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$script`"" $log $Limit
    $took = [int]$clock.Elapsed.TotalSeconds
    $detail = if ($code -eq 0) { 'as expected' } elseif ($code -eq 124 -and $took -ge $Limit - 1) {
        "ended at its time limit ($Limit s)" } else { 'see its log' }
    Add-Result $StepName $(if ($code -eq 0) { 'yes' } else { 'no' }) $took $detail ('logs/' + (Split-Path $log -Leaf))
    return ($code -eq 0)
}

# --- the probe: the machine itself, before the product is tested (each a machine step) -----------------------------

# Any HTTP answer at all (the Pythons' mirror answers 404 at its root). Returns only the answer (its words to the
# host), so two can be joined with -and. Both probes ask as curl asks (Accept: */*): Windows PowerShell sends no
# Accept, and proxpi answers a package's page 406 without one, so its Date can't be read. Each is written in full:
# a check runs in a PowerShell of its own, given only these functions' text
function Test-Answers([string]$Url) {
    try {
        $r = Invoke-WebRequest $Url -UseBasicParsing -TimeoutSec 30 -MaximumRedirection 0 -Headers @{ Accept = '*/*' }
        Write-Host "${Url}: HTTP $([int]$r.StatusCode)"
        return $true
    } catch [System.Net.WebException] {
        if ($_.Exception.Response) { Write-Host "${Url}: HTTP $([int]$_.Exception.Response.StatusCode)"; return $true }
        Write-Host "${Url}: $($_.Exception.Message)"
        return $false
    }
}

# Within 2 minutes of a server's own time (its Date header): TLS and `hiro logs problems --since` read the clock
function Test-Clock([string]$Url) {
    $r = Invoke-WebRequest $Url -Method Head -UseBasicParsing -TimeoutSec 20 -Headers @{ Accept = '*/*' }
    $theirs = [DateTime]::Parse($r.Headers['Date']).ToUniversalTime()
    $now = [DateTime]::UtcNow
    $off = [int]($now - $theirs).TotalSeconds
    "this machine: $($now.ToString('u')), ${Url}: $($theirs.ToString('u')) (off by $off s)"
    ([Math]::Abs($off) -le 120)
}

# The machine's own steps; $false when one failed (the areas are then not run: a machine fault)
function Invoke-Probe([string]$Bundle) {
    Set-Area 'machine'
    $ok = Test-Check 'an administrator (no prompt)' 30 {
        ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole('Administrators')
    }
    $cacheFile = Join-Path $Bundle 'CACHE'
    if (Test-Path $cacheFile) {
        $index, $pythons = (Get-Content $cacheFile -TotalCount 1).Trim() -split '\s+'
        $script:CheckVars['index'] = $index
        $script:CheckVars['pythons'] = $pythons
        # One package's page (pip's), which still goes through to PyPI: the index's root lists every PyPI project, which
        # proxpi rebuilds past the 30 s limit once its copy has expired (as steps.sh's probe)
        $script:CheckVars['page'] = $index.TrimEnd('/') + '/pip/'
        $ok = (Test-Check 'the package cache answers' 60 { $a = Test-Answers $page; $b = Test-Answers $pythons; $a -and $b }) -and $ok
        $ok = (Test-Check 'the clock is right' 60 { Test-Clock $page }) -and $ok
    } else {
        $ok = (Test-Check 'the clock is right' 60 { Test-Clock 'https://pypi.org/simple/' }) -and $ok
    }
    # uv itself comes from there
    $ok = (Test-Check 'reaches the internet' 60 { Test-Answers 'https://astral.sh/uv/install.ps1' }) -and $ok
    return $ok
}

# --- Defender as a real PC has it, before the areas (run-windows.ps1's machine step) -------------------------------

# Whether Defender has been quiet over the last $Window seconds of $Samples (Get-DefenderSample's, oldest first): the
# same process and the same versions all along, using less than $Share of one processor. A pure rule (test_fresh.py).
function Test-DefenderQuiet([object[]]$Samples, [int]$Window, [double]$Share) {
    if (@($Samples).Count -lt 2) { return $false }
    $last = $Samples[-1]
    $from = @($Samples | Where-Object { $_.At -le $last.At - $Window }) | Select-Object -Last 1
    if (-not $from) { return $false }
    $span = @($Samples | Where-Object { $_.At -ge $from.At })
    if (@($span | Where-Object { $_.Id -ne $last.Id -or $_.Versions -ne $last.Versions }).Count -gt 0) { return $false }
    return (($last.Cpu - $from.Cpu) / ($last.At - $from.At)) -lt $Share
}

# Defender's process and versions now ($At: seconds since the wait began)
function Get-DefenderSample([double]$At) {
    $p = Get-Process MsMpEng -ErrorAction SilentlyContinue | Select-Object -First 1
    $s = Get-MpComputerStatus -ErrorAction SilentlyContinue
    [pscustomobject]@{
        At = $At
        Cpu = $(if ($p) { [double]$p.CPU } else { 0 })
        Id = $(if ($p) { $p.Id } else { 0 })
        Versions = $(if ($s) { "platform $($s.AMProductVersion), engine $($s.AMEngineVersion), definitions $($s.AntivirusSignatureVersion)" } else { '' })
    }
}

# Defender brought up to date (its platform, engine and definitions), then waited for until it is quiet. A machine put
# back to its snapshot starts with the snapshot's Defender (Windows 10's from 2019) and updates it by itself 8 to 24
# minutes after it starts, restarting it: in the middle of the install, where its scans of the release's 39,000 new
# files made the service install's package copy take 6 to 13 minutes, with uv itself busy for under 40 s of it (Dec
# 10, 2026). A real PC's Defender is up to date and idle. Where Defender scans no file (Windows Sandbox), nothing waits.
function Update-Defender([string]$Folder) {
    $s = Get-MpComputerStatus -ErrorAction SilentlyContinue
    if (-not $s -or -not $s.RealTimeProtectionEnabled) { "Defender scans no file here: nothing to wait for"; return $true }
    $step = [Diagnostics.Stopwatch]::StartNew()
    "before: platform $($s.AMProductVersion), engine $($s.AMEngineVersion), definitions $($s.AntivirusSignatureVersion) ($($s.AntivirusSignatureAge) days old)"
    # The platform is Microsoft's monthly update (KB4052623), from Microsoft's own link; run only when Microsoft signed
    # it. Its exit code is said, never judged: an update that is already in place may end with one that isn't 0
    New-Item -ItemType Directory -Force $Folder | Out-Null
    $exe = Join-Path $Folder 'updateplatform.exe'
    Invoke-WebRequest 'https://go.microsoft.com/fwlink/?LinkID=870379&clcid=0x409&arch=x64' -OutFile $exe -UseBasicParsing -TimeoutSec 300
    "{0,4} s: the platform update downloaded ({1:N1} MB)" -f [int]$step.Elapsed.TotalSeconds, ((Get-Item $exe).Length / 1MB)
    $sig = Get-AuthenticodeSignature $exe
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') {
        "the platform update isn't a file Microsoft signed ($($sig.Status), $($sig.SignerCertificate.Subject))"
        return $false
    }
    $p = Start-Process $exe -PassThru -NoNewWindow
    $null = $p.Handle  # read at once, or PowerShell 5.1 gives no exit code (an empty one, Dec 10, 2026)
    if (-not $p.WaitForExit(600000)) { "the platform update ran past 10 minutes"; return $false }
    "{0,4} s: the platform update: exit {1}" -f [int]$step.Elapsed.TotalSeconds, $p.ExitCode
    # The engine and the definitions, with the newest platform's own MpCmdRun. Only the folders named by a version
    # (4.18.26100.4-0): Windows 11 has a CurrentVersion folder beside them, which a version sort can't read
    $mp = Get-ChildItem "$env:ProgramData\Microsoft\Windows Defender\Platform\*\MpCmdRun.exe" -ErrorAction SilentlyContinue |
        Where-Object { $_.Directory.Name -match '^\d+(\.\d+){1,3}(-\d+)?$' } |
        Sort-Object { [version]($_.Directory.Name -replace '-.*$', '') } | Select-Object -Last 1
    $mp = if ($mp) { $mp.FullName } else { "$env:ProgramFiles\Windows Defender\MpCmdRun.exe" }
    & $mp -SignatureUpdate | Out-String
    "{0,4} s: MpCmdRun -SignatureUpdate: exit {1}" -f [int]$step.Elapsed.TotalSeconds, $LASTEXITCODE
    # Then quiet: its scan after an update, its restart after a new platform, all done. The step's time limit ends a
    # wait that never ends (a machine fault)
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $samples = @()
    $said = -60
    while ($true) {
        $samples += Get-DefenderSample $clock.Elapsed.TotalSeconds
        if (Test-DefenderQuiet $samples 60 0.1) { break }
        if ($clock.Elapsed.TotalSeconds - $said -ge 60) {
            $said = $clock.Elapsed.TotalSeconds
            $n = $samples[-1]
            "{0,4} s: busy ({1:N0} processor s so far), {2}" -f [int]$said, $n.Cpu, $n.Versions
        }
        Start-Sleep 5
    }
    "{0,4} s: after: {1}; quiet after {2} s of waiting" -f [int]$step.Elapsed.TotalSeconds, $samples[-1].Versions,
        [int]$clock.Elapsed.TotalSeconds
    return $true
}
