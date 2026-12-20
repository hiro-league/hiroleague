"""The admin walked in a headless browser, as a person walks it: first its setup (the onboarding area), then the
admin of a household that is set up (the e2e area). One step per call, so each is a step of the lab's own (steps.sh,
steps.ps1), with its name, its time limit and its log.

    python browser.py <core name> nobody            on a new core the admin says nobody can sign in yet
    python browser.py <core name> owner <name>      the setup link's wizard: About you makes <name> the owner
    python browser.py <core name> ai                the wizard goes on where it stands: Ollama added and tested, its
                                                    models saved, hi said and answered, then the dashboard
    python browser.py <core name> opens             the admin at http://<core>.local shows its sign-in form
    python browser.py <core name> sign-in <name>    the owner signs in through that form, and the dashboard shows
    python browser.py <core name> providers         Providers shows the AI provider kept in setup, online
    python browser.py <core name> app <title>       the dashboard's Apps tile opens the app's page in a new tab,
                                                    signed in through HiroLeague's one sign-in
    python browser.py <core name> secure            at https: no warning, a recording and a copy; by http, neither

- **The session** is kept between calls in the file E2E_STATE, outside the run's results (it holds the sign-in):
  ``owner`` and ``sign-in`` write it, the steps after them read it.
- **The password** is read from LAB_PASSWORD and the setup link from SETUP_LINK, never a command's argument, and
  neither is printed.
- **Names:** every ``*.local`` is this machine (Chromium's host rules), where the core's front door answers on port
  80 and, with https on, 443, as a person's network answers for it (the onboarding area asks it the same way: curl's
  ``--resolve``). The browser trusts Hiro's certificate only because the area put it in the machine's own store, as a
  person does on Set up this device: no error is ever ignored here.
  E2E_ADMIN, when set, is the admin's address instead (a walk tried on the PC against an environment's own servers).
- **What it prints:** each page's addresses (without their query: a sign-in's one-time code rides there), its
  uncaught errors and its failed requests. A step fails on an uncaught error or a server error (5xx) too, not only
  when the page doesn't show what a person needs. On a failure it prints each page's text and leaves a picture of
  it beside the step's log (STEP_LOG).

Runs inside the throwaway machine (areas/e2e/*), on Playwright (requirements.txt) and the standard library. Exits 1
when the page didn't show what a person needs, 2 on a wrong call.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

STEP_MS = 30_000  # what a page may take to show what a person waits for
HELLO_MS = 75_000  # Hiro's first answer: the page itself waits 60 s
APP_MS = 90_000  # an app's page: its own start, then the round trip through HiroLeague's sign-in and back
SHOWN_CHARS = 3000  # of a page's text, on a failure
SAID_LINES = 6  # of a failure's own words (Playwright's go on with the whole page's outline)
HOST_RULES = "--host-resolver-rules=MAP *.local 127.0.0.1"  # every <name>.local is this machine's front door
STEPS = ("nobody", "owner", "ai", "opens", "sign-in", "providers", "app", "secure")
NEEDS_ARG = ("owner", "sign-in", "app")
NO_SESSION = ("nobody", "owner", "opens", "sign-in", "secure")  # the steps that start signed out
SIGNS_IN = ("owner", "sign-in")  # the steps that end signed in: their session is kept
AI_PROVIDER = ("ollama", "Ollama (local)")  # the one the stand-in answers for (areas/onboarding/ai_server.py)
# A microphone that beeps, and its question answered yes: a machine has none
MICROPHONE = ("--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream")
# Half a second recorded, then a line copied and read back, with the calls the chat page uses
RECORD_AND_COPY = """async () => {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const recorder = new MediaRecorder(stream);
  const parts = [];
  recorder.ondataavailable = (e) => parts.push(e.data);
  const stopped = new Promise((done) => { recorder.onstop = done; });
  recorder.start();
  await new Promise((done) => setTimeout(done, 500));
  recorder.stop();
  await stopped;
  stream.getTracks().forEach((t) => t.stop());
  await navigator.clipboard.writeText('copied at https');
  return { bytes: new Blob(parts).size, copied: await navigator.clipboard.readText() };
}"""


def plain(url: str) -> str:
    """An address without its query or fragment: a sign-in's one-time code rides in the query."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}" if parts.netloc else url.split("?", 1)[0].split("#", 1)[0]


def parse(argv: list[str]) -> tuple[str, str, str]:
    """(core name, step, its argument); exits 2 on a wrong call."""
    if len(argv) < 2 or argv[1] not in STEPS or (argv[1] in NEEDS_ARG) != (len(argv) == 3) or len(argv) > 3:
        print(__doc__)
        raise SystemExit(2)
    return argv[0], argv[1], argv[2] if len(argv) == 3 else ""


@dataclass
class Seen:
    """What the pages went through, said in the log; ``fatal`` makes the step fail whatever the page showed."""

    went: list[str] = field(default_factory=list)  # each page's addresses, in order
    errors: list[str] = field(default_factory=list)  # uncaught errors and the console's errors
    failed: list[str] = field(default_factory=list)  # requests answered 4xx or 5xx
    fatal: list[str] = field(default_factory=list)

    def watch(self, page) -> None:  # a Playwright page
        page.on("framenavigated", lambda f: f == page.main_frame and self.went.append(plain(f.url)))
        page.on("pageerror", lambda e: self._error(f"uncaught: {e.message}", fatal=True))
        # a failed request is said below with its address; the console only says "Failed to load resource"
        page.on("console", lambda m: m.type == "error" and not m.text.startswith("Failed to load resource")
                and self._error(f"console: {m.text}"))
        page.on("response", lambda r: r.status >= 400 and self._failed(r.status, r.request.method, r.url))

    def _error(self, line: str, *, fatal: bool = False) -> None:
        self.errors.append(line)
        if fatal:
            self.fatal.append(line)

    def _failed(self, status: int, method: str, url: str) -> None:
        line = f"HTTP {status} {method} {plain(url)}"
        self.failed.append(line)
        if status >= 500:
            self.fatal.append(line)

    def say(self) -> None:
        for title, lines in (("The pages went to", self.went), ("Errors on the pages", self.errors),
                             ("Requests that failed", self.failed)):
            if lines:
                print(f"{title}:")
                for line in lines:
                    print(f"  {line}")


def admin(core: str, path: str = "") -> str:
    return (os.environ.get("E2E_ADMIN", "").rstrip("/") or f"http://{core}.local") + f"/{path}"


def from_env(variable: str) -> str:
    value = os.environ.get(variable, "")
    if not value:
        raise SystemExit(f"{variable} isn't set")
    return value


def nobody(page, core: str, _: str) -> None:
    from playwright.sync_api import expect

    page.goto(admin(core))
    expect(page.get_by_text("Nobody can sign in yet.")).to_be_visible()
    expect(page.get_by_text("hiro setup link")).to_be_visible()  # the way to a new link
    expect(page.get_by_label("Password", exact=True)).to_have_count(0)
    print(f"{page.title()!r}: nobody can sign in yet, and it says how to get the setup link")


def owner(page, _: str, name: str) -> None:
    """About you, from the setup link. The person's sign-in name is made from their name: the page shows it."""
    from playwright.sync_api import expect

    password = from_env("LAB_PASSWORD")
    page.goto(from_env("SETUP_LINK"))
    page.get_by_role("textbox", name="What Hiro calls you").fill(name)
    expect(page.get_by_text(f"This is also your sign-in name: {name.lower()}")).to_be_visible()
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_label("Password again", exact=True).fill(password)
    page.get_by_role("button", name="Continue").click()
    expect(page.get_by_role("button", name="Add provider")).to_be_visible()
    print(f"{name} is the owner, signed in: the wizard goes on to the AI providers")


def ai(page, core: str, _: str) -> None:
    from playwright.sync_api import expect

    page.goto(admin(core))  # the admin opens on the wizard while setup has a needed item left
    page.get_by_role("button", name="Add provider").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Provider", exact=True).click()
    page.get_by_role("option", name=AI_PROVIDER[1]).click()
    dialog.get_by_role("button", name="Test connection").click()
    online = dialog.get_by_text("Online")
    expect(online).to_be_visible()
    print(f"{AI_PROVIDER[1]}: {' '.join(online.inner_text().split())}")
    dialog.get_by_role("button", name="Save").click()
    page.get_by_role("button", name="Continue").click()
    save = page.get_by_role("button", name="Save and continue")
    expect(save).to_be_enabled()
    save.click()
    page.get_by_role("button", name="Send").click()  # the message the page offers
    dashboard = page.get_by_role("link", name="Go to the dashboard", exact=True)  # shown with Hiro's answer alone
    expect(dashboard).to_be_visible(timeout=HELLO_MS)
    dashboard.click()
    expect(page.get_by_role("heading", name="Dashboard", exact=True)).to_be_visible()
    print("the models are saved, Hiro answered, and the dashboard shows")


def opens(page, core: str, _: str) -> None:
    from playwright.sync_api import expect

    page.goto(admin(core))
    expect(page.get_by_text("Sign in to the Control Room")).to_be_visible()
    expect(page.get_by_label("Name", exact=True)).to_be_editable()
    expect(page.get_by_label("Password", exact=True)).to_be_editable()
    print(f"{page.title()!r}: the sign-in form shows")


def sign_in(page, core: str, name: str) -> None:
    from playwright.sync_api import expect

    password = from_env("LAB_PASSWORD")
    page.goto(admin(core))
    page.get_by_label("Name", exact=True).fill(name)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Sign in", exact=True).click()
    expect(page.get_by_role("heading", name="Dashboard", exact=True)).to_be_visible()
    print(f"signed in as {name}: the dashboard shows")


def providers(page, core: str, _: str) -> None:
    from playwright.sync_api import expect

    page.goto(admin(core, "catalog"))
    row = page.locator("tbody tr").filter(has=page.get_by_text(AI_PROVIDER[0], exact=True))
    expect(row.get_by_text("up", exact=True)).to_be_visible()  # the core asked the server itself
    print(f"Providers: {' '.join(row.inner_text().split())[:200]}")


def app(page, core: str, title: str) -> None:
    from playwright.sync_api import expect

    page.goto(admin(core))
    # The Apps card's tile: it says Online beside the app's address (the app switcher's links don't)
    tile = page.get_by_role("link").filter(has_text=title).filter(has_text="Online").first
    expect(tile).to_be_visible()
    where = urlsplit(tile.get_attribute("href") or "").netloc
    print(f"the Apps tile: {' '.join(tile.inner_text().split())}")
    with page.context.expect_page(timeout=STEP_MS) as opened:
        tile.click()
    shown = opened.value
    # First the app's "taking you to HiroLeague", then HiroLeague's sign-in (signed in already) sends it back with a
    # one-time code: the app's own page, in its frame (<main>), only once it knows who is there
    expect(shown.locator("main").first).to_be_visible(timeout=APP_MS)  # the kit's frame holds the page's own
    expect(shown.get_by_role("button", name="Sign in at HiroLeague")).to_have_count(0)
    here = urlsplit(shown.url).netloc
    if here != where:
        raise AssertionError(f"the app's page is at {here}, not at its tile's {where}")
    print(f"{shown.title()!r} at {plain(shown.url)}: signed in")


def secure(page, core: str, _: str) -> None:
    http, https = f"http://{core}.local", f"https://{core}.local"
    can = "() => ({ secure: isSecureContext, records: !!navigator.mediaDevices, copies: !!navigator.clipboard })"
    page.goto(http)
    by_http = page.evaluate(can)
    print(f"by http: {by_http}")
    if any(by_http.values()):  # this browser takes every name as secure: it proves nothing about https
        raise AssertionError("the browser records or copies by http: the test can't tell https apart")
    page.context.grant_permissions(["microphone", "clipboard-read", "clipboard-write"], origin=https)
    page.goto(https)  # a certificate it doesn't trust ends here, as a person's warning page does
    print(f"at https: {page.evaluate(can)}")
    page.bring_to_front()  # a copy needs the page in front
    done = page.evaluate(RECORD_AND_COPY)
    print(f"recorded {done['bytes']} bytes, copied {done['copied']!r}")
    if done["bytes"] <= 0 or done["copied"] != "copied at https":
        raise AssertionError("the recording or the copy is empty")


WALK = {"nobody": nobody, "owner": owner, "ai": ai, "opens": opens, "sign-in": sign_in, "providers": providers, "app": app,
        "secure": secure}


def show_failure(context) -> None:  # a Playwright context
    """Each page's text, and a picture of it beside the step's log."""
    from playwright.sync_api import Error

    log = os.environ.get("STEP_LOG", "")
    for n, page in enumerate(context.pages, 1):
        print(f"--- page {n}: {plain(page.url)}")
        try:
            print(page.inner_text("body")[:SHOWN_CHARS])
            if log:
                picture = Path(log).with_name(f"{Path(log).stem}-page{n}.png")
                page.screenshot(path=str(picture), full_page=True)
                print(f"(its picture: {picture.name})")
        except (Error, OSError) as e:  # a page that closed or hangs, a picture not written: said, the rest shown
            print(f"(couldn't read it: {type(e).__name__}: {e})")


def walk(core: str, step: str, arg: str, state: Path) -> bool:
    from playwright.sync_api import Error, expect, sync_playwright

    expect.set_options(timeout=STEP_MS)
    seen = Seen()
    ok = False
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(args=[HOST_RULES, *(MICROPHONE if step == "secure" else ())])
        except Error as e:  # the machine's browser, not the page: said as such
            print(f"FAILED: the headless browser didn't start: {str(e).strip()}")
            return False
        try:
            kept = str(state) if step not in NO_SESSION and state.is_file() else None
            context = browser.new_context(storage_state=kept)
            context.set_default_timeout(STEP_MS)
            context.on("page", seen.watch)
            try:
                WALK[step](context.new_page(), core, arg)
                ok = True
            except (AssertionError, Error) as e:  # what a person would have met: the page, not this script
                print("FAILED: " + "\n".join(str(e).strip().splitlines()[:SAID_LINES]))
            if ok and seen.fatal:
                print("FAILED: the page showed what it should, with errors on the way")
                ok = False
            if not ok:
                show_failure(context)
            elif step in SIGNS_IN:
                state.parent.mkdir(parents=True, exist_ok=True)
                context.storage_state(path=str(state))
        finally:
            browser.close()
    seen.say()
    return ok


def main(argv: list[str]) -> int:
    core, step, arg = parse(argv)
    state = Path(os.environ.get("E2E_STATE", "") or Path.home() / "hiro-e2e" / "session.json")
    if step not in NO_SESSION and not state.is_file():
        print(f"no session in {state}: the sign-in step comes first")
        return 1
    return 0 if walk(core, step, arg, state) else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a page's words in a console that can't show them
    raise SystemExit(main(sys.argv[1:]))
