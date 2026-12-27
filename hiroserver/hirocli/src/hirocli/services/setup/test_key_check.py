"""What a provider's answer about a key is taken for, against a fake provider (never a real call)."""

from __future__ import annotations

import httpx
import pytest
from hiro_commons import switchboard

from hirocli.domain.model_catalog import get_model_catalog
from hirocli.services.setup import key_check
from hirocli.services.setup.key_check import CHECKS, ask_key, check_key

GOOGLE_NO = '{"error": {"code": 400, "status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}'


@pytest.fixture(autouse=True)
def _real(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(switchboard, "_board", switchboard.Switchboard(live=True))


def _answers(monkeypatch: pytest.MonkeyPatch, status: int, text: str = "") -> list[tuple[str, dict[str, str]]]:
    asked: list[tuple[str, dict[str, str]]] = []

    def get(url: str, headers: dict[str, str]) -> httpx.Response:
        asked.append((url, headers))
        return httpx.Response(status, text=text)

    monkeypatch.setattr(key_check, "_get", get)
    return asked


def test_every_cloud_provider_a_person_can_add_has_its_check() -> None:
    assert {p.id for p in get_model_catalog().list_providers(hosting="cloud")} == set(CHECKS)


@pytest.mark.parametrize("pid", sorted(CHECKS))
def test_the_key_rides_in_a_header_never_in_the_address(monkeypatch: pytest.MonkeyPatch, pid: str) -> None:
    asked = _answers(monkeypatch, 200)
    assert ask_key(pid, "Provider", "made-up-key", "acc-1").state == "works"
    [(url, headers)] = asked
    assert "made-up-key" not in url and any("made-up-key" in v for v in headers.values())
    assert "{" not in url


@pytest.mark.parametrize(
    ("pid", "status", "text", "state"),
    [
        ("openai", 401, "", "refused"),
        ("cohere", 403, "", "refused"),
        ("google", 400, GOOGLE_NO, "refused"),
        ("google", 400, "something else", "unclear"),
        ("openai", 400, "", "unclear"),
        ("cloudflare", 404, "", "refused"),  # no such account
        ("voyage", 429, "", "unclear"),
        ("openrouter", 503, "", "unclear"),
    ],
)
def test_only_a_refusal_refuses(monkeypatch: pytest.MonkeyPatch, pid: str, status: int, text: str, state: str) -> None:
    _answers(monkeypatch, status, text)
    answer = ask_key(pid, "Provider", "made-up-key", "acc-1")
    assert answer.state == state and "Provider" in answer.words and "made-up-key" not in answer.words


def test_cloudflare_is_asked_in_the_account_and_a_refusal_names_the_account_id(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _answers(monkeypatch, 401)
    answer = ask_key("cloudflare", "Cloudflare", "made-up-key", "acc/1")
    assert "/accounts/acc%2F1/" in asked[0][0] and "account ID" in answer.words


def test_a_provider_that_cannot_be_reached_is_unclear(monkeypatch: pytest.MonkeyPatch) -> None:
    def away(url: str, headers: dict[str, str]) -> httpx.Response:
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(key_check, "_get", away)
    assert ask_key("openai", "OpenAI", "made-up-key").state == "unclear"
    assert "couldn't be reached" in (check_key("openai", "OpenAI", "made-up-key") or "")


def test_a_key_no_header_can_carry_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    def get(url: str, headers: dict[str, str]) -> httpx.Response:
        for v in headers.values():
            v.encode("ascii")
        return httpx.Response(200)

    monkeypatch.setattr(key_check, "_get", get)
    assert ask_key("openai", "OpenAI", "مفتاح").state == "refused"


def test_where_ai_is_fake_nobody_is_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _answers(monkeypatch, 200)
    fake = switchboard.Switchboard(live=False, place="env9", modes={"ai": "fake"})
    monkeypatch.setattr(switchboard, "_board", fake)
    assert ask_key("openai", "OpenAI", "made-up-key").state == "unchecked" and not asked
