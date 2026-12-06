"""hirogate package-local constants."""

from __future__ import annotations

APP_NAME: str = "hirogate"
PID_FILENAME: str = "gateway.pid"
ENV_INSTANCE: str = "HIROGATE_INSTANCE"
ENV_HIRO_ENV: str = "HIRO_ENV"
DEFAULT_INSTANCE_NAME: str = "default"
PAIRING_REQUEST_ID_BYTES: int = 12
# Pairing tries the gateway holds open at once. A person pairs one phone at a time; without a cap, a burst of
# connections was a burst of guesses at the 6-digit code (Ground B phase 2). The core counts each try too.
MAX_PENDING_PAIRINGS: int = 4
WS_REASON_MAX_LENGTH: int = 120
