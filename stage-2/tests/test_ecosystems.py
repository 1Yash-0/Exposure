import unittest

from common import advisory, call, release, reset, scan


class EcosystemTests(unittest.TestCase):
    def setUp(self):
        reset()

    def test_ecosystems_are_part_of_package_identity_and_plain_is_default(self):
        self.assertEqual(release("libz", "1.0.0", key="p")[0], 201)
        self.assertEqual(release("libz", "1.0.0", ecosystem="wren", key="w")[0], 201)
        self.assertEqual(release("libz", "1.0.0", ecosystem="heron", key="h")[0], 201)
        self.assertEqual(advisory("W1", ecosystem="wren")[0], 201)
        self.assertEqual(scan([{"package": "libz", "version": "1.0.0", "ecosystem": "wren"}])[0], 200)
        rows = call("GET", "/exposures", token="ops")[1]["exposures"]
        self.assertEqual([(x["ecosystem"], x["package"]) for x in rows], [("wren", "libz")])

    def test_ecosystem_value_and_version_syntax_are_validated(self):
        for index, ecosystem in enumerate(["other", "", None, 1, True]):
            body = {"package": "x", "version": "1.0.0", "day": 0, "ecosystem": ecosystem}
            self.assertEqual(call("POST", "/releases", body, "feed",
                                  "bad-ecosystem-" + str(index))[0], 422)
        for ecosystem, versions in {
            "plain": ["1.0", "01.0.0", "1.0.0-rc", "1." + "1" * 10 + ".0"],
            "wren": ["01.0.0", "1.0.0-", "1.0.0+", "1.0.0-rc.01", "1.0.0-rc_1"],
            "heron": ["1.2.3.4.5.6", "1.0.0-rc1", "1!", "1.0xyz"],
            "crane": ["1.0_1", "1:" + "1" * 10],
        }.items():
            for index, version in enumerate(versions):
                self.assertEqual(release("x", version, key=ecosystem + "-bad-" + str(index),
                                         ecosystem=ecosystem)[0], 422,
                                 (ecosystem, version))
        self.assertEqual(release("x", "1.0.0", key="len", ecosystem="plain")[0], 201)
        self.assertEqual(release("y", "a" * 65, key="long", ecosystem="wren")[0], 422)
        self.assertEqual(release("z", "1abc", key="crane-letters", ecosystem="crane")[0], 201)

    def test_wren_version_order_ignores_build_and_orders_prerelease_parts(self):
        release("x", "1.0.0-rc.2+one", key="r1", ecosystem="wren")
        self.assertEqual(release("x", "1.0.0-rc.2+two", key="r2", ecosystem="wren")[0], 409)
        release("x", "1.0.0-rc.10", key="r3", ecosystem="wren")
        advisory("W", "x", [{"introduced": "1.0.0-rc.2", "fixed": "1.0.0"}], ecosystem="wren")
        scan([{"ecosystem": "wren", "package": "x", "version": "1.0.0-rc.10"}])
        self.assertEqual(len(call("GET", "/exposures", token="ops")[1]["exposures"]), 1)

    def test_heron_epoch_release_padding_and_suffix_order(self):
        for version in ["1.4.2", "1.4.2rc1", "1.4.2.post1", "2!0.3"]:
            self.assertEqual(release("x", version, key="r" + version, ecosystem="heron")[0], 201)
        advisory("H", "x", [{"introduced": "1.4.2rc1", "fixed": "1.4.2.post1"}], ecosystem="heron")
        scan([{"ecosystem": "heron", "package": "x", "version": "1.4.2"}])
        self.assertEqual(len(call("GET", "/exposures", token="ops")[1]["exposures"]), 1)

    def test_crane_epoch_tilde_revision_and_numeric_runs(self):
        versions = ["1.2~rc1", "1.2", "1.2-1", "1.10", "2:0.9~rc1-1"]
        for index, version in enumerate(versions):
            self.assertEqual(release("x", version, key="c" + str(index), ecosystem="crane")[0], 201)
        self.assertEqual(release("x", "1.02", key="same", ecosystem="crane")[0], 409)

    def test_ecosystem_query_filters_exposures(self):
        for idx, eco in enumerate(["plain", "wren", "heron", "crane"]):
            release("pkg", "1.0.0" if eco in ("plain", "wren") else "1.0", key="r" + str(idx), ecosystem=eco)
            advisory("A" + str(idx), "pkg", ecosystem=eco, key="a" + str(idx))
        scan([{"package": "pkg", "version": "1.0.0"},
              {"ecosystem": "wren", "package": "pkg", "version": "1.0.0"},
              {"ecosystem": "heron", "package": "pkg", "version": "1.0"},
              {"ecosystem": "crane", "package": "pkg", "version": "1.0"}])
        for eco in ["plain", "wren", "heron", "crane"]:
            rows = call("GET", "/exposures?ecosystem=" + eco, token="ops")[1]["exposures"]
            self.assertEqual({x["ecosystem"] for x in rows}, {eco})
        for query in ["ecosystem=", "ecosystem=bad", "ecosystem=wren&ecosystem=heron"]:
            self.assertEqual(call("GET", "/exposures?" + query, token="ops")[0], 422)

    def test_deployment_package_order_includes_ecosystem_then_name(self):
        specs = [("wren", "z"), ("plain", "z"), ("crane", "a"), ("heron", "b"),
                 ("plain", "a")]
        for index, (ecosystem, package) in enumerate(specs):
            version = "1.0.0" if ecosystem in ("plain", "wren") else "1.0"
            self.assertEqual(release(package, version, key="order" + str(index),
                                     ecosystem=ecosystem)[0], 201)
        packages = [{"ecosystem": eco, "package": name,
                     "version": "1.0.0" if eco in ("plain", "wren") else "1.0"}
                    for eco, name in specs]
        self.assertEqual(scan(packages)[0], 200)
        actual = call("GET", "/deployments/d1", token="ops")[1]["deployment"]["packages"]
        self.assertEqual([(p["ecosystem"], p["package"]) for p in actual],
                         [("crane", "a"), ("heron", "b"), ("plain", "a"),
                          ("plain", "z"), ("wren", "z")])


if __name__ == "__main__":
    unittest.main()
