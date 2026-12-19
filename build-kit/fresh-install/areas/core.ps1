# What the areas after install share on Windows (dot-sourced by an area's script, on steps.ps1). Each of them starts
# from a machine with no core, whatever an earlier area of the run left there, so it tests its own whole path: a first
# install, or a release first.
$script:CoreHome = 'C:\ProgramData\HiroLeague'
$script:CheckVars['CoreHome'] = $script:CoreHome

# No private key in any file of the Hiro home, the folders named left out (as core.sh's no_key_left)
function Test-NoKeyLeft([string[]]$Out) {
    $left = @(Get-ChildItem $CoreHome -Directory -Force -ErrorAction SilentlyContinue | Where-Object { $Out -notcontains $_.Name } |
        Get-ChildItem -Recurse -File -Force -ErrorAction SilentlyContinue |
        Select-String -Pattern 'PRIVATE KEY-----' -SimpleMatch -List -ErrorAction SilentlyContinue)
    foreach ($f in $left) { Write-Host "a key left behind: $($f.Path)" }
    $left.Count -eq 0
}

# The core an earlier area left, taken away by the core's own commands (its service, every workspace, the program),
# then what those keep on purpose (the Hiro home, its secrets file in it), so the next install is a first one. The
# pinned downloads in the Hiro home stay: the run put them there for every install. A machine with no core has
# nothing to clear. Runs in a check's own PowerShell (steps.ps1).
function Clear-Core {
    if (-not (Get-Command hiro -ErrorAction SilentlyContinue)) { 'no core on this machine'; return $true }
    # A person's own workspaces: the service's data goes with the Hiro home below
    Remove-Item Env:HIRO_DATA_DIR -ErrorAction SilentlyContinue
    foreach ($line in @('hiro service uninstall', 'hiro uninstall --purge --yes', 'uv tool uninstall hiroleague')) {
        "> $line"
        & cmd.exe /d /c "$line 2>&1"
        if ($LASTEXITCODE -ne 0) { "exit $LASTEXITCODE"; return $false }
        # The service's data is kept, the certificate's key in it, and deleted below; the front door's folder stays
        # too, and it must keep no key
        if (-not (Test-NoKeyLeft 'cache', 'releases', 'python', 'channels', 'data')) { return $false }
    }
    Get-ChildItem $CoreHome -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne 'cache' } |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem $CoreHome -Force -ErrorAction SilentlyContinue | Select-Object Name | Out-String
    if (-not (Test-NoKeyLeft 'cache')) { return $false }
    if (Get-Command hiro -ErrorAction SilentlyContinue) { 'hiro is still on the PATH'; return $false }
    'the core is gone'
    $true
}

# The service's secrets file, as `hiro service status` names it
function Get-SecretsFile {
    $text = & hiro service status 2>&1 | Out-String
    if ($text -match '(?m)^\s*Secrets:\s*(\S.*?)\s*$') { return $Matches[1] }
    return ''
}

# A Python 3.12 for the areas' helpers: uv's (the one the core runs on)
$script:Py = 'uv run --no-project --python 3.12 python'
$script:CheckFunctions += 'Clear-Core', 'Test-NoKeyLeft', 'Get-SecretsFile'
