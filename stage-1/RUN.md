# Run Exposure

Build and start the offline service:

```powershell
docker build -t exposure-stage-1 .\stage-1
docker run --rm -p 8000:8000 -e PORT=8000 exposure-stage-1
```

The service stores compressed state in `stage-1/state-<PORT>.json.gz` for local runs. With the default
container port, mount `/app/state-8000.json.gz` as a persistent file to preserve state when the
container is replaced.
The API implementation is split across `server.py`, `domain.py` and `operations.py`.

Planning policy is selected with `POLICY=baseline`, `POLICY=risk` or `POLICY=coverage`.
The default is `risk`. `baseline` implements the specification's starting policy. `risk`
selects the release and deployment/package upgrade that closes the largest total current
exposure weight. `coverage` selects the upgrade that closes the most open exposures, then
uses avoided weight as its tie-breaker.

Run the black-box suite:

```powershell
python -m unittest discover -s stage-1/tests -v
```

The API uses only the Python 3.12 standard library.

## Policy comparison

The policies were compared on the same small quarters (seeds 11, 29 and 47). Scores are
percentage loss reductions against `baseline`:

| Policy | Seed 11 loss / score | Seed 29 loss / score | Seed 47 loss / score | Mean score |
|---|---:|---:|---:|---:|
| `baseline` | 1,525,845 / 0% | 1,411,781 / 0% | 1,143,799 / 0% | 0% |
| `risk` | 1,105,849 / 27.5% | 1,199,875 / 15.0% | 890,292 / 22.2% | 21.6% |
| `coverage` | 1,355,204 / 11.2% | 1,351,507 / 4.3% | 1,137,458 / 0.6% | 5.4% |

The baseline, risk and coverage policies select different versions in a multi-advisory case.
`risk` is the default because it produced the best mean reduction. Its slowest response in
these runs was 0.281 seconds; `coverage`'s was 0.437 seconds. The reference container failed
to reset during earlier local-process comparisons because the two processes shared a state
file; the recorded results above use separate containers and all three comparisons passed.

The default-size single-service run on fresh seed 73 completed with loss 41,420,956 in
481.1 seconds. The slowest response was 0.313 seconds; the run reported no violation.
For full-size request volume, scans refresh only exposures for the deployment and package
names that changed, and advisory publication refreshes only the new advisory. Plan candidate
generation indexes releases by package. State snapshots use gzip level 1 and atomic replace
so each accepted response remains durable without repeatedly writing the full uncompressed
snapshot.

## Objective and decision data

The objective is to minimize the quarter's sum of open exposure weights after each day's
plan. Each plan is limited to `slots`, deployment windows, a package currently reported by
the scanner and a released version newer than that package's current version. At decision
time the service has the current open exposures, each exposure's severity, exploit status
and fix-by day, plus current deployment criticality and windows, scans, and released package
versions. The starting policy ranks exposures one at a time and selects the oldest version
that fixes the selected advisory. This can spend a slot on a version that fixes fewer total
open exposures for the same deployment/package pair.

The `risk` approach groups exposures by deployment/package and chooses the available release
that removes the most total weight on that plan day. The `coverage` approach first maximizes
the number of exposures closed by one upgrade and uses avoided weight as a tie-breaker. Both
keep the same plan constraints and were measured against the starting policy above.
