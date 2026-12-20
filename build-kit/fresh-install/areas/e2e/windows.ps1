# The end-to-end area on Windows (dot-sourced by run-windows.ps1, on steps.ps1): the household the onboarding area
# just set up, walked in a headless browser as its owner walks it: the admin opens at the core's name, the owner signs
# in through its form, Providers shows the AI key, and the dashboard's Apps tile opens CodeHiro's page, signed in
# through HiroLeague's one sign-in.
#
# It runs right after the onboarding area, in the same run (machines.pick_areas holds them together), on its core:
# $Name, $owner and LAB_PASSWORD are onboarding's, and so are the checks it reuses (Test-Admin, Test-CodeHiro). The
# browser is Playwright's (areas\e2e\requirements.txt) in a folder of its own, its Chromium from Playwright's own
# downloads.
$e2e = Join-Path $Bundle 'areas\e2e'
$e2eHome = Join-Path $env:USERPROFILE 'hiro-e2e'
$e2ePy = Join-Path $e2eHome 'venv\Scripts\python.exe'
$env:E2E_STATE = Join-Path $e2eHome 'session.json'  # the browser's sign-in between steps, never in the results
$e2eLogs = "$script:Py $(Join-Path $Bundle 'read_logs.py')"
$e2eSince = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')  # this area's own span
function Invoke-Walk([string]$StepName, [string]$Pattern, [int]$Limit, [string]$Walk) {
    Invoke-Step $StepName ok $Pattern $Limit "`"$e2ePy`" `"$e2e\browser.py`" $Name $Walk"
}

# The same walk at https, with a session of its own (the cookie is https's)
function Invoke-WalkHttps([string]$StepName, [string]$Pattern, [int]$Limit, [string]$Walk) {
    $state = $env:E2E_STATE
    $env:E2E_ADMIN = "https://$Name.local"
    $env:E2E_STATE = Join-Path $e2eHome 'session-https.json'
    try { Invoke-Walk $StepName $Pattern $Limit $Walk } finally {
        $env:E2E_STATE = $state
        Remove-Item Env:E2E_ADMIN
    }
}

# A skipped step keeps the reason the first Skip-Rest gave
function Skip-First([string]$Why) { if (-not $script:SkipWhy) { Skip-Rest $Why } }

if (-not $env:LAB_PASSWORD -or -not $Name) {
    Skip-Rest "it walks the household the onboarding area sets up, and that area didn't run before it"
}

Set-Group 'The browser'
if (-not (Invoke-Step 'Playwright (uv pip install)' ok '' 900 `
        "uv venv --allow-existing --python 3.12 `"$e2eHome\venv`" && uv pip install --python `"$e2eHome\venv`" -r `"$e2e\requirements.txt`"")) {
    Skip-First "Playwright didn't install"
}
if (-not (Invoke-Step 'Chromium (playwright install)' ok '' 1800 "`"$e2ePy`" -m playwright install --only-shell chromium")) {
    Skip-First 'no headless browser on this machine'
}

if (-not (Test-Check "the admin answers at $Name.local" 120 { Test-Admin })) { Skip-First "the admin doesn't answer" }

# Https: the machine trusts Hiro's certificate as a person's computer does (Set up this device), then the two things a
# browser keeps for https. Nobody signs in for these, so they come first: a sign-in that fails skips none of them
Set-Group 'Https, in the browser'
$answers = $script:SkipWhy
if (-not (Invoke-Step 'https on' ok 'Https is on' 120 'hiro https on')) { Skip-First "https isn't on" }
$script:CheckVars['e2ePy'] = $e2ePy
$script:CheckVars['e2eCert'] = Join-Path $e2eHome 'hiro.crt'
$script:CheckVars['httpsPy'] = Join-Path $Bundle 'areas\install\https.py'
$script:CheckVars['Name'] = $Name
if (-not (Test-Check "the machine trusts Hiro's certificate" 300 {
        & $e2ePy $httpsPy $Name file $e2eCert | Out-String
        $kept = Import-Certificate -FilePath $e2eCert -CertStoreLocation Cert:\LocalMachine\Root
        $kept | Out-String
        [bool]$kept
    })) { Skip-First "the machine didn't take the certificate" }
Invoke-Walk 'https opens with no warning; a recording, a copy' 'recorded' 120 'secure' | Out-Null
$httpsOn = $script:SkipWhy  # why the walk at https can't be, when it can't
Skip-Rest $answers

Set-Group 'The admin, in the browser'
Invoke-Walk "the admin opens at $Name.local" 'the sign-in form shows' 120 'opens' | Out-Null
if (-not (Invoke-Walk 'the owner signs in' 'the dashboard shows' 120 "sign-in $owner")) {
    Skip-First "the owner couldn't sign in"
}
Invoke-Walk 'Providers shows the AI key (Scan environment)' '' 120 'providers' | Out-Null
$gated = $script:SkipWhy  # steps.ps1's Skip-Rest: only the app's step is skipped when CodeHiro doesn't run
if (-not $gated -and -not [bool](Test-CodeHiro | Select-Object -Last 1)) {
    Skip-Rest "CodeHiro doesn't run here: onboarding's CodeHiro steps say why"
}
Invoke-Walk 'the Apps tile opens CodeHiro, signed in' 'signed in' 300 'app CodeHiro' | Out-Null
Skip-Rest $gated

# The same walk at https
Set-Group 'Signed in at https'
if (-not $script:SkipWhy) { Skip-Rest $httpsOn }
if (-not (Invoke-WalkHttps 'the owner signs in at https' 'the dashboard shows' 120 "sign-in $owner")) {
    Skip-First "the owner couldn't sign in at https"
}
$gated = $script:SkipWhy
if (-not $gated -and -not [bool](Test-CodeHiro | Select-Object -Last 1)) {
    Skip-Rest "CodeHiro doesn't run here: onboarding's CodeHiro steps say why"
}
Invoke-WalkHttps 'the Apps tile opens CodeHiro from https, signed in' 'signed in' 300 'app CodeHiro' | Out-Null
Skip-Rest $gated

Invoke-Step 'problems in the logs' ok '' 300 "hiro logs problems --since $e2eSince --json | $e2eLogs problems" | Out-Null
Invoke-Step 'service log has no error' ok '' 300 "type `"$serviceLogs\hiro.err.log`" | $e2eLogs service" | Out-Null
