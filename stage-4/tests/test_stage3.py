import unittest

from common import RESET, advisory, call, release, reset, scan


class DependencyTests(unittest.TestCase):
    def setUp(self):
        reset()
        release("libz", "1.0.0", key="lib-old")
        release("libz", "1.1.0", key="lib-fix")
        release("api", "1.0.0", key="api-old")
        release("api", "2.0.0", key="api-fix")

    def test_release_requires_defaults_empty_and_is_returned(self):
        status, body = release("worker", "1.0.0", key="worker")
        self.assertEqual(status, 201)
        self.assertEqual(body["release"]["requires"], [])

    def test_release_requirements_are_preserved(self):
        req = [{"package": "libz", "range": {"introduced": "1.0.0", "fixed": "1.1.0"}}]
        status, body = call("POST", "/releases", {"package": "api", "version": "3.0.0",
                           "day": 1, "requires": req}, "feed", "api-with-requires")
        self.assertEqual(status, 201)
        self.assertEqual(body["release"]["requires"], req)

    def test_requirement_validation(self):
        good = {"package": "api", "version": "3.0.0", "day": 1}
        bad_values = [None, {}, ["libz"], [{"package": "api", "range": {"introduced": None,
                                                                         "fixed": None}}],
                      [{"package": "libz", "range": {"introduced": "2.0.0", "fixed": "1.0.0"}}],
                      [{"package": "x", "range": {"introduced": None, "fixed": None}},
                       {"package": "x", "range": {"introduced": None, "fixed": None}}],
                      [{"package": "x", "range": {"introduced": None, "fixed": None}}] * 11]
        for index, requires in enumerate(bad_values):
            body = dict(good, requires=requires)
            self.assertEqual(call("POST", "/releases", body, "feed", "bad-requires-" + str(index))[0],
                             422, repr(requires))

    def test_requirement_range_versions_use_ecosystem_order(self):
        status = call("POST", "/releases", {"ecosystem": "heron", "package": "api",
                      "version": "1.0", "day": 1, "requires": [{"package": "libz",
                      "range": {"introduced": "1.0rc1", "fixed": "1.0.post1"}}]},
                      "feed", "heron-requires")[0]
        self.assertEqual(status, 201)

    def test_via_reports_each_reaching_top_level_package_once(self):
        release("worker", "1.0.0", key="worker-old")
        release("worker", "2.0.0", key="worker-new")
        release("api", "3.0.0", day=1, key="api-requires")
        release("worker", "3.0.0", day=1, key="worker-requires")
        req = [{"package": "libz", "range": {"introduced": None, "fixed": None}}]
        call("POST", "/releases", {"package": "api", "version": "4.0.0", "day": 1,
             "requires": req}, "feed", "api-link")
        call("POST", "/releases", {"package": "worker", "version": "4.0.0", "day": 1,
             "requires": req}, "feed", "worker-link")
        advisory("V", ranges=[{"introduced": None, "fixed": None}], day=1)
        scan([{"package": "libz", "version": "1.0.0"}, {"package": "api", "version": "4.0.0"},
              {"package": "worker", "version": "4.0.0"}])
        rows = call("GET", "/exposures", token="ops")[1]["exposures"]
        self.assertEqual(rows[0]["via"], ["api", "worker"])

    def test_unreached_package_has_empty_via(self):
        release("orphan", "1.0.0", key="orphan")
        advisory("orphan-adv", "orphan")
        scan([])
        rows = call("GET", "/exposures", token="ops")[1]["exposures"]
        self.assertEqual(rows, [])


class HistoryTests(unittest.TestCase):
    def setUp(self):
        reset()
        release("libz", "1.0.0")
        release("libz", "2.0.0", day=0, key="r2")
        advisory("A1", ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"}], day=0)
        scan([{"package": "libz", "version": "1.0.0"}], day=1)
        call("POST", "/deployments/d1/changes", {"day": 2, "criticality": 5,
             "windows": [1, 2]}, "ops", "change")
        call("POST", "/advisories/A1/exploited", {"day": 3}, "feed", "exploit")
        scan([{"package": "libz", "version": "2.0.0"}], day=5, key="fixed-scan")

    def test_exposures_as_of_show_version_state_and_via_then(self):
        past = call("GET", "/exposures?as_of=2", token="ops")[1]["exposures"]
        self.assertEqual(len(past), 1)
        self.assertEqual(past[0]["version"], "1.0.0")
        self.assertFalse(past[0]["exploited"])
        self.assertEqual(past[0]["via"], ["libz"])
        current = call("GET", "/exposures", token="ops")[1]["exposures"]
        self.assertEqual(current, [])

    def test_summary_as_of_uses_historical_weights_and_exploit(self):
        day2 = call("GET", "/summary?as_of=2", token="ops")[1]
        self.assertEqual(day2["day"], 2)
        self.assertEqual(day2["open_exposures"], 1)
        self.assertEqual(day2["risk"], 5 * 75)
        day3 = call("GET", "/summary?as_of=3", token="ops")[1]
        self.assertEqual(day3["exploited_open"], 1)
        self.assertEqual(day3["risk"], 5 * 75 * 10)

    def test_deployment_as_of_returns_criticality_windows_and_scan(self):
        old = call("GET", "/deployments/d1?as_of=1", token="ops")[1]["deployment"]
        self.assertEqual((old["criticality"], old["windows"], old["last_scan_day"]), (3, [0, 3], 1))
        later = call("GET", "/deployments/d1?as_of=3", token="ops")[1]["deployment"]
        self.assertEqual((later["criticality"], later["windows"], later["last_scan_day"]), (5, [1, 2], 1))
        self.assertEqual(later["packages"][0]["version"], "1.0.0")

    def test_as_of_validation_and_query_order(self):
        for value in ["", "-1", "1.0", "abc", "99"]:
            self.assertEqual(call("GET", "/summary?as_of=" + value, token="ops")[0], 422, value)
        self.assertEqual(call("GET", "/exposures?limit=0&as_of=x", token="ops")[0], 422)
        self.assertEqual(call("GET", "/exposures?after=bad&as_of=x", token="ops")[0], 422)
        self.assertEqual(call("GET", "/exposures?as_of=2&limit=1", token="ops")[0], 200)

    def test_as_of_exposures_keep_other_filters_and_paging(self):
        release("extra", "1.0.0", day=5, key="extra")
        advisory("A2", "extra", day=5, key="a2")
        scan([{"package": "libz", "version": "1.0.0"}, {"package": "extra", "version": "1.0.0"}],
             day=5, key="more")
        page = call("GET", "/exposures?as_of=5&limit=1&deployment_id=d1&ecosystem=plain",
                    token="ops")[1]
        self.assertEqual(len(page["exposures"]), 1)
        self.assertTrue(page["has_more"])


class Stage3PlanningAndImportTests(unittest.TestCase):
    def setUp(self):
        reset()

    def test_stage2_import_defaults_requires_and_keeps_completed_retry(self):
        release("x", "1.0.0")
        previous = call("POST", "/releases", {"package": "saved", "version": "1.0.0", "day": 0},
                        "feed", "saved")
        document = call("GET", "/_test/export")[1]
        call("POST", "/_test/reset", RESET)
        self.assertEqual(call("POST", "/_test/import", document)[0], 204)
        retry = call("POST", "/releases", {"package": "saved", "version": "1.0.0", "day": 0},
                     "feed", "saved")
        self.assertEqual(retry, previous)
        self.assertEqual(release("later", "1.0.0", day=1, key="later")[0], 201)

    def test_stage2_import_as_of_cannot_precede_imported_high_day(self):
        release("x", "1.0.0", day=5)
        document = call("GET", "/_test/export")[1]
        call("POST", "/_test/reset", RESET)
        call("POST", "/_test/import", document)
        self.assertEqual(call("GET", "/summary?as_of=4", token="ops")[0], 422)
        self.assertEqual(call("GET", "/summary?as_of=5", token="ops")[0], 200)

    def test_multi_package_upgrade_requires_hold_after_upgrades_together(self):
        for index, version in enumerate(["1.0.0", "1.1.0", "2.0.0"]):
            release("libz", version, key="l" + str(index))
        old_requirement = [{"package": "libz", "range": {"introduced": None,
                                                              "fixed": "1.1.0"}}]
        for package, prefix in [("api", "a"), ("worker", "w")]:
            for index, version in enumerate(["1.0.0", "2.0.0"]):
                call("POST", "/releases", {"package": package, "version": version, "day": 0,
                     "requires": old_requirement}, "feed", prefix + str(index))
        call("POST", "/releases", {"package": "api", "version": "3.0.0", "day": 1,
             "requires": [{"package": "libz", "range": {"introduced": "1.1.0", "fixed": None}}]},
             "feed", "api3")
        call("POST", "/releases", {"package": "worker", "version": "3.0.0", "day": 1,
             "requires": [{"package": "libz", "range": {"introduced": "1.1.0", "fixed": "2.0.0"}}]},
             "feed", "worker3")
        advisory("A", ranges=[{"introduced": None, "fixed": "1.1.0"}], day=1, key="plan-advisory")
        scan([{"package": p, "version": "1.0.0"} for p in ["libz", "api", "worker"]])
        plan = call("POST", "/plans", {"day": 7, "slots": 3}, "ops", "p")[1]["plan"]
        by_package = {row["package"]: row["version"] for row in plan["upgrades"]}
        self.assertEqual(by_package, {"libz": "1.1.0", "api": "3.0.0", "worker": "3.0.0"})

    def test_plan_does_not_break_requirement_of_non_upgraded_package(self):
        release("libz", "1.0.0", key="l1")
        release("libz", "2.0.0", key="l2")
        release("worker", "1.0.0", key="w1")
        call("POST", "/releases", {"package": "worker", "version": "2.0.0", "day": 1,
             "requires": [{"package": "libz", "range": {"introduced": "1.0.0", "fixed": "2.0.0"}}]},
             "feed", "w2")
        advisory("A", ranges=[{"introduced": None, "fixed": "2.0.0"}])
        scan([{"package": "libz", "version": "1.0.0"}, {"package": "worker", "version": "1.0.0"}])
        plan = call("POST", "/plans", {"day": 7, "slots": 1}, "ops", "plan")[1]["plan"]
        self.assertNotIn("libz", [row["package"] for row in plan["upgrades"]])


if __name__ == "__main__":
    unittest.main()
