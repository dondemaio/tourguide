import json
import socket
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from website_enrichment import extract_proposals, review_website
from website_fetch import (
    UnsafeWebsiteURL, WebsiteUnavailable, WebsiteResponse, normalize_url,
    _public_addresses, _connect_pinned, _get, _follow, _PinnedHTTPSConnection, fetch_html,
)


URL = "https://shop.example/contact"
STAMP = "2026-12-18T12:00:00+00:00"


def document(*objects):
    return "<html><script type=\"application/ld+json\">" + json.dumps({"@graph": objects}) + "</script></html>"


def shop(**fields):
    return {"@type": "Bakery", "name": "Example Bakery", **fields}


def review(*objects, location="", rules=None, name="Example Bakery"):
    return extract_proposals(document(*objects), name=name, location=location, opening_hours=rules or [],
                             source_url=URL, retrieved_at=STAMP)


def addr(street="Hauptstrasse 12"):
    return {"@type":"PostalAddress","streetAddress":street,"postalCode":"8400","addressLocality":"Winterthur"}


def spec(days, opens, closes, **kwargs):
    return {"@type":"OpeningHoursSpecification","dayOfWeek":days,"opens":opens,"closes":closes,**kwargs}


def changes(report):
    return {item["day"] if item["field"] == "opening_hours" else item["field"]: item
            for item in report["proposals"]}


class TestExtraction(unittest.TestCase):
    def test_independent_address_and_weekday_proposals_preserve_unspecified_days(self):
        report = review(shop(address=addr(), openingHoursSpecification=[
            spec(["Monday", "https://schema.org/Tuesday"], "08:00:00", "12:00"),
            spec("Monday", "13:00", "18:00"), spec("Saturday", "09:00", "12:00")]),
            location="Old address",
            rules=[{"days":["Mon"],"times":["09:00-18:00"]},{"days":["Wed"],"times":["10:00-16:00"]},
                   {"date":"2026-12-25","times":[]},{"days":["Sat"],"week_of_month":1,"times":["10:00-13:00"]}])
        proposed = changes(report)
        self.assertEqual(set(proposed), {"location","mon","tue","sat"})
        self.assertEqual(proposed["mon"]["current"], ["09:00-18:00"])
        self.assertEqual(proposed["mon"]["proposed"], ["08:00-12:00","13:00-18:00"])
        self.assertEqual(proposed["location"]["proposed"], "Hauptstrasse 12, 8400 Winterthur")
        self.assertEqual(report["entity_name"], "Example Bakery")
        self.assertEqual(report["source_url"], URL)
        self.assertEqual(report["retrieved_at"], STAMP)
        self.assertIn("Hauptstrasse", proposed["location"]["evidence"])
        self.assertTrue(any("Unspecified weekdays" in w for w in report["warnings"]))

    def test_exact_name_disambiguates_other_businesses_but_same_name_branches_are_ambiguous(self):
        first = shop(address=addr())
        second = shop(address=addr("Other street 3"))
        unrelated = shop(name="Another business", address=addr("Third street 5"))
        self.assertEqual(changes(review(first, unrelated))["location"]["proposed"], "Hauptstrasse 12, 8400 Winterthur")
        report = review(first, second)
        self.assertEqual(report["proposals"], [])
        self.assertTrue(any("Multiple business" in w for w in report["warnings"]))
        report = review(first, second, location="Other street 3, 8400 Winterthur")
        self.assertFalse(report["proposals"])
        self.assertFalse(any("Multiple business" in w for w in report["warnings"]))

    def test_single_different_name_requires_verification_and_no_metadata_is_not_closure(self):
        report = review(shop(name="Different bakery", address=addr()))
        self.assertTrue(report["proposals"])
        self.assertTrue(any("name differs" in w for w in report["warnings"]))
        report = review({"@type":"WebSite","name":"Example Bakery","address":addr()})
        self.assertEqual(report["proposals"], [])
        self.assertTrue(any("No supported" in w for w in report["warnings"]))

    def test_explicit_closed_and_overnight_hours_without_guessing(self):
        report = review(shop(openingHours=["Fr 22:00-02:00","Su off"]),
                        rules=[{"days":["Sun"],"times":["09:00-12:00"]}])
        proposed = changes(report)
        self.assertEqual(proposed["fri"]["proposed"], ["22:00-24:00"])
        self.assertEqual(proposed["sat"]["proposed"], ["00:00-02:00"])
        self.assertEqual(proposed["sun"]["proposed"], [])
        self.assertNotIn("mon", proposed)

    def test_unsupported_conflicting_and_seasonal_hours_never_proposed(self):
        for fields in (
                {"openingHoursSpecification":[spec("Monday","00:00","00:00")]},
                {"openingHoursSpecification":[spec("Monday","08:00","18:00",validFrom="2026-12-01")]},
                {"openingHoursSpecification":[spec("Monday","08:00","18:00"),spec("Monday","12:00","20:00")]},
                {"openingHours":"PH off"},
                {"openingHours":"Mo 08:00-18:00","openingHoursSpecification":[spec("Monday","09:00","18:00")]}):
            with self.subTest(fields=fields):
                report = review(shop(address=addr(), **fields))
                self.assertEqual(set(changes(report)), {"location"})
                self.assertTrue(any("hours" in w.lower() for w in report["warnings"]))

    def test_special_exceptions_are_not_proposed_and_identical_fields_are_omitted(self):
        report = review(shop(address=addr(), openingHours="Mo 08:00-18:00",
                             specialOpeningHoursSpecification=[spec("Monday","09:00","10:00",validFrom="2026-12-25")]),
                        location="Hauptstrasse 12, 8400 Winterthur", rules=[{"days":["Mon"],"times":["08:00-18:00"]}])
        self.assertFalse(report["proposals"])
        self.assertTrue(any("exceptions are preserved" in w for w in report["warnings"]))

    @patch("website_enrichment.fetch_html")
    def test_invalid_input_is_rejected_before_network_and_review_records_final_source(self, fetch):
        with self.assertRaises(ValueError):
            review_website(" ", URL, "", [])
        with self.assertRaises(ValueError):
            review_website("Example Bakery", URL, "", [{"days":["Mon"],"times":["18:00-08:00"]}])
        fetch.assert_not_called()
        fetch.return_value=(URL,document(shop(address=addr())))
        report=review_website("Example Bakery","https://shop.example/","",[])
        self.assertEqual(report["source_url"], URL)
        self.assertTrue(report["retrieved_at"].endswith("+00:00"))


class TestWebsiteFetch(unittest.TestCase):
    def test_url_syntax_and_international_domain(self):
        self.assertEqual(normalize_url("https://bücher.example/über#fragment"),
                         "https://xn--bcher-kva.example/%C3%BCber")
        for value in ("file:///etc/passwd","ftp://shop.example/","https://name:pass@shop.example/",
                      "http://shop.example:8080/","http://shop.example/\r\nX:a","https://localhost/",
                      "https://shop.example\\@evil.example", "https://[fe80::1%25eth0]/"):
            with self.subTest(value=value), self.assertRaises(UnsafeWebsiteURL):
                normalize_url(value)

    @patch("website_fetch.socket.getaddrinfo")
    def test_private_and_mixed_dns_answers_are_rejected(self, lookup):
        for ip in ("127.0.0.1","10.0.0.1","169.254.169.254","100.64.0.1","224.0.0.1",
                   "::1","::ffff:127.0.0.1","fc00::1","fe80::1","64:ff9b::a00:1"):
            family = socket.AF_INET6 if ":" in ip else socket.AF_INET
            sockaddr = (ip,443,0,0) if family == socket.AF_INET6 else (ip,443)
            lookup.return_value=[(socket.AF_INET,socket.SOCK_STREAM,6,"",("93.184.216.34",443)),
                                 (family,socket.SOCK_STREAM,6,"",sockaddr)]
            with self.subTest(ip=ip), self.assertRaises(UnsafeWebsiteURL):
                _public_addresses("shop.example",443)

    @patch("website_fetch.socket.socket")
    def test_connection_pins_numeric_dns_result(self, create):
        address=(socket.AF_INET,("93.184.216.34",443))
        connection=_connect_pinned([address],monotonic()+10)
        self.assertIs(connection,create.return_value)
        create.assert_called_once_with(socket.AF_INET,socket.SOCK_STREAM)
        connection.connect.assert_called_once_with(address[1])

    @patch("website_fetch.ssl.create_default_context")
    @patch("website_fetch._connect_pinned")
    def test_https_retains_original_tls_hostname(self, connect, context):
        conn=_PinnedHTTPSConnection("shop.example",443,[(socket.AF_INET,("93.184.216.34",443))],monotonic()+10)
        conn.connect()
        context.return_value.wrap_socket.assert_called_once_with(connect.return_value,server_hostname="shop.example")

    @patch("website_fetch._PinnedHTTPConnection")
    @patch("website_fetch.socket.getaddrinfo")
    def test_private_ip_is_rejected_before_http_connection(self, lookup, connection):
        lookup.return_value=[(socket.AF_INET,socket.SOCK_STREAM,6,"",("127.0.0.1",80))]
        with self.assertRaises(UnsafeWebsiteURL):
            _get("http://shop.example/",monotonic()+10,100,("text/html",))
        connection.assert_not_called()

    @patch("website_fetch._get")
    def test_robots_disallow_page_and_not_found_does_not_imply_business_closed(self, get):
        get.return_value=WebsiteResponse(200,{"content-type":"text/plain"},b"User-agent: *\nDisallow: /contact\n")
        with self.assertRaisesRegex(WebsiteUnavailable,"robots"):
            fetch_html(URL)
        self.assertEqual(get.call_count,1)
        get.reset_mock()
        get.side_effect=[WebsiteResponse(404,{},b""),WebsiteResponse(404,{},b"")]
        with self.assertRaisesRegex(WebsiteUnavailable,"business status is unknown"):
            fetch_html(URL)

    @patch("website_fetch._get")
    def test_allowed_redirect_checks_destination_origin_robots(self, get):
        get.side_effect=[WebsiteResponse(404,{},b""),
                         WebsiteResponse(302,{"location":"https://other.example/page"},b""),
                         WebsiteResponse(200,{"content-type":"text/plain"},b"User-agent: *\nDisallow: /private\n"),
                         WebsiteResponse(200,{"content-type":"text/html; charset=utf-8"},b"<html>hello</html>")]
        target, html=fetch_html(URL)
        self.assertEqual(target,"https://other.example/page")
        self.assertEqual(html,"<html>hello</html>")
        self.assertEqual([call.args[0] for call in get.call_args_list],
                         ["https://shop.example/robots.txt",URL,"https://other.example/robots.txt","https://other.example/page"])

    @patch("website_fetch._get")
    def test_redirect_scheme_credentials_and_loops_rejected(self, get):
        for destination in ("file:///etc/passwd","https://u:p@other.example/","http://other.example/"):
            get.return_value=WebsiteResponse(302,{"location":destination},b"")
            with self.subTest(destination=destination), self.assertRaises(UnsafeWebsiteURL):
                _follow(URL,monotonic()+10,100,("text/html",))
        get.return_value=WebsiteResponse(302,{"location":URL},b"")
        with self.assertRaisesRegex(WebsiteUnavailable,"loop"):
            _follow(URL,monotonic()+10,100,("text/html",))

    @patch("website_fetch._PinnedHTTPConnection")
    @patch("website_fetch._public_addresses")
    def test_oversize_or_compressed_response_rejected_and_connections_closed(self, resolve, cls):
        conn=cls.return_value
        response=conn.getresponse.return_value
        response.status=200
        for headers in ([("Content-Type","text/html"),("Content-Length","101")],
                        [("Content-Type","text/html"),("Content-Encoding","gzip")],
                        [("Content-Type","application/pdf")]):
            response.getheaders.return_value=headers
            with self.subTest(headers=headers), self.assertRaises(WebsiteUnavailable):
                _get("http://shop.example/",monotonic()+10,100,("text/html",))
        response.getheaders.return_value=[("Content-Type","text/html")]
        response.read1.side_effect=[b"a"*100,b"b"]
        with self.assertRaisesRegex(WebsiteUnavailable,"download limit"):
            _get("http://shop.example/",monotonic()+10,100,("text/html",))
        self.assertEqual(conn.close.call_count,4)
        self.assertEqual(response.close.call_count,4)
