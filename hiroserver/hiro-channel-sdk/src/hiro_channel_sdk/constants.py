"""Channel SDK protocol constants.

Authoritative source for the extension socket's wire names (sign-in frames, requests and events), WebSocket close
codes, auth roles, message content types, and reconnect policy used by every Hiro extension (channel plugins and
apps) and the Hiro/Gateway servers.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# What a channel plugin answers, as an extension the core starts
# ---------------------------------------------------------------------------

# The core's requests to an extension it starts (a channel plugin); the plugin runner (runner.py) answers them.
#   extension.configure  {config} -> {}: its settings, sent after every sign-in (empty when it has none: a
#                        plugin starts on them), and again when they are saved while it runs.
#   extension.status     {} -> {name, version, status}
#   extension.stop       {} -> {}: stop and end the process.
METHOD_EXTENSION_CONFIGURE: str = "extension.configure"
METHOD_EXTENSION_STATUS: str = "extension.status"
METHOD_EXTENSION_STOP: str = "extension.stop"

# A reply for someone the plugin relays for, handed over as a call the plugin answers (Ground B, phase 6): a frame
# written to the socket proves nothing (WhatsApp's send returns silently while it is offline).
#   channel.deliver      {frame: <UnifiedMessage>} -> {"taken": true}, once WhatsApp or the gateway took it.
#                        Errors: DELIVER_NOT_SENT (it couldn't send now: the reply waits for the channel's next
#                        sign-in), DELIVER_REFUSED (refused for good: a blocked chat, a number not on WhatsApp; never
#                        sent again). No answer in time: the core marks it unsure, never sent again.
METHOD_CHANNEL_DELIVER: str = "channel.deliver"
DELIVER_NOT_SENT: str = "not_sent"
DELIVER_REFUSED: str = "refused"

# A plugin's own methods are requests too. The WhatsApp plugin's:
# {to, text?, image_b64?, voice_b64?, voice_seconds?, waveform_b64?, card?, message_id?} → {"sent": true}; card: the card
# of a link in the text, {url, title, line, picture_b64?, width?, height?}; message_id: the core's id of the message, for
# EVENT_CHANNEL_SENT_AS
WHATSAPP_CALL_SEND: str = "send"
# An emoji on a message the person sent: {to, message_id, emoji} → {"sent": true}; message_id: as the core names a
# WhatsApp message (WHATSAPP_MESSAGE_ID_PREFIX)
WHATSAPP_CALL_REACT: str = "react"
WHATSAPP_CALL_CHECK: str = "check"  # {numbers: [...]} → {"answers": [{query, on_whatsapp, jid}]}

# The pairing code the core makes for an extension it starts, or for an app it installs (the service's environment,
# apps/<key>/app.env), in the process's environment, never on its command line: used once, the first time, or when its
# key is lost. Beside it for an installed app, the core's extension socket (ws://127.0.0.1:18082): the app takes it as
# its core's address while none is set (the kit's link).
ENV_PAIRING_CODE: str = "HIRO_PAIRING_CODE"
ENV_CORE_URL: str = "HIRO_CORE_URL"
# The core's process id, in the environment of a channel plugin it starts: the plugin ends when that process does (a
# crashed core, or a foreground start's terminal closed, left it running on Mac and Linux).
ENV_CORE_PID: str = "HIRO_CORE_PID"

# ---------------------------------------------------------------------------
# The phone app and the core: their versions (rules in device_versions.py)
# ---------------------------------------------------------------------------

# The message format every UnifiedMessage carries in ``version``. Its first number changes only when a reader of the
# old one can't read the new; a reader takes any second number under its first, so an app reads a core one step
# ahead and the core reads an app one step behind. It stays "0.1" while phones that read only "0.1" are in use.
MESSAGE_FORMAT_VERSION: str = "0.1"
# The oldest phone app the core talks to. The gateway refuses an older one at sign-in (auth_failed with
# AUTH_FAILED_UPDATE_APP), and the app says "Update the app". An app that says no version is the one before versions,
# 0.1.0. Raised by hand when a change leaves older apps behind: a new first number of the format, or a request they
# lack.
OLDEST_DEVICE_APP: str = "0.1.0"
# Sign-in frames' fields for the versions (protocol/auth-frames.schema.json): the app's in auth_response, the core's
# and the oldest app's in auth_ok, and auth_failed's code for an app below OLDEST_DEVICE_APP.
AUTH_APP_VERSION: str = "app_version"
AUTH_CORE_VERSION: str = "core_version"
AUTH_OLDEST_APP: str = "oldest_app"
AUTH_FAILED_UPDATE_APP: str = "update_app"

# ---------------------------------------------------------------------------
# WebSocket close codes (Hiro application range 4000–4999)
# ---------------------------------------------------------------------------

WS_CLOSE_NORMAL: int = 1000
WS_CLOSE_AUTH_FAILED: int = 4003
WS_CLOSE_PAIRING_FIELD_MISSING: int = 4004
WS_CLOSE_DESKTOP_NOT_CONNECTED: int = 4006
WS_CLOSE_PAIRING_TIMEOUT: int = 4008
WS_CLOSE_DUPLICATE_DEVICE: int = 4009
WS_CLOSE_EXTENSION_DENIED: int = 4011    # extension sign-in or pairing refused
WS_CLOSE_EXTENSION_REPLACED: int = 4012  # a newer connection of the same extension took over
WS_CLOSE_EXTENSION_REMOVED: int = 4013   # the extension was removed in the core's admin
WS_CLOSE_PAIRING_BUSY: int = 4014        # the gateway holds as many pairing tries as it takes at once

# ---------------------------------------------------------------------------
# Extensions — every program that plugs into the core: a channel plugin (the core starts it) or an app (it
# starts itself). Each signs in on the one extension socket:
#   1. core → extension   {"type": "auth_challenge", "nonce": "<hex>"}
#   2. extension → core   {"type": "pair", "code", "public_key", "signature", "info"}   first time
#                         {"type": "auth", "extension_id", "signature", "info"}          after that
#      ``signature`` = the nonce signed with the extension's own Ed25519 key.
#   3. core → extension   {"type": "welcome", "extension_id", "core": {...}}
#      ``core`` holds what core.info answers (its ``version`` and ``build``, and ``kits``: the release in which the
#      kits last changed, null when nothing says it), and ``domain``: the core's own domain, "hiro.local" or "<name>.local"
#      when the house named the core at setup; an app's site name is "<label>.<domain>" (sites.claim, below).
#                      or {"type": "denied", "reason", "message"} and the socket closes
# After the welcome both sides exchange UnifiedMessage frames: requests, responses
# and events (the device language), on routing.channel EXTENSION_CHANNEL. A channel
# plugin also relays other people's frames (a phone's, a WhatsApp contact's): their
# sender is that person and their channel the plugin's; the core routes them to chat.
# ---------------------------------------------------------------------------

EXTENSION_FRAME_CHALLENGE: str = "auth_challenge"
EXTENSION_FRAME_PAIR: str = "pair"
EXTENSION_FRAME_AUTH: str = "auth"
EXTENSION_FRAME_WELCOME: str = "welcome"
EXTENSION_FRAME_DENIED: str = "denied"

# Reasons carried by a "denied" frame.
EXTENSION_DENIED_NOT_PAIRED: str = "not_paired"        # unknown extension_id (never paired, or removed)
EXTENSION_DENIED_BAD_CODE: str = "bad_code"            # pairing code wrong or expired
EXTENSION_DENIED_BAD_SIGNATURE: str = "bad_signature"  # challenge signature didn't verify
EXTENSION_DENIED_BAD_FRAME: str = "bad_frame"          # first frame unreadable or incomplete
EXTENSION_DENIED_NAME_TAKEN: str = "name_taken"        # the name it declares isn't its own: another extension holds it
#                                                         (one name, one app), or it was paired under another name
#                                                         (an app's name is fixed at pairing)

EXTENSION_CHANNEL: str = "extension"  # routing.channel on every extension message
CORE_SENDER_ID: str = "server"        # routing.sender_id on messages the core sends (same as to devices)

# Request methods every extension and the core answer (Phase 3's test calls).
METHOD_CORE_INFO: str = "core.info"            # extension → core: the core's name and version
METHOD_EXTENSION_INFO: str = "extension.info"  # core → extension: the extension's name and version

# Requests an extension makes of the core's WhatsApp (Phase 4: HomeHiro's messages go
# out through the core). Extensions only; errors come back as ExtensionRequestError
# with one of the WHATSAPP_ERROR_* codes (or invalid_params / internal_error).
#   whatsapp.send    {to, text?, image_b64?, voice_b64?, voice_seconds?, waveform_b64?, transcript?}
#                    → {"sent": true}. `to` = digits with country code, or a JID. One of: text,
#                    image (text = caption), voice (OGG/Opus; seconds and the 64-byte waveform are
#                    what WhatsApp shows). `transcript` is what a voice note says: never sent, only
#                    written to the owner's conversation when `to` is the owner's number.
#   whatsapp.check   {numbers: [...]} (at most WHATSAPP_CHECK_MAX) → {"answers": [{query, on_whatsapp, jid}]}
#   whatsapp.status  {} → {"running", "state", "detail", "waiting_for_link", "account"}; state is the
#                    plugin's last report ("" none yet): connected, paired, reconnecting, disconnected,
#                    logged_out, banned, error, replaced.
METHOD_WHATSAPP_SEND: str = "whatsapp.send"
METHOD_WHATSAPP_CHECK: str = "whatsapp.check"
METHOD_WHATSAPP_STATUS: str = "whatsapp.status"
WHATSAPP_CHECK_MAX: int = 20
WHATSAPP_ERROR_NOT_RUNNING: str = "whatsapp_not_running"      # the plugin isn't connected to the core
WHATSAPP_ERROR_NOT_CONNECTED: str = "whatsapp_not_connected"  # the plugin runs, but WhatsApp isn't linked/online
WHATSAPP_ERROR_FAILED: str = "whatsapp_failed"                # WhatsApp refused or the send failed

# Phase 5: the core uses Home.
#   extension.state  core → extension, {} → {"state": {...}}: what the extension knows right now
#                    (Home: who is where), as plain JSON with names, built live when asked (never
#                    stored). The core's agent tool hands it to Hiro as it is; the shape is the
#                    extension's own.
#   notify           extension → core, {to: [{person}], medium, text, style}
#                    → {"results": [{person, name, sent, error?}]}. Hiro tells people something:
#                    style "exact" sends `text` as it is, "character" has Hiro's character write it
#                    in its own voice from `text`. Hiro's own preferences decide text or a voice
#                    note. medium: NOTIFY_MEDIUM_WHATSAPP only for now. Since Phase 6 `person` is a
#                    person id from the core's family list (people.list); the core finds their
#                    number. Extensions only; a failed person doesn't stop the others. Permissions phase 8:
#                    an app tells people only through notify, so it also takes a picture (image_b64) or a voice
#                    note (voice_b64, voice_seconds, waveform_b64, transcript), with or without text.
METHOD_EXTENSION_STATE: str = "extension.state"
# Installing apps, phase 5; Onboarding, phase 3:
#   extension.setup       core → app, {} → {"items": [SetupItem]} (offers.py: id, title, level, group, done, fields,
#                         link, next): what the owner sets in the app (its own settings: an address, a token), each
#                         with whether it is done (read from what the app stores, never by calling out), the values it
#                         takes (never a secret's value) and the page that sets it. Asked live, never kept by the core.
#                         An app with nothing to set answers no items; one from before it answers method_not_found, and
#                         the core shows nothing left.
#   extension.setup_save  core → app, {id, values: {key: value}} → SetupSaved {saved, done, field, fix}: the app checks
#                         the values (offers.check_values, then its own check, which may read its system) and saves
#                         them only when every check passes; else saved false with the field at fault and what to fix
#                         in words. Never sends a value back. Errors: unknown_item (no item with that id), on_a_page
#                         (an item with no fields: set on its page), invalid (params that aren't an id and values),
#                         failed (the app couldn't check or save: its log says why).
METHOD_EXTENSION_SETUP: str = "extension.setup"
METHOD_EXTENSION_SETUP_SAVE: str = "extension.setup_save"
SETUP_ERROR_UNKNOWN_ITEM: str = "unknown_item"
SETUP_ERROR_ON_A_PAGE: str = "on_a_page"
SETUP_ERROR_INVALID: str = "invalid"
SETUP_ERROR_FAILED: str = "failed"
METHOD_NOTIFY: str = "notify"
NOTIFY_MEDIUM_WHATSAPP: str = "whatsapp"
NOTIFY_STYLE_EXACT: str = "exact"
NOTIFY_STYLE_CHARACTER: str = "character"
NOTIFY_MAX_RECIPIENTS: int = 10

# Phase 6: the family lives in the core.
#   people.list      extension → core, {} → {"people": [{person_id, name, calls_them, whatsapp,
#                    role_id, role_ids}], "roles": [{role_id, name, built_in, says, rights}]}. whatsapp = digits with
#                    the country code ("" = none); calls_them "" = their name. Permissions phase 1: role_ids is every
#                    role the person holds, their rights adding up; role_id is the first of them in the roles' order
#                    (Owner first), what an app that knows one role reads.
#   people.add       extension → core, {name, role_id | role_ids, calls_them?, whatsapp?} → {"person": {...}}
#   people.update    extension → core, {person_id, name?, role_id? | role_ids?, calls_them?, whatsapp?}
#                    → {"person": {...}}; a field left out stays as it is. role_ids sets every role they hold;
#                    role_id alone changes nothing when it is already their first role, else becomes their only one.
#   people.photos    extension → core, {have?: {person_id: version}} → {"photos": {person_id: {version, type?, data?}}}:
#                    everyone who has a photo, a square picture; type and data (base64) only where the app's version
#                    isn't the one there is now. Who isn't in the answer has none: the app drops the one it keeps.
#                    A photo that changes sends resource.changed for people, as any change of them.
#   roles.add        extension → core, {name} → {"role": {...}}
#   roles.rename     extension → core, {role_id, name} → {"role": {...}}
#   roles.remove     extension → core, {role_id} → {} (refused while someone has it)
#   Phase 9a: each role in people.list also carries ``says`` (one line on what it is for) and ``rights``: the
#                    right keys ("<feature>.<right>") the core grants it in the calling extension, from the features
#                    the extension declared (ExtensionInfo.features; hiro_channel_sdk.access checks them). A key ending
#                    ":own" (a right the extension declared personal) reaches only the person's own things.
#   roles.import_rights extension → core, {roles: {role_id: {rights: [...], says?: str}}} → {"imported": [role_id]}:
#                    once, an extension's own grants from before Phase 9a; only fills roles the core has no rights
#                    for in this extension yet (and an empty ``says``), never overwrites what the admin set.
#                    Or {copy_from: "<another extension's name>"} (Phase 9b): an app taking features over from another
#                    gets, for each role with none here yet, its rights there in the features this app declares.
#                    Or {renamed: {old key: [new keys]}} (Permissions phase 6): an app that renamed its permissions
#                    has each role that holds an old key, one it no longer declares, given the new keys beside it;
#                    the old key stays stored, unread, until the role is next saved. Asked again, it changes nothing.
#   When the list changes the core sends resource.changed {resource: RESOURCE_PEOPLE} (below): read people.list again.
#   The note names the people it is about (person_ids, and person_id when there is one: Ground B phase 11), so an app
#   drops the sessions of a person whose sign-in ended (sign_in.held).
#   A refused change answers error code "invalid_params" with the reason for people.
METHOD_PEOPLE_LIST: str = "people.list"
METHOD_PEOPLE_ADD: str = "people.add"
METHOD_PEOPLE_UPDATE: str = "people.update"
METHOD_PEOPLE_PHOTOS: str = "people.photos"
METHOD_ROLES_ADD: str = "roles.add"
METHOD_ROLES_RENAME: str = "roles.rename"
METHOD_ROLES_REMOVE: str = "roles.remove"
METHOD_ROLES_IMPORT_RIGHTS: str = "roles.import_rights"

# core.info answers {name, version, workspace, admin_port, repo}: admin_port (Phase 7b) is the core's admin web port, so
# an extension can link to the admin (its own setting may say the address people reach it at, e.g. behind a proxy).
# Phase 7a: the core answers questions (docs/phase7a-ai-asks-design.md in hiroleague).
#   ai.ask       extension → core, {use, profile?, prompt, pictures?: [base64 JPEG], picture_labels?,
#                sound?: {b64, mime}, schema?, detail?, local_only?, timeout?, wait?}
#                → {text, profile_id, profile_name, provider, model, plan, ms, tokens, tokens_in,
#                tokens_out, cost, estimate, notes, tries}. `use` is the extension's own use id
#                (ExtensionInfo.uses); the core reads the profile picked for "<extension>:<use>".
#   ai.profiles  extension → core, {} → {"profiles": [...], "uses": {use id: profile id | None}}.
#   Errors (the response's error code): no_profile, budget, busy, failed, invalid.
METHOD_AI_ASK: str = "ai.ask"
#   ai.chat      extension → core, a conversation for a model that may call tools: {use, profile?, messages:
#                [{role: system|user|assistant|tool, content, tool_calls? (assistant: [{id, name, args}]),
#                tool_call_id? (tool)}], tools?: [{name, description, parameters (JSON schema)}], schema?, timeout?,
#                label?} → ai.ask's answer plus message: {content, tool_calls: [{id, name, args}]} (`text` is the
#                content, or the JSON answer with a schema). The profile's model and tuning answer, not its
#                instructions (the messages hold the whole prompt); a plan profile (Claude Code, Codex) is passed
#                over: it can't take a conversation or tools. Errors as ai.ask's.
METHOD_AI_CHAT: str = "ai.chat"
METHOD_AI_PROFILES: str = "ai.profiles"
#   ai.usage     extension → core, the questions every asker made (the core's own jobs and every app), per UTC hour:
#                {start, end (ISO times; at most 93 days apart), billing?: api | plan | local} → {"rows": [{hour,
#                source, use, provider, model, billing, result, requests, tokens_in, tokens_out, cost, estimate,
#                unpriced}]}: the hours that overlap [start, end), one row per hour, asker, use, model and result.
#                `source` is the asker (``hiro`` for the core's own jobs, else the app's name); `estimate` is what a
#                plan's calls would cost on an API key. CodeHiro's Claude usage page reads it. Error: invalid.
METHOD_AI_USAGE: str = "ai.usage"
#   ai.plans     extension → core, {} → {"tools": [{id, name, signed_in, problem, ends_at, attention, warn_days,
#                failing_since, failing_error}]}: each plan tool's sign-in (Claude Code, Codex), never its account.
#                `problem`: why its status can't be read (not installed); `ends_at`: when its sign-in ends by itself
#                (ISO, Claude Code's 30 days); `attention`: it ends within `warn_days` days, is signed out or its asks
#                fail to sign in; `failing_since` / `failing_error`: since when its asks fail to sign in (expired,
#                signed out), and the first one's words. NetHiro's System health checks it.
METHOD_AI_PLANS: str = "ai.plans"
AI_ERROR_NO_PROFILE: str = "no_profile"  # no profile given and none picked for the use
AI_ERROR_BUDGET: str = "budget"          # every profile in the chain is over its limit
AI_ERROR_BUSY: str = "busy"              # wait=false and the plan tool is already answering as many as allowed
AI_ERROR_FAILED: str = "failed"          # every profile tried failed (the message says why)
AI_ERROR_INVALID: str = "invalid"        # the ask itself is wrong (no prompt, bad picture, bad schema)

# The core searches for extensions with the same models as Hiro's memory (embedding and reranker profiles;
# hiroleague domain/preferences/models_search.py). Like ai.ask, the core doesn't check that the use was declared.
#   ai.embed         extension → core, {use, profile?, texts: [text]} → {vectors: [[float]], dimensions, model,
#                    profile_id, profile_name, ms}. `use` is the extension's own embed use id (ExtensionInfo.embed_uses);
#                    the core embeds with the profile picked for "<extension>:<use>", or `profile`. A query and a
#                    document are embedded the same way.
#   ai.rerank        extension → core, {use, profile?, query, documents: [text], top_n?} → {results: [{index, score}],
#                    model, profile_id, profile_name, ms}: the documents in order of relevance, best first, each by its
#                    index in `documents`, with the model's score in [0, 1]; top_n keeps the best n (default: all).
#   memory.settings  extension → core, {} → {memory, graph, embedder: {profile_id, model}, reranker: {profile_id,
#                    model}}: chat's memory settings as the core runs them (preferences memory and graph), and
#                    the models its memory embeds and reranks with.
#   knowledge.settings extension → core, {} → {knowledge, embedder: {profile_id, model}, reranker: {profile_id, model},
#                    sparse_model}: chat's knowledge-base settings as the core runs them (preferences knowledge:
#                    chunking, retrieval, answering, rewrite), the models its knowledge base embeds and reranks with,
#                    and the BM25 model its sparse vectors come from. Read only.
#   Errors (the response's error code): no_profile, invalid, failed (AI_ERROR_*).
METHOD_AI_EMBED: str = "ai.embed"
METHOD_AI_RERANK: str = "ai.rerank"
METHOD_MEMORY_SETTINGS: str = "memory.settings"
METHOD_KNOWLEDGE_SETTINGS: str = "knowledge.settings"

# The logging plan, phase 5: every app sends its lines to the core's log store (each keeps its own file first).
#   logs.send   extension → core, {lines: [[place, line], ...], restart?} → {last: place | None}. `line` is one line
#               of the app's own log file (the logging foundation's JSON, INFO and up); `place` is where it ends in
#               that file, "<YYYY-MM-DD>:<byte offset>", in the file's order. The core keeps what is after the last
#               place it kept for this app (a batch sent twice is kept once) and answers that last place, which the
#               app's sender (log_sender.py) starts from next time. `restart`: the app's file was replaced, so the
#               core forgets its last place first. Answered quietly: the core logs no line per batch.
METHOD_LOGS_SEND: str = "logs.send"
#   logs.report device → core (through the gateway), {lines: [...]}: the device app's problems (WARNING and up), each
#               with its own id so a resend is kept once; the core writes them to its log store's `device` stream
#               (hirocli runtime/device_problems.py, the logging plan's phase 8).
METHOD_LOGS_REPORT: str = "logs.report"

# Phase 7b: the core speaks (voice profiles; hiroleague services/voice).
#   voice.speak     extension → core, {text, use? | profile?, person?, label?}
#                   → {ogg_b64, seconds, waveform_b64, cached, cost, profile_id, profile_name, provider,
#                   model, voice}. `use` is the extension's own voice use id (ExtensionInfo.voice_uses);
#                   the core speaks with the profile picked for "<extension>:<use>", or `profile` (an
#                   alert's or a Speak node's own pick). OGG/Opus, mono 48 kHz: ready for a WhatsApp voice
#                   note or a speaker. The same words in the same voice come from the core's clip cache.
#   voice.profiles  extension → core, {} → {"profiles": [{id, name, line}], "uses": {use id: profile id | None}}.
#   Errors (the response's error code): no_profile, invalid, failed.
METHOD_VOICE_SPEAK: str = "voice.speak"
# Phase 7b: an extension picks the profile one of its own declared uses asks with (saved in the core's
# ai.uses / voice.uses; profiles are edited only in the core's admin).
#   ai.uses.set / voice.uses.set  extension → core, {use, profile: id | null} → {use, profile}. Error: invalid.
METHOD_AI_USES_SET: str = "ai.uses.set"
METHOD_VOICE_USES_SET: str = "voice.uses.set"
METHOD_VOICE_PROFILES: str = "voice.profiles"
VOICE_ERROR_NO_PROFILE: str = "no_profile"  # no profile given and none picked for the use
VOICE_ERROR_INVALID: str = "invalid"        # the request itself is wrong (no text, too long, unknown person)
VOICE_ERROR_FAILED: str = "failed"          # the provider failed (the message says why)
VOICE_ERROR_BUSY: str = "busy"              # the core is stopping: asked again shortly (Ground B, phase 12)

# Phase 8: one sign-in (docs/phase8-one-sign-in-design.md in hiroleague). An extension's site sends a signed-out
# browser to the core's sign-in page (<admin>/sign-in?for=<extension name>&next=<path>); the core sends it back to
# the site the extension declared (offers.shows, kind "site") at <site>/api/auth/hiro?code=<one-time>&next=<path>.
#   auth.code        extension → core, {code} → {person_id, name, role_id, role_ids, role_name}: role_ids every
#                    role they hold, role_id the first (role_name its name). One use, 60 s, only by the
#                    extension the code was made for. Error: invalid_code.
# An extension declares its site in offers.shows: {"kind": "site", "title": "Home", "icon": "house",
# "url": "http://homehiro.local", "roles": []} (roles [] = every role). No extension offers a way to sign in: the core
# runs every sign-in, "Sign in with Home Assistant" included, and only tells an app who signed in (auth.code).
#   auth.code also answers {token}: the person's proof for this app alone (Permissions phase 8). The app sends it as
#                    `_signed_in` with each ask a page makes for that person; it lasts while it is used (90 days).
#   auth.end         extension → core, {token} → {}: the person signed out of the app; their proof ends.
#   sign_in.held     extension → core, {hashes: ["<sha256 hex of a proof>", ...]} → {held: [...]}: which of the
#                    proofs the app keeps the core still holds for it (Ground B phase 11). The others ended (the person
#                    removed, a new password, a sign-in taken away, the app's grant ended): the app drops their
#                    sessions. Asking counts as using the ones held, so a session used only on the app's own pages
#                    doesn't end at 90 days.
METHOD_AUTH_CODE: str = "auth.code"
METHOD_AUTH_END: str = "auth.end"
METHOD_SIGN_IN_HELD: str = "sign_in.held"
AUTH_ERROR_INVALID_CODE: str = "invalid_code"
OFFER_KIND_SITE: str = "site"
AUTH_CODE_SECONDS: int = 60

# CodeHiro keeps a report for the core and each extension, from each one's repo (hiro-code-reports' R4).
#   core.info         also answers {repo}: the core's own repo, CORE_REPO.
#   extensions.list   extension -> core, {} -> {"extensions": [{extension_id, name, version, description, repo,
#                     connected}]}: every paired extension, as it last described itself (live while connected), repo
#                     its ExtensionInfo.repo ("" = not said). Extensions only.
METHOD_EXTENSIONS_LIST: str = "extensions.list"
CORE_REPO: str = "hiroleague"
CORE_TITLE: str = "Hiro Core"  # the core's tile in the app switcher, in the admin and in every app
CORE_EXTENSIONS_PATH: str = "/extensions"  # the admin's Extensions: it forwards to the page that holds them

# Phase 9b: extensions ask each other, through the core (never directly).
#   An extension offers what it answers in ExtensionInfo.offers: `knows` (questions) and `can_do` (actions), each
#   {"method": "<its request method>", "name": "...", "says": "..."}, and answers them with register_request().
#   extensions.ask  extension -> core, {to: "<extension name>", method, params?, timeout?} -> the asked extension's
#                   answer as it is. The core passes it on only when `to` is connected and offers `method`; the
#                   asked extension gets params plus ASKED_BY ("<asker's name>"). Errors: not_connected (to isn't
#                   connected), not_offered (to doesn't offer method), timeout, and the asked extension's own errors.
#                   Ground B phase 11: the owner approves each method one app asks another (approvals.py, APPS_ASK
#                   with the method as its subject; not_approved otherwise). An ask made for a person signed in to the
#                   asking app carries their proof (`_signed_in`, as every ask for a person does) and needs the asking
#                   app's people.act; the asked app then gets FOR_PERSON set to that person (sign_in_again when the
#                   proof ended), and answers by that person's rights in it.
METHOD_EXTENSIONS_ASK: str = "extensions.ask"
ASKED_BY: str = "_asked_by"  # added to the params the asked extension gets: who asked
# The person an ask is for (unified communication, phase 3): when the core asks an app on someone's behalf (Hiro reading
# the home for the person chatting), it adds FOR_PERSON: "<person_id>" to the params, beside ASKED_BY; the app answers
# with that person's rights (the kit's asked_for.py), and the core never filters the answer. Only the core sets it: one
# an app puts in an extensions.ask never reaches the asked app; an ask an app makes for a person who signed in to it
# carries their proof, and the core sets FOR_PERSON from it. Left out = an ask for nobody.
FOR_PERSON: str = "_for_person"
ASK_ERROR_NOT_OFFERED: str = "not_offered"
ASK_TIMEOUT_MAX_SECONDS: float = 60.0

# An app's LAN name, set up by the core (docs/site-names-design.md in hiroleague). The extension's address setting
# claims a name; the core checks it is free, publishes it on the LAN (mDNS) and points the web proxy at the port the
# extension listens on, then the extension declares http://<name> as its site (offers.shows).
#   sites.claim   extension -> core, {name, port} -> {name, url, published, proxied, note}. name: "<label>.<domain>"
#                 or "<label>.local" (letters, digits, dashes). One name per extension: a new claim drops its old one.
#                 published / proxied say whether the mDNS name and the proxy entry are live (False on a core whose
#                 machine isn't set up for names: the claim is kept, note says why). Errors: invalid, taken.
METHOD_SITES_CLAIM: str = "sites.claim"
SITES_ERROR_INVALID: str = "invalid"
SITES_ERROR_TAKEN: str = "taken"
# The default core's domain (a core named hiro). A core the house named otherwise sends its own in welcome's domain.
SITES_DOMAIN: str = "hiro.local"  # an app's name is <label>.<domain>, or a one-word <label>.local
# The app switcher (the grid of apps in every app's menu head) lists the apps one person may open.
#   sites.list    extension -> core, {person_id, https?} -> {"apps": [{extension, title, icon, url, online, picture}],
#                 "opens_settings": bool, "opens_extensions": bool}: every paired extension's site this person's role
#                 sees (the core's Apps card), an app the owner switched off left out,
#                 in the order every app's grid shows them, whether their role opens HiroLeague's settings,
#                 and whether it opens its Extensions page (missing from an older core: no). picture: the hash of the
#                 app's own picture ("" = none), and "core_picture" the core's: asked with sites.picture.
#                 An unknown person gets no apps. Extensions only.
#                 https: true, asked for a page opened at https, gives the addresses at https of the apps whose kit can
#                 follow a person there (addresses.py); the others', and a core that doesn't know it, stay at http.
METHOD_SITES_LIST: str = "sites.list"
# An app's own picture (pictures.py): it travels in the app's build, and the grid of apps shows it.
#   extension.picture  core -> app, {} -> {type, hash, data (base64)}: the picture the app declares (ExtensionInfo.picture,
#                      its hash), asked when that hash isn't the one the core keeps.
#   sites.picture      extension -> core, {extension} -> the same answer, for the grid in another app; "hiroleague" is the
#                      core's own. Extensions only. Error: not_found (an app with no picture, or none by that name).
METHOD_EXTENSION_PICTURE: str = "extension.picture"
METHOD_SITES_PICTURE: str = "sites.picture"

EXTENSION_AUTH_TIMEOUT_SECONDS: float = 10.0
EXTENSION_REQUEST_TIMEOUT_SECONDS: float = 15.0
# Largest frame on the extension socket, both ends. An AI ask (ai.ask, Phase 7a) carries up to 60
# pictures as base64; websockets' default of 1 MiB would close the connection on it.
EXTENSION_MAX_MESSAGE_BYTES: int = 64 * 1024 * 1024
# Largest frame through the gateway, both ways: the gateway's socket and the devices plugin's connection to it. A voice
# note travels inside one frame, as base64; websockets' default of 1 MiB held about 49 s of the phone's recording, and
# a longer spoken reply closed the core's link to the gateway, so every phone lost what was on its way (Ground B phase
# 2). 8 MiB holds a 3-minute voice note (the app's cap) even at the old app's 128 kbps, with room for the frame.
GATEWAY_MAX_MESSAGE_BYTES: int = 8 * 1024 * 1024

# ---------------------------------------------------------------------------
# Auth roles
# ---------------------------------------------------------------------------

AUTH_ROLE_DESKTOP: str = "desktop"
AUTH_ROLE_DEVICE: str = "device"

# ---------------------------------------------------------------------------
# Message types — communication intent discriminator on UnifiedMessage
# ---------------------------------------------------------------------------

MESSAGE_TYPE_MESSAGE: str = "message"    # content exchange (text, images, files…)
MESSAGE_TYPE_EVENT: str = "event"        # fire-and-forget server→device (or device→server) signal
MESSAGE_TYPE_REQUEST: str = "request"    # reserved — expects a response
MESSAGE_TYPE_RESPONSE: str = "response"  # reserved — answer to a request
MESSAGE_TYPE_STREAM: str = "stream"      # reserved — streaming chunks

# ---------------------------------------------------------------------------
# Event types — type values used in EventPayload
# ---------------------------------------------------------------------------

EVENT_TYPE_MESSAGE_RECEIVED: str = "message.received"          # server acknowledged receipt of a message
# message.received's data: whether Hiro will answer the message (false: sent too long ago, it is kept and reported as
# missed). The WhatsApp channel marks a message read (blue ticks) only when it is answered.
EVENT_DATA_ANSWERING: str = "answering"
# message.received's data: whether the core kept the message (false: it couldn't save it, or the sender's lane was full:
# "not kept yet"). A channel that holds its messages (WhatsApp) offers one not kept again; absent means kept.
EVENT_DATA_KEPT: str = "kept"
EVENT_TYPE_MESSAGE_TRANSCRIBED: str = "message.transcribed"    # transcript is ready for a voice message (audio → text modality mirror)
EVENT_TYPE_MESSAGE_VOICED: str = "message.voiced"              # spoken audio of a text reply (text → audio modality mirror)
# A reply's audio item that stands for its words (WhatsApp's voice note), in its metadata: the words that go as text
# beside it (the lines that hold a link; "" for none). The message's own text goes instead when the voice can't
AUDIO_WORDS_BESIDE: str = "words_beside"
# A person put an emoji on a message, or took it off: ref_id names the message (the core's id of it, or the one the
# channel gave it when it was sent), data its emoji ("" for none). It comes from a channel as that person's
EVENT_TYPE_MESSAGE_EMOJI: str = "message.emoji"
EVENT_DATA_EMOJI: str = "emoji"
# The emojis a message has now, told to its person's phones at each change: ref_id names the message, data its emojis,
# {"emojis": {"person", "hiro"}}, a side with none left out
EVENT_TYPE_MESSAGE_EMOJIS: str = "message.emojis"
EVENT_DATA_EMOJIS: str = "emojis"
# What a channel plugin tells the core, as itself, once a message went: the ids the channel gave it (its words, its voice
# note), {message_id, ids}. A person's reply to it or emoji on it names one of them
EVENT_CHANNEL_SENT_AS: str = "channel.sent_as"
# In a message's routing metadata: the earlier message it replies to, {id, by, words}. ``by`` is "person" or "hiro"; a
# channel gives the words it has, and the core's own copy of the message wins. Out, one of Hiro's own that the channel
# sent has its id there too, ``sent_as``
METADATA_REPLY_TO: str = "reply_to"
# How the core names a WhatsApp message: WhatsApp's own id after this
WHATSAPP_MESSAGE_ID_PREFIX: str = "wa-"
# A piece of content joined a message already sent (a link's card): ref_id names it, data is the piece as history gives it
EVENT_TYPE_MESSAGE_CONTENT_ADDED: str = "message.content_added"
EVENT_TYPE_RESOURCE_CHANGED: str = "resource.changed"          # hint: named cache invalidated — pull via *.list / *.get (Tier 1+ sync substrate)
# The one "read it again" note (unified communication, phase 4): one sender in the core and one list of resources for the
# phones and the apps (hirocli runtime/resource_registry.py), each resource read by one kind of reader. Its data is
# {resource, reason, resource_sync_version}: what to read again, the core change that caused it, and a version that
# grows with each note. A hint, never the data; events aren't queued, so a reader also reads again when it connects.
# The resources apps keep a copy of (the kit follows them: hiroleague.link.follow):
RESOURCE_PEOPLE: str = "people"  # the family list and its roles: people.list
RESOURCE_AI_PROFILES: str = "ai.profiles"  # the AI profiles and the uses' picks: ai.profiles
RESOURCE_VOICE_PROFILES: str = "voice.profiles"  # the voice profiles and the uses' picks: voice.profiles
# The same name from an extension (unified communication, phase 3): extension → core, an event sent as itself with
# {resource, ids?}: "my <resource> changed, read it again" (a hint, never the data). The resource must be one its
# description names in offers.tells, or the core drops it with a warning; the core puts it on its bus with the
# extension's name, for whichever feature keeps a copy. Events aren't queued: whoever keeps a copy also reads it again
# when the extension connects. The event of that name the core sends phones is apart and untouched.

# ---------------------------------------------------------------------------
# Message content types — content_type values used in ContentItem
# ---------------------------------------------------------------------------

CONTENT_TYPE_TEXT: str = "text"
CONTENT_TYPE_JSON: str = "json"
CONTENT_TYPE_IMAGE: str = "image"
CONTENT_TYPE_AUDIO: str = "audio"
CONTENT_TYPE_VIDEO: str = "video"
CONTENT_TYPE_FILE: str = "file"
CONTENT_TYPE_LOCATION: str = "location"
# The card of a link in the message's words: metadata {url, title, line}, and its small picture as an attachment's
# (blob_id, size, media_type, chunk_size, chunk_count, and its width and height), absent when it has none. In a frame handed to WhatsApp, which
# sends the card as part of the message, the picture itself is inside instead (picture_b64).
CONTENT_TYPE_LINK_CARD: str = "link_card"

# ---------------------------------------------------------------------------
# Reconnect / backoff policy
# ---------------------------------------------------------------------------

RECONNECT_DELAY_SECONDS: float = 5.0
RECONNECT_BACKOFF_BASE: float = 1.0
RECONNECT_BACKOFF_MAX: float = 60.0
