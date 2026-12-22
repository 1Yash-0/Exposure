"""Factory tool: play sample quarters of one stage against a service and its baseline build.

Usage (run with the factory tools Python):
  python quarter_score.py --stage N --service http://127.0.0.1:PORT [--baseline http://127.0.0.1:PORT2]
                          [--seeds 7,8,9] [--profile NAME] [--size small|default]

Uses only the organizers' public simulator for that stage (challenges/<track>/test/world_N.py) and
held.quarter_score, exactly as the participant guide shows. Prints one line per seed and a mean.
"""
import argparse
import os
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("--stage", type=int, required=True)
ap.add_argument("--service", required=True)
ap.add_argument("--baseline")
ap.add_argument("--seeds", default="7,8,9")
ap.add_argument("--profile", help="one published profile; default: a different one for each seed")
ap.add_argument("--track", default="exposure")
ap.add_argument("--size", choices=["small", "default"], default="small",
                help="small: a short quarter for fast iteration; default: the judges' default size")
a = ap.parse_args()

here = os.path.dirname(os.path.abspath(__file__))
test_dir = os.path.normpath(os.path.join(here, "..", "..", "..", "starfield-buildathon-2026",
                                         "challenges", a.track, "test"))
sys.path.insert(0, test_dir)
import concurrent.futures  # noqa: E402
import importlib  # noqa: E402
world = importlib.import_module(f"world_{a.stage}")
held = importlib.import_module("held")


PROFILES = getattr(world, "PROFILES", ())


def profile_of(seed):
    return a.profile or (PROFILES[seed % len(PROFILES)] if PROFILES else None)


def play(url, seed):
    t = time.time()
    profile = profile_of(seed)
    kw = {"profile": profile} if profile else {}
    if a.size == "small":
        kw.update(deployments=60, teams=4, packages=25, advisories=120, days=45)
    quarter = world.make_quarter(seed, **kw)
    service = world.Http(url)
    try:
        played = world.World(quarter, service, a.stage)
        result = played.play()
        world.audit(played)
        return result.loss, None, round(time.time() - t, 1), round(service.slowest, 3)
    except Exception as error:  # report the broken rule, late answer or mismatch
        return None, f"{type(error).__name__}: {error}"[:400], round(time.time() - t, 1), None
    finally:
        service.close()



def main():
    pool = concurrent.futures.ProcessPoolExecutor(max_workers=2)
    scores = []
    violations = invalid = 0
    seeds = [int(x) for x in a.seeds.split(",") if x.strip()]
    for seed in seeds:
        # The two instances are separate servers, so one seed plays on both at once in separate processes.
        waiting = pool.submit(play, a.baseline, seed) if a.baseline else None
        loss, err, secs, slowest = pool.submit(play, a.service, seed).result()
        label = f"seed {seed}" + (f" ({profile_of(seed)})" if profile_of(seed) else "")
        line = f"{label}: service loss={loss} secs={secs} slowest answer={slowest}s"
        if err:
            violations += 1
            line += f" BROKEN {err}"
        if a.baseline:
            bloss, berr, _, _ = waiting.result()
            line += f" | reference loss={bloss}" + (f" BROKEN {berr}" if berr else "")
            if berr:
                invalid += 1
                line += " | INVALID COMPARISON: the reference broke, so this seed has no score"
            elif err:
                scores.append(0.0)
                line += " | score=0.0"
            elif bloss:
                scores.append(held.quarter_score(loss, bloss))
                line += f" | score={scores[-1]} (loss change {round(100 * (loss - bloss) / bloss, 1)}%)"
        print(line, flush=True)
    if scores:
        print(f"mean score {round(sum(scores) / len(scores), 1)} over {len(scores)} of {len(seeds)} seeds "
              "(0 = the reference or worse, 100 = no loss)")
    if violations:
        print(f"RESULT: VIOLATION in {violations} of {len(seeds)} seeds")
        sys.exit(2)
    if invalid:
        print(f"RESULT: INCOMPLETE, the reference broke in {invalid} of {len(seeds)} seeds")
        sys.exit(3)
    print("RESULT: OK, no violation")


if __name__ == "__main__":
    main()
