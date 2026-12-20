# The onboarding area on Windows (dot-sourced by run-windows.ps1, on steps.ps1): a new household's first setup as it
# is today: the core and its service under the household's name, then the one setup link the install printed, opened in
# a headless browser: the welcome wizard (the owner, an AI provider, its models, hi to Hiro) to the dashboard, then
# CodeHiro installed and paired through the core, and its page answering at its name.
#
# It starts from a machine with no core (areas\core.ps1): an earlier area's core is taken away first. The password
# is made here and never kept. The AI provider is a stand-in for Ollama on the machine (ai_server.py): no key, nothing
# paid. The account is an administrator, so no prompt is asked.
#
# It leaves for the e2e area: $Name, $owner, LAB_PASSWORD, the browser (Invoke-Walk, $e2eHome), $browserReady once the
# browser is in, and $setupDone once the wizard has ended on the dashboard.
. (Join-Path $Bundle 'areas\core.ps1')
$Name = $env:HIRO_FRESH_NAME  # the machine's core (machines.py): <name>.local
$owner = 'owner'  # the sign-in name; the wizard makes it from the name typed there, Owner
$here = 'C:\hiro-test\areas\onboarding'
$codehiro = Get-ChildItem 'C:\hiro-test\codehiro\codehiro-*.whl' -ErrorAction SilentlyContinue | Select-Object -First 1
$serviceLogs = 'C:\ProgramData\HiroLeague\data\service-logs'
$readLogs = "$script:Py C:\hiro-test\read_logs.py"
$env:LAB_PASSWORD = 'lab-' + [Guid]::NewGuid().ToString('N')  # every step's process takes it
$since = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')  # this area's own span
$e2e = Join-Path $Bundle 'areas\e2e'  # browser.py and the browser's version are the e2e area's
$e2eHome = Join-Path $env:USERPROFILE 'hiro-e2e'
$e2ePy = Join-Path $e2eHome 'venv\Scripts\python.exe'
$env:E2E_STATE = Join-Path $e2eHome 'session.json'  # the browser's sign-in between steps, never in the results
$browserReady = $false
$setupDone = $false

# The admin answers at the core's name, through the front door (up to a minute after a start)
function Test-Admin {
    foreach ($i in 1..30) {
        try {
            $r = Invoke-WebRequest 'http://127.0.0.1/api/auth/me' -Headers @{ Host = "$Name.local" } -UseBasicParsing -TimeoutSec 10
            "HTTP $([int]$r.StatusCode)"
            if ([int]$r.StatusCode -eq 200) { return $true }
        } catch {
            "not yet: $($_.Exception.Message)"
        }
        Start-Sleep -Seconds 2
    }
    $false
}

# The setup link the install printed, at the core's name (what a person opens); '' when there is none
function Get-SetupLink {
    $log = Get-ChildItem $stepLogs -Filter '*service-install*' | Sort-Object LastWriteTime | Select-Object -Last 1
    if (-not $log) { return '' }
    $found = Select-String -Path $log.FullName -Pattern "http://$([regex]::Escape($Name))\.local/welcome#[A-Za-z0-9_-]+" |
        Select-Object -Last 1
    if ($found) { $found.Matches[0].Value } else { '' }
}

# One step in the browser (browser.py)
function Invoke-Walk([string]$StepName, [string]$Pattern, [int]$Limit, [string]$Walk) {
    Invoke-Step $StepName ok $Pattern $Limit "`"$e2ePy`" `"$e2e\browser.py`" $Name $Walk"
}

# A skipped step keeps the reason the first Skip-Rest gave
function Skip-First([string]$Why) { if (-not $script:SkipWhy) { Skip-Rest $Why } }

function Test-CodeHiro {
    $json = & hiro extension list --json | Out-String
    $json
    $rows = @((ConvertFrom-Json $json).installs | Where-Object { $_.key -eq 'code' })
    ($rows.Count -eq 1 -and $rows[0].running -eq $true)
}

# Its page, at the name it claimed, through the front door
function Test-CodeHiroPage {
    $names = & hiro extension names | Out-String
    $names
    if ($names -notmatch '\b(code\.[a-z0-9.-]+\.local)\b') { 'CodeHiro claimed no name'; return $false }
    $site = $Matches[1]
    try {
        $r = Invoke-WebRequest 'http://127.0.0.1/api/health' -Headers @{ Host = $site } -UseBasicParsing -TimeoutSec 20
        $code = [int]$r.StatusCode
    } catch [System.Net.WebException] {
        $code = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 0 }
    }
    "http://$site/api/health: HTTP $code"
    ($code -eq 200)
}
$stepLogs = Join-Path $Results 'logs'
$script:CheckVars['Name'] = $Name
$script:CheckVars['serviceLogs'] = $serviceLogs
$script:CheckVars['stepLogs'] = $stepLogs
$script:CheckFunctions += 'Test-Admin', 'Get-SetupLink', 'Test-CodeHiro', 'Test-CodeHiroPage'

if (-not (Test-Check 'no core left from an earlier area' 900 { Clear-Core })) { Skip-First "an earlier area's core couldn't be taken away" }
Remove-Item Env:HIRO_DATA_DIR -ErrorAction SilentlyContinue  # set again once the service has its data
if (-not (Invoke-Step 'uv' ok '' 600 'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"')) {
    Skip-First "uv didn't install"
}
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"  # every step's process takes it
if (-not (Invoke-Step 'core (uv tool install)' ok '' 3600 "uv tool install --python 3.12 $CoreInstall")) { Skip-First "the core didn't install" }
if (-not (Invoke-Step "service install, named $Name" ok '' $ServiceInstallLimit "hiro service install --from `"$CoreWheel`" --name $Name")) {
    Skip-First "the service didn't install"
}
$env:HIRO_DATA_DIR = 'C:\ProgramData\HiroLeague\data'  # as the install's words say: the service's data
if (-not (Test-Check "the admin answers at $Name.local" 120 { Test-Admin })) { Skip-First "the admin doesn't answer" }
if (-not (Test-Check 'the install printed the setup link' 60 {
        $link = Get-SetupLink
        if ($link) { "$(($link -split '#')[0])#..." } else { "no setup link at $Name.local in the install's output" }
        [bool]$link
    })) { Skip-First 'there is no setup link to open' }
$env:SETUP_LINK = Get-SetupLink  # browser.py reads it, never a command's argument

Set-Group 'The browser'
if (-not (Invoke-Step 'Playwright (uv pip install)' ok '' 900 `
        "uv venv --allow-existing --python 3.12 `"$e2eHome\venv`" && uv pip install --python `"$e2eHome\venv`" -r `"$e2e\requirements.txt`"")) {
    Skip-First "Playwright didn't install"
}
if (Invoke-Step 'Chromium (playwright install)' ok '' 1800 "`"$e2ePy`" -m playwright install --only-shell chromium") {
    $browserReady = $true
} else {
    Skip-First 'no headless browser on this machine'
}

Set-Group 'The welcome wizard'
# The household's AI server (ai_server.py says why): beside the steps until the machine goes, as Ollama would be. Its
# output is cmd's to redirect: Start-Process's own redirect hands the child this shell's handles, and an SSH session
# then waits for it
if (-not $script:SkipWhy) {
    Start-Process $env:ComSpec -WindowStyle Hidden -ArgumentList "/d /s /c `"$script:Py $here\ai_server.py > `"$Results\ai-server.log`" 2>&1`""
}
if (-not (Invoke-Step 'the stand-in for Ollama answers' ok '' 60 "$script:Py $here\ai_server.py --check")) {
    Skip-First 'the wizard has no AI server to add'
}
Invoke-Walk 'nobody can sign in yet' 'nobody can sign in yet' 120 'nobody' | Out-Null
if (-not (Invoke-Walk 'the setup link makes the owner' 'is the owner, signed in' 120 'owner Owner')) { Skip-First 'there is no owner' }
if (-not (Invoke-Walk 'Ollama, its models, hi to Hiro, the dashboard' 'the dashboard shows' 240 'ai')) { Skip-First "the wizard didn't end" }
if (Invoke-Step 'nothing needed is left (hiro setup)' ok 'Every needed item is done' 60 'hiro setup') {
    $setupDone = $true
} else {
    Skip-First "setup isn't done"
}

Set-Group 'CodeHiro'
if (-not $codehiro) { Skip-First 'the bundle has no CodeHiro wheel' }
if (-not (Invoke-Step 'CodeHiro install (paired through the core)' ok 'it runs and is paired' 1800 `
        "hiro extension install $($codehiro.FullName) --approve")) {
    Skip-First "CodeHiro didn't install"
}
Test-Check 'CodeHiro runs' 120 { Test-CodeHiro } | Out-Null
Test-Check 'CodeHiro answers at its name' 120 { Test-CodeHiroPage } | Out-Null
Set-Group ''

Invoke-Step 'problems in the logs' ok '' 300 "hiro logs problems --since $since --json | $readLogs problems" | Out-Null
Invoke-Step 'service log has no error' ok '' 300 "type `"$serviceLogs\hiro.err.log`" | $readLogs service" | Out-Null
