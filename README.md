```text
██████╗  █████╗ ██████╗ ██╗  ██╗    ███████╗ █████╗  ██████╗████████╗ ██████╗ ██████╗ ██╗   ██╗
██╔══██╗██╔══██╗██╔══██╗██║ ██╔╝    ██╔════╝██╔══██╗██╔════╝╚══██╔══╝██╔═══██╗██╔══██╗╚██╗ ██╔╝
██║  ██║███████║██████╔╝█████╔╝     █████╗  ███████║██║        ██║   ██║   ██║██████╔╝ ╚████╔╝
██║  ██║██╔══██║██╔══██╗██╔═██╗     ██╔══╝  ██╔══██║██║        ██║   ██║   ██║██╔══██╗  ╚██╔╝
██████╔╝██║  ██║██║  ██║██║  ██╗    ██║     ██║  ██║╚██████╗   ██║   ╚██████╔╝██║  ██║   ██║
╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝    ╚═╝     ╚═╝  ╚═╝ ╚═════╝   ╚═╝    ╚═════╝ ╚═╝  ╚═╝   ╚═╝
```

**One message goes in. Tested software comes out. Nobody writes in the room in between.**

Four agents in Band Desktop built this service in four stages, with 50 commits in about ten hours.

Starfield Buildathon · Exposure track · Yash Verdhan

![One task goes in. The Coordinator, Test Author, Maker and Auditor pass it along. BLOCKED sends it back to the Maker, PASS closes the stage.](assets/factory.svg)

## What they built

A company runs many apps, and new security warnings arrive every day. **Exposure** finds the affected apps, gives each problem a fix-by day, and plans which upgrades to do today.

![The dashboard: sign in, see the open problems, filter by ecosystem](assets/dashboard.gif)

<details>
<summary>The same page on a phone</summary>
<br>
<img src="assets/dashboard-phone.png" width="300" alt="The dashboard at phone width">
</details>

Each stage starts from a copy of the last one and makes the problem harder:

```text
 stage 1            stage 2            stage 3            stage 4
┌──────────────┐   ┌──────────────┐   ┌──────────────┐   ┌──────────────┐
│ warnings     │   │ 4 package    │   │ upgrades     │   │ corrected    │
│ scans        │   │ ecosystems   │   │ that need    │   │ warnings     │
│ fix-by days  │──>│              │──>│ upgrades     │──>│ late scans   │
│ daily plan   │   │ dashboard    │   │ past days    │   │ failed fixes │
└──────────────┘   └──────────────┘   └──────────────┘   └──────────────┘
```

## The bug that passed every test

In stage 1 the Maker handed over a version that passed all 35 tests and the organizers' sample check. The Auditor wrote its own test anyway:

```text
10:26  Maker     BUILT    ad691ea   35/35 tests pass, sample check passes
10:29  Auditor   BLOCKED  ad691ea   an invalid data import was accepted
11:52  Maker     commit   554d68e   refuses garbage records in an import
12:18  stage 1 closed
```

The fix is not complete: garbage records are refused now, but the Auditor's own file, with every section empty, is still accepted. The Maker is not allowed to edit the tests, and the Auditor judges one exact commit. The full conversation is in `room-1.json`.

## How the run went

```text
stage 1  █████████████                  130 min   3 repair rounds   PASS
stage 2  █████████                       85 min   2 repair rounds   PASS
stage 3  █████████                       88 min   3 repair rounds   PASS, with open findings
stage 4  ████████████████████████████   284 min   3 repair rounds   stopped at the time limit
```

All four folders claim their stage in the organizers' checker, run in isolated mode on a fresh clone.

**What is still open:** stage 3 broke in every simulated quarter the Auditor played on its final version, mostly because planning is too slow. Stage 4 ended without the Auditor's PASS, and its plans still break in simulated quarters. [FACTORY.md](FACTORY.md#limits) has the details.

## Try it

```sh
docker build -t exposure stage-4
docker run --rm -e PORT=8000 -p 127.0.0.1:8000:8000 exposure
```

Then open `http://127.0.0.1:8000/dashboard`. A new service has no data yet; [stage-4/RUN.md](stage-4/RUN.md) has the details and the test command.

## Where to look

```text
.
├── FACTORY.md         how the factory works, how to set it up, what failed, what it cost
├── mandates/          one job description per agent, plus the shared AGENTS.md
├── factory/           the scripts that open rooms, post the task and check the result
├── stage-1 … stage-4  one complete service per stage, with Dockerfile, RUN.md and tests
├── room-1 … 4.json    every message from each stage's Band room
├── spec/              the requirement texts of the earlier stages
└── usage.json         tokens used by the four agents
```

The room files are the original Band downloads. In `room-4.json`, one made-up token from the sample test is replaced with `[REDACTED]`, as the guide asks.
