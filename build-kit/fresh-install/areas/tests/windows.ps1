# The tests area on Windows (dot-sourced by run-windows.ps1, on steps.ps1): the core's own test suites, as the PC's
# check runs them, in a copy of the core's tree with a test environment of its own: uv (there already when the
# install area ran), the copy, its environment from the lock (`uv sync`, through the package cache), the lock's
# versions kept, then each suite of areas\tests\suites.txt a step (suites.py). A failed test is a product failure,
# with its lines in the report; a test that can't pass here, or that the code skips, is named there with why.
$tests = 'C:\hiro-tests'  # a copy of the core's code (run-windows.ps1: $CoreCode), never the bundle's
$testsPy = "$tests\hiroserver\.venv\Scripts\python.exe"
$suitesPy = 'C:\hiro-test\suites.py'
$script:CheckVars['tests'] = $tests
$script:CheckVars['testsPy'] = $testsPy
$script:CheckVars['suitesPy'] = $suitesPy
$script:CheckVars['coreCode'] = $CoreCode

$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"  # where uv's installer puts it; every step's process takes it
# No progress bar: the installer's Expand-Archive draws one in PowerShell 5.1, and with no console under SSH (the
# Windows VMs on Simone) it fails ("Access is denied"), as the install area's uv step found
$uv = 'where uv || powershell -ExecutionPolicy ByPass -c "$ProgressPreference=''SilentlyContinue''; irm https://astral.sh/uv/install.ps1 | iex"'
Set-Group 'The test environment'
if (-not (Invoke-Step 'uv' ok '' 600 $uv)) { Skip-Rest "uv didn't install" }
# Microsoft's C++ runtime, as `hiro service install` brings it (hirocli's cpp_runtime.py): Kuzu and onnxruntime load
# MSVCP140.dll, which a fresh Windows lacks, and the PC's check runs where it is installed. Without it every test that
# loads either failed ("DLL load failed"). The installer is the pinned one run-windows.ps1 put in the downloads folder
$cpp = Test-Check "Microsoft's C++ runtime" 600 {
    $dll = Join-Path $env:SystemRoot 'System32\msvcp140.dll'
    if (Test-Path $dll) { 'already installed'; $true; return }
    $exe = 'C:\ProgramData\HiroLeague\cache\downloads\vc_redist.x64.exe'
    if (-not (Test-Path $exe)) { "no installer at $exe (a --fresh run brings no pinned downloads)"; $false; return }
    # A GUI program: Start-Process waits for it, & would not. 3010: a restart finishes it; 1638: installed already
    $p = Start-Process -FilePath $exe -ArgumentList '/install', '/quiet', '/norestart' -Wait -PassThru
    "exit $($p.ExitCode)"
    (@(0, 3010, 1638) -contains $p.ExitCode) -and (Test-Path $dll)
}
if (-not $cpp) { Skip-Rest "Microsoft's C++ runtime didn't install" }
$copied = Test-Check "the core's tree copied out" 300 {
    robocopy $CoreCode $tests /E /NFL /NDL /NJH /NJS /NP | Out-Null
    "robocopy: exit $LASTEXITCODE"
    ($LASTEXITCODE -lt 8)
}
if (-not $copied) { Skip-Rest "the core's tree wasn't copied" }
# As the PC's check: `uv sync` in hiroserver, the workspace with its dev tools (pytest, pytest-xdist)
if (-not (Invoke-Step 'test environment (uv sync)' ok '' 3600 "cd /d $tests\hiroserver && uv sync --python 3.12")) {
    Skip-Rest "the test environment didn't install"
}
Test-Check "the lock's versions" 120 {
    & $testsPy $suitesPy lock $CoreCode\hiroserver\uv.lock "$tests\hiroserver\uv.lock"
    ($LASTEXITCODE -eq 0)
} | Out-Null
Set-Group 'The suites'
foreach ($line in (Get-Content 'C:\hiro-test\areas\tests\suites.txt')) {
    if (-not $line -or $line.StartsWith('#')) { continue }
    # Six fields a line: named one by one, since the last of a list of variables takes every field left over (the
    # limit was an array, and no suite ran)
    $key, $name, $limit, $null, $null, $null = $line -split '\|'
    Invoke-Step $name ok '' ([int]$limit) "$testsPy $suitesPy run $tests windows $key" | Out-Null
}
