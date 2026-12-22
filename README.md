# Starfield Buildathon: Exposure

- **Team:** Yash Verdhan
- **Track:** Exposure
- **Stages:** 1 to 3 finished with the Auditor's PASS. Stage 4 is included but ended at its time limit without one. All four folders claim their stage in the organizers' checker, run in isolated mode on a fresh clone. `FACTORY.md` lists what is still open.

Four agents in Band Desktop built this service. Each stage started from one task message in its own room, and nobody wrote in a room after that.

## Where to look

| Path | What it is |
| --- | --- |
| `FACTORY.md` | How the factory works, how to set it up, what failed, time and usage |
| `mandates/` | One instruction file per seat, plus `AGENTS.md`, the full shared text they are generated from |
| `factory/` | The generic tools: stage driver, supervisor, mandate generator, code-quality check |
| `stage-1/` to `stage-4/` | One complete service per stage, each with its `Dockerfile`, `RUN.md`, source and tests |
| `room-1.json` to `room-4.json` | The Band session download for each stage's room, unchanged except that `room-4.json` has one sample-test token replaced with `[REDACTED]`, as the guide asks |
| `usage.json` | Tokens per model, from `python -m harness usage` |

## Run a stage

```sh
docker build -t exposure stage-4
docker run --rm -e PORT=8000 -p 127.0.0.1:8000:8000 exposure
```

Then open `http://127.0.0.1:8000/dashboard`. `stage-4/RUN.md` has the details and the test command.
