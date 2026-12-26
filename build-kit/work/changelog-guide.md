# Writing a release's notes

Each release a deploy makes carries notes: the entry at the top of the repo's `CHANGELOG.md`, and what CodeHiro's
Releases tab shows. The session that runs the deploy writes them, once per release, from the whole release. The dry
run says where (release.py):

- **The material** (`C:\hiro\logs\releases\<repo>-<version>-<commit>.material.md`): the release's work, plan by plan
  and task by task, with each task's commits and what they touched, and the commits no task brought.
- **The notes** (the same name without `.material`): what you write. The dry run read again shows them as the
  changelog will hold them, or why it can't read them. The deploy stops while one is missing.

## Who reads them

The notes are a changelog for the people who use the piece, never a report of the work. Plans and tasks are how the
work was organised; the notes say what is different for the reader. So they don't map one to one:

- **Several tasks or plans that make one change** are one entry.
- **One task that made two changes people see** is two entries.
- **Work nobody outside sees** is left out: tests, refactors, the PC's tooling (hiro-work, the checks, the test lab),
  the standard's documents, a rename inside the code. Keep it only when people feel its effect (a page that loads
  faster, a deploy that no longer fails), and then write the effect.
- **A release with nothing for its readers** says so, alone: `No user-facing changes.`

Each part has its own readers: the household and its admin for the core and the apps, the people building an app
for the kits and the SDK. Write each entry for the readers of the part it is under.

## The layout the deploy reads

Exactly this shape; the deploy puts it in order and refuses anything else, naming the line.

**Hiro League (the core repo):** a `###` heading per component that changed, in any order, then a `####` heading per
kind of change, then `- ` items:

```markdown
### Core

#### Added

- People can sign in with a passkey from the admin's Profile page.

#### Fixed

- WhatsApp reconnects by itself after the server restarts.

### UI kit

#### Changed

- **Breaking:** `PageHeader` takes its actions in an `actions` snippet. Move each page's buttons into it.
```

The components:

| Component | What it holds |
|---|---|
| Core | The server, its admin, Hiro the assistant, the channels (WhatsApp, voice), the core's own pages |
| Device app | The phone and desktop app people talk to Hiro with |
| Backend kit | `hiro-extension-kit` and `hiro-commons`: what an app's backend is built with |
| UI kit | `@hiroleague/ui`: what an app's pages are built with |
| Build kit | The Dockerfile, the deploy scripts and the check every app on the build kit shares |
| Channel SDK | `hiro-channel-sdk`: what a channel plugin is built with |

The material says what each task touched. A task touching a component doesn't make it a change of that component:
a fix in `hiro-commons` that only the core's server notices is a Core entry.

**An app (CodeHiro, HomeHiro...):** a `###` heading per kind of change, then `- ` items, each led by the place people
find it, in bold, by the name its menu gives it:

```markdown
### Added

- **Pipeline › Releases:** Every release of each piece, with its notes and the work it came from.

### Fixed

- **Reviews:** A review's comments stay on their line after the file changes.
```

For CodeHiro the places are its menu's: **Dashboard**, **Projects dashboard**, **Claude usage**, a project's reviews (**Reviews**),
**Pipeline › Plans**, **Tasks**, **Deployments**, **Releases** and Pipeline's other rows, **AI governance › Skills** and its other
pages, **Documents**, **Maintenance › Speed**, **Sweep**, **Settings › Review AI** and Settings' other tabs. A change felt everywhere names none (`- Pages load faster on a slow connection.`).

The deploy adds the rest: the release's heading with its version, build and date, and an app's
`Needs Hiro League 0.3.12 or newer.` line.

## The kinds of change

The kinds of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), in this order, an empty one left out:

| Kind | For |
|---|---|
| Added | Something people can do or see that they couldn't before |
| Changed | Something that works differently now |
| Deprecated | Something that still works but will go: say what replaces it |
| Removed | Something that is gone: say what to use instead, if anything |
| Fixed | Something that was wrong and now works |
| Security | A protection added or a weakness closed |

## Writing each entry

Write the way well-kept changelogs do (Keep a Changelog, the changelogs of mature open-source projects):

- **Say what is different for the reader, not what was done.** "Plans show which phase is live." not "Implemented
  the phase-live sync in plan.py".
- **Name things as the reader sees them:** the page, the button, the setting, as the screen labels it. For the kits
  and the SDK, the exact API in backticks, since that is what a developer searches for. Never a task's id, a plan's
  name, a branch, a file path, a function inside the code, or words like "phase", "task", "refactor".
- **One sentence, in the present tense,** starting with the thing that changed. A second sentence only when the reader
  must do something or would otherwise misread it.
- **A fix names the symptom that is gone:** "Deploys no longer stop when Simone's clock runs ahead." Not "Fixed a bug
  in the deploy".
- **A breaking change starts with `**Breaking:**`** and says what to do: the setting to change, the call to rename.
- **A step the reader must take** (a restart, a setting to fill) is said in the entry it belongs to.
- **Most important first** within a kind.
- **Plain and factual:** no "we", no marketing, no exclamation, nothing vague ("various improvements", "bug fixes",
  "under the hood").
- **Security:** say what is protected now, never how the weakness could be used.

## Working from the material

- Read every task and its commits. Group what makes one change for the reader, across plans and tasks.
- When a task's effect isn't clear from its about line and its commits, look before you write: `git show <commit>` (the
  material names the repo and the range), or the plan (`hiro-work plan show "<plan>"`). Never guess an effect.
- Commits outside any task are read too: some are changes people see.
- Write the notes file, then run the dry run again and read them as it shows them.
