# One run inside a fresh Windows (a new Windows Sandbox), started at its logon by fresh.py, never on a machine anyone
# uses: the probe (the machine itself: steps.ps1), the machine set up for the run (the bundle copied in as a person
# unzips it, the package cache, the pinned downloads, Defender up to date and quiet), then each area picked, in order
# (areas\<area>\windows.ps1).
#
#     run-windows.ps1 -Bundle <bundle folder> -Results <results folder> -Areas <areas, comma-separated>
#                     -CoreName <the core's name: machines.py's row>
#
# The bundle is fresh.py's (hiroleague\, hiroleague-code\, hello\, areas\), copied to C:\hiro-test. Each step's
# output goes to <results>\logs\NN-<step>.log and its line to <results>\steps.txt (steps.ps1); fresh.py writes the
# result from them.
# <results>\started says the run began, <results>\finished that it reached its end.
param(
    [Parameter(Mandatory = $true)][string]$Bundle,
    [Parameter(Mandatory = $true)][string]$Results,
    [string]$Areas = 'install',
    [Parameter(Mandatory = $true)][string]$CoreName
)
$env:HIRO_FRESH_NAME = $CoreName  # what the areas name the core: one name per machine
$ErrorActionPreference = 'Continue'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
$env:COLUMNS = '160'
$env:NO_COLOR = '1'
New-Item -ItemType Directory -Force $Results | Out-Null
. (Join-Path $Bundle 'steps.ps1')
[IO.File]::WriteAllText((Join-Path $Results 'steps.txt'), '', $script:Utf8)
[IO.File]::WriteAllText((Join-Path $Results 'started'), 'started', $script:Utf8)

if (Invoke-Probe $Bundle) {
    $script:CheckVars['bundle'] = $Bundle
    $ready = Test-Check 'the bundle copied in' 600 {
        robocopy $bundle C:\hiro-test /E /NFL /NDL /NJH /NJS /NP | Out-Null
        "robocopy: exit $LASTEXITCODE"
        ($LASTEXITCODE -lt 8)
    }
    # The package cache (fresh.py, unless --fresh): uv's machine-wide settings, which every uv here obeys (the
    # person's, the service's, the core's own for apps), point at Simone's cache. The only difference from a
    # person's machine.
    if ($ready -and (Test-Path (Join-Path $Bundle 'CACHE'))) {
        $ready = Test-Check 'uv set to the package cache' 60 {
            New-Item -ItemType Directory -Force 'C:\ProgramData\uv' | Out-Null
            $toml = "python-install-mirror = `"$pythons`"`n`n[[index]]`nurl = `"$index`"`ndefault = true`n"
            [IO.File]::WriteAllText('C:\ProgramData\uv\uv.toml', $toml, (New-Object Text.UTF8Encoding($false)))
            Get-Content 'C:\ProgramData\uv\uv.toml' | Out-String
            Test-Path 'C:\ProgramData\uv\uv.toml'
        }
    }
    # The pinned downloads (fresh.py, unless --fresh): WinSW, Caddy and Microsoft's C++ runtime installer, in the
    # machine's downloads folder, where the core looks first (each still checked there: the hash it pins, Microsoft's
    # signature)
    if ($ready -and (Test-Path (Join-Path $Bundle 'downloads\windows'))) {
        $ready = Test-Check 'the pinned downloads in place' 120 {
            New-Item -ItemType Directory -Force 'C:\ProgramData\HiroLeague\cache\downloads' | Out-Null
            Copy-Item (Join-Path $bundle 'downloads\windows\*') 'C:\ProgramData\HiroLeague\cache\downloads'
            Get-ChildItem 'C:\ProgramData\HiroLeague\cache\downloads' | Select-Object Name, Length | Out-String
            $?
        }
    }
    # Defender up to date and idle, as on a real PC, before anything is installed and timed (steps.ps1's
    # Update-Defender says why)
    if ($ready) {
        $script:CheckFunctions += @('Update-Defender', 'Get-DefenderSample', 'Test-DefenderQuiet')
        $ready = Test-Check 'Defender up to date and quiet' 1500 { Update-Defender 'C:\hiro-test\defender' }
    }
    if ($ready) {
        # The core's packages (fresh.py: build-kit/package.py --core), every wheel stamped with one release: what the
        # areas install, as a person does ($CoreInstall: uv tool install's arguments). Its code is beside them, for the
        # tests area (hiroleague-code\).
        $script:Core = 'C:\hiro-test\hiroleague'
        $script:CoreVersion = (Get-Content (Join-Path $Core 'VERSION') -TotalCount 1).Trim()
        $script:CoreWheel = (Get-ChildItem (Join-Path $Core "hiroleague-$CoreVersion-*.whl") | Select-Object -First 1).FullName
        $script:CoreInstall = "--find-links $Core --constraints $Core\hiro-constraints.txt `"$CoreWheel`""
        $script:CoreCode = 'C:\hiro-test\hiroleague-code'
        foreach ($a in ($Areas -split ',')) {
            Set-Area $a
            . (Join-Path $Bundle "areas\$a\windows.ps1")
        }
    }
}

[IO.File]::WriteAllText((Join-Path $Results 'finished'), 'done', $script:Utf8)
if (Test-Path (Join-Path $Bundle 'CLOSE')) { shutdown /s /t 5 }
