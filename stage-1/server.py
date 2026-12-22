import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

PATH = os.path.join(os.path.dirname(__file__), "state.json")
LOCK = threading.RLock()
VERSION = re.compile(r"^(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})$")
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
IDENT = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def initial():
    return {"teams": {}, "deployments": {}, "tokens": {}, "used_tokens": [],
            "feed": None, "scanner": None, "ops": None, "releases": {},
            "advisories": {}, "scans": {}, "changes": {}, "plans": {},
            "exposures": {}, "highest": 0, "retries": {}}


def load():
    try:
        with open(PATH, encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return initial()


STATE = load()


def save():
    temp = PATH + ".tmp"
    with open(temp, "w", encoding="utf-8") as stream:
        json.dump(STATE, stream, separators=(",", ":"))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, PATH)


def version(value):
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        raise ValueError("version")
    return tuple(map(int, value.split(".")))


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def valid_id(value):
    return isinstance(value, str) and bool(IDENT.fullmatch(value))


def validate_reset(body):
    if not isinstance(body, dict) or set(body) != {"teams", "deployments", "feed_token", "scanner_token", "ops_token"}:
        raise ValueError("body")
    teams = body["teams"]
    deployments = body["deployments"]
    if not isinstance(teams, list) or not isinstance(deployments, list):
        raise ValueError("lists")
    tokens = [body[k] for k in ("feed_token", "scanner_token", "ops_token")]
    ids = []
    for team in teams:
        if not isinstance(team, dict) or set(team) != {"team_id", "token"}:
            raise ValueError("team")
        if not valid_id(team["team_id"]) or not isinstance(team["token"], str) or not team["token"]:
            raise ValueError("team values")
        ids.append(team["team_id"])
        tokens.append(team["token"])
    if len(set(ids)) != len(ids) or any(not isinstance(x, str) or not x for x in tokens) or len(set(tokens)) != len(tokens):
        raise ValueError("unique")
    dids = []
    for deployment in deployments:
        if not isinstance(deployment, dict) or set(deployment) != {"deployment_id", "team_id", "criticality", "windows"}:
            raise ValueError("deployment")
        if not valid_id(deployment["deployment_id"]) or deployment["team_id"] not in ids:
            raise ValueError("deployment values")
        windows = deployment["windows"]
        if not integer(deployment["criticality"], 1, 5) or not isinstance(windows, list) or not windows:
            raise ValueError("deployment values")
        if any(not integer(x, 0, 6) for x in windows) or len(set(windows)) != len(windows):
            raise ValueError("windows")
        dids.append(deployment["deployment_id"])
    if len(set(dids)) != len(dids):
        raise ValueError("deployment ids")


def ranges_match(v, ranges):
    current = version(v)
    return any((r["introduced"] is None or current >= version(r["introduced"])) and
               (r["fixed"] is None or current < version(r["fixed"])) for r in ranges)


def refresh_exposures(day):
    for did, deployment in STATE["deployments"].items():
        packages = STATE["scans"].get(did, {}).get("packages", {})
        for aid, advisory in STATE["advisories"].items():
            key = did + "/" + aid
            current = packages.get(advisory["package"])
            exposed = current is not None and ranges_match(current, advisory["ranges"])
            active = STATE["exposures"].get(key)
            if exposed and (active is None or active.get("closed_day") is not None):
                delay = 7 if advisory["severity"] >= 90 else 30 if advisory["severity"] >= 70 else 90 if advisory["severity"] >= 40 else 180
                STATE["exposures"][key] = {"deployment_id": did, "advisory_id": aid,
                    "package": advisory["package"], "version": current,
                    "opened_day": day, "fix_by": day + delay, "closed_day": None}
            elif not exposed and active is not None and active.get("closed_day") is None:
                active["closed_day"] = day
            elif exposed and active is not None and active.get("closed_day") is None:
                active["version"] = current


def exposure_view(record):
    advisory = STATE["advisories"][record["advisory_id"]]
    return {"deployment_id": record["deployment_id"], "advisory_id": record["advisory_id"],
            "package": record["package"], "version": record["version"],
            "opened_day": record["opened_day"], "fix_by": record["fix_by"],
            "exploited": advisory["exploited_day"] is not None,
            "overdue": STATE["highest"] > record["fix_by"]}


def deployment_view(did):
    item = STATE["deployments"][did]
    scan = STATE["scans"].get(did)
    packages = scan["packages"] if scan else {}
    return {"deployment_id": did, "team_id": item["team_id"], "criticality": item["criticality"],
            "windows": item["windows"], "packages": [{"package": k, "version": packages[k]} for k in sorted(packages)],
            "last_scan_day": scan["day"] if scan else None}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def send(self, status, value=None):
        data = b"" if value is None else json.dumps(value, separators=(",", ":")).encode()
        self.send_response(status)
        if data:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def fail(self, status, code):
        self.send(status, {"error": {"code": code, "message": code.replace("_", " ")}})

    def body(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(size)) if size else None
        except (ValueError, json.JSONDecodeError):
            raise ValueError("json")

    def auth(self, path):
        if path == "/health" or path.startswith("/_test/"):
            return ("test", None)
        header = self.headers.get("Authorization", "")
        token = header[7:] if header.startswith("Bearer ") else None
        if token not in STATE["tokens"]:
            raise PermissionError("unauthenticated")
        return STATE["tokens"][token]

    def handle_request(self):
        path = urlsplit(self.path).path
        query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        if path == "/health" and self.command == "GET":
            self.send(200, {"status": "ok"})
            return
        if path.startswith("/_test/"):
            self.test_route(path)
            return
        caller = self.auth(path)
        method_path = (self.command, path)
        route = None
        if method_path[0] == "POST" and path in ("/releases", "/advisories", "/tokens", "/plans"):
            route = path
            role = {"/releases": "feed", "/advisories": "feed", "/tokens": "ops", "/plans": "ops"}[path]
        elif method_path[0] == "POST" and re.fullmatch(r"/advisories/[^/]+/exploited", path):
            route = "advisory_exploited"
            role = "feed"
        elif method_path[0] == "POST" and re.fullmatch(r"/deployments/[^/]+/scans", path):
            route = "deployment_scan"
            role = "scanner"
        elif method_path[0] == "POST" and re.fullmatch(r"/deployments/[^/]+/changes", path):
            route = "deployment_change"
            role = "ops"
        elif self.command == "GET" and path == "/summary":
            route = "summary"
            role = "ops"
        elif self.command == "GET" and re.fullmatch(r"/advisories/[^/]+", path):
            route = "advisory_get"
            role = "ops"
        elif self.command == "GET" and (path == "/exposures" or re.fullmatch(r"/deployments/[^/]+", path)):
            route = "exposures" if path == "/exposures" else "deployment_get"
            role = "read"
        else:
            self.fail(404, "not_found")
            return
        permitted = caller[0] == role
        if role == "read" and caller[0] in ("team", "ops"):
            permitted = True
        if not permitted:
            self.fail(403, "forbidden")
            return
        try:
            with LOCK:
                self.check_path_id(route, path)
                self.execute(path, query, caller)
        except PermissionError as error:
            self.fail(401, str(error))
        except KeyError:
            self.fail(404, "not_found")
        except ValueError:
            self.fail(422, "validation_failed")

    def check_path_id(self, route, path):
        if route in ("deployment_scan", "deployment_change", "deployment_get"):
            deployment_id = path.split("/")[2]
            if deployment_id not in STATE["deployments"]:
                raise KeyError()
        if route in ("advisory_exploited", "advisory_get"):
            advisory_id = path.split("/")[2]
            if advisory_id not in STATE["advisories"]:
                raise KeyError()

    def dispatch(self):
        try:
            self.handle_request()
        except PermissionError as error:
            self.fail(401, str(error))
        except Exception:
            self.fail(422, "validation_failed")

    do_GET = dispatch
    do_POST = dispatch

    def test_route(self, path):
        try:
            if path == "/_test/reset" and self.command == "POST":
                body = self.body()
                validate_reset(body)
                STATE.clear()
                fresh = initial()
                for team in body["teams"]:
                    fresh["teams"][team["team_id"]] = team["token"]
                    fresh["tokens"][team["token"]] = ("team", team["team_id"])
                    fresh["used_tokens"].append(team["token"])
                for dep in body["deployments"]:
                    fresh["deployments"][dep["deployment_id"]] = {k: dep[k] for k in ("team_id", "criticality", "windows")}
                fresh["feed"], fresh["scanner"], fresh["ops"] = body["feed_token"], body["scanner_token"], body["ops_token"]
                for role in ("feed", "scanner", "ops"):
                    fresh["tokens"][fresh[role]] = (role, None)
                    fresh["used_tokens"].append(fresh[role])
                STATE.update(fresh)
                save()
                self.send(204)
            elif path == "/_test/export" and self.command == "GET":
                self.send(200, STATE)
            elif path == "/_test/import" and self.command == "POST":
                data = self.body()
                if not isinstance(data, dict) or set(data) != set(initial()):
                    raise ValueError("import")
                STATE.clear(); STATE.update(data); save(); self.send(204)
            else:
                self.fail(404, "not_found")
        except Exception:
            self.fail(422, "validation_failed")

    def execute(self, path, query, caller):
        mutating = self.command == "POST"
        body = self.body() if mutating else None
        key = self.headers.get("Idempotency-Key") if path not in ("/_test/reset", "_test/import") and mutating else None
        if mutating and (not isinstance(key, str) or not 1 <= len(key) <= 200):
            raise ValueError("key")
        if key is not None:
            slot = caller[0] + (":" + str(caller[1]) if caller[1] else "") + ":" + key
            prior = STATE["retries"].get(slot)
            if prior:
                if prior["path"] != path or prior["body"] != body:
                    self.fail(409, "idempotency_key_reuse"); return
                self.send(prior["status"], prior["response"]); return
        if isinstance(body, dict) and "day" in body and integer(body["day"], 0, 10**18) and body["day"] < STATE["highest"]:
            status, response = 409, {"error": {"code": "stale_time", "message": "stale time"}}
            if key is not None:
                STATE["retries"][slot] = {"path": path, "body": body, "status": status, "response": response}
            save()
            self.send(status, response)
            return
        status, response = self.operation(path, query, caller, body)
        if status in (200, 201) and isinstance(body, dict) and "day" in body and integer(body["day"], 0, 10**18):
                STATE["highest"] = max(STATE["highest"], body["day"])
        if key is not None:
            STATE["retries"][slot] = {"path": path, "body": body, "status": status, "response": response}
        save()
        self.send(status, response)

    def operation(self, path, query, caller, body):
        if path == "/releases":
            if not isinstance(body, dict) or set(body) != {"package", "version", "day"}: raise ValueError()
            if not isinstance(body["package"], str) or not NAME.fullmatch(body["package"]): raise ValueError()
            version(body["version"])
            if not integer(body["day"], 0, 10**18): raise ValueError()
            key = body["package"] + "@" + body["version"]
            if key in STATE["releases"]: return 409, {"error":{"code":"already_released","message":"already released"}}
            STATE["releases"][key] = body["day"]
            refresh_exposures(body["day"])
            return 201, {"release": body}
        if path == "/advisories":
            required = {"advisory_id", "package", "ranges", "severity", "likelihood", "day"}
            if not isinstance(body, dict) or set(body) != required: raise ValueError()
            aid, package = body["advisory_id"], body["package"]
            if not valid_id(aid) or not isinstance(package, str) or not NAME.fullmatch(package): raise ValueError()
            rs = body["ranges"]
            if not isinstance(rs, list) or not 1 <= len(rs) <= 10: raise ValueError()
            for r in rs:
                if not isinstance(r, dict) or set(r) != {"introduced", "fixed"}: raise ValueError()
                for x in r.values():
                    if x is not None: version(x)
                if r["introduced"] is not None and r["fixed"] is not None and version(r["introduced"]) >= version(r["fixed"]): raise ValueError()
            if not integer(body["severity"], 0, 100) or not integer(body["likelihood"], 0, 1000) or not integer(body["day"], 0, 10**18): raise ValueError()
            if aid in STATE["advisories"]: return 409, {"error":{"code":"already_exists","message":"already exists"}}
            item = {"advisory_id": aid, "package": package, "ranges": rs, "severity": body["severity"], "likelihood": body["likelihood"], "published_day": body["day"], "exploited_day": None}
            STATE["advisories"][aid] = item; refresh_exposures(body["day"])
            return 201, {"advisory": item}
        if path.startswith("/advisories/") and path.endswith("/exploited"):
            aid = path.split("/")[2]
            if aid not in STATE["advisories"]: raise KeyError()
            if not isinstance(body, dict) or set(body) != {"day"} or not integer(body["day"], 0, 10**18): raise ValueError()
            item = STATE["advisories"][aid]
            if item["exploited_day"] is not None: return 409, {"error":{"code":"already_exploited","message":"already exploited"}}
            item["exploited_day"] = body["day"]
            return 200, {"advisory": item}
        if path.startswith("/deployments/") and path.endswith("/scans"):
            did = path.split("/")[2]
            if did not in STATE["deployments"]: raise KeyError()
            if not isinstance(body, dict) or set(body) != {"day", "packages"} or not integer(body["day"], 0, 10**18) or not isinstance(body["packages"], list): raise ValueError()
            packages = {}
            for entry in body["packages"]:
                if not isinstance(entry, dict) or set(entry) != {"package", "version"}: raise ValueError()
                if not isinstance(entry["package"], str) or not NAME.fullmatch(entry["package"]): raise ValueError()
                version(entry["version"])
                if entry["package"] in packages: raise ValueError()
                release_key = entry["package"] + "@" + entry["version"]
                if release_key not in STATE["releases"]: return 409, {"error":{"code":"unknown_release","message":"unknown release"}}
                packages[entry["package"]] = entry["version"]
            STATE["scans"][did] = {"day": body["day"], "packages": packages}
            refresh_exposures(body["day"])
            return 200, {"deployment": deployment_view(did)}
        if path.startswith("/deployments/") and path.endswith("/changes"):
            did = path.split("/")[2]
            if did not in STATE["deployments"]: raise KeyError()
            if not isinstance(body, dict) or "day" not in body or not integer(body["day"], 0, 10**18) or set(body) - {"day", "criticality", "windows"} or not ({"criticality", "windows"} & set(body)): raise ValueError()
            item = STATE["deployments"][did]
            if "criticality" in body:
                if not integer(body["criticality"], 1, 5): raise ValueError()
                item["criticality"] = body["criticality"]
            if "windows" in body:
                windows = body["windows"]
                if not isinstance(windows, list) or not windows or any(not integer(x, 0, 6) for x in windows) or len(set(windows)) != len(windows): raise ValueError()
                item["windows"] = windows
            STATE["changes"].setdefault(did, []).append(dict(body))
            return 200, {"deployment": deployment_view(did)}
        if path == "/tokens":
            if not isinstance(body, dict) or set(body) not in ({"role", "token", "day"}, {"team_id", "token", "day"}): raise ValueError()
            if not isinstance(body["token"], str) or not body["token"] or not integer(body["day"], 0, 10**18): raise ValueError()
            token = body["token"]
            if token in STATE["used_tokens"]: return 409, {"error":{"code":"token_taken","message":"token taken"}}
            if "role" in body:
                role = body["role"]
                if role not in ("feed", "scanner"): raise ValueError()
                old = STATE[role]
                STATE[role] = token
                STATE["tokens"].pop(old, None)
                STATE["tokens"][token] = (role, None)
                result = {"role": role, "day": body["day"]}
            else:
                tid = body["team_id"]
                if tid not in STATE["teams"]: raise KeyError()
                old = STATE["teams"][tid]
                STATE["teams"][tid] = token
                STATE["tokens"].pop(old, None)
                STATE["tokens"][token] = ("team", tid)
                result = {"team_id": tid, "day": body["day"]}
            STATE["used_tokens"].append(token)
            return 200, {"token": result}
        if path.startswith("/deployments/") and self.command == "GET":
            did = path.split("/")[2]
            if did not in STATE["deployments"]: raise KeyError()
            if caller[0] == "team" and STATE["deployments"][did]["team_id"] != caller[1]: raise KeyError()
            return 200, {"deployment": deployment_view(did)}
        if path.startswith("/advisories/") and self.command == "GET":
            aid = path.split("/")[2]
            if aid not in STATE["advisories"]: raise KeyError()
            return 200, {"advisory": STATE["advisories"][aid]}
        if path == "/exposures":
            if set(query) - {"deployment_id", "limit", "after"} or any(len(v) != 1 for v in query.values()): raise ValueError()
            limit = int(query.get("limit", ["100"])[0])
            if not 1 <= limit <= 500: raise ValueError()
            did = query.get("deployment_id", [None])[0]
            if did is not None:
                if did not in STATE["deployments"] or (caller[0] == "team" and STATE["deployments"][did]["team_id"] != caller[1]): raise KeyError()
            after = query.get("after", [""])[0]
            if after and (after.count("/") != 1 or not all(valid_id(x) for x in after.split("/"))): raise ValueError()
            values = [exposure_view(x) for x in STATE["exposures"].values() if x.get("closed_day") is None and (did is None or x["deployment_id"] == did) and (caller[0] != "team" or STATE["deployments"][x["deployment_id"]]["team_id"] == caller[1])]
            values.sort(key=lambda x: (x["deployment_id"], x["advisory_id"]))
            if after:
                a, b = after.split("/"); values = [x for x in values if (x["deployment_id"], x["advisory_id"]) > (a, b)]
            page = values[:limit]
            return 200, {"exposures": page, "has_more": len(values) > limit}
        if path == "/summary":
            values = [exposure_view(x) for x in STATE["exposures"].values() if x.get("closed_day") is None]
            risk = 0
            for x in values:
                adv = STATE["advisories"][x["advisory_id"]]
                criticality = STATE["deployments"][x["deployment_id"]]["criticality"]
                risk += criticality * adv["severity"] * (10 if adv["exploited_day"] is not None and adv["exploited_day"] <= STATE["highest"] else 1) * (5 if STATE["highest"] > x["fix_by"] else 1)
            return 200, {"day": STATE["highest"], "open_exposures": len(values), "overdue": sum(x["overdue"] for x in values), "exploited_open": sum(x["exploited"] for x in values), "risk": risk}
        if path == "/plans":
            if not isinstance(body, dict) or set(body) != {"day", "slots"} or not integer(body["day"], 0, 10**18) or not integer(body["slots"], 0, 1000): raise ValueError()
            day, slots = body["day"], body["slots"]
            if str(day) in STATE["plans"]: return 409, {"error":{"code":"already_planned","message":"already planned"}}
            candidates = []
            for raw in STATE["exposures"].values():
                if raw.get("closed_day") is not None: continue
                did, aid, package = raw["deployment_id"], raw["advisory_id"], raw["package"]
                dep, adv = STATE["deployments"][did], STATE["advisories"][raw["advisory_id"]]
                if day % 7 not in dep["windows"]: continue
                current = STATE["scans"].get(did, {}).get("packages", {}).get(package)
                if current is None: continue
                fixes = [k.split("@", 1)[1] for k in STATE["releases"] if k.startswith(package + "@") and version(k.split("@", 1)[1]) > version(current) and not ranges_match(k.split("@", 1)[1], adv["ranges"])]
                if fixes:
                    weight = dep["criticality"] * adv["severity"] * (10 if adv["exploited_day"] is not None and adv["exploited_day"] <= day else 1) * (5 if day > raw["fix_by"] else 1)
                    candidates.append((-weight, did, aid, package, min(fixes, key=version)))
            candidates.sort()
            upgrades = []
            used = set()
            for _, did, aid, package, fixed in candidates:
                pair = (did, package)
                if pair not in used and len(upgrades) < slots:
                    used.add(pair); upgrades.append({"deployment_id": did, "package": package, "version": fixed})
            result = {"day": day, "slots": slots, "upgrades": upgrades}
            STATE["plans"][str(day)] = result
            return 201, {"plan": result}
        return 404, {"error":{"code":"not_found","message":"not found"}}


def main():
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
