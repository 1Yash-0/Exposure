import unittest

from common import RESET, advisory, call, release, request, reset, scan


class YankAndFreezeTests(unittest.TestCase):
    def setUp(self):
        reset()
        release("libz", "1.0.0")
        release("libz", "2.0.0", key="r2")
        advisory("A1", ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"}])
        scan([{"package": "libz", "version": "1.0.0"}])

    def test_yank_returns_released_spelling_and_blocks_upgrade(self):
        self.assertEqual(call("POST", "/yanks", {"package": "libz", "version": "2.0.0",
                                                    "day": 2}, "feed", "y1")[0], 200)
        body = call("POST", "/yanks", {"package": "libz", "version": "2.0.0",
                                        "day": 3}, "feed", "y2")
        self.assertEqual(body[0], 409)
        plan = call("POST", "/plans", {"day": 7, "slots": 2}, "ops", "p1")
        self.assertEqual(plan[0], 201)
        self.assertEqual(plan[1]["plan"]["upgrades"], [])

    def test_yank_unknown_version_validation_and_idempotency(self):
        base = {"package": "libz", "version": "nope", "day": 2}
        self.assertEqual(call("POST", "/yanks", base, "feed", "bad")[0], 422)
        self.assertEqual(call("POST", "/yanks", {"package": "libz", "version": "3.0.0",
                                                    "day": 2}, "feed", "unknown")[0], 409)
        self.assertEqual(call("POST", "/yanks", {"package": "libz", "version": "2.0.0",
                                                    "day": 2}, "feed", "y")[0], 200)
        self.assertEqual(call("POST", "/yanks", {"package": "libz", "version": "2.0.0",
                                                    "day": 2}, "feed", "y")[0], 200)

    def test_freeze_suppresses_upgrade_on_each_inclusive_day(self):
        status, result = call("POST", "/freezes", {"deployment_id": "d1", "from": 7,
                                                     "until": 14, "day": 2}, "team1", "f1")
        self.assertEqual(status, 201)
        self.assertEqual(result["freeze"], {"deployment_id": "d1", "from": 7,
                                             "until": 14, "day": 2})
        self.assertEqual(call("POST", "/plans", {"day": 7, "slots": 1}, "ops", "p7")[1]
                         ["plan"]["upgrades"], [])
        self.assertEqual(call("POST", "/plans", {"day": 14, "slots": 1}, "ops", "p14")[1]
                         ["plan"]["upgrades"], [])
        self.assertEqual(len(call("POST", "/plans", {"day": 21, "slots": 1}, "ops", "p21")
                              [1]["plan"]["upgrades"]), 1)

    def test_freeze_owner_permissions_and_invalid_ranges(self):
        self.assertEqual(call("POST", "/freezes", {"deployment_id": "d2", "from": 2,
                                                     "until": 3, "day": 1}, "team1", "f")[0], 404)
        self.assertEqual(call("POST", "/freezes", {"deployment_id": "no", "from": 2,
                                                     "until": 3, "day": 1}, "ops", "f2")[0], 404)
        invalid_ranges = [(3, 2, 1), (1, 2, 2), (True, 3, 1), (1, 1, -1)]
        for index, (start, end, day) in enumerate(invalid_ranges):
            self.assertEqual(call("POST", "/freezes", {"deployment_id": "d1", "from": start,
                                                         "until": end, "day": day}, "ops",
                                  "bad-freeze-" + str(index))[0], 422)

    def test_plan_slots_are_shared_by_same_ecosystem_package_version(self):
        release("shared", "1.0.0", day=1, ecosystem="wren", key="w1")
        release("shared", "2.0.0", day=1, ecosystem="wren", key="w2")
        advisory("W", "shared", [{"introduced": "1.0.0", "fixed": "2.0.0"}],
                 ecosystem="wren", day=1, key="w-advisory")
        scan([{"ecosystem": "wren", "package": "shared", "version": "1.0.0"}], day=2,
             deployment="d1", key="w-scan-d1")
        scan([{"ecosystem": "wren", "package": "shared", "version": "1.0.0"}], day=2,
             deployment="d2", key="w-scan-d2")
        result = call("POST", "/plans", {"day": 7, "slots": 1}, "ops", "p")
        self.assertEqual(result[0], 201)
        upgrades = result[1]["plan"]["upgrades"]
        self.assertEqual(len(upgrades), 2)
        self.assertEqual({(x["ecosystem"], x["package"], x["version"]) for x in upgrades},
                         {("wren", "shared", "2.0.0")})


class StageTransferTests(unittest.TestCase):
    def setUp(self):
        reset()

    def test_stage1_export_import_keeps_plain_state_and_clock(self):
        release("plain", "1.0.0")
        advisory("A1", "plain", [{"introduced": "1.0.0", "fixed": None}])
        scan([{"package": "plain", "version": "1.0.0"}])
        status, document = call("GET", "/_test/export")
        self.assertEqual(status, 200)
        self.assertEqual(call("POST", "/_test/reset", RESET)[0], 204)
        self.assertEqual(call("POST", "/_test/import", document)[0], 204)
        self.assertEqual(call("GET", "/deployments/d1", token="ops")[1]["deployment"]["packages"],
                         [{"ecosystem": "plain", "package": "plain", "version": "1.0.0"}])
        self.assertEqual(call("GET", "/exposures", token="ops")[1]["exposures"][0]["ecosystem"],
                         "plain")
        self.assertEqual(call("POST", "/releases", {"package": "later", "version": "1.0.0",
                                                       "day": 1}, "feed", "after")[0], 201)

    def test_invalid_import_changes_nothing(self):
        release("x", "1.0.0")
        self.assertEqual(call("POST", "/_test/import", {"not": "export"})[0], 422)
        self.assertEqual(call("GET", "/deployments/d1", token="ops")[0], 200)
        self.assertEqual(release("x", "1.0.0", day=1, key="dup")[0], 409)


if __name__ == "__main__":
    unittest.main()
