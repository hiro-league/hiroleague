# Changelog

Every release of Hiro League, newest first: the core (its server and admin), the device app, and the kits and SDK apps are built with, each under its own heading. The deploy writes it when it releases this repo, in the layout of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). A release marked [FAILED] never ran live; the fix is the next release.

## Hiro League 0.3.1 · build 3 - Tue, Dec 1, 2026, 12:16 AM

### Core

#### Changed

- When the server stops answering for more than 2 seconds, its log's warning names where it was held.

#### Fixed

- The core no longer stops answering for several seconds at its first start on a fresh Windows: it publishes its LAN names and starts its channels without holding everything else.

## Hiro League 0.3.0 · build 2 - Mon, Nov 30, 2026, 7:30 PM

### Core

#### Added

- The admin's menu footer shows the core's version and build, and opens About.
- The Extensions page shows each extension's version and build, the Hiro League release it is built with, and marks it Behind or Needs a newer core.

#### Changed

- The server runs the core from its own packages, each carrying the release's version, so what runs always names its release.

#### Fixed

- The channels say their real version instead of 0.1.0.

### Backend kit

#### Added

- `hiro_extension_kit.version.answer()`: the version answer an app's `GET /api/health` adds: its version and build, the release it is built with, the core it runs on, whether it is behind, and the core it needs.
- `hiro_commons.versions` reads a piece's version, build and the release it is built with, and says whether an app is behind or needs a newer core.

#### Changed

- `hiro-extension-kit` and `hiro-commons` are on Hiro League's 0.3 line; an app takes them with `uv lock`.

### UI kit

#### Added

- The menu footer shows the app's version line and opens an About sheet with the release it is built with, the core it runs on, and a warning when it needs a newer core. `AppShell` takes the core admin's own version in `version`.

### Build kit

#### Added

- Each app's image is built with its version and the Hiro League release its kits come from, handed as `HIRO_VERSION` and `HIRO_BUILT_WITH`.

### Channel SDK

#### Added

- An extension's declaration carries its `build` and `built_with`, and a package's manifest its `build`, `built_with` and the core it needs (that release or newer).
