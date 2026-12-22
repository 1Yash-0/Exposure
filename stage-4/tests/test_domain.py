import unittest

from common import advisory, call, release, reset, scan


class FeedTests(unittest.TestCase):
    def setUp(self):
        reset()

    def test_release_create_and_duplicate(self):
        self.assertEqual(release()[0], 201)
        self.assertEqual(release(key="r2")[0], 409)

    def test_advisory_create_get_exploit(self):
        status, created = advisory()
        self.assertEqual(status, 201)
        self.assertIsNone(created["advisory"]["exploited_day"])
        self.assertEqual(call("GET", "/advisories/A1", token="ops")[0], 200)
        status, flagged = call("POST", "/advisories/A1/exploited", {"day": 2}, "feed", "e1")
        self.assertEqual(status, 200)
        self.assertEqual(flagged["advisory"]["exploited_day"], 2)
        self.assertEqual(call("POST", "/advisories/A1/exploited", {"day": 3}, "feed", "e2")[0], 409)

    def test_advisory_validation(self):
        base = {"advisory_id": "A1", "package": "x", "ranges": [
            {"introduced": None, "fixed": None}], "severity": 0, "likelihood": 1000, "day": 0}
        self.assertEqual(call("POST", "/advisories", base, "feed", "a")[0], 201)
        self.assertEqual(call("POST", "/advisories", base, "feed", "b")[0], 409)
        invalid_ranges = [[], [{"introduced": "2.0.0", "fixed": "1.0.0"}],
                          [{"introduced": None, "fixed": None, "extra": 1}], [None]]
        for index, ranges in enumerate(invalid_ranges):
            candidate = dict(base, advisory_id="A" + str(index), ranges=ranges)
            self.assertEqual(call("POST", "/advisories", candidate, "feed",
                                  "bad-range-" + str(index))[0], 422)

    def test_advisory_severity_likelihood_and_range_count_bounds(self):
        base = {"advisory_id": "B", "package": "x", "ranges": [
            {"introduced": None, "fixed": None}], "severity": 50, "likelihood": 500, "day": 0}
        cases = [("severity", -1), ("severity", 101), ("severity", True),
                 ("likelihood", -1), ("likelihood", 1001), ("likelihood", 1.2),
                 ("ranges", [{"introduced": None, "fixed": None}] * 11)]
        for number, (field, value) in enumerate(cases):
            candidate = dict(base, advisory_id="B" + str(number), **{field: value})
            self.assertEqual(call("POST", "/advisories", candidate, "feed",
                                  "bad-field-" + str(number))[0], 422)


class ScansAndExposureTests(unittest.TestCase):
    def setUp(self):
        reset()
        release("libz", "1.0.0")
        release("libz", "1.2.0", key="r2")
        advisory("A1", ranges=[{"introduced": "1.0.0", "fixed": "1.2.0"}])

    def test_scan_replaces_packages_and_deployment_read_shape(self):
        self.assertEqual(scan([{"package": "libz", "version": "1.0.0"}])[0], 200)
        status, result = call("GET", "/deployments/d1", token="team1")
        self.assertEqual(status, 200)
        deployment = result["deployment"]
        self.assertEqual(deployment["packages"], [{"ecosystem": "plain", "package": "libz",
                                                    "version": "1.0.0"}])
        self.assertEqual(deployment["last_scan_day"], 1)
        self.assertEqual(scan([], day=2, key="s2")[0], 200)
        self.assertEqual(call("GET", "/deployments/d1", token="ops")[1]["deployment"]["packages"], [])

    def test_scan_rejects_duplicate_or_unknown_release_atomically(self):
        duplicate = [{"package": "libz", "version": "1.0.0"}] * 2
        self.assertEqual(scan(duplicate)[0], 422)
        self.assertEqual(scan([{"package": "libz", "version": "2.0.0"}], key="s2")[0], 409)
        self.assertEqual(call("GET", "/deployments/d1", token="ops")[1]["deployment"]["packages"], [])

    def test_scan_body_rejects_extra_and_wrong_fields(self):
        for index, packages in enumerate([None, {}, [{"package": "libz", "version": "1.0.0",
                                                       "extra": 1}], [{"package": "libz"}],
                                          [{"package": [], "version": "1.0.0"}]]):
            self.assertEqual(call("POST", "/deployments/d1/scans", {"day": 1, "packages": packages},
                                  "scanner", "bad-scan-" + str(index))[0], 422)

    def test_scan_package_order_is_lexical(self):
        release("beta", "1.0.0", key="rb")
        release("alpha", "1.0.0", key="ra")
        scan([{"package": "beta", "version": "1.0.0"},
              {"package": "alpha", "version": "1.0.0"}])
        packages = call("GET", "/deployments/d1", token="ops")[1]["deployment"]["packages"]
        self.assertEqual([p["package"] for p in packages], ["alpha", "beta"])
        self.assertEqual([p["ecosystem"] for p in packages], ["plain", "plain"])

    def test_exposure_opens_closes_and_reopens(self):
        scan([{"package": "libz", "version": "1.0.0"}])
        status, result = call("GET", "/exposures", token="ops")
        self.assertEqual(status, 200)
        exposure = result["exposures"][0]
        self.assertEqual((exposure["opened_day"], exposure["fix_by"], exposure["version"]), (1, 31, "1.0.0"))
        self.assertFalse(exposure["overdue"])
        self.assertEqual(scan([{"package": "libz", "version": "1.2.0"}], day=2, key="s2")[0], 200)
        self.assertEqual(call("GET", "/exposures", token="ops")[1]["exposures"], [])
        scan([{"package": "libz", "version": "1.0.0"}], day=3, key="s3")
        self.assertEqual(call("GET", "/exposures", token="ops")[1]["exposures"][0]["opened_day"], 3)

    def test_publication_opens_exposure_for_existing_scan(self):
        scan([{"package": "libz", "version": "1.0.0"}])
        advisory("A2", ranges=[{"introduced": "1.0.0", "fixed": None}], day=2, key="a2")
        values = call("GET", "/exposures", token="team1")[1]["exposures"]
        self.assertIn("A2", [item["advisory_id"] for item in values])

    def test_team_exposure_scope_and_query_validation(self):
        scan([{"package": "libz", "version": "1.0.0"}])
        scan([{"package": "libz", "version": "1.0.0"}], deployment="d2", key="s2")
        self.assertEqual(len(call("GET", "/exposures", token="team1")[1]["exposures"]), 1)
        self.assertEqual(call("GET", "/exposures?deployment_id=d2", token="team1")[0], 404)
        for query in ["limit=0", "limit=501", "limit=x", "limit=", "after=bad", "unknown=x"]:
            self.assertEqual(call("GET", "/exposures?" + query, token="ops")[0], 422)
        self.assertEqual(call("GET", "/exposures?limit=1", token="ops")[0], 200)

    def test_deployment_changes_and_windows(self):
        change = {"day": 2, "criticality": 5}
        status, result = call("POST", "/deployments/d1/changes", change, "ops", "c1")
        self.assertEqual(status, 200)
        self.assertEqual(result["deployment"]["criticality"], 5)
        self.assertEqual(call("POST", "/deployments/d1/changes", {"day": 3}, "ops", "c2")[0], 422)
        invalid_windows = {"day": 3, "windows": [7]}
        self.assertEqual(call("POST", "/deployments/d1/changes", invalid_windows, "ops", "c3")[0], 422)

    def test_exposure_limits_and_paging_order(self):
        scan([{"package": "libz", "version": "1.0.0"}])
        advisory("A2", ranges=[{"introduced": "1.0.0", "fixed": "1.2.0"}], day=1, key="A2")
        result = call("GET", "/exposures?limit=1", token="ops")[1]
        self.assertTrue(result["has_more"])
        self.assertEqual([x["advisory_id"] for x in result["exposures"]], ["A1"])
        next_page = call("GET", "/exposures?limit=1&after=d1%2FA1", token="ops")[1]
        self.assertEqual([x["advisory_id"] for x in next_page["exposures"]], ["A2"])
        self.assertFalse(next_page["has_more"])


class PlanningAndSummaryTests(unittest.TestCase):
    def setUp(self):
        reset()

    def test_plan_respects_windows_slots_versions_and_does_not_change_scan(self):
        release("x", "1.0.0")
        release("x", "1.2.0", key="r2")
        advisory("A", "x", [{"introduced": "1.0.0", "fixed": "1.2.0"}])
        scan([{"package": "x", "version": "1.0.0"}])
        status, result = call("POST", "/plans", {"day": 1, "slots": 1}, "ops", "p1")
        self.assertEqual(status, 201)
        self.assertEqual(len(result["plan"]["upgrades"]), 0)
        self.assertEqual(call("POST", "/plans", {"day": 7, "slots": 0}, "ops", "p2")[0], 201)
        status, result = call("POST", "/plans", {"day": 7, "slots": 1}, "ops", "p3")
        self.assertEqual(status, 409)
        self.assertEqual(call("GET", "/deployments/d1", token="ops")[1]["deployment"]["packages"],
                         [{"ecosystem": "plain", "package": "x", "version": "1.0.0"}])

    def test_plan_validation_and_plan_duplicate(self):
        for index, slots in enumerate([-1, 1001, True, 1.2]):
            self.assertEqual(call("POST", "/plans", {"day": 1, "slots": slots}, "ops",
                                  "bad-slots-" + str(index))[0], 422)
        self.assertEqual(call("POST", "/plans", {"day": 1, "slots": 0}, "ops", "p1")[0], 201)
        self.assertEqual(call("POST", "/plans", {"day": 1, "slots": 0}, "ops", "p2")[0], 409)

    def test_stale_day_and_retry_precedence(self):
        first = call("POST", "/releases", {"package": "z", "version": "1.0.0", "day": 5}, "feed", "t")
        self.assertEqual(first[0], 201)
        self.assertEqual(call("POST", "/releases", {"package": "x", "version": "1.0.0", "day": 10},
                              "feed", "r")[0], 201)
        retry = call("POST", "/releases", {"package": "z", "version": "1.0.0", "day": 5}, "feed", "t")
        self.assertEqual(first, retry)
        self.assertEqual(retry[0], 201)
        stale = {"package": "y", "version": "1.0.0", "day": 9}
        self.assertEqual(call("POST", "/releases", stale, "feed", "s")[0], 409)
        self.assertEqual(call("POST", "/releases", stale, "feed", "s")[0], 409)

    def test_summary_empty_and_exposure_weight_components(self):
        summary = call("GET", "/summary", token="ops")[1]
        self.assertEqual(summary, {"day": 0, "open_exposures": 0, "overdue": 0,
                                  "exploited_open": 0, "risk": 0})
        release("x", "1.0.0")
        advisory("A", "x", [{"introduced": None, "fixed": None}], severity=90)
        scan([{"package": "x", "version": "1.0.0"}])
        self.assertEqual(call("GET", "/summary", token="ops")[1]["risk"], 270)

    def test_exploit_and_overdue_affect_summary_weight(self):
        release("x", "1.0.0")
        advisory("A", "x", [{"introduced": None, "fixed": None}], severity=90)
        scan([{"package": "x", "version": "1.0.0"}])
        call("POST", "/advisories/A/exploited", {"day": 2}, "feed", "e")
        self.assertEqual(call("GET", "/summary", token="ops")[1]["exploited_open"], 1)
        self.assertEqual(call("GET", "/summary", token="ops")[1]["risk"], 2700)

    def test_plan_has_one_upgrade_per_deployment_package(self):
        release("x", "1.0.0")
        release("x", "2.0.0", key="r2")
        advisory("A", "x", [{"introduced": None, "fixed": "2.0.0"}])
        advisory("B", "x", [{"introduced": None, "fixed": "2.0.0"}], key="b")
        scan([{"package": "x", "version": "1.0.0"}])
        status, body = call("POST", "/plans", {"day": 7, "slots": 10}, "ops", "p")
        self.assertEqual(status, 201)
        upgrades = body["plan"]["upgrades"]
        pairs = [(x["deployment_id"], x["package"]) for x in upgrades]
        self.assertEqual(len(pairs), len(set(pairs)))
        self.assertLessEqual(len(upgrades), 10)


if __name__ == "__main__":
    unittest.main()
