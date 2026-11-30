"""Install Hiro League fresh on a throwaway machine, along a person's whole path, and write one result.

    uv run --project hiroserver python build-kit/fresh-install/fresh.py linux [--keep]
    uv run --project hiroserver python build-kit/fresh-install/fresh.py windows [--keep]
    uv run --project hiroserver python build-kit/fresh-install/fresh.py simone [--distro <name>|all] [--keep]
    uv run --project hiroserver python build-kit/fresh-install/fresh.py mac [--keep]

Run from the root of a hiroleague checkout. Everything lands in ``C:\\hiro\\test-packages\\fresh`` (``--root``):

1. **The bundle, as it ships** (``runs/<time>/bundle``): the core's packages at this checkout's HEAD
   (``build-kit/package.py --core``: its committed code, nothing uncommitted, with the admin pages this checkout
   built, every wheel stamped with HEAD's release, as the deploy installs them on Simone), Hello's test wheels (0.1.0,
   and 0.1.1 to 0.1.3 for the three upgrade paths) with the kits' wheels beside them, and the run scripts. The same
   bundle a person unzips (the clean laptop's hiro-clean-pc.zip).
2. **A fresh machine:**
   - ``linux``: a new WSL distro of Ubuntu 24.04 (Simone's release) with systemd, imported from a pristine image kept
     in ``ubuntu-24.04.tar`` (downloaded once by ``wsl --install``), a person with sudo, then removed (``--keep``
     keeps it: ``wsl -d <its name>``). Needs nothing of an administrator.
   - ``windows``: a new Windows Sandbox (``fresh.wsb``: the bundle mapped read-only, the results folder writable,
     run-windows.ps1 at logon). It closes itself at the end (``--keep`` leaves it open). Needs the Sandbox switched
     on once (an administrator, then a restart).
   - ``simone``: a new virtual machine on Simone per distribution (simone-vm.sh: libvirt, the distribution's official
     cloud image, a person with sudo, 2 CPUs and 4 GB on libvirt's NAT network), deleted after the run; Simone then
     asks for the core's name, as another machine. Ubuntu 24.04 and Debian 13 (``--distro all``: one after
     the other). Needs Michel's account's libvirt group, no sudo; it touches only machines and volumes
     named ``hiro-fresh-*``.
   - ``mac``: the macOS test VM on Simone (aicam's ``docs/macos-test-vm.md``: Sequoia, Intel), put back to its
     snapshot ``ready`` before the run and after it (``--keep`` leaves it running as the run left it). Its path ends
     with a restart of the Mac, then checks the core came back by itself (launchd, as a new process) and answers at
     its name. Needs ``ssh mac-test`` (the PC's ``~/.ssh/config``, through Simone).
3. **The result:** ``runs/<time>/results/result.md`` (simone: ``runs/<time>/<distro>/results``; one table: each
   step, PASS or FAIL, its time, its log) and ``result.json``. The run script inside the machine walks the path:
   uv, the core, ``hiro service install``, Hello's install, 0.1.3 (goes back), 0.1.2 (stays), 0.1.1 (upgrades), its
   removal, WhatsApp's install, upgrade and removal, the phones' channel refused, the core's LAN name, the service's
   log read for problems.

**The package cache** (the default; ``--fresh`` skips it): every file uv downloads (PyPI's packages, its Pythons)
comes through a cache on Simone (cache-start.sh: proxpi for PyPI, python_mirror.py for the Pythons, kept in
``~/hiro-fresh/cache``), which downloads each file once and serves it from disk after. uv still picks every version
(a list of versions older than 30 minutes is asked again), so a build that changes one package downloads that one.
The only difference from a person's machine: uv's machine-wide settings file points at the cache.

**The pinned downloads** (the same default; ``--fresh`` skips them too): WinSW and Caddy from GitHub, Microsoft's C++
runtime installer. Kept once in ``<root>/downloads`` (each checked: WinSW and Caddy by the hash the core pins, the
installer by Microsoft's signature; WinSW or Caddy downloaded again only when the core pins a new one), and put in
the machine's downloads folder (``<Hiro home>/cache/downloads``) before the core installs, where the core looks first.

Nothing here touches this PC's or Simone's own Hiro League: no service, no uv tool, no workspace; the machine is
thrown away.
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
ADMIN_PAGES = Path("hiroserver/hirocli/src/hirocli/admin_svelte/static")
DEFAULT_ROOT = Path(r"C:\hiro\test-packages\fresh")
UBUNTU = "Ubuntu-24.04"
PERSON = "person"
# Inside the Sandbox: where the bundle and the results are mapped
SANDBOX_BUNDLE = r"C:\fresh\bundle"
SANDBOX_RESULTS = r"C:\fresh\results"
_WAIT_S = 3 * 3600  # a first run downloads uv, Python, every package, WinSW and Caddy
# The package cache on Simone (cache-start.sh): every machine reaches it at Simone's LAN address (the VMs too, through
# their NAT network)
CACHE_HOST = "192.168.1.10"
CACHE_INDEX = f"http://{CACHE_HOST}:3141/index/"
CACHE_PYTHONS = f"http://{CACHE_HOST}:3142"


def say(text: str) -> None:
    print(text, flush=True)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, **kw)


# --- the bundle ----------------------------------------------------------------------------------------------------


def start_cache() -> None:
    """Start the package cache on Simone when it isn't running (cache-start.sh): PyPI and uv's Pythons."""
    run(["ssh", SIMONE, "mkdir -p hiro-fresh"])
    run(["scp", "-q", str(HERE / "cache-start.sh"), str(HERE / "python_mirror.py"), f"{SIMONE}:hiro-fresh/"])
    run(["ssh", SIMONE, "bash hiro-fresh/cache-start.sh"])


def pinned_downloads(system: str) -> list[tuple[str, str]]:
    """What the core downloads on a fresh machine of that system, as (address, SHA-256): what the run preloads."""
    from hiro_commons.winsw_service import WINSW_SHA256, WINSW_URL
    from hirocli import caddy_release

    archive, sha256 = caddy_release.ARCHIVES[(system, "amd64")]
    files = [(f"{caddy_release.RELEASE_URL}/{archive}", sha256)]
    if system == "windows":
        files.append((WINSW_URL, WINSW_SHA256))
    return files


def fill_downloads(kept: Path, out: Path, system: str) -> None:
    """Put the pinned downloads of that system in ``out``, downloaded into ``kept`` only when it lacks them."""
    from hiro_commons.fetch import fetch_checked, shared_name

    from hirocli import cpp_runtime

    out.mkdir(parents=True)
    for url, sha256 in pinned_downloads(system):
        name = shared_name(url, sha256)
        if fetch_checked(url, kept / name, sha256):
            say(f"Downloaded once, kept in {kept}: {name}")
        shutil.copy2(kept / name, out / name)
    if system == "windows":
        installer = kept / cpp_runtime.INSTALLER
        if not installer.is_file():
            part = installer.with_name(installer.name + ".part")
            with urllib.request.urlopen(cpp_runtime.INSTALLER_URL, timeout=600) as response, part.open("wb") as fh:  # noqa: S310 — Microsoft's fixed link
                shutil.copyfileobj(response, fh)
            if cpp_runtime.SIGNER not in cpp_runtime.signer_of(part):
                part.unlink()
                raise SystemExit(f"{cpp_runtime.INSTALLER_URL} isn't signed by Microsoft: nothing kept")
            part.replace(installer)
            say(f"Downloaded once, kept in {kept}: {installer.name}")
        shutil.copy2(installer, out / installer.name)


def build_bundle(out: Path, *, close: bool, cache: bool) -> str:
    """The bundle as it ships; returns the commit it holds."""
    commit = run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = run(["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=no"], capture_output=True,
                text=True).stdout.strip()
    if dirty:
        say(f"Note: this checkout has uncommitted changes; the bundle holds the commit {commit} only.")
    pages = REPO / ADMIN_PAGES
    if not (pages / "index.html").is_file():
        raise SystemExit(f"The admin pages aren't built here ({pages}): npm --prefix admin_frontend run package:python")
    say(f"Bundle: the core's packages at {commit}, with its admin pages, Hello's wheels → {out}")
    python = sys.executable
    run([python, str(REPO / "build-kit" / "package.py"), "--core", "--rev", "HEAD", "--admin-pages", str(pages),
         "--out", str(out / "hiroleague")], cwd=REPO)
    say(f"The core's packages carry {(out / 'hiroleague' / 'VERSION').read_text(encoding='utf-8').strip()}")
    hello = out / "hello"
    run([python, str(REPO / "build-kit" / "package.py"), str(REPO / "build-kit" / "test-app"), "--out", str(hello),
         "--ui-built"], cwd=REPO)
    run([python, str(REPO / "build-kit" / "test-app" / "variants.py"), "--out", str(hello)], cwd=REPO)
    for script in ("run-linux.sh", "run-windows.ps1", "run-mac.sh", "read_logs.py"):
        shutil.copy2(HERE / script, out / script)
    (out / "COMMIT").write_text(commit + "\n", encoding="utf-8")
    if close:
        (out / "CLOSE").write_text("close the machine when the run ends\n", encoding="utf-8")
    if cache:  # the run scripts point the machine's uv at the cache (--fresh: no file, the internet as a person's)
        # \n alone: written on Windows, a \r\n ended up inside the Linux machine's uv settings
        (out / "CACHE").write_text(f"{CACHE_INDEX} {CACHE_PYTHONS}\n", encoding="utf-8", newline="\n")
    return commit


# --- Windows Sandbox -----------------------------------------------------------------------------------------------


def wsb(bundle: Path, results: Path) -> str:
    """The Sandbox's configuration: the bundle read-only, the results writable, the run script at logon."""
    command = (f"powershell.exe -NoProfile -ExecutionPolicy Bypass -File {SANDBOX_BUNDLE}\\run-windows.ps1 "
               f"-Bundle {SANDBOX_BUNDLE} -Results {SANDBOX_RESULTS}")
    return f"""<Configuration>
  <Networking>Enable</Networking>
  <MemoryInMB>8192</MemoryInMB>
  <MappedFolders>
    <MappedFolder>
      <HostFolder>{bundle}</HostFolder>
      <SandboxFolder>{SANDBOX_BUNDLE}</SandboxFolder>
      <ReadOnly>true</ReadOnly>
    </MappedFolder>
    <MappedFolder>
      <HostFolder>{results}</HostFolder>
      <SandboxFolder>{SANDBOX_RESULTS}</SandboxFolder>
      <ReadOnly>false</ReadOnly>
    </MappedFolder>
  </MappedFolders>
  <LogonCommand>
    <Command>{command}</Command>
  </LogonCommand>
</Configuration>
"""


def run_windows(run_dir: Path, bundle: Path, results: Path) -> None:
    sandbox = shutil.which("WindowsSandbox.exe") or r"C:\Windows\System32\WindowsSandbox.exe"
    if not Path(sandbox).is_file():
        raise SystemExit("Windows Sandbox isn't switched on. In an administrator PowerShell: Enable-WindowsOptionalFeature "
                         "-Online -FeatureName Containers-DisposableClientVM -All, then restart.")
    config = run_dir / "fresh.wsb"
    config.write_text(wsb(bundle, results), encoding="utf-8")
    say(f"Windows Sandbox: {config}")
    subprocess.Popen([sandbox, str(config)])
    wait_for(results)


# --- WSL -----------------------------------------------------------------------------------------------------------


def wsl(*args: str, **kw) -> subprocess.CompletedProcess:
    return run(["wsl.exe", *args], **kw)


def pristine_image(root: Path) -> Path:
    """Ubuntu 24.04 as it comes, exported once: each run imports a new distro from it."""
    image = root / "ubuntu-24.04.tar"
    if image.is_file():
        return image
    name = "hiro-fresh-image"
    say(f"First run: downloading {UBUNTU} once → {image}")
    wsl("--install", UBUNTU, "--name", name, "--location", str(root / "image-distro"), "--no-launch")
    try:
        wsl("--export", name, str(image))
    finally:
        subprocess.run(["wsl.exe", "--unregister", name], check=False)
    return image


def to_linux(path: Path) -> str:
    """A Windows path as WSL mounts it: C:\\a\\b → /mnt/c/a/b."""
    return "/mnt/" + path.drive[0].lower() + path.as_posix()[2:]


SETUP = f"""set -e
useradd -m -s /bin/bash -G sudo {PERSON}
echo '{PERSON} ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/{PERSON}
# No Windows programs and no Windows PATH inside: a fresh machine has neither
printf '[boot]\\nsystemd=true\\n[user]\\ndefault={PERSON}\\n[interop]\\nenabled=false\\nappendWindowsPath=false\\n' > /etc/wsl.conf
"""


def run_linux(root: Path, run_dir: Path, bundle: Path, results: Path, *, keep: bool) -> None:
    image = pristine_image(root)
    name = f"hiro-fresh-{run_dir.name}"
    wsl("--import", name, str(run_dir / "distro"), str(image))
    try:
        wsl("-d", name, "-u", "root", "--", "bash", "-c", SETUP)
        wsl("--terminate", name)  # the next start has systemd and the person
        home_bundle = f"/home/{PERSON}/hiro-test"
        wsl("-d", name, "-u", PERSON, "--", "cp", "-r", to_linux(bundle), home_bundle)
        say(f"WSL {name}: the person's path (its output below)")
        subprocess.run(["wsl.exe", "-d", name, "-u", PERSON, "--cd", "~", "--", "bash",
                        f"{home_bundle}/run-linux.sh", home_bundle, to_linux(results)], check=False)
    finally:
        if keep:
            say(f"Kept: wsl -d {name}   (remove it: wsl --unregister {name})")
        else:
            subprocess.run(["wsl.exe", "--unregister", name], check=False)
    if not (results / "finished").is_file():
        raise SystemExit(f"The run script stopped before its result: see its output above and {results / 'logs'}")


# --- Simone: a throwaway virtual machine per distribution ---------------------------------------------------------

SIMONE = "simone"  # the server, as ssh names it
# The distributions the core is tried on (Michel, Nov 27, 2026: no others for now)
DISTROS = ("ubuntu-24.04", "debian-13")


def run_simone(run_dir: Path, bundle: Path, distro: str, *, keep: bool) -> Path:
    """One throwaway machine on Simone (simone-vm.sh: libvirt, the distribution's cloud image); returns its results."""
    name = f"{run_dir.name}-{distro}"
    remote = f"hiro-fresh/runs/{name}"
    local = run_dir / distro
    local.mkdir(parents=True)
    tar = bundle_tar(run_dir, bundle)
    run(["ssh", SIMONE, f"mkdir -p {remote}"])
    run(["scp", "-q", str(tar), str(HERE / "simone-vm.sh"), f"{SIMONE}:{remote}/"])
    say(f"Simone: {distro} in a throwaway machine (its output below)")
    subprocess.run(["ssh", SIMONE, "bash", f"{remote}/simone-vm.sh", distro, name, *(["--keep"] if keep else [])],
                   check=False)
    subprocess.run(["scp", "-q", "-r", f"{SIMONE}:{remote}/results", str(local)], check=False)
    return local / "results"


def bundle_tar(run_dir: Path, bundle: Path) -> Path:
    """The bundle as one file, made once per run: what is copied to a machine on Simone."""
    tar = run_dir / "bundle.tar"
    if not tar.is_file():
        with tarfile.open(tar, "w") as out:
            out.add(bundle, arcname=".")
    return tar


# --- the macOS test VM on Simone (aicam's docs/macos-test-vm.md) ---------------------------------------------------

MAC = "mac-test"  # the VM, as ssh names it (the PC's ~/.ssh/config: through Simone)
MAC_VM = "macos-test"  # its libvirt name
MAC_DISK = "/srv/bulk/vms/macos-test/macos.qcow2"
MAC_READY = "ready"  # its snapshot: macOS signed out, SSH with the PC's key, sudo without a password
VIRSH = "virsh -c qemu:///system"
MAC_HOME = "hiro-test"  # the bundle and the results, in the person's home on the Mac
_MAC_BOOT_S = 300  # it boots in about 20 s


def mac_state() -> str:
    return run(["ssh", SIMONE, f"{VIRSH} domstate {MAC_VM}"], capture_output=True, text=True).stdout.strip()


def mac_answers() -> bool:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", MAC, "true"],
                          capture_output=True, check=False).returncode == 0


def wait_mac_up() -> None:
    deadline = time.monotonic() + _MAC_BOOT_S
    while not mac_answers():
        if time.monotonic() > deadline:
            raise SystemExit(f"The Mac VM has no SSH after {_MAC_BOOT_S // 60} min: look at its screen (aicam's "
                             "tools/macos-test/macos-test.sh shot)")
        time.sleep(5)


def stop_mac() -> None:
    """Shut macOS down, then put its disk back to the snapshot ``ready``."""
    if mac_state() != "shut off":
        # macOS doesn't answer libvirt's ACPI shutdown at its sign-in screen, so it is asked over SSH
        subprocess.run(["ssh", "-o", "BatchMode=yes", MAC, "sudo shutdown -h now"], capture_output=True, check=False)
        deadline = time.monotonic() + 120
        while mac_state() != "shut off":
            if time.monotonic() > deadline:
                # A shutdown right after a boot now and then hangs on the Apple logo (aicam's docs): forced off
                say("The Mac didn't shut down in 2 minutes: forced off")
                run(["ssh", SIMONE, f"{VIRSH} destroy {MAC_VM}"], capture_output=True)
                break
            time.sleep(3)
    run(["ssh", SIMONE, f"qemu-img snapshot -a {MAC_READY} {MAC_DISK}"])


def run_mac(run_dir: Path, bundle: Path, results: Path, *, keep: bool) -> None:
    """The macOS test VM from its snapshot ``ready``: the person's path, a restart of the Mac, then the core is back."""
    stop_mac()
    run(["ssh", SIMONE, f"{VIRSH} start {MAC_VM}"], capture_output=True)
    try:
        wait_mac_up()
        run(["scp", "-q", str(bundle_tar(run_dir, bundle)), f"{MAC}:bundle.tar"])
        run(["ssh", MAC, f"mkdir {MAC_HOME} && tar -xf bundle.tar -C {MAC_HOME}"])
        script = f"bash {MAC_HOME}/run-mac.sh {MAC_HOME} {MAC_HOME}/results"
        say("Mac: the person's path (its output below)")
        subprocess.run(["ssh", MAC, script], check=False)
        say("Mac: restarting it")
        # ssh ends with the connection the restart drops
        subprocess.run(["ssh", MAC, "sudo shutdown -r now"], capture_output=True, check=False)
        time.sleep(20)  # it still answers SSH as it goes down
        wait_mac_up()
        subprocess.run(["ssh", MAC, f"{script} restart"], check=False)
        archive = subprocess.run(["ssh", MAC, f"tar -cf - -C {MAC_HOME}/results ."], capture_output=True, check=False)
        if archive.returncode == 0:
            with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
                tar.extractall(results, filter="data")
    finally:
        if keep:
            say(f"Kept running: ssh {MAC}   (put it back: aicam's tools/macos-test/macos-test.sh stop, then revert "
                f"{MAC_READY})")
        else:
            stop_mac()
    if not (results / "finished").is_file():
        raise SystemExit(f"The run script stopped before its result: see its output above and {results / 'logs'}")


# --- the result ----------------------------------------------------------------------------------------------------


def wait_for(results: Path, timeout_s: int = _WAIT_S) -> None:
    deadline = time.monotonic() + timeout_s
    while not (results / "finished").is_file():
        if time.monotonic() > deadline:
            raise SystemExit(f"No result after {timeout_s // 60} min: see {results / 'logs'}")
        time.sleep(10)


def report(results: Path) -> bool:
    """Print one machine's result; True when every step passed."""
    result, summary = results / "result.md", results / "result.json"
    if not (result.is_file() and summary.is_file()):
        say(f"The run wrote no result: see {results / 'logs'}")
        return False
    say(result.read_text(encoding="utf-8"))
    say(f"Result: {result}")
    return bool(json.loads(summary.read_text(encoding="utf-8")).get("passed"))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Install Hiro League fresh on a throwaway machine.")
    parser.add_argument("system", choices=("linux", "windows", "simone", "mac"))
    parser.add_argument("--distro", choices=(*DISTROS, "all"), default=DISTROS[0],
                        help=f"simone: the distribution, or all of them one after another (default {DISTROS[0]})")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help=f"where runs go (default {DEFAULT_ROOT})")
    parser.add_argument("--keep", action="store_true", help="keep the machine after the run, to look inside")
    parser.add_argument("--fresh", action="store_true",
                        help="download everything from the internet, as a person's first install (default: through "
                             "the package cache on Simone, which downloads each file once)")
    args = parser.parse_args(argv)
    run_dir = args.root / "runs" / f"{datetime.now().astimezone():%Y%m%d-%H%M%S}-{args.system}"  # this PC's time
    bundle, results = run_dir / "bundle", run_dir / "results"
    results.mkdir(parents=True)
    if not args.fresh:
        start_cache()
    build_bundle(bundle, close=not args.keep, cache=not args.fresh)
    if not args.fresh:  # the run copies these into the machine's downloads folder before the core installs
        fill_downloads(args.root / "downloads", bundle / "downloads",
                       args.system if args.system in ("windows", "mac") else "linux")
    if args.system == "simone":
        distros = DISTROS if args.distro == "all" else (args.distro,)
        passed = {d: report(run_simone(run_dir, bundle, d, keep=args.keep)) for d in distros}
        if len(passed) > 1:
            say("\n".join(f"{'PASS' if ok else 'FAIL'}  {d}" for d, ok in passed.items()))
        return 0 if all(passed.values()) else 1
    if args.system == "windows":
        run_windows(run_dir, bundle, results)
    elif args.system == "mac":
        run_mac(run_dir, bundle, results, keep=args.keep)
    else:
        run_linux(args.root, run_dir, bundle, results, keep=args.keep)
    return 0 if report(results) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
