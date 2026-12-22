import unittest

from common import RESET, call, request, reset


class RuntimeAndAuthTests(unittest.TestCase):
    def setUp(self):
        reset()

    def test_health_probe(self):
        self.assertEqual(call("GET", "/health"), (200, {"status": "ok"}))

    def test_reset_and_export_round_trip(self):
        status, document = call("GET", "/_test/export")
        self.assertEqual(status, 200)
        self.assertEqual(request("POST", "/_test/import", document)[0], 204)

    def test_bad_reset_is_atomic(self):
        invalid = dict(RESET, extra=True)
        self.assertEqual(call("POST", "/_test/reset", invalid)[0], 422)
        self.assertEqual(call("GET", "/deployments/d1", token="ops")[0], 200)

    def test_bad_import_is_atomic(self):
        self.assertEqual(call("POST", "/_test/import", {"bad": 1})[0], 422)
        self.assertEqual(call("GET", "/deployments/d1", token="ops")[0], 200)

    def test_reset_rejects_invalid_topology_and_wrong_types(self):
        candidates = [
            dict(RESET, deployments=[dict(RESET["deployments"][0], team_id="absent")]),
            dict(RESET, teams=[dict(RESET["teams"][0], token="")]),
            dict(RESET, deployments=[dict(RESET["deployments"][0], criticality=True)]),
            dict(RESET, deployments=[dict(RESET["deployments"][0], windows=[0, 0])]),
            dict(RESET, deployments=[dict(RESET["deployments"][0], windows=[])]),
            dict(RESET, deployments=[dict(RESET["deployments"][0], windows=[7])]),
        ]
        for candidate in candidates:
            self.assertEqual(call("POST", "/_test/reset", candidate)[0], 422)

    def test_authentication_and_permissions(self):
        self.assertEqual(call("GET", "/summary")[0], 401)
        self.assertEqual(call("GET", "/summary", token="unknown")[0], 401)
        self.assertEqual(call("GET", "/summary", token="feed")[0], 403)
        self.assertEqual(call("POST", "/releases", {}, token="ops", key="x")[0], 403)

    def test_team_visibility_and_ops_access(self):
        self.assertEqual(call("GET", "/deployments/d2", token="team1")[0], 404)
        self.assertEqual(call("GET", "/deployments/d2", token="ops")[0], 200)

    def test_unknown_path_method_and_slash_are_not_success(self):
        for method, path in [("GET", "/missing"), ("GET", "/deployments/d1/extra"),
                             ("GET", "/deployments/d1/"), ("POST", "/summary")]:
            with self.subTest(method=method, path=path):
                status, _ = request(method, path, token="ops")
                self.assertIn(status, (404, 405))
                self.assertNotEqual(status, 500)

    def test_unknown_path_id(self):
        self.assertEqual(call("GET", "/deployments/nope", token="ops")[0], 404)
        self.assertEqual(call("GET", "/advisories/nope", token="ops")[0], 404)

    def test_team_token_rotation_and_reuse(self):
        status, body = call("POST", "/tokens", {"team_id": "t1", "token": "team-new", "day": 1},
                            "ops", "tok1")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"token": {"team_id": "t1", "day": 1}})
        self.assertEqual(call("GET", "/deployments/d1", token="team1")[0], 401)
        self.assertEqual(call("GET", "/deployments/d1", token="team-new")[0], 200)

    def test_token_endpoint_rejects_unknown_team_and_reused_token(self):
        self.assertEqual(call("POST", "/tokens", {"team_id": "bad", "token": "new", "day": 1},
                              "ops", "k1")[0], 404)
        self.assertEqual(call("POST", "/tokens", {"team_id": "t1", "token": "feed", "day": 1},
                              "ops", "k2")[0], 409)

    def test_token_body_requires_exact_target_and_day(self):
        base = {"team_id": "t1", "token": "fresh", "day": 1}
        self.assertEqual(call("POST", "/tokens", dict(base, extra=1), "ops", "k")[0], 422)
        self.assertEqual(call("POST", "/tokens", {"role": "feed", "token": "fresh", "day": 1},
                              "ops", "k2")[0], 200)
        self.assertEqual(call("POST", "/tokens", {"role": "scanner", "token": "fresh2", "day": 2},
                              "ops", "k3")[0], 200)


class ValidationAndRoutingTests(unittest.TestCase):
    def setUp(self):
        reset()

    def test_release_versions_and_package_names(self):
        for index, version in enumerate(["01.2.3", "1.2", "1.2.3x", "1.1234567890.0", None]):
            with self.subTest(version=version):
                self.assertEqual(call("POST", "/releases", {"package": "libz", "version": version,
                                                              "day": 0}, "feed",
                                 "bad-version-" + str(index))[0], 422)
        for index, package in enumerate(["Upper", "x_", "-x", "a" * 65]):
            self.assertEqual(call("POST", "/releases", {"package": package, "version": "1.0.0",
                                                          "day": 0}, "feed",
                             "bad-package-" + str(index))[0], 422)

    def test_strict_integer_types_and_extra_fields(self):
        for index, day in enumerate([True, 1.0, "1", -1]):
            self.assertEqual(call("POST", "/releases", {"package": "libz", "version": "1.0.0",
                                                          "day": day}, "feed",
                             "bad-day-" + str(index))[0], 422)
        self.assertEqual(call("POST", "/releases", {"package": "libz", "version": "1.0.0",
                                                      "day": 0, "extra": 1}, "feed", "extra")[0], 422)
        self.assertEqual(call("POST", "/releases", None, "feed", "null-body")[0], 422)

    def test_idempotency_key_validation_and_path_scope(self):
        body = {"package": "libz", "version": "1.0.0", "day": 0}
        self.assertEqual(call("POST", "/releases", body, "feed")[0], 422)
        self.assertEqual(call("POST", "/releases", body, "feed", "")[0], 422)
        self.assertEqual(call("POST", "/releases", body, "feed", "k" * 201)[0], 422)
        self.assertEqual(call("POST", "/releases", body, "feed", "same")[0], 201)
        other_body = {"advisory_id": "A", "package": "libz", "ranges": [
            {"introduced": None, "fixed": None}], "severity": 1, "likelihood": 1, "day": 0}
        self.assertEqual(call("POST", "/advisories", other_body, "feed", "same")[0], 409)

    def test_request_check_order_auth_path_body(self):
        self.assertEqual(call("GET", "/deployments/no-such", token="bad")[0], 401)
        self.assertEqual(call("GET", "/deployments/no-such", token="feed")[0], 403)
        self.assertEqual(call("POST", "/deployments/no-such/scans", {}, "scanner", "k")[0], 404)


if __name__ == "__main__":
    unittest.main()
