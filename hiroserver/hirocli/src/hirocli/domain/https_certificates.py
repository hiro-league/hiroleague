"""Hiro's own certificates for https on the house names (the Https for the house names design, §7).

Three levels, each signed by the one above it:

- **Hiro's certificate** (``hiro.crt``): what a device downloads and trusts, for ten years. Its key signs the signing
  certificate and is then thrown away: it never touches the disk.
- **The signing certificate** (``signing.pem``, with its key): signs each name's own. Its key is the one secret here.
- **A name's certificate** (``names/<name>.pem``, with its key): what the front door shows for that name, for a year.

**The limit:** both certificates that sign are good only for websites at names ending in ``.local``, and for no
address. It is written in both on purpose: Chrome on Android ignores it in the certificate it was told to trust and
respects it in the one below (tried on a phone, Dec 19, 2026).

Everything is in ``<workspace>/https/``, files and not the database: a copy of the database goes to the test
environments, and the key must not. Whether https is on is kept beside them (``state.json``). The key is never logged,
answered, or given to the front door; only ``HttpsCertificates`` reads it. The front door gets each name's certificate
and that name's own key (runtime/site_names.py).
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import json
import os
import re
import shutil
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from hiro_commons import files
from hiro_commons.log import Logger

log = Logger.get("HTTPS")

HTTPS_DIR = "https"
DEVICE_FILE = "hiro.crt"  # what a device downloads, by this name too
DEVICE_FILE_TYPE = "application/x-x509-ca-cert"
_SIGNING_FILE = "signing.pem"
_STATE_FILE = "state.json"
_NAMES_DIR = "names"

HIRO_YEARS = 10
NAME_DAYS = 365  # Apple takes at most 825 for a server's certificate under one a person added
RENEW_BEFORE = dt.timedelta(days=30)
# A device's clock may be behind this machine's: a certificate that starts now would not be valid there yet
_STARTED = dt.timedelta(days=1)
_LIMIT = "local"  # a name constraint "local" covers hiro.local, home.hiro.local and every other .local name
_NAME = re.compile(r"^(?:[a-z0-9-]+\.)+local$")


class HttpsCertificateError(RuntimeError):
    """Hiro's certificates can't be made, read or saved; the message is for people."""


@dataclass(frozen=True)
class NamePair:
    """One name's certificate as the front door takes it: the chain (its own, then the signing one) and its key, PEM."""

    name: str
    certificate: str
    key: str


@dataclass(frozen=True)
class HttpsState:
    """Whether https is on, and Hiro's certificate (None: there is none, never made or removed)."""

    on: bool = False
    expires: dt.datetime | None = None
    fingerprint: str | None = None  # SHA-256, as devices show it, in pairs

    @property
    def certificate(self) -> bool:
        return self.expires is not None


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _subject(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Hiro League"),
                      x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _limit() -> x509.NameConstraints:
    return x509.NameConstraints(
        permitted_subtrees=[x509.DNSName(_LIMIT)],
        excluded_subtrees=[x509.IPAddress(ipaddress.ip_network("0.0.0.0/0")),
                           x509.IPAddress(ipaddress.ip_network("::/0"))],
    )


def _usage(*, signs: bool) -> x509.KeyUsage:
    return x509.KeyUsage(digital_signature=not signs, content_commitment=False, key_encipherment=False,
                         data_encipherment=False, key_agreement=False, key_cert_sign=signs, crl_sign=signs,
                         encipher_only=False, decipher_only=False)


def _build(subject: x509.Name, issuer: x509.Name, key: ec.EllipticCurvePrivateKey, signer: ec.EllipticCurvePrivateKey,
           starts: dt.datetime, ends: dt.datetime, *, signs: bool, path_length: int | None,
           limited: bool) -> x509.CertificateBuilder:
    builder = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(starts).not_valid_after(ends)
        .add_extension(x509.BasicConstraints(ca=signs, path_length=path_length), critical=True)
        .add_extension(_usage(signs=signs), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False)
    )
    return builder.add_extension(_limit(), critical=True) if limited else builder


def make_authority(
    core_domain: str, now: dt.datetime, *, limit_hiro: bool = True, limit_signing: bool = True,
) -> tuple[x509.Certificate, x509.Certificate, ec.EllipticCurvePrivateKey]:
    """Hiro's certificate, the signing certificate and the signing key; the first one's key is dropped here. The two
    ``limit_`` switches are for the tests, which prove each limit alone."""
    hiro_key, signing_key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    hiro_name = _subject(f"Hiro League ({core_domain})")
    starts, ends = now - _STARTED, now + dt.timedelta(days=365 * HIRO_YEARS + HIRO_YEARS // 4)
    hiro = _build(hiro_name, hiro_name, hiro_key, hiro_key, starts, ends, signs=True, path_length=1,
                  limited=limit_hiro).sign(hiro_key, hashes.SHA256())
    signing = _build(_subject(f"Hiro League signing ({core_domain})"), hiro_name, signing_key, hiro_key, starts, ends,
                     signs=True, path_length=0, limited=limit_signing).sign(hiro_key, hashes.SHA256())
    return hiro, signing, signing_key


def sign_name(name: str, signing: x509.Certificate, signing_key: ec.EllipticCurvePrivateKey,
              now: dt.datetime) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    """A name's own certificate, for a year and never past the signing one's end."""
    key = ec.generate_private_key(ec.SECP256R1())
    ends = min(now + dt.timedelta(days=NAME_DAYS), signing.not_valid_after_utc)
    leaf = (_build(_subject(name), signing.subject, key, signing_key, now - _STARTED, ends, signs=False,
                   path_length=None, limited=False)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .sign(signing_key, hashes.SHA256()))
    return leaf, key


def _pem(cert: x509.Certificate) -> str:
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


def _key_pem(key: ec.EllipticCurvePrivateKey) -> str:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode("ascii")


def _read_pair(path: Path) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    """A saved certificate and its key; ValueError when the file holds neither, or keys of another kind."""
    data = path.read_bytes()
    key = serialization.load_pem_private_key(data, None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise ValueError("another kind of key")
    return x509.load_pem_x509_certificate(data), key


class HttpsCertificates:
    """The certificate folder of one workspace. Blocking (files and signing): run it in a thread."""

    def __init__(self, workspace_path: Path, *, clock: Callable[[], dt.datetime] = _utc_now) -> None:
        self.folder = Path(workspace_path) / HTTPS_DIR
        self._clock = clock

    # -- what there is ---------------------------------------------------------------------------

    @property
    def _device_path(self) -> Path:
        return self.folder / DEVICE_FILE

    @property
    def _signing_path(self) -> Path:
        return self.folder / _SIGNING_FILE

    def exists(self) -> bool:
        """Both certificates are there. One alone is a making or a removal that stopped half way: there is none."""
        return self._device_path.is_file() and self._signing_path.is_file()

    def device_file(self) -> bytes | None:
        """The file a device downloads; None when there is no certificate."""
        if not self.exists():
            return None
        try:
            return self._device_path.read_bytes()
        except OSError as exc:
            raise self._unreadable(exc) from exc

    def state(self) -> HttpsState:
        data = self.device_file()
        if data is None:
            return HttpsState()
        try:
            cert = x509.load_der_x509_certificate(data)
            on = json.loads((self.folder / _STATE_FILE).read_text(encoding="utf-8"))["on"] is True
        except FileNotFoundError:  # made, and not switched on yet
            on = False
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise self._unreadable(exc) from exc
        digest = cert.fingerprint(hashes.SHA256()).hex().upper()
        return HttpsState(on=on, expires=cert.not_valid_after_utc,
                          fingerprint=" ".join(digest[i:i + 2] for i in range(0, len(digest), 2)))

    def _unreadable(self, exc: Exception) -> HttpsCertificateError:
        log.error("❌ Https — Hiro's certificate can't be read", error=type(exc).__name__, path=str(self.folder))
        return HttpsCertificateError(
            f"Hiro's certificate can't be read ({self.folder}): put the folder back from a backup, or remove the "
            "certificate and turn https on again."
        )

    # -- changing it -----------------------------------------------------------------------------

    def make(self, core_domain: str) -> bool:
        """Make the two certificates when there are none; True when they were made now."""
        if self.exists():
            return False
        hiro, signing, signing_key = make_authority(core_domain, self._clock())
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if sys.platform != "win32":  # Windows: the data folder's own permissions hold (its service's account)
                os.chmod(self.folder, 0o700)
            # A name's certificate left by a making that stopped half way was signed by another key
            shutil.rmtree(self.folder / _NAMES_DIR, ignore_errors=True)
            (self.folder / _STATE_FILE).unlink(missing_ok=True)
            # The key first: hiro.crt is what says the certificate is there
            self._save_secret(self._signing_path, _pem(signing) + _key_pem(signing_key))
            files.write_bytes(self._device_path, hiro.public_bytes(serialization.Encoding.DER), keep_previous=False)
        except OSError as exc:
            raise self._unsaved(exc) from exc
        log.info(f"✅ Https — Hiro's certificate made, for {HIRO_YEARS} years", name=f"Hiro League ({core_domain})")
        return True

    def set_on(self, on: bool) -> None:
        try:
            files.write_text(self.folder / _STATE_FILE, json.dumps({"on": on}) + "\n", keep_previous=False)
        except OSError as exc:
            raise self._unsaved(exc) from exc

    def remove(self) -> None:
        """Delete the folder, the key first: from there on there is no certificate, whatever is left."""
        try:
            self._signing_path.unlink(missing_ok=True)
            self._device_path.unlink(missing_ok=True)
            if self.folder.exists():
                shutil.rmtree(self.folder)
        except OSError as exc:
            log.error("❌ Https — the certificate's folder couldn't be deleted", error=type(exc).__name__,
                      path=str(self.folder))
            raise HttpsCertificateError(
                f"The certificate's folder couldn't be deleted ({self.folder}): try again."
            ) from exc

    def for_names(self, names: Iterable[str]) -> list[NamePair]:
        """Each name's certificate: the one kept, or a new one when there is none or it ends within a month. The
        certificates of names no longer served are deleted."""
        wanted = sorted(set(names))
        if bad := [n for n in wanted if not _NAME.match(n)]:
            raise ValueError(f"not .local names: {', '.join(bad)}")
        try:
            signing, signing_key = _read_pair(self._signing_path)
        except (OSError, ValueError, TypeError, UnsupportedAlgorithm) as exc:
            raise self._unreadable(exc) from exc
        chain = _pem(signing)
        pairs = []
        for name in wanted:
            cert, key = self._name_pair(name, signing, signing_key)
            pairs.append(NamePair(name, _pem(cert) + chain, _key_pem(key)))
        self._drop_others(set(wanted))
        return pairs

    def _name_pair(self, name: str, signing: x509.Certificate,
                   signing_key: ec.EllipticCurvePrivateKey) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
        path = self.folder / _NAMES_DIR / f"{name}.pem"
        kept = self._kept(path, name, signing)
        now = self._clock()
        if kept is not None:
            ends = kept[0].not_valid_after_utc
            # One that already goes as far as Hiro's certificate can't be made to last longer
            if now < ends - RENEW_BEFORE or ends >= signing.not_valid_after_utc:
                return kept
        cert, key = sign_name(name, signing, signing_key, now)
        try:
            self._save_secret(path, _pem(cert) + _key_pem(key))
        except OSError as exc:
            raise self._unsaved(exc) from exc
        log.info(f"✅ Https — a certificate {'renewed' if kept else 'made'} for {name}",
                 until=cert.not_valid_after_utc.date().isoformat())
        return cert, key

    @staticmethod
    def _kept(path: Path, name: str, signing: x509.Certificate,
              ) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey] | None:
        """The name's saved certificate, when it is whole and this signing certificate's; else None (a new one)."""
        try:
            cert, key = _read_pair(path)
            cert.verify_directly_issued_by(signing)
            return cert, key
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm) as exc:
            log.warning(f"⚠️ Https — the certificate kept for {name} can't be used; a new one is made",
                        error=type(exc).__name__)
            return None

    def _drop_others(self, wanted: set[str]) -> None:
        for path in (self.folder / _NAMES_DIR).glob("*.pem"):
            if path.stem not in wanted:
                try:
                    path.unlink()
                except OSError as exc:  # it serves nothing now; the next round tries again
                    log.warning(f"⚠️ Https — {path.stem}'s old certificate couldn't be deleted",
                                error=type(exc).__name__)
                else:
                    log.info(f"Https — {path.stem} is no longer served: its certificate is deleted")

    @staticmethod
    def _save_secret(path: Path, text: str) -> None:
        # For this account alone from its first byte, and no copy of the one before (as the core's master key)
        files.write_text(path, text, keep_previous=False, mode=0o600)

    def _unsaved(self, exc: OSError) -> HttpsCertificateError:
        log.error("❌ Https — the certificate folder can't be written", error=str(exc), path=str(self.folder))
        return HttpsCertificateError(f"Hiro's certificate couldn't be saved ({self.folder}): check the disk.")
