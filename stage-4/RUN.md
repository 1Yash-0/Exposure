# Run Exposure Stage 4

Build the offline image and start it on the requested port:

```powershell
docker build -t exposure-stage-4 .\stage-4
docker run --rm -p 8000:8000 -e PORT=8000 exposure-stage-4
```

The service listens on `0.0.0.0:$PORT`. Local runs store compressed durable state beside the service
source; a container deployment should mount persistent storage at `/app/state-8000.json.gz`.
The implementation uses only the Python 3.12 standard library.

Run the HTTP and browser suite with the factory browser Python:

```powershell
$env:BASE_URL = "http://127.0.0.1:8000"
& "E:\\Chaos\\Hackathons\\automated_hackathons\\df-runs\\factory-next\\tools\\venv\\Scripts\\python.exe" -m unittest discover -s stage-4/tests -v
```

The dashboard is served at `/dashboard`. Its stylesheet and script are local files under
`stage-4/static/`. API roles are selected from Bearer tokens configured through `/_test/reset`.

## Planning approaches

The objective is the Stage 1 quarter loss: sum each day's open exposure weights after that day's
plan. Plans may upgrade only a package reported by a scan, in a deployment window, to a newer
released version, and may not exceed the available slots. Stage 2 counts one non-plain slot for
each ecosystem/package/version upgrade shared across deployments; plain upgrades each use a slot.
At decision time the service has reported scans, open exposures and their severity, exploit and
due-day data, deployment criticality/windows, releases, yanks and freezes.

The `baseline` policy applies the starting priority order, taking the oldest release that closes
the selected exposure and sharing non-plain slots. The `risk` policy chooses the upgrade that
removes the most current risk; `coverage` chooses the one closing the most exposures, then risk.
Each policy is selected by `POLICY`; the default is `risk`.

All evaluations below used identical small-quarter simulator inputs (seeds 11, 29, 47), with
independent service state per port. The organizer baseline was `POLICY=baseline`.

| Policy | Seed 11 loss / score | Seed 29 loss / score | Seed 47 loss / score | Mean score |
|---|---:|---:|---:|---:|
| baseline | 907,827 / 0% | 1,600,375 / 0% | 1,527,811 / 0% | 0% |
| risk | 769,397 / 15.2% | 1,223,994 / 23.5% | 1,283,796 / 16.0% | 18.2% |
| coverage | 778,584 / 14.2% | 1,275,841 / 20.3% | 1,302,209 / 14.8% | 16.4% |

Risk is the default because it had the best mean score. Its slowest response across those runs
was 0.250 seconds; coverage's was 0.172 seconds. All three runs for both improved policies and
the reference reported no violation. An additional full-size run is recorded below when complete.

The plan code shares identical non-plain package/version work across eligible deployments. It
filters yanked targets, skips frozen deployments, and walks until no eligible upgrade remains or
all slots are used. Version ordering was compared against the organizer comparator over 8,000
randomized pairs (2,000 per ecosystem); every comparison matched.

Full-size evaluation: seed 73 completed with loss 33,422,224 in 398.0 seconds. The slowest response was 0.391 seconds; no violation was reported.

## Stage 4 verification update

The Stage 4 sample checker passed at `99327ca`. The 79 browser-Python tests and the code
quality check also passed. Planner candidate generation and dependency repair now exclude
releases whose recorded day is later than the plan day.

A focused score run on seed 11 completed the risk policy with loss 5,867,919, 317.1 seconds
total and a 0.469 second slowest response. The baseline reference was marked BROKEN at day 39
for proposing `crane/lib016 2.0-1` while `1.3-1` was running. The comparison is therefore
incomplete; the baseline failure remains an open finding for independent review.


