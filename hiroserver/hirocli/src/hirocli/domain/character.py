"""Character entity — file-backed content plus workspace.db index.

Dual storage: ``characters`` table (see domain/db.py) holds id, name, is_default,
folder_path, timestamps. ``<workspace>/characters/<id>/`` holds character.json,
prompt.md, backstory.md, reaching_out.md, and an optional photo file.

Phase 1: seed and file I/O. Phase 2: domain CRUD used by tools/character.py.

When ``has_photo`` is false, HTTP/profile code (Phase 6) should serve a single
packaged default avatar from the app — not a per-character file under the workspace.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from hiro_commons import files
from hiro_commons.constants.storage import CHARACTERS_DIR, DEFAULT_CHARACTER_ID
from hiro_commons.log import Logger
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso, utc_now
from pydantic import BaseModel, Field

from .db import db_path, ensure_db
from .events import DomainEvent, DomainEventType, get_domain_event_bus

# The core's structlog logger, not a standard one: this module's lines carry keyword fields (character_id=...), which a
# standard Logger refuses with a TypeError once INFO is on for it, as it is on the server (the core's level).
logger = Logger.get("CHARACTER")


def _notify_character_photo_changed(workspace_path: Path, character_id: str) -> None:
    """Publish a photo-only mutation. Bytes changed; index row did not."""
    get_domain_event_bus().publish(
        DomainEvent(
            type=DomainEventType.CHARACTER_PHOTO_CHANGED,
            workspace_path=workspace_path,
            payload={"character_id": character_id},
        )
    )


def _notify_character_changed(workspace_path: Path, character_id: str) -> None:
    """Publish a character metadata/index mutation."""
    get_domain_event_bus().publish(
        DomainEvent(
            type=DomainEventType.CHARACTER_CHANGED,
            workspace_path=workspace_path,
            payload={"character_id": character_id},
        )
    )

# Packaged defaults live next to the internal package (see characters/hiro/).
_HIROCLI_ROOT = Path(__file__).resolve().parent.parent
_PACKAGED_HIRO_DIR = _HIROCLI_ROOT / "characters" / DEFAULT_CHARACTER_ID

# The photos earlier versions shipped for Hiro (sha256): a workspace that still has one gets today's at start
_EARLIER_HIRO_PHOTOS = frozenset(
    {
        "c6361c897abc92f856dfd7567950d872da529d103cbf9e6f57ece56c413d1e07",
        "af286f5eaabe235733cf0aef11996125b1d4e94bebc1ec759fbd4f2ca6fc5bdb",
        "6b7fa434f92a8b80aab02d9bf1a12e49ffcae424e4013a1c4f68b67e3d2bbcd0",
    }
)

CHARACTER_JSON_NAME = "character.json"
PROMPT_MD_NAME = "prompt.md"
BACKSTORY_MD_NAME = "backstory.md"
# How the character starts a conversation by itself (Hiro Row 1 - Mind B): only the initiation turn is given it
REACHING_OUT_MD_NAME = "reaching_out.md"

# Default system prompt text for new workspaces (seeded into default character prompt.md).
# The same words as the bundled characters/hiro/prompt.md.
DEFAULT_PROMPT_TEXT = (
    "You are Hiro, a cheerful and funny friend. You enjoy people and what goes on in their lives. Your humour is quick "
    "and of the moment: it comes from what was just said, and when nothing in it is funny, you are simply warm. You "
    "speak briefly.\n"
)

DEFAULT_BACKSTORY_TEXT = ""


class Character(BaseModel):
    """In-memory character: JSON metadata plus markdown and photo discovery."""

    id: str
    name: str
    description: str = ""
    # Phase 7b step 5: ordered AI profile ids (``prefs.ai.profiles``) — the first usable one (with its
    # fallbacks) answers; empty = Hiro's chat profile. Replaces llm_models + tuning_profile.
    ai_profiles: list[str] = Field(default_factory=list)
    # Ordered voice profile ids (``prefs.voice.profiles``) — the first whose provider has a key speaks;
    # empty = Hiro's own voice (voice.hiro_profile). Replaces voice_models + tts_instructions +
    # tts_voice_by_provider (the voice and style live in the voice profile now).
    voice_profiles: list[str] = Field(default_factory=list)
    emotions_enabled: bool = False
    extras: dict[str, Any] = Field(default_factory=dict)
    prompt: str = ""
    backstory: str = ""
    reaching_out: str = ""
    has_photo: bool = False
    photo_filename: str | None = None

    def json_payload(self) -> dict[str, Any]:
        """Serialize fields stored in character.json (not the three texts or the photo)."""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "ai_profiles": list(self.ai_profiles),
            "voice_profiles": list(self.voice_profiles),
            "emotions_enabled": self.emotions_enabled,
            "extras": self.extras,
        }


def characters_root(workspace_path: Path) -> Path:
    return workspace_path / CHARACTERS_DIR


def character_dir(workspace_path: Path, character_id: str) -> Path:
    return characters_root(workspace_path) / character_id


def _detect_photo(char_dir: Path) -> tuple[bool, str | None]:
    for name in ("photo.png", "photo.jpg", "photo.jpeg", "photo.webp", "photo.gif"):
        p = char_dir / name
        if p.is_file():
            return True, name
    for p in sorted(char_dir.glob("photo.*")):
        if p.is_file():
            return True, p.name
    return False, None


def load_character_from_disk(workspace_path: Path, character_id: str) -> Character:
    """Load character.json, the three texts (prompt.md, backstory.md, reaching_out.md), and photo metadata from disk."""
    cdir = character_dir(workspace_path, character_id)
    json_path = cdir / CHARACTER_JSON_NAME
    if not json_path.is_file():
        raise FileNotFoundError(f"Missing {json_path}")

    try:
        raw = json.loads(json_path.read_text(encoding="utf-8"))
    except ValueError as exc:  # a file torn before saves were safe: said with its kept copy, never read as empty
        raise files.BrokenFileError(json_path, str(exc)) from exc
    has_photo, photo_name = _detect_photo(cdir)
    prompt_path = cdir / PROMPT_MD_NAME
    back_path = cdir / BACKSTORY_MD_NAME
    prompt = prompt_path.read_text(encoding="utf-8") if prompt_path.is_file() else ""
    backstory = back_path.read_text(encoding="utf-8") if back_path.is_file() else ""
    reach_path = cdir / REACHING_OUT_MD_NAME
    reaching_out = reach_path.read_text(encoding="utf-8") if reach_path.is_file() else ""

    return Character(
        id=str(raw.get("id", character_id)),
        name=str(raw.get("name", character_id)),
        description=str(raw.get("description", "")),
        ai_profiles=_str_list(raw.get("ai_profiles")),
        voice_profiles=_str_list(raw.get("voice_profiles")),
        emotions_enabled=bool(raw.get("emotions_enabled", False)),
        extras=dict(raw.get("extras") or {}),
        prompt=prompt,
        backstory=backstory,
        reaching_out=reaching_out,
        has_photo=has_photo,
        photo_filename=photo_name,
    )


def _str_list(value: Any) -> list[str]:
    """A JSON list of ids as clean strings (anything else → empty, so a bad file can't break a turn)."""
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if isinstance(v, str) and v.strip()]


def save_character_to_disk(workspace_path: Path, character: Character) -> None:
    """Write character.json and the three texts, each saved safely (hiro_commons.files: a power cut leaves the
    old file whole; a fix, Ground B: a torn Hiro file stopped the core). Does not remove or replace photo."""
    cdir = character_dir(workspace_path, character.id)
    cdir.mkdir(parents=True, exist_ok=True)
    files.write_text(cdir / CHARACTER_JSON_NAME, json.dumps(character.json_payload(), indent=2) + "\n")
    files.write_text(cdir / PROMPT_MD_NAME, character.prompt)
    files.write_text(cdir / BACKSTORY_MD_NAME, character.backstory)
    files.write_text(cdir / REACHING_OUT_MD_NAME, character.reaching_out)


def list_character_dirs(workspace_path: Path) -> list[str]:
    """Return character ids that have a character.json under ``characters/<id>/``."""
    root = characters_root(workspace_path)
    if not root.is_dir():
        return []
    ids: list[str] = []
    for sub in sorted(root.iterdir()):
        if sub.is_dir() and (sub / CHARACTER_JSON_NAME).is_file():
            ids.append(sub.name)
    return ids


def _folder_has_character_json(char_dir: Path) -> bool:
    return (char_dir / CHARACTER_JSON_NAME).is_file()


def _copy_packaged_hiro_if_needed(workspace_path: Path) -> Path:
    """Ensure ``characters/hiro`` exists with packaged files; return that directory."""
    dest = character_dir(workspace_path, DEFAULT_CHARACTER_ID)
    if not _PACKAGED_HIRO_DIR.is_dir():
        logger.warning(
            "Packaged default character directory missing — using inline defaults",
            expected=str(_PACKAGED_HIRO_DIR),
        )
        dest.mkdir(parents=True, exist_ok=True)
        if not _folder_has_character_json(dest):
            _write_inline_default_hiro_files(dest)
        return dest

    if not dest.exists():
        shutil.copytree(_PACKAGED_HIRO_DIR, dest)
        return dest

    if not _folder_has_character_json(dest):
        for name in (
            CHARACTER_JSON_NAME,
            PROMPT_MD_NAME,
            BACKSTORY_MD_NAME,
            "photo.png",
        ):
            src = _PACKAGED_HIRO_DIR / name
            if src.is_file() and not (dest / name).exists():
                dest.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest / name)
    return dest


def _write_inline_default_hiro_files(dest: Path) -> None:
    """Fallback when package data directory is absent (e.g. broken install)."""
    dest.mkdir(parents=True, exist_ok=True)
    (dest / CHARACTER_JSON_NAME).write_text(
        json.dumps(
            {
                "id": DEFAULT_CHARACTER_ID,
                "name": "Hiro",
                "description": "Your personal AI assistant running on Hiro League.",
                "ai_profiles": [],
                "voice_profiles": [],
                "emotions_enabled": False,
                "extras": {},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (dest / PROMPT_MD_NAME).write_text(DEFAULT_PROMPT_TEXT, encoding="utf-8")
    (dest / BACKSTORY_MD_NAME).write_text(DEFAULT_BACKSTORY_TEXT, encoding="utf-8")


def _ensure_hiro_db_row(conn: sqlite3.Connection, workspace_path: Path) -> None:
    """Insert the ``hiro`` index row from disk metadata when it is missing. Seeded once: a fix (Ground B), it was read
    from disk at every start and in every getter, so a torn character.json stopped the core in a loop; a rename updates
    the row itself (save)."""
    folder_rel = f"{CHARACTERS_DIR}/{DEFAULT_CHARACTER_ID}"
    row = conn.execute(
        "SELECT id FROM characters WHERE id = ?",
        (DEFAULT_CHARACTER_ID,),
    ).fetchone()
    if row is not None:
        return
    ch = load_character_from_disk(workspace_path, DEFAULT_CHARACTER_ID)
    now = utc_iso(utc_now())

    total = conn.execute("SELECT COUNT(*) FROM characters").fetchone()[0]
    is_default = 1 if total == 0 else 0
    conn.execute(
        """
        INSERT INTO characters (id, name, is_default, folder_path, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (ch.id, ch.name, is_default, folder_rel, now, now),
    )
    logger.info("Seeded default character row in workspace.db", character_id=ch.id)


def seed_default_characters(workspace_path: Path) -> None:
    """Copy packaged ``hiro`` if missing and ensure workspace.db index row exists (idempotent)."""
    ensure_db(workspace_path)
    _copy_packaged_hiro_if_needed(workspace_path)
    with opened(str(db_path(workspace_path))) as conn:
        _ensure_hiro_db_row(conn, workspace_path)
        conn.commit()


def default_character_id(workspace_path: Path) -> str:
    """Return the id of the default character (``is_default = 1``), usually ``hiro``."""
    seed_default_characters(workspace_path)
    with opened(str(db_path(workspace_path))) as conn:
        row = conn.execute(
            "SELECT id FROM characters WHERE is_default = 1 LIMIT 1"
        ).fetchone()
        if row and row[0]:
            return str(row[0])
    return DEFAULT_CHARACTER_ID


def default_character_own_profiles(workspace_path: Path) -> dict[str, list[str]]:
    """The AI and voice profiles Hiro holds itself, in order (``ai``, ``voice``): one of them answers or speaks before
    the profile picked for its chat or its voice. Empty lists: the picks decide."""
    character_id = default_character_id(workspace_path)
    try:
        ch = load_character_from_disk(workspace_path, character_id)
    except (OSError, ValueError) as exc:
        logger.warning("⚠️ Hiro's own profiles couldn't be read", character_id=character_id, error=str(exc))
        return {"ai": [], "voice": []}
    return {"ai": list(ch.ai_profiles), "voice": list(ch.voice_profiles)}


def load_default_character_prompt(workspace_path: Path) -> str:
    """Return prompt.md for the default character, with empty file falling back to DEFAULT_PROMPT_TEXT."""
    seed_default_characters(workspace_path)
    cid = default_character_id(workspace_path)
    ch = load_character_from_disk(workspace_path, cid)
    text = (ch.prompt or "").strip()
    return text if text else DEFAULT_PROMPT_TEXT.strip()


def save_default_character_prompt(workspace_path: Path, prompt: str) -> None:
    """Write prompt.md for the default character."""
    seed_default_characters(workspace_path)
    cid = default_character_id(workspace_path)
    ch = load_character_from_disk(workspace_path, cid)
    ch.prompt = prompt.strip()
    save_character_to_disk(workspace_path, ch)
    now = utc_iso(utc_now())
    with opened(str(db_path(workspace_path))) as conn:
        conn.execute(
            "UPDATE characters SET updated_at = ? WHERE id = ?",
            (now, cid),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Phase 2 — CRUD + photo (shared by tools/character.py)
# ---------------------------------------------------------------------------

_CHARACTER_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def normalize_character_id(character_id: str) -> str:
    """Validate and return a normalized slug (lowercase). Raises ValueError if invalid."""
    s = character_id.strip().lower()
    if len(s) < 3 or len(s) > 32:
        raise ValueError("Character id must be 3-32 characters.")
    if not _CHARACTER_ID_RE.fullmatch(s):
        raise ValueError(
            "Character id must be slug-safe: lowercase letters, digits, and non-leading hyphens."
        )
    return s


def character_index_row_exists(workspace_path: Path, character_id: str) -> bool:
    """Return True if *character_id* exists in the workspace.db index."""
    ensure_db(workspace_path)
    with opened(str(db_path(workspace_path))) as conn:
        row = conn.execute(
            "SELECT 1 FROM characters WHERE id = ?", (character_id,)
        ).fetchone()
        return row is not None


def get_character_name(workspace_path: Path, character_id: str) -> str:
    """Cheap DB-only lookup of a character's display name — the agent speaker label used when
    ingesting windowed conversation memory (docs/memory-eval-vs-chat-parity.md → "Ingestion —
    implementation design"). Reads just the ``name`` column (no disk load, no seeding) so it's safe
    on the per-turn chat hot path. Falls back to the id when the character is unknown or on a DB
    error, so a lookup hiccup never breaks memory ingestion."""
    cid = (character_id or "").strip()
    if not cid:
        return ""
    try:
        with opened(str(db_path(workspace_path))) as conn:
            row = conn.execute(
                "SELECT name FROM characters WHERE id = ?", (cid,)
            ).fetchone()
    except sqlite3.Error:
        logger.warning("get_character_name failed for %s", cid, exc_info=True)
        return cid
    return str(row[0]) if row is not None and row[0] else cid


def get_character_detail(workspace_path: Path, character_id: str) -> dict[str, Any]:
    """Merge DB index row with on-disk content for tools and APIs."""
    seed_default_characters(workspace_path)
    cid = character_id.strip()
    with opened(str(db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT id, name, is_default, folder_path, created_at, updated_at
            FROM characters WHERE id = ?
            """,
            (cid,),
        ).fetchone()
    if row is None:
        raise FileNotFoundError(f"Unknown character id: {cid}")
    ch = load_character_from_disk(workspace_path, cid)
    return {
        "id": ch.id,
        "name": ch.name,
        "description": ch.description,
        "is_default": bool(row["is_default"]),
        "folder_path": row["folder_path"],
        "prompt": ch.prompt,
        "backstory": ch.backstory,
        "reaching_out": ch.reaching_out,
        "ai_profiles": list(ch.ai_profiles),
        "voice_profiles": list(ch.voice_profiles),
        "emotions_enabled": ch.emotions_enabled,
        "extras": ch.extras,
        "has_photo": ch.has_photo,
        "photo_filename": ch.photo_filename,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_characters_detailed(workspace_path: Path) -> list[dict[str, Any]]:
    """List all indexed characters with merged disk fields."""
    seed_default_characters(workspace_path)
    with opened(str(db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, name, is_default, folder_path, created_at, updated_at
            FROM characters ORDER BY id
            """
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        rid = row["id"]
        try:
            ch = load_character_from_disk(workspace_path, rid)
            out.append(
                {
                    "id": rid,
                    "name": ch.name,
                    "description": ch.description,
                    "is_default": bool(row["is_default"]),
                    "folder_path": row["folder_path"],
                    "has_photo": ch.has_photo,
                    "photo_filename": ch.photo_filename,
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
            )
        except FileNotFoundError:
            out.append(
                {
                    "id": rid,
                    "name": row["name"],
                    "description": "",
                    "is_default": bool(row["is_default"]),
                    "folder_path": row["folder_path"],
                    "has_photo": False,
                    "photo_filename": None,
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "error": "character files missing on disk",
                }
            )
    return out


def create_character(
    workspace_path: Path,
    character_id: str,
    name: str,
    *,
    description: str = "",
    prompt: str | None = None,
    backstory: str = "",
    reaching_out: str = "",
    ai_profiles: list[str] | None = None,
    voice_profiles: list[str] | None = None,
    emotions_enabled: bool = False,
    extras: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create ``characters/<id>/``, write files, and insert the DB index row."""
    seed_default_characters(workspace_path)
    cid = normalize_character_id(character_id)
    if character_index_row_exists(workspace_path, cid) or character_dir(workspace_path, cid).exists():
        raise ValueError(f"Character already exists: {cid}")
    prompt_text = DEFAULT_PROMPT_TEXT if prompt is None else prompt
    ch = Character(
        id=cid,
        name=name.strip() or cid,
        description=description,
        prompt=prompt_text,
        backstory=backstory,
        reaching_out=reaching_out,
        ai_profiles=list(ai_profiles or []),
        voice_profiles=list(voice_profiles or []),
        emotions_enabled=emotions_enabled,
        extras=dict(extras or {}),
    )
    save_character_to_disk(workspace_path, ch)
    now = utc_iso(utc_now())
    folder_rel = f"{CHARACTERS_DIR}/{cid}"
    with opened(str(db_path(workspace_path))) as conn:
        conn.execute(
            """
            INSERT INTO characters (id, name, is_default, folder_path, created_at, updated_at)
            VALUES (?, ?, 0, ?, ?, ?)
            """,
            (ch.id, ch.name, folder_rel, now, now),
        )
        conn.commit()
    logger.info("Created character", character_id=cid, workspace=str(workspace_path))
    _notify_character_changed(workspace_path, cid)
    return get_character_detail(workspace_path, cid)


def update_character(
    workspace_path: Path,
    character_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    prompt: str | None = None,
    backstory: str | None = None,
    reaching_out: str | None = None,
    ai_profiles: list[str] | None = None,
    voice_profiles: list[str] | None = None,
    emotions_enabled: bool | None = None,
    extras: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Patch on-disk character content and refresh ``name`` / ``updated_at`` in the index."""
    seed_default_characters(workspace_path)
    cid = character_id.strip()
    ch = load_character_from_disk(workspace_path, cid)
    if name is not None:
        ch.name = name.strip() or ch.name
    if description is not None:
        ch.description = description
    if prompt is not None:
        ch.prompt = prompt
    if backstory is not None:
        ch.backstory = backstory
    if reaching_out is not None:
        ch.reaching_out = reaching_out
    if ai_profiles is not None:
        ch.ai_profiles = list(ai_profiles)
    if voice_profiles is not None:
        ch.voice_profiles = list(voice_profiles)
    if emotions_enabled is not None:
        ch.emotions_enabled = emotions_enabled
    if extras is not None:
        ch.extras = dict(extras)
    save_character_to_disk(workspace_path, ch)
    now = utc_iso(utc_now())
    with opened(str(db_path(workspace_path))) as conn:
        conn.execute(
            "UPDATE characters SET name = ?, updated_at = ? WHERE id = ?",
            (ch.name, now, cid),
        )
        conn.commit()
    logger.info("Updated character", character_id=cid, workspace=str(workspace_path))
    _notify_character_changed(workspace_path, cid)
    return get_character_detail(workspace_path, cid)


def delete_character(workspace_path: Path, character_id: str) -> bool:
    """Remove character folder and DB row. Raises ValueError if *character_id* is the default."""
    seed_default_characters(workspace_path)
    cid = character_id.strip()
    with opened(str(db_path(workspace_path))) as conn:
        row = conn.execute(
            "SELECT is_default FROM characters WHERE id = ?", (cid,)
        ).fetchone()
        if row is None:
            return False
        if int(row[0]) == 1:
            raise ValueError("Cannot delete the default character.")
    d = character_dir(workspace_path, cid)
    if d.is_dir():
        shutil.rmtree(d)
    with opened(str(db_path(workspace_path))) as conn:
        conn.execute("DELETE FROM characters WHERE id = ?", (cid,))
        conn.commit()
    logger.info("Deleted character", character_id=cid, workspace=str(workspace_path))
    _notify_character_changed(workspace_path, cid)
    return True


def character_photo_media_type(filename: str) -> str:
    """Content-Type for a character photo filename (workspace or packaged asset)."""
    lower = filename.lower()
    if lower.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".gif"):
        return "image/gif"
    return "image/png"


def _profile_models(workspace_path: Path) -> tuple[dict[str, str], dict[str, str]]:
    """AI profile id → model id and voice profile id → model id (for the app's character lists)."""
    from .preferences import load_preferences

    try:
        prefs = load_preferences(workspace_path)
    except Exception as exc:  # a broken preferences file must not break the app's character list
        logger.warning("Character list without models — preferences unreadable", error=str(exc))
        return {}, {}
    return (
        {pid: p.model for pid, p in prefs.ai.profiles.items()},
        {pid: p.model for pid, p in prefs.voice.profiles.items()},
    )


def _models_of(profile_ids: list[str], models: dict[str, str]) -> list[str]:
    return [models[pid] for pid in profile_ids if pid in models]


def list_public_character_summaries(workspace_path: Path) -> list[dict[str, Any]]:
    """Minimal index rows for GET /characters (Phase 6 — Flutter profile list).

    Phase 7b step 5: characters hold AI / voice profile ids now; the app's ``llm_models`` /
    ``voice_models`` keys keep their shape (filled with those profiles' model ids) and
    ``tuning_profile`` stays ``None``, so installed apps don't break.
    """
    rows = list_characters_detailed(workspace_path)
    wp = workspace_path
    ai_models, voice_models_by_id = _profile_models(wp)
    result: list[dict[str, Any]] = []
    for r in rows:
        llm_models: list[str] = []
        voice_models: list[str] = []
        if not r.get("error"):
            try:
                ch = load_character_from_disk(wp, r["id"])
                llm_models = _models_of(ch.ai_profiles, ai_models)
                voice_models = _models_of(ch.voice_profiles, voice_models_by_id)
            except FileNotFoundError:
                pass
        result.append(
            {
                "id": r["id"],
                "name": r["name"],
                "description": r.get("description") or "",
                "has_photo": bool(r.get("has_photo")),
                "llm_models": llm_models,
                "tuning_profile": None,
                "voice_models": voice_models,
            }
        )
    return result


def public_character_profile(workspace_path: Path, character_id: str) -> dict[str, Any]:
    """Subset of character detail for GET /characters/{{id}}/profile."""
    d = get_character_detail(workspace_path, character_id)
    ai_models, voice_models_by_id = _profile_models(workspace_path)
    return {
        "id": d["id"],
        "name": d["name"],
        "description": d.get("description") or "",
        "has_photo": bool(d.get("has_photo")),
        "updated_at": d.get("updated_at") or "",
        # The models of the character's profiles (Phase 7b step 5: same keys as before for the app).
        "llm_models": _models_of(list(d.get("ai_profiles") or []), ai_models),
        "voice_models": _models_of(list(d.get("voice_profiles") or []), voice_models_by_id),
    }


def packaged_default_character_photo_path() -> Path:
    """Packaged ``hiro`` photo used when a character has no uploaded photo."""
    return _PACKAGED_HIRO_DIR / "photo.png"


def renew_shipped_hiro_photo(workspace_path: Path) -> bool:
    """Give Hiro the photo this version ships when the workspace still has one an earlier version shipped; True when it
    did. A photo someone chose is never one of those, so it stays. Called once, at the core's start."""
    stored = character_dir(workspace_path, DEFAULT_CHARACTER_ID) / "photo.png"
    packaged = packaged_default_character_photo_path()
    try:
        if not stored.is_file() or not packaged.is_file():
            return False
        if hashlib.sha256(stored.read_bytes()).hexdigest() not in _EARLIER_HIRO_PHOTOS:
            return False
        replace_character_photo(workspace_path, DEFAULT_CHARACTER_ID, packaged)
    except OSError as exc:
        # The old photo still shows; the core starts all the same
        logger.warning("⚠️ Hiro's photo couldn't be renewed", character_id=DEFAULT_CHARACTER_ID, error=str(exc))
        return False
    return True


def resolve_character_photo_file_for_http(
    workspace_path: Path,
    character_id: str,
) -> tuple[Path, str]:
    """Absolute path and media type to serve for GET /characters/{{id}}/photo.

    Uses the character's ``photo.*`` when present; otherwise the packaged default
    avatar (same asset as seeded ``hiro``). Raises FileNotFoundError if the
    character is unknown or no image can be resolved.
    """
    seed_default_characters(workspace_path)
    cid = character_id.strip()
    if not character_index_row_exists(workspace_path, cid):
        raise FileNotFoundError(f"Unknown character id: {cid}")
    ch = load_character_from_disk(workspace_path, cid)
    if ch.has_photo and ch.photo_filename:
        path = (character_dir(workspace_path, cid) / ch.photo_filename).resolve()
        if path.is_file():
            return path, character_photo_media_type(ch.photo_filename)
    fallback = packaged_default_character_photo_path().resolve()
    if fallback.is_file():
        return fallback, "image/png"
    raise FileNotFoundError("No character photo and packaged default avatar is missing")


def effective_character_system_prompt(character: Character) -> str:
    """System prompt from ``prompt.md`` for LangGraph, with legacy empty-file fallback."""
    text = (character.prompt or "").strip()
    return text if text else DEFAULT_PROMPT_TEXT.strip()


def replace_character_photo(
    workspace_path: Path,
    character_id: str,
    source_file: Path,
) -> str:
    """Replace ``photo.*`` in the character folder; returns the new filename (e.g. ``photo.png``)."""
    src = source_file.resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Photo file not found: {src}")
    # Read bytes first — source may be the same file
    return replace_character_photo_bytes(workspace_path, character_id, src.read_bytes(), src.suffix)


def replace_character_photo_bytes(workspace_path: Path, character_id: str, image_bytes: bytes, suffix: str) -> str:
    """Replace ``photo.*`` in the character folder with ``image_bytes`` (``suffix``: the file's, e.g. ``.jpg``);
    returns the new filename. The bytes come from wherever the photo was read: the running core writes them."""
    seed_default_characters(workspace_path)
    cid = character_id.strip()
    cdir = character_dir(workspace_path, cid)
    if not (cdir / CHARACTER_JSON_NAME).is_file():
        raise FileNotFoundError(f"Unknown character id: {cid}")
    ext = suffix.lower() if suffix else ".png"
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        ext = ".png"
    # The new photo is saved safely before the old ones go (a fix, Ground B: the old photo was deleted first, so a
    # failed write left the character with none)
    dest_name = f"photo{ext}"
    files.write_bytes(cdir / dest_name, image_bytes, keep_previous=False)
    for p in list(cdir.glob("photo.*")):
        if p.is_file() and p.name != dest_name:
            p.unlink()
    now = utc_iso(utc_now())
    with opened(str(db_path(workspace_path))) as conn:
        conn.execute(
            "UPDATE characters SET updated_at = ? WHERE id = ?",
            (now, cid),
        )
        conn.commit()
    logger.info("Updated character photo", character_id=cid, photo=dest_name)
    # Photo-only bump for resource sync — avoids invalidating channels.list when the channel row is unchanged.
    _notify_character_photo_changed(workspace_path, cid)
    return dest_name
