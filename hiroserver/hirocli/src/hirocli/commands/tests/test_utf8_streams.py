"""Every `hiro` command writes UTF-8: a Windows pipe's code page (cp1252) took no "→" or emoji and ended the command
half way."""

from __future__ import annotations

import io
import sys

import pytest
from rich.console import Console

from hirocli.commands.app import utf8_streams


def test_a_cp1252_pipe_takes_arrows_and_emoji_after_it(monkeypatch: pytest.MonkeyPatch) -> None:
    out, err = io.BytesIO(), io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(out, encoding="cp1252"))
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(err, encoding="cp1252"))
    utf8_streams()
    Console(force_terminal=False).print("Set endpoint → ✅ 🌐")  # Rich reads the stream it finds at each print
    print("❌ ←", file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    assert out.getvalue().decode("utf-8").strip() == "Set endpoint → ✅ 🌐"
    assert err.getvalue().decode("utf-8").strip() == "❌ ←"
