# The upgrade area on Windows (dot-sourced by run-windows.ps1, on steps.ps1): the core's last release installed as a
# person installed it then (from PyPI, through the cache), a household made on it (its workspace, a character, an AI
# key), then the core upgraded to the commit under test with the command `hiro upgrade` runs, and the household back
# with its data on the new core.
#
# The release is the newest version tag that PyPI holds (fresh.py writes it in RELEASE). It starts from a machine with
# no core (areas\core.ps1): an earlier area's core is taken away first. The key is no real one: stored unchecked, never
# used.
. (Join-Path $Bundle 'areas\core.ps1')
$release = (Get-Content (Join-Path $Bundle 'RELEASE') -TotalCount 1).Trim()
$commit = (Get-Content (Join-Path $Bundle 'COMMIT') -TotalCount 1).Trim()
$household = 'C:\hiro-test\areas\upgrade\household.py'
$before = Join-Path $Results "household-on-$release.json"
$readLogs = "$script:Py C:\hiro-test\read_logs.py"

# 0.2.0 stores a key in the system's keyring; where none answers its error message itself crashed (a TypeError, fixed
# since): a known issue of the release, after which the key is only in the environment, and household.py asks for none
function Add-ReleaseKey {
    $env:OPENAI_API_KEY = 'sk-lab-not-a-real-key'
    $out = (cmd /c 'hiro provider scan-env --import-keys 2>&1') -join "`n"
    $out
    if ($out -match "unexpected keyword argument 'provider_id'") {
        'a known issue of the release: no keyring answers here, and its error crashed; the key stays in the environment'
    }
    ($out -match 'Imported 1') -or ($out -match "unexpected keyword argument 'provider_id'")
}
$script:CheckFunctions += 'Add-ReleaseKey'

if (-not (Test-Check 'no core left from an earlier area' 900 { Clear-Core })) { Skip-Rest "an earlier area's core couldn't be taken away" }
# This area's core is a person's own, in their profile: never the service's data the install area pointed at
Remove-Item Env:HIRO_DATA_DIR -ErrorAction SilentlyContinue
if (-not (Invoke-Step 'uv' ok '' 600 'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"')) {
    Skip-Rest "uv didn't install"
}
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"  # every step's process takes it
if (-not (Invoke-Step "release $release (uv tool install)" ok '' 3600 "uv tool install --python 3.12 hiroleague==$release")) {
    Skip-Rest "the release didn't install"
}
if (-not (Invoke-Step 'workspace setup (release)' ok '' 600 'hiro workspaces setup --non-interactive --skip-autostart')) {
    Skip-Rest "the release's setup failed"
}
if (-not (Invoke-Step 'start (release)' ok '' 300 'hiro start')) { Skip-Rest "the release didn't start" }
Invoke-Step 'a character (release)' ok 'lab-friend' 120 'hiro character create lab-friend "Lab Friend" --description "made on the release"' | Out-Null
Test-Check 'an AI key (release)' 120 { Add-ReleaseKey } | Out-Null
if (-not (Invoke-Step 'its household read (release)' ok '' 120 "$script:Py $household record `"$before`"")) {
    Skip-Rest "the household on the release couldn't be read"
}
Invoke-Step 'stop (release)' ok '' 300 'hiro stop' | Out-Null

$upgraded = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
# `hiro upgrade`'s own command for a uv install (tools/server.py): the commit isn't on PyPI, so it comes from the
# bundle, as the core does
if (-not (Invoke-Step "upgrade to $commit" ok '' 3600 "uv tool install --upgrade --reinstall --python 3.12 $CoreInstall")) {
    Skip-Rest "the upgrade didn't install"
}
Invoke-Step "the commit's core is the one on the PATH" ok '' 60 'hiro people --help' | Out-Null  # the release has no people
if (-not (Invoke-Step 'start after the upgrade' ok '' 300 'hiro start')) { Skip-Rest "the core didn't start after the upgrade" }
Invoke-Step 'the household is back with its data' ok '' 120 "$script:Py $household same `"$before`"" | Out-Null
Invoke-Step 'still http alone: https is off' ok 'There is no certificate' 120 'hiro https status' | Out-Null
Invoke-Step 'the family list is there (new on this core)' ok '' 120 'hiro people list' | Out-Null
if (-not $script:SkipWhy) { Start-Sleep -Seconds 60 }  # a server that fails after its start ends in this time
Invoke-Step 'the server still runs after 60 s' ok 'Server running +yes' 60 'hiro status' | Out-Null
Invoke-Step 'no problems since the upgrade' ok '' 300 "hiro logs problems --since $upgraded --json | $readLogs problems" | Out-Null
