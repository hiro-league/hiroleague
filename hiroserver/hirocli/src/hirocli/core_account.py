"""The core's own account on Linux and the Mac, and what the service install sets up around it (the design's phase 13,
"the core under its own account"; Windows' is ``NT SERVICE\\hiro``, windows_service).

The service install, as root, makes:

- **the account** ``hiro``: a system account on Linux (``useradd --system``), a hidden one on a Mac (ids 400 to 499, as
  each app's: app_system), with no password, no login shell and no sudo; its home is its data folder;
- **the group** ``hiro``, the account's own, with the person installing (``SUDO_USER``) added: the administrators read
  the core's data and its control token through it (a new group reaches a terminal at the next sign-in);
- **the owners** of the Hiro home (``program_owners``): the home itself, ``releases/``, ``current``, ``python/`` and
  ``bin/`` are root's, readable by all; ``data/`` the core's, closed to all but its group (0750); ``channels/`` the
  core's;
- **the sudo lines** (``sudoers_text``), one file of the installer's, ``/etc/sudoers.d/hiro``, checked by visudo
  before it is put in place: for each administrator in the group, starting and stopping the service, the server
  deploy's database copy and release install (Linux), and running ``<home>/current/bin/hiro`` as the core's account.
  The core's account gets no line.

Pure rules (the paths, the modes, the sudoers text) are kept apart from what touches the system, so the tests check
them on any system.
"""

from __future__ import annotations

import fnmatch
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from hiro_commons.log import Logger
from hiro_commons.systemd_service import ServiceError, ServiceUser

from .release_install import DATA_FOLDER

log = Logger.get("CLI.SERVICE")

CORE_ACCOUNT = "hiro"
CORE_GROUP = "hiro"  # the account's own group: the administrators the installer adds read the core's data through it
SUDOERS_FILE = PurePosixPath("/etc/sudoers.d/hiro")  # no dot in the name: sudo skips such files in sudoers.d
VISUDO = "/usr/sbin/visudo"
SYSTEMCTL = "/usr/bin/systemctl"  # the deploy's (deploy/deploy.sh): the sudo line names the path it runs
LAUNCHCTL = "/bin/launchctl"
SNAPSHOT_HELPER = "/usr/local/sbin/hiro-db-snapshot"  # the server deploy's root helpers (deploy/)
RELEASE_HELPER = "/usr/local/sbin/hiro-release"
_NAME = re.compile(r"[a-z_][a-z0-9_-]*")
_TIMEOUT_S = 120
# The folders of the Hiro home that hold the program, which root's administrator step runs: root's, readable by all
PROGRAM_PARTS = ("releases", "python", "bin")
DATA_MODE = 0o750
PROGRAM_MODE = 0o755


def data_folder(home: Path) -> Path:
    """The core's data on Linux and the Mac, as on Windows: ``<home>/data``."""
    return home / DATA_FOLDER


@dataclass(frozen=True)
class Owner:
    """Who owns one path of the Hiro home, and its mode."""

    path: str  # from the home ("" is the home itself)
    owner: str  # "root" or "core"
    mode: int
    whole: bool = False  # everything inside too


def program_owners() -> list[Owner]:
    """The owner and mode of each Hiro home path the install sets (the design's §8). Pure."""
    return [
        Owner("", "root", PROGRAM_MODE),
        *(Owner(part, "root", PROGRAM_MODE, whole=True) for part in PROGRAM_PARTS),
        Owner(DATA_FOLDER, "core", DATA_MODE, whole=True),
        Owner("channels", "core", PROGRAM_MODE, whole=True),
    ]


def _sudo_path(path: str) -> str:
    """A path in a sudoers line: a space (the Mac's Hiro home) and sudoers' own special characters escaped."""
    return re.sub(r"([\\ ,:=()!])", r"\\\1", path)


def sudoers_text(system: str, admins: list[str], home: str, service: str) -> str:
    """The installer's sudoers file: each administrator's passwordless lines (the design's §8, "The passwordless
    lines"), or an empty string with no administrator. ``service`` is the unit (hiro.service) or the LaunchDaemon's
    label (com.hiroleague.hiro). Pure."""
    for name in (*admins, CORE_ACCOUNT):
        if not _NAME.fullmatch(name):
            raise ServiceError(f"{name!r} can't be named in a sudoers line.")
    people = sorted({a for a in admins if a not in (CORE_ACCOUNT, "root")})
    if not people:
        return ""
    hiro = _sudo_path(f"{home.rstrip('/')}/current/bin/hiro")
    if system == "darwin":
        target = f"system/{service}"
        root_cmds = [f"{LAUNCHCTL} kickstart {target}", f"{LAUNCHCTL} kill SIGTERM {target}"]
    else:
        root_cmds = [f"{SYSTEMCTL} start {service}", f"{SYSTEMCTL} stop {service}",
                     *(f"{SNAPSHOT_HELPER} {verb} {service}" for verb in ("save", "trial", "restore")),
                     f"{RELEASE_HELPER} * {service} *"]
    users = ", ".join(people)
    return (
        "# Written by `hiro service install` (Hiro League): the passwordless lines of the core's administrators, the\n"
        f"# members of the {CORE_GROUP} group. Install the service again to change them; edits here are overwritten.\n"
        f"User_Alias HIRO_ADMINS = {users}\n"
        f"HIRO_ADMINS ALL=(root) NOPASSWD: {', '.join(root_cmds)}\n"
        f"HIRO_ADMINS ALL=({CORE_ACCOUNT}) NOPASSWD: {hiro}\n"
    )


@dataclass(frozen=True)
class HandLines:
    """A sudoers file written by hand that holds lines of the installer's own file: ``covered``, its lines the
    installer's file allows already, which can go; ``kept``, its other lines, which stay (another tool's, the nightly
    backup's tar...)."""

    file: str
    covered: list[str]
    kept: list[str]


_ALIASES = ("User_Alias", "Runas_Alias", "Host_Alias", "Cmnd_Alias", "Cmd_Alias")
_TAGS = re.compile(r"^(?:[A-Z_]+:\s*)+")  # NOPASSWD: SETENV: ...


def _sudo_lines(text: str) -> list[str]:
    """A sudoers file's lines, comments and blank lines left out, a line continued with a backslash joined, spaces
    made single. ``#`` and a number is a user id, never a comment. Pure."""
    lines: list[str] = []
    held = ""
    for raw in text.splitlines():
        line = f"{held} {raw.strip()}".strip() if held else raw.strip()
        held = ""
        if line.endswith("\\"):
            held = line[:-1].rstrip()
            continue
        if not line or (line.startswith("#") and not re.match(r"#\d", line)):
            continue
        lines.append(" ".join(line.split()))
    if held:
        lines.append(" ".join(held.split()))
    return lines


def _rule(line: str) -> tuple[list[str], list[tuple[str, str]]] | None:
    """A sudoers rule read as its users and its (run as, command) pairs, or None for a line that is no plain rule
    (Defaults, an alias, several host lists). A command with no run-as names root's, as sudo reads it. Pure."""
    head, sep, rest = line.partition("=")
    if not sep or head.split(" ", 1)[0] in (*_ALIASES, "Defaults") or ":" in rest.split("(", 1)[0]:
        return None
    left = head.rsplit(None, 1)
    if len(left) != 2:
        return None
    users = [u.strip() for u in left[0].split(",") if u.strip()]
    runas, cmds = "root", []
    for piece in re.split(r"(?<!\\),", rest):
        piece = piece.strip()
        if piece.startswith("("):
            spec, _, piece = piece[1:].partition(")")
            runas = spec.split(":", 1)[0].strip() or "root"
        piece = _TAGS.sub("", piece.strip()).strip()
        if piece:
            cmds.append((runas, piece))
    return users, cmds


def covered_lines(text: str, own: str) -> tuple[list[str], list[str]]:
    """Which of a sudoers file's lines the installer's own file (``own``) allows already, and which it doesn't. A line
    is covered only when each of its people is one of the installer's administrators and each of its commands, run as
    the same account, is one the installer's lines allow (sudo's ``*`` matching as sudo does). An alias, a Defaults
    line or a rule read otherwise is never covered: it stays. Pure."""
    aliases: dict[str, set[str]] = {}
    people: set[str] = set()
    allowed: list[tuple[str, str]] = []
    for line in _sudo_lines(own):
        if line.startswith("User_Alias "):
            name, _, members = line[len("User_Alias "):].partition("=")
            aliases[name.strip()] = {m.strip() for m in members.split(",") if m.strip()}
            continue
        rule = _rule(line)
        if rule:
            for user in rule[0]:
                people |= aliases.get(user, {user})
            allowed += rule[1]
    covered: list[str] = []
    kept: list[str] = []
    for line in _sudo_lines(text):
        rule = _rule(line)
        ok = bool(rule and rule[1]) and all(u in people for u in rule[0]) and all(
            any(runas == own_runas and fnmatch.fnmatchcase(cmd, pattern) for own_runas, pattern in allowed)
            for runas, cmd in rule[1])
        (covered if ok else kept).append(line)
    return covered, kept


def moved_name(folder: Path) -> Path:
    """Where a core's old data folder goes once its copy runs: renamed beside it, kept until the administrator deletes
    it; the new name keeps any command from taking it for the core's. Pure."""
    return folder.with_name(f"{folder.name}-before-own-account")


# ---------------------------------------------------------------------------
# The system (root)
# ---------------------------------------------------------------------------


def _run(cmd: list[str], what: str, *, ok_codes: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(  # noqa: S603 — fixed system programs, no shell
            cmd, capture_output=True, text=True, timeout=_TIMEOUT_S, check=False, encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ServiceError(f"{what} failed: {exc}") from exc
    if result.returncode not in ok_codes:
        detail = " | ".join((result.stderr or result.stdout).strip().splitlines()[-3:])
        log.error("❌ A system command of the service install failed — HiroServer · service", command=" ".join(cmd),
                  error=detail)
        raise ServiceError(f"{what} failed: {detail or f'exit code {result.returncode}'}")
    return result


def ensure_account(home: Path, system: str) -> ServiceUser:
    """The core's account and its group, made when missing, with no password and no shell, its home the data folder;
    kept as it is when it exists."""
    import grp
    import pwd

    data = data_folder(home)
    try:
        pwd.getpwnam(CORE_ACCOUNT)
    except KeyError:
        if system == "darwin":
            from .app_system import mac_account

            mac_account(CORE_ACCOUNT, "Hiro League core", data)
        else:
            try:
                grp.getgrnam(CORE_GROUP)
                group = ["--gid", CORE_GROUP]  # a group of that name already there: the account joins it
            except KeyError:
                group = ["--user-group"]
            _run(["useradd", "--system", *group, "--no-create-home", "--home-dir", str(data),
                  "--shell", "/usr/sbin/nologin", "--comment", "Hiro League core", CORE_ACCOUNT],
                 f"Creating the account {CORE_ACCOUNT}")
        log.info("✅ The core's own account made — HiroServer · service", account=CORE_ACCOUNT)
    pw = pwd.getpwnam(CORE_ACCOUNT)
    return ServiceUser(name=pw.pw_name, uid=pw.pw_uid, gid=pw.pw_gid, group=grp.getgrgid(pw.pw_gid).gr_name,
                       home=Path(pw.pw_dir))


def installing_person() -> str | None:
    """The administrator who typed sudo, or None (a root login, or the core's own account)."""
    person = os.environ.get("SUDO_USER", "").strip()
    return person if person and person not in ("root", CORE_ACCOUNT) else None


def add_admin(person: str, system: str) -> bool:
    """``person`` in the core's group (its data and token through it); True when added now."""
    import grp

    if person in grp.getgrnam(CORE_GROUP).gr_mem:
        return False
    if system == "darwin":
        _run(["/usr/sbin/dseditgroup", "-o", "edit", "-a", person, "-t", "user", CORE_GROUP],
             f"Adding {person} to the {CORE_GROUP} group")
    else:
        _run(["usermod", "--append", "--groups", CORE_GROUP, person], f"Adding {person} to the {CORE_GROUP} group")
    log.info(f"✅ {person} reads the core's data through the {CORE_GROUP} group — HiroServer · service")
    return True


def admins() -> list[str]:
    """The administrators: the members of the core's group (the core's own account is in it as its main group, never
    as a member)."""
    import grp

    try:
        return sorted(grp.getgrnam(CORE_GROUP).gr_mem)
    except KeyError:
        return []


def _set(path: Path, uid: int, gid: int, mode: int | None) -> None:
    os.chown(path, uid, gid, follow_symlinks=False)
    if mode is not None:
        os.chmod(path, mode)


def _set_tree(path: Path, uid: int, gid: int) -> None:
    """``path`` and everything in it to that owner, never through a link (a link is given, its target not), and
    writable by its owner alone."""
    for root, dirs, files in os.walk(path, followlinks=False):
        here = Path(root)
        st = os.lstat(here)
        os.chown(here, uid, gid, follow_symlinks=False)
        os.chmod(here, stat.S_IMODE(st.st_mode) & ~0o022)
        for name in (*dirs, *files):
            child = here / name
            st = os.lstat(child)
            os.chown(child, uid, gid, follow_symlinks=False)
            if not stat.S_ISLNK(st.st_mode) and not stat.S_ISDIR(st.st_mode):
                os.chmod(child, stat.S_IMODE(st.st_mode) & ~0o022)


def set_owners(home: Path, core: ServiceUser) -> None:
    """Each Hiro home path's owner and mode (program_owners), made when missing; the data folder's own contents are
    the move's (core_move) or the core's."""
    for item in program_owners():
        path = home / item.path if item.path else home
        uid, gid = (0, 0) if item.owner == "root" else (core.uid, core.gid)
        path.mkdir(mode=item.mode, parents=True, exist_ok=True)
        if item.whole:
            _set_tree(path, uid, gid)
        _set(path, uid, gid, item.mode)
    current = home / "current"
    if current.is_symlink():
        os.chown(current, 0, 0, follow_symlinks=False)


def write_sudoers(text: str) -> None:
    """The installer's sudoers file, checked by visudo before it is put in place (a broken file there would break
    sudo); removed when it has no line."""
    path = Path(str(SUDOERS_FILE))
    if not text:
        path.unlink(missing_ok=True)
        return
    tmp = path.with_name(f".{path.name}.tmp")  # a dot in the name: sudo never reads it
    try:
        path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        tmp.write_text(text, encoding="utf-8")
        tmp.chmod(0o440)
        _run([VISUDO, "-cf", str(tmp)], "Checking the sudo lines")
        tmp.replace(path)
    except OSError as exc:
        raise ServiceError(f"Could not write {path}: {exc}") from exc
    finally:
        tmp.unlink(missing_ok=True)


def lines_by_hand() -> list[HandLines]:
    """The other sudoers files holding lines the installer's file allows now: lines written by hand before it, said
    to the administrator, never removed here. A fix: a file was named whole when its text named the service anywhere
    (aicam-backup's comment does), and its removal advised, though its nightly backup's tar line is in no file of the
    installer's. Now each line is compared with the installer's (covered_lines); a file none of whose lines it covers
    isn't named."""
    folder = Path(str(SUDOERS_FILE.parent))
    try:
        own = Path(str(SUDOERS_FILE)).read_text(encoding="utf-8", errors="replace")
        files = sorted(p for p in folder.iterdir() if p.is_file() and p.name != SUDOERS_FILE.name
                       and "." not in p.name and not p.name.endswith("~"))  # what sudo itself skips
    except OSError:  # no file of the installer's (no administrator): nothing is covered
        return []
    found: list[HandLines] = []
    for file in files:
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            log.warning("⚠️ A sudoers file couldn't be read: its lines aren't compared — HiroServer · service",
                        file=str(file), error=str(exc))
            continue
        covered, kept = covered_lines(text, own)
        if covered:
            found.append(HandLines(str(file), covered, kept))
    return found


def remove_account(system: str) -> str:
    """The core's account and its group, and the installer's sudo lines, removed with the default service (its data
    stays, kept as the uninstall says). Returns what was left on purpose, in words: macOS may refuse to delete an
    account over SSH (app_system's words)."""
    import grp
    import pwd

    write_sudoers("")
    kept = ""
    if system == "darwin":
        from .app_system import _mac_delete

        refused = [kind for kind, lookup in (("Users", pwd.getpwnam), ("Groups", grp.getgrnam))
                   if _exists(lookup, CORE_ACCOUNT) and not _mac_delete(kind, CORE_ACCOUNT)]
        if refused:
            kept = (f"macOS didn't let it remove the account {CORE_ACCOUNT} (hidden, no password, nothing runs as it; "
                    "an install uses it again).")
    else:
        if _exists(pwd.getpwnam, CORE_ACCOUNT):
            _run(["userdel", CORE_ACCOUNT], f"Removing the account {CORE_ACCOUNT}", ok_codes=(0, 6))
        if _exists(grp.getgrnam, CORE_GROUP):
            _run(["groupdel", CORE_GROUP], f"Removing the group {CORE_GROUP}", ok_codes=(0, 6))
    log.info("✅ The core's own account removed — HiroServer · service", account=CORE_ACCOUNT, kept=kept)
    return kept


def _exists(lookup, name: str) -> bool:  # noqa: ANN001 — pwd.getpwnam or grp.getgrnam
    try:
        lookup(name)
    except KeyError:
        return False
    return True
