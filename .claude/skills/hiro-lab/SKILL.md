---
name: hiro-lab
description: Run the Hiro League test lab on Michel's request ("run the lab: Mac, install", "lab on Ubuntu and Debian, tests"), set a lab schedule he asks for ("run the lab every night at 2 AM on all systems"), or read a run's report ("lab report") — show the run's list (systems, areas, commit, time, download size) and wait for his OK, then end with one card per group of fixes. Also what a scheduled lab task runs.
---

# The test lab

The lab tests the core on fresh machines (`hiro-work lab`, the core's `build-kit/work/lab.py`; how a run goes:
`build-kit/fresh-install/fresh.py`). **A run starts only on Michel's OK to its list, or on a schedule he set; the
schedule's list is the go.**

**The command** is `C:\hiro\bin\hiro-work.cmd lab ...`. When it says `lab` is no command (env0 doesn't have the lab
yet), run the checkout's own: `python <this hiroleague checkout>\build-kit\work\hiro_work.py lab ...`.

## A run now

1. **His words make the list:** the systems he named, the areas he named (`install` when he names none; `tests`,
   `all`), and the environment whose code is tested (env0, what the next deploy ships, unless he names a task or an
   environment). `hiro-work lab run --help` names the machines.
   - **Never widen the list.** A word that fits several machines ("Linux", "Windows") is a question for him, never
     all of them. `all` only when he says every system.
2. **Show the list, start nothing:** `hiro-work lab run <machines> --areas <areas> --env <N> --dry-run`. Show what it
   prints as it prints it (the systems, the areas, the commit, the time, the download size), and `hiro-work lab status`
   when a machine is held: the run would wait for it.
3. **Wait for his OK.** It covers that list only: a machine, an area or an environment changed means the list again.
4. **Start it** in a background Bash, its output in a log:
   `mkdir -p C:/hiro/logs/lab && hiro-work lab run <the same list> > C:/hiro/logs/lab/<run's time>.log 2>&1`. Read the log's first lines once to
   see it started (the run's id), say so in a line with where Michel watches it live (CodeHiro, Work › Lab, the
   run's own page), and don't poll: the Bash says when it ends.
5. **When it ends:** "The report", below.

## A schedule

1. **His words make the list and the time:** the list as in "A run now", the time in local time (every night, some
   nights, once), and a short name (`night`, `mac-weekly`).
2. **Show it, set nothing:** the dry run's list (as above), the time, and what a night run needs: the PC on, and the
   Claude app open (a task due while the app is closed runs when it opens next).
3. **On his OK, and only then:**
   - `hiro-work lab schedule add <name> <machines> --areas <areas> --env <N>` keeps the list (`all` written out as
     today's machines, so none joins later);
   - then the Claude app's scheduled task, `create_scheduled_task`: `taskId` `hiro-lab-<name>`, the time as
     `cronExpression` (or `fireAt` for once), and this prompt, with the command that works today:

     > Run the test lab's schedule `<name>`. Michel set it: its list is the go, run exactly it and nothing added.
     > 1. In a background Bash: `mkdir -p C:/hiro/logs/lab && <command> lab run --schedule <name> > C:/hiro/logs/lab/<name>-<today>.log 2>&1`.
     >    Don't poll: the Bash says when it ends.
     > 2. When it ends, follow "The report" in the hiro-lab skill (`C:\hiro\env0\hiroleague\.claude\skills\hiro-lab\SKILL.md`).
     > Start no other run, add no machine or area, and never merge, deploy or delete anything.
4. **Changing or removing one:** the same OK first. `hiro-work lab schedule list` shows the lists; `schedule remove
   <name>` forgets one, and its task goes too (`delete_scheduled_task`).

## The report

1. `hiro-work lab report --json` (the latest finished run; `lab report <run>` for another). Say in a few lines how each
   system did, with the report's path (`report.md`).
2. **One card per fix** (each item of `fixes`): `start_session`, `own_initiative`, `fresh`, its title the fix's
   `title`. The brief names the run, the commit, the systems, the step or the test file, each system's detail and log,
   and the repo (hiroleague; a `lab` fix is the lab's own, in `build-kit/fresh-install`, never the product's). It
   starts as a task (workflow.md), and a run that checks the fix shows its list and waits for Michel's OK, like any
   run.
   - At most three cards a turn: name the others in a line, and offer their cards on his word.
   - No fix: say the run passed, and make no card.
3. **Machines skipped** (a machine held, its host short of memory) are no fix: say why in a line.

$ARGUMENTS
