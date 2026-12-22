# Factory

One task message goes in per stage. A tested service in its own folder comes out. Four agents work in sequence in a fresh Band room, share one git repository, and hand over exact commits.

## Seats

| Seat in the room | Role | Owns |
| --- | --- | --- |
| Express Reviewer | Coordinator | Assigning the stage, relaying real blockers, the final report |
| Plan Reviewer | Test Author | `stage-N/tests/` and its coverage index |
| Architect Reviewer | Maker | The service, `Dockerfile`, `RUN.md`, and `DESIGN.md` once there is a dashboard |
| Code Reviewer | Auditor | Independent verification and the verdict |

All four run Codex with `gpt-6-luna` at medium effort, through Band's `codex-app-server` transport. The seat names come from the Band agents we reused; the mandates define the roles.

## How a stage runs

1. The driver opens a new room, checks every seat's model and folder, and posts the task once.
2. The Coordinator assigns the stage to the Test Author.
3. The Test Author writes black-box tests from the specification and commits them.
4. The Maker builds until the tests pass, then improves the result if the task names a way to measure it.
5. The Auditor checks out that exact commit elsewhere, builds the image, runs the tests and tries to break the service with its own script.
6. The Auditor sends PASS to the Coordinator, or BLOCKED to the one seat that must repair. The Coordinator closes the stage.

There are at most four repair rounds. At the limit the Auditor may pass a stage only if the tests and sample check are green, and it must list what is still open.

## Design choices

- **Tests before code, by another agent.** The Maker cannot edit tests. If it disagrees with one, it says so and the Auditor decides from the specification.
- **Exact commits.** Every hand-off names a full commit id, so the Auditor judges what was delivered and not what happens to be on disk.
- **One seat edits at a time.** One shared folder, one owner per turn, no merges.
- **Every message needs an answer.** A practice run died because the Auditor left a disputed finding without a verdict. Now a build always gets a verdict, and a dispute counts as a build.
- **Generic rules.** The mandates name no product, endpoint or strategy. Those appear only in the task message and the specification.
- **Full host access.** Codex's narrower Windows sandbox blocked git commits and Docker. The seats therefore run with full access and no approval prompts, limited by written rules only. Use a machine where that is acceptable.

## How bad results are caught

- The Auditor writes its own test script, with cases the Test Author did not cover.
- The organizers' sample checks run on a clean copy of the commit. They ship only a small part of the graded checks, so a pass is necessary and not sufficient.
- Where the task has a measurable goal, the service plays fresh inputs against a plain reference version of itself. A broken rule and a weak score are reported separately.
- `quality_check.py` rejects packed or minified source, very long functions and very long files.
- The driver runs the sample check again itself before it starts the next stage.

A bad result it caught: in stage 1, all 35 tests and the sample check passed on `ad691ea`. The Auditor's own script then showed that a malformed data import was accepted, and that the improved strategy could not be compared with the reference. It sent the stage back. `554d68e` made the comparison possible and refuses imports with garbage records. The Auditor's exact file, with every section empty, is still accepted, and nobody caught that during the run. The strategy scored 24.5 of 100 on three quarters the Maker had not reported using (0 is the reference).

## What failed in practice

| What happened | What we changed |
| --- | --- |
| A Maker refused to build because Band's default text called it a reviewer | Each seat gets its own mandate as owner instructions |
| A failed edit was reported as a blocker and ended the stage | Only a broken environment is a blocker; the Coordinator sends other cases back with CONTINUE |
| The Maker disputed a finding, nobody answered, and stage 3 stopped after three repair rounds | Every reply from the Maker gets a verdict. The finding was correct: we reproduced it |
| The driver died from a stray Ctrl+C | It ignores Ctrl+C, and a supervisor restarts it without dispatching again |
| Two practice stages passed the sample check, but a separate audit still found 33 of 239 and 45 of 482 checks failing | New rules for strict requests, every operation tested, and an Auditor sweep |
| The code worked but was packed into very long lines | Readability limits and an automatic check |
| In the submitted run, the Maker's "working on it" message in stage 4 was audited as if it were a delivery, which used up a repair round | Not changed, because the rules were frozen. Next time only a message with a new commit should count |

## Time and usage

| Stage | Dispatched | Finished | Time | Repair rounds | Commit |
| --- | --- | --- | --- | --- | --- |
| 1 | 10:08 | 12:18 | 130 min | 3 | `5e729ec` |
| 2 | 12:19 | 13:44 | 85 min | 2 | `faed9f2` |
| 3 | 13:46 | 15:14 | 88 min | 3, passed at the limit with open findings | `1b662e0` |
| 4 | 15:16 | stopped 20:00 | 284 min | 3, no final verdict | `b07a63b` |

Stage 4 hit its time limit. The limit was 240 minutes; the owner raised it to 284 while the stage ran, by restarting the watcher. No agent got a message about it.

In practice, stage 1 took 52.5 minutes and stage 2 took 45.8. The seats ran on a ChatGPT plan, so there was no bill per token. `usage.json` has the token counts.

## Set it up

You need Windows, PowerShell 7, Python 3.12, git, Docker, WSL2 for the organizers' checker, and Band Desktop with four Codex agents.

1. Lay out one workspace folder, because the scripts find each other by path:
   - `starfield-buildathon-2026/`: the organizers' kit
   - `df-runs/factory-next/`: the contents of `factory/`
   - `df-runs/factory-next/mandates-codex/`: the contents of `mandates/`
   - `darkfactory/tools/offline_check.py`: moved here from `factory/`
   - `df-runs/factory-next/tools/venv/`: a Python environment with `playwright` and its Chromium
   - in WSL2, `~/.venvs/df-kickoff/`: a Python environment with the kit's `harness/requirements.txt`
2. Paste each seat file from `mandates/` (all except `AGENTS.md`) into the owner instructions of the agent with the same name. To change the rules, edit `AGENTS.md` and run `python make_mandates.py <AGENTS.md> <output folder>`.
3. In a normal terminal, run `owner-set-seats.ps1 -Name <run>`. It sets the model, effort and working folder. Band accepts this only from a person.
4. Start with empty agent memory and no global `AGENTS.md`.
5. Replace our values with yours: the agent handles, the Coordinator id and the starter room (any finished room with the same four agents) at the top of `run_stages.ps1`, and the path to `band.exe` in `dispatch_send.py`.
6. Run `supervise.ps1 -Name <run> -Track <track> -Prefix <tag>`. It starts the driver, which creates the repository, the rooms and the task messages.
7. Download each room's full session from Band when its stage ends.

## Limits

- The driver is written for Windows and this folder layout.
- The seats share one model, so they can share a blind spot. The scripts and the sample checks do not depend on the model's opinion.
- **Stage 3 is correct on its tests but too slow on whole simulated quarters.** Every quarter the Auditor played on the final commit broke, mostly because planning took longer than the allowed second. The plain reference version broke too, so stage 3 has no valid score. The Auditor recorded this when it passed the stage at the repair limit.
- **Stage 4 was not finished.** The Auditor's last verdict on `b07a63b` is BLOCKED, and time ran out before the next delivery. The commit passes its 79 tests and the sample check, but every simulated quarter the Auditor played on it broke: some plans broke a rule, and the full-size quarter had a plan that took over a second. An empty `after` value in `GET /exposures` is also accepted instead of refused. Later repairs were never committed, so they are not in this repository.
- **Strict requests in stages 1 and 2.** Our own check after the run found 13 of 238 cases failing in stage 1 and 13 of 458 in stage 2. Most concern which error comes first when a request has several, or the status for an unsupported method.
