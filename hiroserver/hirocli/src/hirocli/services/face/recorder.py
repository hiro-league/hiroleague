"""Hiro's face as a picture, for WhatsApp (Hiro Row 1 - Body, phase 8).

The face is never drawn a second time here: the recorder opens the same face the admin's chat page shows, alone on
the admin's bare page (``/face-bare``), in Chromium with no screen, through Playwright, a package every
install of the core carries (its browser is downloaded once on the server). The face runs no clock of its own there:
the recorder steps it by hand, so a picture is the same whatever the machine's speed, and the same seed gives the same
picture (the design's clock rule).

A picture is the feeling at its pose: set at the face's start, stepped until the pose has settled, taken before the
first blink. The screen glows full, as when Hiro speaks.
"""

from __future__ import annotations

import time
from urllib.parse import urlencode

from hiro_commons.log import Logger

log = Logger.get("FACE.RECORDER")

# How far the face's clock moves at each step (the face's springs take smaller steps inside it), and where the picture
# is taken: the pose has settled, and the face's first blink (1.2 s after its start) hasn't begun.
STEP_S = 0.1
PICTURE_AT_S = 1.1
PICTURE_PX = 1024
JPEG_QUALITY = 90
# The face's page loads three.js and the head's parts: generous for a slow server, and a stuck browser still ends.
OPEN_TIMEOUT_S = 45
# WebGL in software (SwiftShader) where there is no graphics card: the same drawing on the PC and on the server.
CHROMIUM_ARGS = ("--use-angle=swiftshader", "--enable-unsafe-swiftshader")
# The admin's own default background behind the head
BACKGROUND = "Aurora"

# Sets the feeling at the face's start, keeps the screen at full glow, and steps the clock to the picture's time.
_POSE_JS = """([feeling, strength, steps, dt]) => {
  const face = window.hiroFace;
  face.setRestGlow(1, 1);
  face.setExpression(feeling, strength);
  for (let i = 0; i < steps; i++) face.step(dt);
}"""


class FaceUnavailable(Exception):
    """The face can't be drawn on this machine: its browser isn't downloaded, or the system lacks libraries the browser
    needs. Expected: its words say what is missing and what to do."""


class FaceFailed(Exception):
    """The face was there but no picture came of it (the page didn't load, the browser stopped). Expected: its words
    say what happened."""


def page_address(admin_port: int, admin_ui: str = "") -> str:
    """The face's bare page: on the core's own admin, or where the admin's pages are served when that is elsewhere (a
    dev environment's Vite). Pure."""
    return f"{(admin_ui or f'http://127.0.0.1:{admin_port}').rstrip('/')}/face-bare"


def unavailable_words(error: str) -> str:
    """What a browser that won't start lacks, in words, from Playwright's launch error. Pure."""
    if "missing dependencies" in error:  # Linux: Playwright checks the browser's libraries before it starts it
        return ("the browser that draws Hiro's face can't start: this system lacks libraries it needs. Run "
                "`sudo hiro service install` again: it installs them")
    if "Executable doesn't exist" in error:
        return ("the browser that draws Hiro's face isn't downloaded: the core downloads it at its start where "
                "WhatsApp is on")
    return "the browser that draws Hiro's face can't start"


def picture_steps() -> int:
    """How many steps reach the picture's time. The first step only draws (the face's clock starts on it). Pure."""
    return round(PICTURE_AT_S / STEP_S) + 1


async def picture(page: str, feeling: str, strength: float, *, seed: int = 1, size: int = PICTURE_PX) -> bytes:
    """A JPEG of Hiro's face showing ``feeling`` at ``strength`` (0 to 1), ``size`` pixels square, from the face's page
    at ``page``. Raises :class:`FaceUnavailable` or :class:`FaceFailed`."""
    # Imported here: only the face needs it, and the core's start shouldn't wait for it.
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import async_playwright

    started = time.monotonic()
    address = f"{page}?{urlencode({'renderer': 'WebGL', 'background': BACKGROUND, 'seed': seed})}"
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.launch(args=list(CHROMIUM_ARGS))
        except PlaywrightError as exc:
            raise FaceUnavailable(unavailable_words(str(exc))) from exc
        try:
            tab = await browser.new_page(viewport={"width": size, "height": size})
            await tab.goto(address, timeout=OPEN_TIMEOUT_S * 1000)
            await tab.wait_for_function("window.hiroFace || window.hiroFaceFailed", timeout=OPEN_TIMEOUT_S * 1000)
            failed = await tab.evaluate("window.hiroFaceFailed ?? null")
            if failed:
                raise FaceFailed(f"Hiro's face didn't load on its page: {failed}")
            await tab.evaluate(_POSE_JS, [feeling, strength, picture_steps(), STEP_S])
            shot = await tab.screenshot(type="jpeg", quality=JPEG_QUALITY)
        except PlaywrightError as exc:
            raise FaceFailed("The browser drawing Hiro's face stopped before the picture was taken") from exc
        finally:
            await browser.close()
    log.info(f"🙂 Face: drew Hiro's {feeling} face ({round(strength, 2)})",
             feeling=feeling, strength=strength, size_px=size, bytes=len(shot),
             elapsed_ms=round((time.monotonic() - started) * 1000))
    return shot


async def starts() -> None:
    """Starts the face's browser and closes it again, so a browser that can't start is said at the core's start
    rather than at the first face. Raises :class:`FaceUnavailable`."""
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.launch(args=list(CHROMIUM_ARGS))
        except PlaywrightError as exc:
            raise FaceUnavailable(unavailable_words(str(exc))) from exc
        await browser.close()


__all__ = ["FaceFailed", "FaceUnavailable", "PICTURE_PX", "page_address", "picture", "picture_steps", "starts",
           "unavailable_words"]
