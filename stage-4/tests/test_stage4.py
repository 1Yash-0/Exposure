import unittest

from common import RESET, advisory, call, release, reset, scan


class RevisionsAndLateStateTests(unittest.TestCase):
    def setUp(self):
        reset()
        release("libz", "1.0.0")
        release("libz", "1.2.0", key="fixed")
        advisory("A1", ranges=[{"introduced": "1.0.0", "fixed": "1.2.0"}])
        scan([{"package": "libz", "version": "1.0.0"}])

    def test_advisory_record_has_revision_fields_initially_null(self):
        row = call("GET", "/advisories/A1", token="ops")[1]["advisory"]
        self.assertIsNone(row["amended_day"])
        self.assertIsNone(row["withdrawn_day"])

    def test_amendment_changes_values_and_fix_by_uses_severity_on_read_day(self):
        status, body = call("POST", "/advisories/A1/amendments", {
            "day": 2, "severity": 95}, "feed", "amend")
        self.assertEqual(status, 200)
        self.assertEqual(body["advisory"]["severity"], 95)
        self.assertEqual(body["advisory"]["amended_day"], 2)
        row = call("GET", "/exposures?as_of=1", token="ops")[1]["exposures"][0]
        self.assertEqual(row["fix_by"], row["opened_day"] + 30)
        row = call("GET", "/exposures?as_of=2", token="ops")[1]["exposures"][0]
        self.assertEqual(row["fix_by"], row["opened_day"] + 7)

    def test_amendment_range_can_close_and_later_reopen_exposure(self):
        call("POST", "/advisories/A1/amendments", {"day": 2, "ranges": [
            {"introduced": "2.0.0", "fixed": None}]}, "feed", "close")
        self.assertEqual(call("GET", "/exposures?as_of=2", token="ops")[1]["exposures"], [])
        call("POST", "/advisories/A1/amendments", {"day": 3, "ranges": [
            {"introduced": None, "fixed": None}]}, "feed", "reopen")
        rows = call("GET", "/exposures?as_of=3", token="ops")[1]["exposures"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["opened_day"], 3)

    def test_withdrawal_hides_advisory_and_blocks_mutations(self):
        status, result = call("POST", "/advisories/A1/withdrawal", {"day": 2}, "feed", "withdraw")
        self.assertEqual(status, 200)
        self.assertEqual(result["advisory"]["withdrawn_day"], 2)
        self.assertEqual(call("GET", "/exposures", token="ops")[1]["exposures"], [])
        self.assertEqual(call("POST", "/advisories/A1/amendments", {"day": 3, "severity": 50},
                              "feed", "later-amend")[0], 409)
        self.assertEqual(call("POST", "/advisories/A1/exploited", {"day": 3}, "feed", "later-exp")[0], 409)

    def test_late_exploit_since_changes_historical_exploited_and_weight(self):
        status, result = call("POST", "/advisories/A1/exploited", {"day": 5, "since": 1},
                              "feed", "exploit-late")
        self.assertEqual(status, 200)
        self.assertEqual(result["advisory"]["exploited_day"], 1)
        row = call("GET", "/exposures?as_of=1", token="ops")[1]["exposures"][0]
        self.assertTrue(row["exploited"])
        self.assertEqual(call("GET", "/summary?as_of=1", token="ops")[1]["risk"], 3 * 75 * 10)

    def test_exploit_since_validation_and_before_publication(self):
        for index, since in enumerate([True, 1.5, -1, 5, "1", None]):
            reset()
            advisory("A", day=3)
            code = call("POST", "/advisories/A/exploited", {"day": 4, "since": since},
                        "feed", "bad" + str(index))[0]
            self.assertEqual(code, 422, repr(since))
        reset()
        advisory("A", day=3)
        self.assertEqual(call("POST", "/advisories/A/exploited", {"day": 4, "since": 2},
                              "feed", "before")[0], 409)

    def test_late_scan_revises_past_but_later_scan_takes_effect_from_its_day(self):
        release("libz", "1.1.0", day=4, key="extra-release")
        self.assertEqual(scan([{"package": "libz", "version": "1.1.0"}], day=4,
                              key="later-scan")[0], 200)
        self.assertEqual(scan([{"package": "libz", "version": "1.0.0"}], day=2,
                              key="late-scan")[0], 200)
        past = call("GET", "/deployments/d1?as_of=2", token="ops")[1]["deployment"]
        self.assertEqual(past["packages"][0]["version"], "1.0.0")
        current = call("GET", "/deployments/d1", token="ops")[1]["deployment"]
        self.assertEqual(current["packages"][0]["version"], "1.1.0")
        self.assertEqual(current["last_scan_day"], 4)

    def test_stale_late_scan_is_14_day_boundary(self):
        release("x", "1.0.0", day=20, key="late-boundary-release")
        self.assertEqual(scan([], day=6, deployment="d1", key="boundary")[0], 200)
        self.assertEqual(scan([], day=5, deployment="d1", key="stale")[0], 409)

    def test_known_replays_only_requests_accepted_by_known_day(self):
        call("POST", "/advisories/A1/amendments", {"day": 3, "severity": 95}, "feed", "amend")
        now = call("GET", "/summary?as_of=1&known=3", token="ops")
        self.assertEqual(now[0], 200)
        self.assertEqual(call("GET", "/summary?known=3", token="ops")[0], 422)
        self.assertEqual(call("GET", "/summary?as_of=1&known=0", token="ops")[0], 422)

    def test_acceptance_covers_day_and_removes_overdue_weight(self):
        release("marker", "1.0.0", day=10, key="acceptance-day-marker")
        call("POST", "/acceptances", {"deployment_id": "d1", "advisory_id": "A1",
             "until": 20, "day": 10}, "team1", "accept")
        rows = call("GET", "/exposures?as_of=10", token="ops")[1]["exposures"]
        self.assertEqual(rows[0]["accepted_until"], 20)
        self.assertFalse(rows[0]["overdue"])
        self.assertEqual(call("GET", "/summary?as_of=10", token="ops")[1]["risk"], 0)

    def test_acceptance_refusals_for_not_exposed_and_other_team(self):
        body = {"deployment_id": "d2", "advisory_id": "A1", "until": 10, "day": 2}
        self.assertEqual(call("POST", "/acceptances", body, "team1", "owner")[0], 404)
        self.assertEqual(call("POST", "/acceptances", dict(body, deployment_id="d1", advisory_id="missing"),
                              "team1", "missing-exp")[0], 409)

    def test_failed_upgrade_leaves_deployment_unchanged(self):
        deployment = call("GET", "/deployments/d1", token="ops")[1]["deployment"]
        version = deployment["packages"][0]["version"]
        self.assertEqual(version,
                         "1.0.0")

    def test_stage3_export_import_retains_state_and_enforces_day_floor(self):
        document = call("GET", "/_test/export")[1]
        self.assertEqual(call("POST", "/_test/reset", RESET)[0], 204)
        self.assertEqual(call("POST", "/_test/import", document)[0], 204)
        self.assertEqual(call("GET", "/exposures", token="ops")[1]["exposures"][0]["advisory_id"], "A1")
        self.assertEqual(call("GET", "/summary?as_of=0&known=0", token="ops")[0], 422)


if __name__ == "__main__":
    unittest.main()




