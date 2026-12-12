"""Run with:  python -m unittest discover tests"""

import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from backend import data_sources, model, places, service, usage
from backend.data_sources import make_demo, normalise_tide

WARD = {"id": "X", "area_km2": 10, "runoff_c": 0.9, "design_mmhr": 25, "low_lying": False, "coastal": False, "hotspots": ["Spot"]}


class TestModel(unittest.TestCase):
    def test_rational_method(self):
        # 0.9 * 25 mm/hr * 1000 ha / 360 = 62.5 m3/s
        self.assertAlmostEqual(model.runoff_m3s(0.9, 25, 10), 62.5)

    def test_design_storm_is_exactly_at_limit(self):
        s = model.Scenario(blockage=0, green=0, tide_mode="low")
        r = model.assess(WARD, 25, s, 0)
        self.assertAlmostEqual(r["ratio"], 1.0)
        self.assertEqual(r["level"], "high")
        self.assertAlmostEqual(r["limit_mmhr"], 25)

    def test_blockage_and_tide_lower_the_limit(self):
        coastal = dict(WARD, coastal=True)
        s = model.Scenario(blockage=0.2, tide_mode="high")
        self.assertAlmostEqual(model.limit_mmhr(coastal, s, 1.0), 25 * 0.8 * (1 - model.TIDE_IMPACT_COASTAL))

    def test_green_cover_reduces_runoff(self):
        base = model.assess(WARD, 30, model.Scenario(green=0), 0)["runoff_m3s"]
        greener = model.assess(WARD, 30, model.Scenario(green=0.3), 0)["runoff_m3s"]
        self.assertLess(greener, base)

    def test_levels(self):
        self.assertEqual(model.risk_level(0.5), "low")
        self.assertEqual(model.risk_level(0.8), "medium")
        self.assertEqual(model.risk_level(1.3), "high")

    def test_tide_normalisation(self):
        self.assertEqual(normalise_tide([1.0, 2.0, 3.0]), [0.0, 0.5, 1.0])
        self.assertIsNone(normalise_tide([None, None, 1.0]))


class TestService(unittest.TestCase):
    def setUp(self):
        self.ds = make_demo(service.CITIES["mumbai"]["wards"])

    def test_risk_response_shape(self):
        out = service.compute_risk("demo", None, "3h", 20, 0, "auto", 0, dataset=self.ds)
        self.assertEqual(out["meta"]["offset"], 0)
        self.assertEqual(len(out["wards"]), 24)
        self.assertEqual(sum(out["summary"]["counts"].values()), 24)
        self.assertIn("solutions", out["wards"][0])

    def test_rain_override(self):
        out = service.compute_risk("demo", None, "now", 0, 0, "low", 100, dataset=self.ds)
        self.assertTrue(all(w["level"] == "high" for w in out["wards"]))

    def test_time_slider_offset(self):
        out = service.compute_risk("demo", None, "now", 20, 0, "auto", 0, offset=-24, dataset=self.ds)
        self.assertEqual(out["meta"]["offset"], -24)
        self.assertEqual(out["meta"]["view_time"], self.ds["times"][0])

    def test_timeseries(self):
        ts = service.compute_timeseries("F/S", "demo", None, 20, 0, "auto", dataset=self.ds)
        self.assertEqual(len(ts["times"]), len(ts["rain"]))
        self.assertEqual(len(ts["limit_mmhr"]), len(ts["rain"]))


class TestCities(unittest.TestCase):
    def test_every_city_runs(self):
        for cid, city in service.CITIES.items():
            ids = [w["id"] for w in city["wards"]]
            self.assertEqual(len(ids), len(set(ids)), cid)
            self.assertEqual(city["tidal"], city["tide_point"] is not None, cid)
            out = service.compute_risk("demo", None, "3h", 20, 0, "auto", 0, city_id=cid)
            self.assertEqual(out["meta"]["city_id"], cid)
            self.assertEqual(len(out["wards"]), len(ids))

    def test_inland_city_ignores_tide(self):
        high = service.compute_risk("demo", None, "3h", 20, 0, "high", 0, city_id="pune")
        low = service.compute_risk("demo", None, "3h", 20, 0, "low", 0, city_id="pune")
        self.assertEqual(high["wards"], low["wards"])
        self.assertTrue(all(w["tide_factor"] == 1 for w in high["wards"]))

    def test_unknown_city(self):
        with self.assertRaises(ValueError):
            service.get_city("atlantis")

    def test_overview_lists_every_city(self):
        out = service.compute_overview("demo", None, "3h", 20, 0, "auto", 0)
        self.assertEqual([c["id"] for c in out["cities"]], list(service.CITIES))


class TestLiveResilience(unittest.TestCase):
    """Live mode must survive outages and never call old or simulated data 'live'."""

    def setUp(self):
        self.calls = 0
        self.down = False
        self.cities = list(service.CITIES.values())
        for p in (mock.patch.dict(data_sources._live, cities=None, fetched=0.0, failed=0.0, error=""),
                  mock.patch.object(data_sources, "_get_json", self.fake_api)):
            p.start()
            self.addCleanup(p.stop)

    def fake_api(self, url, params):
        self.calls += 1
        if self.down:
            raise OSError("down")
        day = data_sources.now_ist().replace(hour=0) - timedelta(days=1)
        times = [data_sources.hour_str(day + timedelta(hours=h)) for h in range(96)]
        if url == data_sources.MARINE_URL:
            return {"hourly": {"time": times, "sea_level_height_msl": [h % 12 for h in range(96)]}}
        n = len(params["latitude"].split(","))
        return [{"hourly": {"time": times, "precipitation": [i] * 96}} for i in range(n)]

    def get(self, city="pune"):
        return data_sources.get_live(city, self.cities)

    def test_all_cities_need_only_two_requests(self):
        for c in self.cities:
            self.assertEqual(self.get(c["id"])["status"], "live")
        self.assertEqual(self.calls, 2)      # one for rain, one for tide

    def test_rain_is_matched_to_the_right_area(self):
        order = [(c["id"], w["id"]) for c in self.cities for w in c["wards"]]
        for i, (cid, wid) in enumerate(order):
            self.assertEqual(self.get(cid)["rain"][wid][0], i)

    def test_outage_serves_stale_then_recovers(self):
        self.get()
        self.down = True
        data_sources._live["fetched"] = 0.0
        self.assertEqual(self.get()["status"], "stale")
        calls = self.calls
        self.get()
        self.assertEqual(self.calls, calls)  # waits before asking again
        self.down = False
        data_sources._live["failed"] = 1.0
        self.assertEqual(self.get()["status"], "live")

    def test_stale_data_keeps_up_with_the_clock(self):
        self.get()
        self.down = True
        data_sources._live["fetched"] = 0.0
        later = data_sources.now_ist() + timedelta(hours=20)
        with mock.patch.object(data_sources, "now_ist", return_value=later):
            d = self.get()
            self.assertEqual(d["times"][d["now_index"]], data_sources.hour_str(later))

    def test_no_data_is_an_error_not_a_fake_storm(self):
        self.down = True
        with self.assertRaises(data_sources.LiveDataUnavailable):
            self.get()


class TestSearch(unittest.TestCase):
    ONLINE = [
        {"name": "Kudāl", "admin1": "Maharashtra", "admin2": "Sindhudurg District", "feature_code": "PPL", "latitude": 16.01, "longitude": 73.69},
        {"name": "Kudal", "admin1": "Karnataka", "feature_code": "PPL", "latitude": 16.2, "longitude": 75.1},
        {"name": "Kudal Airport", "admin1": "Maharashtra", "feature_code": "AIRP", "latitude": 16.0, "longitude": 73.5},
    ]

    def find(self, q, online=()):
        with mock.patch.object(data_sources, "_get_json", return_value={"results": list(online)}):
            return service.search_cities(q)

    def test_english_marathi_and_old_names(self):
        for q, name in [("satara", "Satara"), ("सातारा", "Satara"), ("Ahmednagar", "Ahilyanagar"), ("osman", "Dharashiv"), ("dombivli", "Kalyan-Dombivli")]:
            self.assertEqual(self.find(q)[0]["name"], name, q)

    def test_builtin_city_comes_first(self):
        self.assertEqual(self.find("पुणे")[0]["id"], "pune")
        self.assertEqual(self.find("aurangabad")[0]["id"], "sambhajinagar")

    def test_online_results_are_filtered(self):
        self.assertEqual([(r["name"], r["district"]) for r in self.find("kudal", self.ONLINE)], [("Kudal", "Sindhudurg")])

    def test_online_search_down(self):
        with mock.patch.object(data_sources, "_get_json", side_effect=OSError):
            self.assertEqual(service.search_cities("satara")[0]["name"], "Satara")
            with self.assertRaises(places.SearchUnavailable):
                service.search_cities("kudal")

    def test_every_listed_town_works(self):
        for p in places.PLACES:
            out = service.compute_risk("demo", None, "3h", 20, 0, "high", 0, city_id=places.place_id(p["lat"], p["lon"]))
            self.assertEqual(len(out["wards"]), 1)
            self.assertEqual(out["wards"][0]["tide_factor"], 1)

    def test_bad_places_are_rejected(self):
        for bad in ("at:28.61,77.21", "at:1,2", "at:17.69,74.00;x", "atlantis"):
            with self.assertRaises(ValueError):
                service.get_city(bad)


class TestUsage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(usage, "FILE", Path(tmp.name) / "u.json"), mock.patch.object(usage, "_state", None)):
            p.start()
            self.addCleanup(p.stop)

    def reply(self, status=200, cost=None, text=""):
        return SimpleNamespace(status_code=status, text=text, headers={"X-RateLimit-Cost": cost} if cost else {})

    def test_adds_reported_cost_or_counts_locations(self):
        usage.record(self.reply(cost="85.0"), {"latitude": "1"})
        usage.record(self.reply(), {"latitude": "1,2,3"})
        usage.record(self.reply(), {"name": "Satara"})
        self.assertEqual((usage.today()["used"], usage.today()["left"]), (89, 9911))

    def test_survives_restart_and_resets_next_day(self):
        usage.record(self.reply(cost="85.0"), {})
        usage._state = None
        self.assertEqual(usage.today()["used"], 85)
        with mock.patch.object(usage, "_today", return_value="2099-01-01"):
            self.assertEqual(usage.today()["used"], 0)

    def test_only_a_daily_refusal_means_nothing_left(self):
        usage.record(self.reply(429, text="Minutely API request limit exceeded."), {})
        self.assertEqual(usage.today()["left"], 10000)
        usage.record(self.reply(429, text="Daily API request limit exceeded."), {})
        self.assertEqual(usage.today()["left"], 0)


if __name__ == "__main__":
    unittest.main()
