import json
import os
import urllib.error
import urllib.request

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
RESET = {
    "teams": [{"team_id": "t1", "token": "team1"}, {"team_id": "t2", "token": "team2"}],
    "deployments": [
        {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]},
        {"deployment_id": "d2", "team_id": "t2", "criticality": 2, "windows": [0, 3]},
    ],
    "feed_token": "feed", "scanner_token": "scanner", "ops_token": "ops",
}


def request(method, path, body=None, token=None, key=None):
    headers = {}
    data = None if body is None else json.dumps(body).encode()
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    if key is not None:
        headers["Idempotency-Key"] = key
    req = urllib.request.Request(BASE_URL + path, data=data, headers=headers, method=method)
    try:
        response = urllib.request.urlopen(req, timeout=2)
        return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def call(method, path, body=None, token=None, key=None):
    status, raw = request(method, path, body, token, key)
    value = json.loads(raw) if raw else None
    return status, value


def reset():
    status, _ = request("POST", "/_test/reset", RESET)
    assert status == 204


def release(package="libz", version="1.0.0", day=0, key="r1", ecosystem=None):
    body = {"package": package, "version": version, "day": day}
    if ecosystem is not None:
        body["ecosystem"] = ecosystem
    return call("POST", "/releases", body, "feed", key)


def advisory(aid="A1", package="libz", ranges=None, severity=75, likelihood=120, day=0,
             key="a1", ecosystem=None):
    body = {
        "advisory_id": aid, "package": package,
        "ranges": ranges or [{"introduced": None, "fixed": None}],
        "severity": severity, "likelihood": likelihood, "day": day,
    }
    if ecosystem is not None:
        body["ecosystem"] = ecosystem
    return call("POST", "/advisories", body, "feed", key)


def scan(packages, day=1, deployment="d1", key="s1"):
    return call("POST", f"/deployments/{deployment}/scans",
                {"day": day, "packages": packages}, "scanner", key)
