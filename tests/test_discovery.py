from unittest.mock import Mock
import unittest

from discovery import ENDPOINT, MAX_RESULTS, build_query, discover, normalize_element, parse_hours, validate_area
from unittest.mock import patch


BOUNDS = [47.4, 8.6, 47.5, 8.7]
POLYGON = [[47.4, 8.6], [47.5, 8.6], [47.4, 8.7]]


def node(key=1, lat=47.42, lon=8.62, **tags):
    return {"type": "node", "id": key, "lat": lat, "lon": lon, "tags": {"name": "Example bakery", **tags}}


class TestDiscovery(unittest.TestCase):
    def test_query_uses_categories_aliases_and_literal_names(self):
        query = build_query(" Bäckerei ", BOUNDS)
        self.assertIn('["shop"="bakery"]', query)
        self.assertIn('["name"~"Bäckerei",i]', query)
        self.assertIn('["brand"~"Bäckerei",i]', query)
        self.assertIn('["shop"="bicycle"]', build_query("bicycle", BOUNDS))
        # Quotes and literal regex metacharacters cannot end the string or
        # change the query structure.
        self.assertIn(r'["name"~"a\"b\\.\\*",i]', build_query('a"b.*', BOUNDS))
        self.assertIn('poly:"47.4000000 8.6000000', build_query("shop", BOUNDS, POLYGON))
        self.assertTrue(query.endswith("out center 501;"))

    def test_provider_patterns_preserve_literal_unicode(self):
        for term in ("Straße", "İstanbul", "Œuvre", "ﬃ"):
            with self.subTest(term=term):
                query = build_query("  " + term + "  ", BOUNDS)
                for key in ("name", "brand", "operator"):
                    self.assertIn(f'["{key}"~"{term}",i]', query)

    def test_casefold_expansion_does_not_change_the_input_length_limit(self):
        term = "ß" * 120
        query = build_query(term, BOUNDS)
        self.assertIn(f'["name"~"{term}",i]', query)
        with self.assertRaises(ValueError):
            build_query(term + "ß", BOUNDS)

    def test_invalid_areas(self):
        for bounds in ([47.4,8.6,91,8.7], [47.5,8.6,47.4,8.7], [0,170,1,-170], [float("nan"),8.6,47.5,8.7]):
            with self.subTest(bounds=bounds), self.assertRaises(ValueError):
                build_query("bakery", bounds)
        for polygon in ([[47.4,8.6],[47.4,8.6],[47.5,8.7]], [[47.4,8.6],[47.5,8.7],[47.4,8.7],[47.5,8.6]],
                        [[47.3,8.6],[47.5,8.6],[47.4,8.7]]):
            with self.subTest(polygon=polygon), self.assertRaises(ValueError):
                validate_area(BOUNDS, polygon)

    def test_supported_hours(self):
        self.assertEqual(parse_hours("24/7"), [{"days":["mon","tue","wed","thu","fri","sat","sun"],"times":["00:00-24:00"]}])
        self.assertEqual(parse_hours("Sa 22:00-02:00"), [{"days":["sat"],"times":["22:00-24:00"]},{"days":["sun"],"times":["00:00-02:00"]}])
        hours = parse_hours("Mo-Fr 08:00-12:00,13:00-18:00; Sa 09:00-12:00; Su off")
        self.assertEqual(len(hours), 6)
        self.assertEqual(hours[0]["times"], ["08:00-12:00","13:00-18:00"])

    def test_unsupported_hours_are_never_guessed(self):
        for hours in ("", "PH off", "Mo-Fr sunrise-sunset", "Mo 09:00-12:00; Mo 10:00-13:00", "Mo 08:00-12:00,11:00-13:00",
                      "Sa 22:00-02:00; Su off", "Mo 24:01-25:00", "Mo 09:00-09:00", "off"):
            with self.subTest(hours=hours):
                self.assertIsNone(parse_hours(hours))

    def test_normalization_preserves_identity_and_unverified_hours(self):
        record = normalize_element(node(opening_hours="24/7", shop="bakery", website="https://example.org"))
        self.assertTrue(record["draft"])
        self.assertEqual(record["provider_ids"], {"osm":"node/1"})
        self.assertEqual(record["coordinates"]["source"], "OpenStreetMap")
        self.assertEqual(record["location"], "8.62,47.42")
        self.assertEqual(record["provenance"]["osm_tags"]["opening_hours"], "24/7")
        self.assertTrue(record["opening_hours"])
        self.assertNotIn("opening_hours", normalize_element(node(opening_hours="PH off")))
        self.assertIsNone(normalize_element(node(lat=float("nan"))))
        self.assertIsNone(normalize_element({"type":"way","id":1,"tags":{"name":"Missing center"}}))
        way = {"type":"way","id":1,"center":{"lat":47.42,"lon":8.62},"tags":{"name":"Shop","addr:street":"Main","addr:housenumber":"1","addr:city":"Example"}}
        self.assertEqual(normalize_element(way)["location"], "Main 1, Example")

    @patch("discovery.requests.post")
    def test_local_endpoint_polygon_and_deduplication(self, post):
        post.return_value.json.return_value = {"elements":[node(),node(),node(2,47.49,8.69),node(3,47.6,8.62),None]}
        results, truncated = discover("bakery", BOUNDS, POLYGON)
        self.assertFalse(truncated)
        self.assertEqual([r["provider_ids"]["osm"] for r in results], ["node/1"])
        self.assertEqual(post.call_args.args[0], ENDPOINT)
        self.assertEqual(post.call_args.kwargs["timeout"], (5,75))
        discover("bakery", BOUNDS, endpoint="http://other/api/interpreter")
        self.assertEqual(post.call_args.args[0], "http://other/api/interpreter")

    @patch("discovery.requests.post")
    def test_incomplete_provider_response_fails_without_partial_success(self, post):
        for payload in ({"elements":[], "remark":"runtime error"}, {"unexpected":[]}, None):
            post.return_value.json.return_value = payload
            with self.assertRaises(RuntimeError):
                discover("bakery", BOUNDS)
        post.return_value.json.side_effect = ValueError("not JSON")
        post.return_value.text = "not JSON"
        with self.assertRaises(RuntimeError):
            discover("bakery", BOUNDS)


    @patch("discovery.requests.post")
    def test_lasso_with_outward_rounded_extrema_reaches_overpass(self, post):
        bounds = [47.40000004, 8.60000004, 47.50000001, 8.70000001]
        south, west, north, east = bounds
        polygon = [[south, west], [north, west], [south, east]]
        post.return_value.json.return_value = {"elements":[node(),node(2,47.49,8.69)]}
        results, truncated = discover("bakery", bounds, polygon)
        self.assertFalse(truncated)
        self.assertEqual([r["provider_ids"]["osm"] for r in results], ["node/1"])
        post.assert_called_once()
        self.assertIn('poly:"47.4000000 8.6000000', post.call_args.kwargs["data"]["data"])

    @patch("discovery.requests.post")
    def test_country_scale_search_returns_results_and_reports_provider_limit(self, post):
        bounds = [45.5, 5.5, 48.2, 11.0]  # Includes the whole Swiss extract.
        elements = [node(key, 47.42, 8.62) for key in range(1, MAX_RESULTS + 2)]
        for count in (1, MAX_RESULTS, MAX_RESULTS + 1):
            with self.subTest(count=count):
                post.return_value.json.return_value = {"elements": elements[:count]}
                records, truncated = discover("bakery", bounds)
                self.assertEqual(len(records), min(MAX_RESULTS, count))
                self.assertEqual(truncated, count > MAX_RESULTS)
                self.assertIn("(45.5000000,5.5000000,48.2000000,11.0000000)", post.call_args.kwargs["data"]["data"])
                self.assertIn(f"out center {MAX_RESULTS + 1};", post.call_args.kwargs["data"]["data"])
