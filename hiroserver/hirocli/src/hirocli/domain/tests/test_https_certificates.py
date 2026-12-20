"""Hiro's own certificates for https (domain/https_certificates.py): what a real check makes of them, where their keys
are, and renewing them. The check is OpenSSL's, in a real handshake with no network: Python's ssl over memory."""

from __future__ import annotations

import datetime as dt
import os
import ssl
import sys
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from hirocli.domain import https_certificates as https
from hirocli.domain.https_certificates import HttpsCertificateError, HttpsCertificates

NOW = dt.datetime.now(dt.UTC).replace(microsecond=0)


def _opens(folder: Path, hiro: x509.Certificate, chain: str, key: str, name: str) -> str:
    """A device that trusts only Hiro's certificate opens ``name``: "" when it is accepted, else why not."""
    pair = folder / "pair.pem"
    pair.write_text(chain + key, encoding="ascii")
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(pair)
    device = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    device.load_verify_locations(cadata=hiro.public_bytes(serialization.Encoding.PEM).decode("ascii"))
    to_server, to_device = ssl.MemoryBIO(), ssl.MemoryBIO()
    here = device.wrap_bio(to_device, to_server, server_hostname=name)
    there = server.wrap_bio(to_server, to_device, server_side=True)
    for _ in range(6):
        for side in (here, there):
            try:
                side.do_handshake()
            except ssl.SSLWantReadError:
                continue
            except ssl.SSLCertVerificationError as exc:
                return exc.verify_message
    return "" if here.version() else "no handshake"


def _hiro(certs: HttpsCertificates) -> x509.Certificate:
    data = certs.device_file()
    assert data is not None
    return x509.load_der_x509_certificate(data)


def test_every_local_name_opens_once_hiros_certificate_is_trusted(tmp_path: Path) -> None:
    certs = HttpsCertificates(tmp_path)
    assert certs.state() == https.HttpsState() and certs.device_file() is None
    assert certs.make("hiro.local") is True and certs.make("hiro.local") is False  # the one kept is used again
    hiro = _hiro(certs)
    for pair in certs.for_names(["hiro.local", "home.hiro.local", "adguard.local"]):
        assert _opens(tmp_path, hiro, pair.certificate, pair.key, pair.name) == "", pair.name
    home, adguard = certs.for_names(["home.hiro.local", "adguard.local"])[::-1]
    assert "mismatch" in _opens(tmp_path, hiro, home.certificate, home.key, "adguard.local").lower()
    assert adguard.name == "adguard.local"

    subject = hiro.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)[0].value
    assert subject == "Hiro League (hiro.local)"
    assert (hiro.not_valid_after_utc - NOW).days in range(3650, 3656)  # ten years
    state = certs.state()
    assert state.on is False and state.expires == hiro.not_valid_after_utc
    assert state.fingerprint is not None and len(state.fingerprint.split(" ")) == 32


@pytest.mark.parametrize(("limit_hiro", "limit_signing"), [(True, False), (False, True)],
                         ids=["the one devices trust", "the signing one"])
def test_each_limit_alone_refuses_another_name_and_an_address(tmp_path: Path, limit_hiro: bool,
                                                              limit_signing: bool) -> None:
    hiro, signing, key = https.make_authority("hiro.local", NOW, limit_hiro=limit_hiro, limit_signing=limit_signing)

    def opens(name: str, alternative: x509.GeneralName) -> str:
        leaf_key = ec.generate_private_key(ec.SECP256R1())
        leaf = (https._build(https._subject(name), signing.subject, leaf_key, key, NOW - dt.timedelta(days=1),
                             NOW + dt.timedelta(days=30), signs=False, path_length=None, limited=False)
                .add_extension(x509.SubjectAlternativeName([alternative]), critical=False)
                .sign(key, https.hashes.SHA256()))
        return _opens(tmp_path, hiro, https._pem(leaf) + https._pem(signing), https._key_pem(leaf_key), name)

    import ipaddress

    assert opens("home.hiro.local", x509.DNSName("home.hiro.local")) == ""
    assert "subtree" in opens("bank.example.com", x509.DNSName("bank.example.com"))
    assert "subtree" in opens("192.168.1.10", x509.IPAddress(ipaddress.ip_address("192.168.1.10")))
    assert "subtree" in opens("::1", x509.IPAddress(ipaddress.ip_address("::1")))


def test_the_first_key_is_nowhere_and_the_signing_key_is_this_accounts_alone(tmp_path: Path, monkeypatch) -> None:
    made: list[ec.EllipticCurvePrivateKey] = []
    generate = ec.generate_private_key

    def keep(curve: ec.EllipticCurve) -> ec.EllipticCurvePrivateKey:
        made.append(generate(curve))
        return made[-1]

    monkeypatch.setattr(https.ec, "generate_private_key", keep)
    certs = HttpsCertificates(tmp_path)
    certs.make("hiro.local")
    certs.for_names(["hiro.local"])
    saved = {p.name: p.read_bytes() for p in certs.folder.rglob("*") if p.is_file()}
    assert set(saved) == {"hiro.crt", "signing.pem", "hiro.local.pem"}

    def inside(key: ec.EllipticCurvePrivateKey) -> set[str]:
        return {name for name, data in saved.items() if https._key_pem(key).encode() in data}

    hiro_key, signing_key, name_key = made
    assert hiro_key.public_key() == _hiro(certs).public_key()
    assert (inside(hiro_key), inside(signing_key), inside(name_key)) == (set(), {"signing.pem"}, {"hiro.local.pem"})
    # What the front door is given: each name's own key, never the one that signs
    given = certs.for_names(["hiro.local"])[0]
    assert https._key_pem(signing_key) not in given.certificate + given.key
    if sys.platform != "win32":
        assert os.stat(certs.folder).st_mode & 0o777 == 0o700
        assert os.stat(certs.folder / "signing.pem").st_mode & 0o777 == 0o600
        assert os.stat(certs.folder / "names" / "hiro.local.pem").st_mode & 0o777 == 0o600


def test_a_names_certificate_is_renewed_a_month_before_it_ends_and_never_past_hiros(tmp_path: Path) -> None:
    now = [NOW]
    certs = HttpsCertificates(tmp_path, clock=lambda: now[0])
    certs.make("hiro.local")

    def ends(name: str = "hiro.local") -> dt.datetime:
        pair = next(p for p in certs.for_names([name]) if p.name == name)
        return x509.load_pem_x509_certificate(pair.certificate.encode()).not_valid_after_utc

    first = ends()
    assert (first - NOW).days == 365
    now[0] = first - dt.timedelta(days=31)
    assert ends() == first
    now[0] = first - dt.timedelta(days=29)
    second = ends()
    assert (second - now[0]).days == 365

    hiro_ends = certs.state().expires
    assert hiro_ends is not None
    now[0] = hiro_ends - dt.timedelta(days=20)
    last = ends()
    assert last == hiro_ends
    before = (certs.folder / "names" / "hiro.local.pem").read_bytes()
    ends()  # nothing longer to be had: not signed again at every round
    assert (certs.folder / "names" / "hiro.local.pem").read_bytes() == before


def test_a_name_no_longer_served_loses_its_certificate_and_a_torn_one_is_made_again(tmp_path: Path) -> None:
    certs = HttpsCertificates(tmp_path)
    certs.make("hiro.local")
    certs.for_names(["hiro.local", "net.hiro.local"])
    names = certs.folder / "names"
    (names / "hiro.local.pem").write_bytes(b"torn")
    certs.for_names(["hiro.local"])
    assert [p.name for p in names.iterdir()] == ["hiro.local.pem"]
    assert b"PRIVATE KEY" in (names / "hiro.local.pem").read_bytes()
    with pytest.raises(ValueError):
        certs.for_names(["../../elsewhere"])


def test_removing_deletes_the_folder_and_turning_on_again_is_a_new_certificate(tmp_path: Path) -> None:
    certs = HttpsCertificates(tmp_path)
    certs.make("hiro.local")
    certs.set_on(True)
    first = certs.state()
    assert first.on is True
    certs.remove()
    assert not certs.folder.exists() and certs.state() == https.HttpsState()
    certs.remove()  # nothing there: nothing to say
    certs.make("hiro.local")
    assert certs.state().fingerprint != first.fingerprint and certs.state().on is False


def test_a_certificate_that_cant_be_read_is_said_in_words(tmp_path: Path) -> None:
    certs = HttpsCertificates(tmp_path)
    certs.make("hiro.local")
    (certs.folder / "hiro.crt").write_bytes(b"torn")
    with pytest.raises(HttpsCertificateError, match="can't be read"):
        certs.state()
    (certs.folder / "signing.pem").write_bytes(b"torn")
    with pytest.raises(HttpsCertificateError, match="can't be read"):
        certs.for_names(["hiro.local"])
    certs.remove()
    assert certs.state() == https.HttpsState()
