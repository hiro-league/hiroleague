# The end-to-end area on Windows (dot-sourced by run-windows.ps1, on steps.ps1): the household the onboarding area
# just set up, walked in a headless browser as its owner walks it: the admin opens at the core's name, the owner signs
# in through its form, Providers shows the AI provider kept in setup, and the dashboard's Apps tile opens CodeHiro's
# page, signed in through HiroLeague's one sign-in.
#
# It runs right after the onboarding area, in the same run (machines.pick_areas holds them together), on its core:
# $Name, $owner and LAB_PASSWORD are onboarding's, and so are the browser (Invoke-Walk, $browserReady), whether the
# household's setup is done ($setupDone) and the checks it reuses (Test-Admin, Test-CodeHiro).
$e2eLogs = "$script:Py $(Join-Path $Bundle 'read_logs.py')"
$e2eSince = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')  # this area's own span

if (-not $env:LAB_PASSWORD -or -not $Name) {
    Skip-Rest "it walks the household the onboarding area sets up, and that area didn't run before it"
}

if (-not $browserReady) { Skip-First "the onboarding area couldn't install its browser" }

Set-Group 'The admin, in the browser'
if (-not (Test-Check "the admin answers at $Name.local" 120 { Test-Admin })) { Skip-First "the admin doesn't answer" }
if (-not $setupDone) { Skip-First "the onboarding area didn't finish the household's setup" }
Invoke-Walk "the admin opens at $Name.local" 'the sign-in form shows' 120 'opens' | Out-Null
if (-not (Invoke-Walk 'the owner signs in' 'the dashboard shows' 120 "sign-in $owner")) {
    Skip-First "the owner couldn't sign in"
}
Invoke-Walk 'Providers shows the AI provider online' '' 120 'providers' | Out-Null
$gated = $script:SkipWhy  # steps.ps1's Skip-Rest: only the app's step is skipped when CodeHiro doesn't run
if (-not $gated -and -not [bool](Test-CodeHiro | Select-Object -Last 1)) {
    Skip-Rest "CodeHiro doesn't run here: onboarding's CodeHiro steps say why"
}
Invoke-Walk 'the Apps tile opens CodeHiro, signed in' 'signed in' 300 'app CodeHiro' | Out-Null
Skip-Rest $gated

Invoke-Step 'problems in the logs' ok '' 300 "hiro logs problems --since $e2eSince --json | $e2eLogs problems" | Out-Null
Invoke-Step 'service log has no error' ok '' 300 "type `"$serviceLogs\hiro.err.log`" | $e2eLogs service" | Out-Null
