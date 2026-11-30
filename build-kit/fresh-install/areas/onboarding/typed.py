"""Run a command at a terminal of its own, and type its answers as a person would when it asks: for the questions only
a terminal answers (a password, which `hiro` asks for hidden and refuses to take from a pipe).

    python typed.py --answer <words of the question> <variable holding the answer> [--answer ...] -- <command...>

Each answer is typed once its question shows, in order, then Enter. The answers are read from the environment, never
from the command line, and never printed: the questions are asked hidden. Exits with the command's exit code, or 1
when a question never came.

- **Linux and the Mac:** a pseudo-terminal (``pty``): the command reads and writes it as its terminal.
- **Windows:** a console of its own, hidden: the command's input is that console (Python's hidden prompt reads the
  console itself), its output goes to a file read here; a question is seen in either, and the keys are written into
  the console's input.

Runs inside the throwaway machine (areas/onboarding/*), with the standard library only.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time

QUESTION_WAIT_S = 120  # a question that doesn't come in this time never will


def parse(argv: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """The answers (question words, answer) and the command."""
    if "--" not in argv:
        raise SystemExit(__doc__)
    cut = argv.index("--")
    head, command = argv[:cut], argv[cut + 1:]
    answers = []
    i = 0
    while i < len(head):
        if head[i] != "--answer" or i + 2 >= len(head):
            raise SystemExit(__doc__)
        words, variable = head[i + 1], head[i + 2]
        if variable not in os.environ:
            raise SystemExit(f"typed.py: {variable} isn't set")
        answers.append((words, os.environ[variable]))
        i += 3
    if not command:
        raise SystemExit(__doc__)
    return answers, command


def posix(command: list[str], answers: list[tuple[str, str]]) -> int:
    import pty
    import select

    pid, fd = pty.fork()
    if pid == 0:  # the command, with the terminal as its own
        try:
            os.execvp(command[0], command)
        finally:
            os._exit(127)
    pending = list(answers)
    seen = b""
    asked_at = time.monotonic()
    while True:
        ready, _, _ = select.select([fd], [], [], 1.0)
        if ready:
            try:
                data = os.read(fd, 4096)
            except OSError:  # EIO: the command closed its terminal (it ended)
                data = b""
            if not data:
                break
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
            seen += data
        if pending and pending[0][0].encode() in seen:
            # A hidden question turns the echo off before it asks: what is typed now isn't shown, nor flushed
            time.sleep(0.2)
            os.write(fd, pending[0][1].encode() + b"\r")
            print(f"\n[typed.py: answered {pending[0][0]!r}]", flush=True)
            pending.pop(0)
            seen = b""
            asked_at = time.monotonic()
        elif pending and time.monotonic() - asked_at > QUESTION_WAIT_S:
            break
    if pending:  # the question never came: end the command
        os.kill(pid, 15)
    _, status = os.waitpid(pid, 0)
    code = os.waitstatus_to_exitcode(status)
    if pending:
        print(f"[typed.py: {pending[0][0]!r} was never asked]")
        return code or 1
    return code


def windows(command: list[str], answers: list[tuple[str, str]]) -> int:
    import ctypes
    import subprocess
    from ctypes import wintypes as w

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class KeyEvent(ctypes.Structure):
        _fields_ = [("bKeyDown", w.BOOL), ("wRepeatCount", w.WORD), ("wVirtualKeyCode", w.WORD),
                    ("wVirtualScanCode", w.WORD), ("uChar", w.WCHAR), ("dwControlKeyState", w.DWORD)]

    class Event(ctypes.Union):
        _fields_ = [("KeyEvent", KeyEvent)]

    class InputRecord(ctypes.Structure):
        _fields_ = [("EventType", w.WORD), ("Event", Event)]

    class Coord(ctypes.Structure):
        _fields_ = [("X", w.SHORT), ("Y", w.SHORT)]

    class SmallRect(ctypes.Structure):
        _fields_ = [("Left", w.SHORT), ("Top", w.SHORT), ("Right", w.SHORT), ("Bottom", w.SHORT)]

    class BufferInfo(ctypes.Structure):
        _fields_ = [("dwSize", Coord), ("dwCursorPosition", Coord), ("wAttributes", w.WORD),
                    ("srWindow", SmallRect), ("dwMaximumWindowSize", Coord)]

    k32.CreateFileW.restype = w.HANDLE
    generic_rw, share_rw, open_existing = 0xC0000000, 0x3, 3
    invalid = w.HANDLE(-1).value

    def console(name: str) -> int:
        h = k32.CreateFileW(name, generic_rw, share_rw, None, open_existing, 0, None)
        if h in (None, invalid):
            raise OSError(ctypes.get_last_error(), f"{name} can't be opened")
        return h

    def screen(out: int) -> str:
        info = BufferInfo()
        if not k32.GetConsoleScreenBufferInfo(out, ctypes.byref(info)):
            return ""
        size = info.dwSize.X * (info.dwCursorPosition.Y + 1)
        buf = ctypes.create_unicode_buffer(size)
        read = w.DWORD()
        k32.ReadConsoleOutputCharacterW(out, buf, size, Coord(0, 0), ctypes.byref(read))
        return buf.value[: read.value]

    def type_keys(inp: int, text: str) -> None:
        records = (InputRecord * (2 * len(text)))()
        for i, ch in enumerate(text):
            vk = 0x0D if ch == "\r" else 0
            for j, down in enumerate((True, False)):
                r = records[2 * i + j]
                r.EventType = 1  # KEY_EVENT
                r.Event.KeyEvent = KeyEvent(down, 1, vk, 0, ch, 0)
        written = w.DWORD()
        if not k32.WriteConsoleInputW(inp, records, len(records), ctypes.byref(written)):
            raise OSError(ctypes.get_last_error(), "the keys couldn't be written")

    out_file = tempfile.NamedTemporaryFile("w+b", suffix=".out", delete=False)
    out_file.close()
    line = f'{subprocess.list2cmdline(command)} > "{out_file.name}" 2>&1'
    hidden = subprocess.STARTUPINFO()
    hidden.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    hidden.wShowWindow = 0  # SW_HIDE
    # No handle given: the command's input and output are its new console's (cmd sends the output to the file). One
    # string: a list's quotes would be escaped, which cmd doesn't read
    proc = subprocess.Popen(f'cmd.exe /d /s /c "{line}"', creationflags=subprocess.CREATE_NEW_CONSOLE,
                            startupinfo=hidden)
    k32.FreeConsole()  # this process's console (if any) is left, to attach to the command's
    for _ in range(100):
        if k32.AttachConsole(proc.pid):
            break
        time.sleep(0.1)
    else:
        error = ctypes.get_last_error()
        ended = proc.poll()
        if ended is None:
            print(f"[typed.py: its console couldn't be reached (error {error})]")
            proc.kill()
        with open(out_file.name, "rb") as f:
            print("--- its output:\n" + f.read().decode("utf-8", "replace"))
        if ended is None:
            return 1
        if answers:  # it ended before it could ask
            print(f"[typed.py: {answers[0][0]!r} was never asked]")
            return ended or 1
        return ended
    inp, out = console("CONIN$"), console("CONOUT$")
    pending = list(answers)
    shown = ""
    asked_at = time.monotonic()
    while pending and proc.poll() is None:
        # click writes a question's words to the output (the file) and only its last character to the console
        with open(out_file.name, "rb") as f:
            now = f.read().decode("utf-8", "replace") + screen(out)
        words = pending[0][0]
        if now.count(words) > shown.count(words):
            time.sleep(0.2)
            type_keys(inp, pending[0][1] + "\r")
            print(f"[typed.py: answered {words!r}]", flush=True)
            pending.pop(0)
            shown = now
            asked_at = time.monotonic()
        elif time.monotonic() - asked_at > QUESTION_WAIT_S:
            break
        time.sleep(0.2)
    if pending and proc.poll() is None:
        proc.kill()
    code = proc.wait()
    print("--- its console:\n" + screen(out).rstrip())
    k32.FreeConsole()
    with open(out_file.name, "rb") as f:
        print("--- its output:\n" + f.read().decode("utf-8", "replace"))
    os.unlink(out_file.name)
    if pending:
        print(f"[typed.py: {pending[0][0]!r} was never asked]")
        return code or 1
    return code


def main(argv: list[str]) -> int:
    answers, command = parse(argv)
    return windows(command, answers) if os.name == "nt" else posix(command, answers)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
