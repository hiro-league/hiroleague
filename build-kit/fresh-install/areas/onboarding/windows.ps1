# The onboarding area on Windows (dot-sourced by run-windows.ps1, on steps.ps1): a new household's first setup as it
# is today, in the terminal, the way the core's own words lead a person: the core and its service under the
# household's name, the owner's sign-in (`hiro people owner`, which the core names when nobody signs in), an AI key
# as `hiro service install`'s next steps say (the secrets file, a restart, the admin's Scan environment), then
# CodeHiro installed and paired through the core, and its page answering at its name.
#
# It starts from a machine with no core (areas\core.ps1): an earlier area's core is taken away first. The password
# is made here and typed at a console of its own (typed.py), never kept; the key is no real one: stored, never used.
# The Sandbox's account is an administrator, so no prompt is asked.
. (Join-Path $Bundle 'areas\core.ps1')
$Name = $env:HIRO_FRESH_NAME  # the machine's core (machines.py): <name>.local
$owner = 'owner'
$here = 'C:\hiro-test\areas\onboarding'
$core = 'C:\hiro-test\hiroleague\hiroserver\hiroleague'
$codehiro = Get-ChildItem 'C:\hiro-test\codehiro\codehiro-*.whl' -ErrorAction SilentlyContinue | Select-Object -First 1
$serviceLogs = 'C:\ProgramData\HiroLeague\data\service-logs'
$readLogs = "$script:Py C:\hiro-test\read_logs.py"
$env:LAB_PASSWORD = 'lab-' + [Guid]::NewGuid().ToString('N')  # every step's process takes it; typed.py types it
$since = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')  # this area's own span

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
$script:CheckVars['Name'] = $Name
$script:CheckVars['serviceLogs'] = $serviceLogs
$script:CheckFunctions += 'Test-Admin', 'Test-CodeHiro', 'Test-CodeHiroPage'

if (-not (Test-Check 'no core left from an earlier area' 900 { Clear-Core })) { Skip-Rest "an earlier area's core couldn't be taken away" }
Remove-Item Env:HIRO_DATA_DIR -ErrorAction SilentlyContinue  # set again once the service has its data
if (-not (Invoke-Step 'uv' ok '' 600 'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"')) {
    Skip-Rest "uv didn't install"
}
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"  # every step's process takes it
if (-not (Invoke-Step 'core (uv tool install)' ok '' 3600 "uv tool install --python 3.12 $core")) { Skip-Rest "the core didn't install" }
if (-not (Invoke-Step "service install, named $Name" ok '' 900 "hiro service install --from $core --name $Name")) {
    Skip-Rest "the service didn't install"
}
$env:HIRO_DATA_DIR = 'C:\ProgramData\HiroLeague\data'  # as the install's words say: the service's data
if (-not (Test-Check "the admin answers at $Name.local" 120 { Test-Admin })) { Skip-Rest "the admin doesn't answer" }
Invoke-Step 'nobody signs in yet' ok '' 60 "$script:Py $here\admin.py $Name nobody" | Out-Null

if (-not (Invoke-Step "the owner's sign-in (hiro people owner)" ok 'signs in to the admin as' 300 `
        "$script:Py $here\typed.py --answer Password LAB_PASSWORD --answer Repeat LAB_PASSWORD -- hiro people owner --name `"Lab Owner`" --as $owner")) {
    Skip-Rest "the owner's sign-in wasn't set"
}
Invoke-Step 'the owner signs in to the admin' ok '' 60 "$script:Py $here\admin.py $Name sign-in $owner" | Out-Null

# As a person edits the secrets file (an administrator's editor): one line added
$script:CheckVars['secretsLine'] = 'OPENAI_API_KEY=sk-lab-not-a-real-key'
Test-Check 'an AI key in the secrets file' 60 {
    $file = Get-SecretsFile
    "the secrets file: $file"
    if (-not $file) { return $false }
    [IO.File]::AppendAllText($file, "`r`n$secretsLine`r`n", (New-Object Text.UTF8Encoding($false)))
    $true
} | Out-Null
# What a person reads in the install's output: its next step 2, the restart that loads the keys
$installLog = Get-ChildItem (Join-Path $Results 'logs') -Filter '*service-install*' | Sort-Object LastWriteTime |
    Select-Object -Last 1
$said = if ($installLog) {
    Select-String -Path $installLog.FullName -Pattern '^\s*2\.\s*Load them:\s*(.+?)(\s+\(in an administrator PowerShell\))?\s*$' |
        Select-Object -Last 1
}
$restart = if ($said) { 'powershell -NoProfile -NonInteractive -Command "' + $said.Matches[0].Groups[1].Value + '"' }
           else { 'echo no "Load them:" line in the install''s output& exit /b 1' }
if (-not (Invoke-Step 'the service restarted, as its next steps say' ok '' 300 $restart)) {
    Skip-Rest "the service didn't start again"
}
Test-Check 'the admin answers after the restart' 120 { Test-Admin } | Out-Null
Invoke-Step "Scan environment (the admin's button)" ok '' 120 "$script:Py $here\admin.py $Name scan-env $owner" | Out-Null
Invoke-Step 'the AI key is stored' ok 'openai' 60 'hiro provider list' | Out-Null

if (-not $codehiro) { Skip-Rest 'the bundle has no CodeHiro wheel' }
if (-not (Invoke-Step 'CodeHiro install (paired through the core)' ok 'it runs and is paired' 1800 `
        "hiro extension install $($codehiro.FullName) --approve")) {
    Skip-Rest "CodeHiro didn't install"
}
Test-Check 'CodeHiro runs' 120 { Test-CodeHiro } | Out-Null
Test-Check 'CodeHiro answers at its name' 120 { Test-CodeHiroPage } | Out-Null

Invoke-Step 'problems in the logs' ok '' 300 "hiro logs problems --since $since --json | $readLogs problems" | Out-Null
Invoke-Step 'service log has no error' ok '' 300 "type `"$serviceLogs\hiro.err.log`" | $readLogs service" | Out-Null
