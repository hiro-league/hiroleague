"""Pydantic models shared by Svelte admin HTTP routes."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ApiResponse(BaseModel):
    ok: bool
    error: str | None = None
    data: Any = None


class WorkspaceListResponse(ApiResponse):
    hosting_workspace_id: str | None = None


class WorkspaceCreateRequest(BaseModel):
    name: str
    path: str | None = None


class WorkspaceUpdateRequest(BaseModel):
    name: str | None = None
    gateway_url: str | None = None
    set_default: bool = False
    previous_display_name: str = ""


class WorkspaceRemoveRequest(BaseModel):
    purge: bool = False


class WorkspaceRestartRequest(BaseModel):
    admin: bool = False
    # Wait for the live work running now, or cut it (Ground B, phase 12)
    mode: Literal["wait", "now"] = "wait"


class WorkspaceSetupRequest(BaseModel):
    gateway_url: str
    http_port: int | None = None
    start_server: bool = False


class OpenFolderRequest(BaseModel):
    path: str


class GatewayCreateRequest(BaseModel):
    name: str
    desktop_public_key: str
    port: int
    host: str = "0.0.0.0"
    log_dir: str = ""
    make_default: bool = False


class GatewayStartRequest(BaseModel):
    verbose: bool = False


class GatewayRemoveRequest(BaseModel):
    purge: bool = False


class ProviderAddApiKeyRequest(BaseModel):
    provider_id: str
    api_key: str
    # Non-secret vendor account id — required by providers with requires_account_id (cloudflare).
    account_id: str | None = None
    # Ask the provider about the key first; False keeps it as it is (the person's choice when it can't be asked)
    check: bool = True


class ProviderEnvKeysRequest(BaseModel):
    provider_ids: list[str]
    check: bool = True


class ProviderSetEndpointRequest(BaseModel):
    provider_id: str
    base_url: str


class ProviderCheckRequest(BaseModel):
    provider_id: str
    # Optional candidate URL to test before saving; omit to probe the stored/catalog endpoint.
    base_url: str | None = None


class PreferencesPatchRequest(BaseModel):
    edits: dict[str, Any]


class ImageLabGenerateRequest(BaseModel):
    prompt: str
    profile_id: str | None = None
    model: str | None = None
    steps: int | None = None
    seed: int | None = None


class CharacterSaveRequest(BaseModel):
    character_id: str | None = None
    name: str = ""
    description: str = ""
    prompt: str | None = None
    backstory: str = ""
    reaching_out: str = ""
    # Phase 7b step 5: ordered AI / voice profile ids as JSON arrays ("" = unchanged on update,
    # "[]" = none: Hiro's chat profile / Hiro's own voice). Replaced llm_models_json, tuning_profile,
    # voice_models_json, tts_instructions and tts_voice_by_provider_json.
    ai_profiles_json: str = ""
    voice_profiles_json: str = ""
    emotions_enabled: bool = False
    extras_json: str = ""


class CharacterPhotoUploadRequest(BaseModel):
    data_url: str


class ChatChannelSaveRequest(BaseModel):
    name: str
    character_id: str
    description: str = ""


class ChatChannelPhotoUploadRequest(BaseModel):
    data_url: str


class ChatChannelMessageSendRequest(BaseModel):
    """POST admin → workspace server ``message_send`` (text or recorded audio)."""

    text: str | None = None
    audio_base64: str | None = None
    audio_mime_type: str | None = None
    audio_duration_ms: int | None = None
    use_knowledge: bool = True
    disable_tools: bool = False
    # The id of an earlier message of the chat this one replies to
    reply_to: str | None = None


class MessageEmojiRequest(BaseModel):
    """The signed-in person's emoji on a message; "" takes it off."""

    emoji: str = Field(max_length=64)


class MessageEmojis(BaseModel):
    """The emojis on a message, each only when there is one."""

    person: str | None = None
    hiro: str | None = None


class MessageEmojisAnswer(BaseModel):
    emojis: MessageEmojis


class LogsTailRequest(BaseModel):
    """POST /logs/tail — live tail snapshot. ``since_seconds_ago`` is ignored when ``last_session_only``."""

    after_offsets: dict[str, int] | None = None
    lines: int | None = None
    last_session_only: bool = False
    since_seconds_ago: int | None = None


class GraphRunsTailRequest(BaseModel):
    """POST /graph-runs/tail - live graph ledger snapshot."""

    after_offsets: dict[str, int] | None = None
    lines: int | None = 100
    since_seconds_ago: int | None = None
    skip_from_end: int | None = 0
    filters: dict[str, str] | None = None


class MetricsConfigureRequest(BaseModel):
    enabled: bool | None = None
    interval: float | None = None
