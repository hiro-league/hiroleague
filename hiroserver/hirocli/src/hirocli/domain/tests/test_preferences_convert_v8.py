"""The one-time preferences v7 → v8 conversion: the default profile for background jobs (``convert_v8``).

In v7 an empty background job borrowed chat's model with its own tuning from the code. From v8 it runs on the default
profile whole, so the upgrade makes that profile from chat's and pins each job that would run otherwise to a profile
holding what it ran with: nothing runs differently the day the house upgrades.
"""

from __future__ import annotations

import json
from pathlib import Path

from hirocli.domain.preferences import load_preferences, preferences_file
from hirocli.domain.preferences.convert_v8 import convert_preferences_v7_to_v8
from hirocli.domain.preferences.jobs import job_profile_in_use

CHAT_MODEL = "google:gemini-3.8-flash"
KB_MODEL = "openai:gpt-6-luna"

V7 = {
    "version": 7,
    "llm": {"chat_profile": "chat", "vision_profile": None},
    "knowledge": {"answering": {"profile": "kb"}},
    "ai": {
        "profiles": {
            "chat": {"label": "Hiro's chat", "model": CHAT_MODEL, "temperature": 0.3, "max_tokens": 8192,
                     "fallback": "spare", "max_cost_day": 4.0, "preset": "chat"},
            "spare": {"label": "Spare", "model": KB_MODEL, "max_cost_day": 2.0},
            "kb": {"label": "Knowledge", "model": KB_MODEL, "temperature": 0.1, "max_tokens": 900, "max_cost_day": 3.0},
        },
        "uses": {"home:ask": "spare"},
    },
}

# What each job ran with in v7: (model, temperature, max tokens, thinking).
V7_RAN = {
    "memory": (CHAT_MODEL, 0.0, 8192, "low"),
    "rewrite": (KB_MODEL, 0.0, 1024, "off"),  # it borrowed knowledge's profile, set to kb
    "graph_extraction": (CHAT_MODEL, 0.0, 4096, "off"),
    "graph_small": (CHAT_MODEL, 0.0, 2048, "off"),
    "reminders": (CHAT_MODEL, 0.0, 4096, "off"),
    "memory_extraction": (CHAT_MODEL, 0.0, 4096, "off"),
    "initiation": (CHAT_MODEL, 0.3, 2048, "off"),
}


def test_the_upgrade_makes_the_default_profile_from_chat_and_keeps_every_job_running_as_it_did(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    preferences_file(ws).write_text(json.dumps(V7), encoding="utf-8")

    prefs = load_preferences(ws)

    assert prefs.version == 8
    default = prefs.ai.profiles[prefs.llm.background_profile or ""]
    assert (default.label, default.model, default.temperature, default.max_tokens, default.thinking) == (
        "Default profile", CHAT_MODEL, 0.0, 4096, "off")
    # Hiro's chat's daily limit: the jobs shared chat's budget in v7, so none stops sooner than it did
    assert (default.fallback, default.max_cost_day, default.preset) == ("spare", 4.0, "background")
    # Each job runs on a profile holding what it ran with in v7, whole: its own when the default differs.
    for job, ran in V7_RAN.items():
        profile = prefs.ai.profiles[job_profile_in_use(prefs, job) or ""]
        assert (profile.model, profile.temperature, profile.max_tokens, profile.thinking) == ran, job
    # Those the default profile fits stay on it; the others are pinned to a profile of their own.
    assert prefs.graph.extraction_profile is None and prefs.reminders.agent_profile is None
    assert prefs.memory.person.profile is None
    pinned = {
        "memory": prefs.memory.retrieval.profile,
        "rewrite": prefs.knowledge.answering.rewrite_profile,
        "graph_small": prefs.graph.small_profile,
        "initiation": prefs.initiation.profile,
    }
    assert pinned == {"memory": "hiro-memory", "rewrite": "hiro-rewrite", "graph_small": "hiro-graph-small",
                      "initiation": "hiro-initiation"}
    assert prefs.ai.profiles["hiro-rewrite"].fallback is None  # kb's backups: none
    assert prefs.ai.profiles["hiro-memory"].fallback == "spare"  # chat's backups
    assert all(prefs.ai.profiles[pid].preset == job and prefs.ai.profiles[pid].max_cost_day == 4.0
               for job, pid in pinned.items())
    # Reading pictures stays off, and chat and knowledge keep their own.
    assert prefs.llm.vision_profile is None
    assert (prefs.llm.chat_profile, prefs.knowledge.answering.profile) == ("chat", "kb")
    saved = json.loads(preferences_file(ws).read_text(encoding="utf-8"))
    assert saved["version"] == 8 and saved["llm"]["background_profile"] == "hiro-background"


def test_the_upgrade_loses_no_profile_and_changes_none_and_the_input_is_not_changed() -> None:
    before = json.dumps(V7, sort_keys=True)
    out, summary = convert_preferences_v7_to_v8(V7)
    assert json.dumps(V7, sort_keys=True) == before
    for pid, profile in V7["ai"]["profiles"].items():
        assert out["ai"]["profiles"][pid] == profile
    assert out["ai"]["uses"] == V7["ai"]["uses"]
    assert out["knowledge"]["answering"]["profile"] == "kb" and out["llm"]["chat_profile"] == "chat"
    assert summary.default_profile == "hiro-background"
    assert list(summary.pinned) == ["memory", "rewrite", "graph_small", "initiation"]
    assert summary.line().startswith("default profile hiro-background made from Hiro's chat; kept on their v7")


def test_with_no_chat_profile_there_is_no_default_and_a_job_that_ran_is_still_pinned() -> None:
    v7 = json.loads(json.dumps(V7))
    v7["llm"]["chat_profile"] = None
    out, summary = convert_preferences_v7_to_v8(v7)
    assert summary.default_profile is None and out["llm"].get("background_profile") is None
    # The rewrite ran on knowledge's profile: it keeps running. The jobs that borrowed chat were off, and stay off.
    assert summary.pinned == {"rewrite": "hiro-rewrite"}
    assert out["ai"]["profiles"]["hiro-rewrite"]["model"] == KB_MODEL
    assert out["version"] == 8


def test_a_job_with_its_own_profile_is_never_touched() -> None:
    v7 = json.loads(json.dumps(V7))
    v7["memory"] = {"retrieval": {"profile": "kb"}}
    out, summary = convert_preferences_v7_to_v8(v7)
    assert out["memory"]["retrieval"]["profile"] == "kb"
    assert "memory" not in summary.pinned and "hiro-memory" not in out["ai"]["profiles"]
