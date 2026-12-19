"""Every link follows the page it is on (addresses.py): each row of the https design's table, and whom it believes."""

from types import SimpleNamespace

import pytest

from hiro_channel_sdk.addresses import at_https, over_https, same_way


def asked(proto: str | None = None, peer: str | None = "127.0.0.1", scheme: str = "http"):
    return SimpleNamespace(scope={"scheme": scheme}, client=SimpleNamespace(host=peer) if peer else None,
                           headers={"x-forwarded-proto": proto} if proto else {})


@pytest.mark.parametrize(("request_", "https"), [
    (None, False),  # a link in a message: no page it is for
    (asked(), False),  # no word from the front door
    (asked("http"), False),
    (asked("https"), True),
    (asked("HTTPS, http"), True),
    (asked("https", peer="::1"), True),
    (asked("https", peer="192.168.1.50"), False),  # another machine's own words
    (asked("https", peer=None), False),
    (asked(peer="192.168.1.50", scheme="https"), True),  # uvicorn read the front door's word already
])
def test_how_a_request_came(request_, https):
    assert over_https(request_) is https


@pytest.mark.parametrize(("url", "https"), [
    ("http://hiro.local", "https://hiro.local"),
    ("http://home.hiro.local/people?x=1", "https://home.hiro.local/people?x=1"),
    ("http://mozakra.local", "https://mozakra.local"),
    ("http://192.168.1.20:8100", "http://192.168.1.20:8100"),
    ("http://192.168.1.20", "http://192.168.1.20"),
    ("http://hiro.local:7602", "http://hiro.local:7602"),
    ("http://hiro.local:80", "http://hiro.local:80"),
    ("http://127.0.0.1:7602", "http://127.0.0.1:7602"),
    ("http://localhost", "http://localhost"),
    ("https://ha.example.com", "https://ha.example.com"),
    ("http://ha.example.com", "http://ha.example.com"),
    ("http://hiro.local:port", "http://hiro.local:port"),
    ("", ""),
])
def test_only_a_house_name_goes_to_https(url, https):
    assert at_https(url) == https
    assert same_way(url, asked("https")) == https
    assert same_way(url, asked("http")) == url  # nobody is moved to https
    assert same_way(url, None) == url
