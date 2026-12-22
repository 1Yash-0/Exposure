import os
import unittest

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

from common import BASE_URL, advisory, call, release, reset, scan


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        reset()
        release("libz", "1.0.0")
        advisory("A1", ranges=[{"introduced": "1.0.0", "fixed": None}], severity=90)
        scan([{"package": "libz", "version": "1.0.0"}])
        self.page = self.browser.new_page()
        self.page.goto(BASE_URL + "/dashboard")

    def tearDown(self):
        self.page.close()

    def test_dashboard_initial_state_and_wrong_token(self):
        self.assertEqual(self.page.get_by_test_id("summary-day").count(), 0)
        self.assertEqual(self.page.locator("[data-testid^='exposure-']").count(), 0)
        self.page.get_by_test_id("dashboard-token").fill("wrong")
        self.page.get_by_test_id("dashboard-open").click()
        self.page.get_by_test_id("dashboard-error").wait_for(state="visible")
        self.assertFalse(self.page.get_by_test_id("summary-day").is_visible())
        self.assertFalse(self.page.get_by_test_id("exposures").is_visible())

    def test_dashboard_loads_summary_and_exposure_fields(self):
        token = self.page.get_by_test_id("dashboard-token")
        token.fill("ops")
        self.page.get_by_test_id("dashboard-open").click()
        self.page.get_by_test_id("summary-day").wait_for(state="visible")
        for name in ["summary-day", "summary-open-exposures", "summary-overdue",
                     "summary-exploited-open", "summary-risk"]:
            self.assertRegex(self.page.get_by_test_id(name).inner_text().strip(), r"^\d+$")
        select = self.page.get_by_test_id("exposures-ecosystem")
        self.assertEqual(select.locator("option").count(), 5)
        self.assertEqual(self.page.get_by_test_id("exposure-d1/A1").count(), 1)
        for suffix in ["package", "version", "due", "state"]:
            self.assertTrue(self.page.get_by_test_id("exposure-d1/A1-" + suffix).is_visible())
        select.select_option("wren")
        self.assertEqual(self.page.get_by_test_id("exposures").locator("[data-testid^='exposure-']")
                         .count(), 0)
        self.page.get_by_test_id("dashboard-refresh").click()
        self.assertTrue(token.is_visible())


if __name__ == "__main__":
    unittest.main()
