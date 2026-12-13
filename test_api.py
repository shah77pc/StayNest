import http.client
import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import uuid
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import server  # noqa: E402
import auth  # noqa: E402
import db  # noqa: E402


LISTING_KEYS = {
    "id", "host_id", "host_name", "title", "description", "city", "country",
    "price_per_night", "max_guests", "bedrooms", "image_url", "created_at",
    "rating_avg", "review_count", "is_favorite",
}
BOOKING_KEYS = {
    "id", "listing_id", "listing_title", "listing_city", "listing_country",
    "listing_image_url", "guest_id", "guest_name", "check_in", "check_out",
    "nights", "guests", "total_price", "status", "created_at",
    "review_id", "can_review",
}
REVIEW_KEYS = {
    "id", "listing_id", "booking_id", "author_name", "rating", "comment", "created_at",
}
USER_KEYS = {"id", "email", "name"}


def d(days):
    return (date.today() + timedelta(days=days)).isoformat()


class Client:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )

    def request(self, method, path, body=None, content_type="application/json"):
        method = method.upper()
        headers = {}
        data = None
        if method != "GET":
            headers["Content-Type"] = content_type
            if body is None:
                data = b""
            elif isinstance(body, (bytes, bytearray)):
                data = bytes(body)
            elif isinstance(body, str):
                data = body.encode("utf-8")
            else:
                data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers
        )
        try:
            with self.opener.open(req, timeout=30) as res:
                status = res.status
                raw = res.read()
        except urllib.error.HTTPError as e:
            status = e.code
            try:
                raw = e.read()
            except Exception:
                raw = b""
            finally:
                e.close()
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, UnicodeDecodeError):
            parsed = {}
        if not isinstance(parsed, dict):
            parsed = {"_value": parsed}
        return status, parsed

    def login(self, email, password):
        return self.request("POST", "/api/auth/login", {"email": email, "password": password})

    def signup(self, name="Test User"):
        email = f"user-{uuid.uuid4().hex}@example.test"
        status, data = self.request(
            "POST",
            "/api/auth/signup",
            {"email": email, "name": name, "password": "password123"},
        )
        return status, data, email


def raw_get(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request("GET", path)
        res = conn.getresponse()
        body = res.read()
        return res.status, res, body
    finally:
        conn.close()


class StayNestApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp()
        cls.db_path = os.path.join(cls.tmpdir, "test.db")
        cls.srv = server.make_server(cls.db_path, 0)
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = cls.srv.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"

        cls.host = Client(cls.base)
        status, data = cls.host.login("host@staynest.test", "password123")
        assert status == 200, (status, data)
        cls.host_user = data["user"]

        cls.guest = Client(cls.base)
        status, data = cls.guest.login("guest@staynest.test", "password123")
        assert status == 200, (status, data)
        cls.guest_user = data["user"]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        auth.reset_login_limits()

    # ---------- helpers ----------

    def new_client(self, name="Test User"):
        c = Client(self.base)
        status, data, _ = c.signup(name=name)
        self.assertEqual(status, 201, data)
        return c, data["user"]

    def insert_booking(self, listing_id, guest_id, check_in, check_out,
                       status="confirmed", guests=1):
        """Insert a booking directly; the API refuses check-in dates in the past."""
        conn = db.connect(self.db_path)
        try:
            price = conn.execute(
                "SELECT price_per_night FROM listings WHERE id = ?", (listing_id,)
            ).fetchone()[0]
            nights = (date.fromisoformat(check_out) - date.fromisoformat(check_in)).days
            cur = conn.execute(
                "INSERT INTO bookings (listing_id, guest_id, check_in, check_out, guests, "
                "total_price, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (listing_id, guest_id, check_in, check_out, guests, nights * price, status),
            )
            return cur.lastrowid
        finally:
            conn.close()

    def review(self, client, booking_id, rating=5, comment="Lovely stay, would book again."):
        return client.request(
            "POST", f"/api/bookings/{booking_id}/review", {"rating": rating, "comment": comment}
        )

    def find_booking(self, client, booking_id):
        status, data = client.request("GET", "/api/me/bookings")
        self.assertEqual(status, 200)
        found = [b for b in data["bookings"] if b["id"] == booking_id]
        self.assertEqual(len(found), 1)
        return found[0]

    def listing_ids(self, client, query=""):
        status, data = client.request("GET", "/api/listings" + query)
        self.assertEqual(status, 200, data)
        return [l["id"] for l in data["listings"]]

    def listing_payload(self, **overrides):
        payload = {
            "title": "Test Cottage " + uuid.uuid4().hex[:6],
            "description": "A quiet test cottage with a garden and a view.",
            "city": "Testville",
            "country": "Testland",
            "price_per_night": 120,
            "max_guests": 4,
            "bedrooms": 2,
            "image_url": "",
        }
        payload.update(overrides)
        return payload

    def make_listing(self, client=None, **overrides):
        client = client or self.host
        status, data = client.request("POST", "/api/listings", self.listing_payload(**overrides))
        self.assertEqual(status, 201, data)
        self.assertIn("listing", data)
        return data["listing"]

    def book(self, client, listing_id, check_in, check_out, guests=2):
        return client.request(
            "POST",
            f"/api/listings/{listing_id}/bookings",
            {"check_in": check_in, "check_out": check_out, "guests": guests},
        )

    # ---------- listings ----------

    def test_seeded_listings(self):
        status, data = Client(self.base).request("GET", "/api/listings")
        self.assertEqual(status, 200)
        self.assertIn("listings", data)
        self.assertGreaterEqual(len(data["listings"]), 8)
        for listing in data["listings"]:
            self.assertEqual(set(listing.keys()), LISTING_KEYS)

    def test_listing_detail_shape(self):
        listing = self.make_listing()
        status, data = Client(self.base).request("GET", f"/api/listings/{listing['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(set(data["listing"].keys()), LISTING_KEYS)
        self.assertIn("booked_ranges", data)
        self.assertEqual(data["booked_ranges"], [])

    def test_city_filter_case_insensitive(self):
        status, data = Client(self.base).request("GET", "/api/listings?city=lisbon")
        self.assertEqual(status, 200)
        cities = [l["city"] for l in data["listings"]]
        self.assertIn("Lisbon", cities)
        for l in data["listings"]:
            self.assertTrue(
                "lisbon" in l["city"].lower() or "lisbon" in l["country"].lower()
            )

    def test_create_listing_unauthenticated(self):
        status, data = Client(self.base).request("POST", "/api/listings", self.listing_payload())
        self.assertEqual(status, 401)
        self.assertIn("error", data)

    def test_create_listing_authenticated(self):
        listing = self.make_listing(price_per_night=150)
        self.assertEqual(set(listing.keys()), LISTING_KEYS)
        self.assertEqual(listing["host_id"], self.host_user["id"])
        self.assertEqual(listing["price_per_night"], 150)

    def test_create_listing_invalid(self):
        status, data = self.host.request(
            "POST", "/api/listings", self.listing_payload(price_per_night=0)
        )
        self.assertEqual(status, 400)
        self.assertIn("error", data)
        status, data = self.host.request(
            "POST", "/api/listings", self.listing_payload(image_url="javascript:alert(1)")
        )
        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_builtin_destination_illustration(self):
        art = "/static/destinations/lisbon.svg"
        listing = self.make_listing(image_url=art)
        self.assertEqual(listing["image_url"], art)
        status, response, body = raw_get(self.port, art)
        self.assertEqual(status, 200)
        self.assertIn(b"<svg", body)
        status, data = self.host.request(
            "PATCH", f"/api/listings/{listing['id']}",
            {"image_url": "/static/destinations/other.svg"},
        )
        self.assertEqual(status, 400, data)

    def test_delete_listing(self):
        listing = self.make_listing()
        status, data = self.guest.request("DELETE", f"/api/listings/{listing['id']}")
        self.assertEqual(status, 403)
        self.assertIn("error", data)
        status, data = self.host.request("DELETE", f"/api/listings/{listing['id']}")
        self.assertEqual(status, 200)
        self.assertTrue(data.get("ok"))
        status, data = Client(self.base).request("GET", f"/api/listings/{listing['id']}")
        self.assertEqual(status, 404)
        self.assertIn("error", data)

    # ---------- auth ----------

    def test_signup_and_me(self):
        c = Client(self.base)
        status, data, email = c.signup(name="Alice Tester")
        self.assertEqual(status, 201)
        self.assertEqual(set(data["user"].keys()), USER_KEYS)
        status, data = c.request("GET", "/api/auth/me")
        self.assertEqual(status, 200)
        self.assertIsNotNone(data["user"])
        self.assertEqual(data["user"]["email"], email)

    def test_duplicate_email(self):
        c = Client(self.base)
        status, data, email = c.signup()
        self.assertEqual(status, 201)
        status, data = Client(self.base).request(
            "POST", "/api/auth/signup",
            {"email": email, "name": "Dup", "password": "password123"},
        )
        self.assertEqual(status, 409)
        self.assertIn("error", data)

    def test_short_password(self):
        status, data = Client(self.base).request(
            "POST", "/api/auth/signup",
            {"email": f"short-{uuid.uuid4().hex}@example.test", "name": "Shorty", "password": "abc"},
        )
        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_wrong_login(self):
        status, data = Client(self.base).login("guest@staynest.test", "wrong-password")
        self.assertEqual(status, 401)
        self.assertIn("error", data)
        status, data = Client(self.base).login("nobody@staynest.test", "password123")
        self.assertEqual(status, 401)

    def test_logout(self):
        c, _ = self.new_client()
        status, data = c.request("GET", "/api/auth/me")
        self.assertIsNotNone(data["user"])
        status, data = c.request("POST", "/api/auth/logout", {})
        self.assertEqual(status, 200)
        self.assertTrue(data.get("ok"))
        status, data = c.request("GET", "/api/auth/me")
        self.assertEqual(status, 200)
        self.assertIn("user", data)
        self.assertIsNone(data["user"])

    # ---------- bookings ----------

    def test_booking_overlap_and_back_to_back(self):
        listing = self.make_listing(price_per_night=120, max_guests=4)
        status, data = self.book(self.guest, listing["id"], d(40), d(43), 2)
        self.assertEqual(status, 201, data)
        booking = data["booking"]
        self.assertEqual(set(booking.keys()), BOOKING_KEYS)
        self.assertEqual(booking["nights"], 3)
        self.assertEqual(booking["total_price"], 3 * 120)
        self.assertEqual(booking["status"], "confirmed")

        status, data = self.book(self.guest, listing["id"], d(42), d(45), 2)
        self.assertEqual(status, 409)
        self.assertIn("error", data)

        status, data = self.book(self.guest, listing["id"], d(43), d(45), 1)
        self.assertEqual(status, 201, data)
        self.assertEqual(data["booking"]["nights"], 2)
        self.assertEqual(data["booking"]["total_price"], 2 * 120)

        status, data = Client(self.base).request("GET", f"/api/listings/{listing['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["booked_ranges"]), 2)
        for r in data["booked_ranges"]:
            self.assertEqual(set(r.keys()), {"check_in", "check_out"})

    def test_booking_validation(self):
        listing = self.make_listing(max_guests=3)
        lid = listing["id"]
        status, data = self.book(self.guest, lid, d(-5), d(-2), 1)
        self.assertEqual(status, 400)
        self.assertIn("error", data)
        status, data = self.book(self.guest, lid, d(46), d(46), 1)
        self.assertEqual(status, 400)
        status, data = self.book(self.guest, lid, d(47), d(46), 1)
        self.assertEqual(status, 400)
        status, data = self.book(self.guest, lid, d(46), d(48), 4)
        self.assertEqual(status, 400)
        status, data = self.book(self.host, lid, d(46), d(48), 1)
        self.assertEqual(status, 400)
        status, data = self.book(Client(self.base), lid, d(46), d(48), 1)
        self.assertEqual(status, 401)
        status, data = self.book(self.guest, 99999999, d(46), d(48), 1)
        self.assertEqual(status, 404)

    def test_search_excludes_booked(self):
        listing = self.make_listing()
        lid = listing["id"]
        status, data = self.book(self.guest, lid, d(50), d(53), 2)
        self.assertEqual(status, 201, data)
        status, data = Client(self.base).request(
            "GET", f"/api/listings?check_in={d(51)}&check_out={d(52)}"
        )
        self.assertEqual(status, 200)
        ids = [l["id"] for l in data["listings"]]
        self.assertNotIn(lid, ids)
        status, data = Client(self.base).request(
            "GET", f"/api/listings?check_in={d(53)}&check_out={d(55)}"
        )
        self.assertEqual(status, 200)
        ids = [l["id"] for l in data["listings"]]
        self.assertIn(lid, ids)
        status, data = Client(self.base).request(
            "GET", f"/api/listings?check_in={d(53)}"
        )
        self.assertEqual(status, 400)

    def test_cancel_booking(self):
        listing = self.make_listing()
        lid = listing["id"]
        status, data = self.book(self.guest, lid, d(60), d(62), 2)
        self.assertEqual(status, 201, data)
        bid = data["booking"]["id"]

        other, _ = self.new_client()
        status, data = other.request("POST", f"/api/bookings/{bid}/cancel", {})
        self.assertEqual(status, 403)
        self.assertIn("error", data)

        status, data = self.guest.request("POST", f"/api/bookings/{bid}/cancel", {})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["booking"]["status"], "cancelled")

        status, data = self.guest.request("POST", f"/api/bookings/{bid}/cancel", {})
        self.assertEqual(status, 400)

        status, data = self.guest.request("POST", "/api/bookings/99999999/cancel", {})
        self.assertEqual(status, 404)

        status, data = self.book(other, lid, d(60), d(62), 2)
        self.assertEqual(status, 201, data)

    def test_my_bookings(self):
        c, user = self.new_client()
        listing = self.make_listing()
        status, data = self.book(c, listing["id"], d(65), d(67), 1)
        self.assertEqual(status, 201, data)
        bid = data["booking"]["id"]
        status, data = c.request("GET", "/api/me/bookings")
        self.assertEqual(status, 200)
        self.assertEqual([b["id"] for b in data["bookings"]], [bid])
        self.assertEqual(set(data["bookings"][0].keys()), BOOKING_KEYS)
        status, data = Client(self.base).request("GET", "/api/me/bookings")
        self.assertEqual(status, 401)

    def test_host_listings_include_bookings(self):
        listing = self.make_listing()
        status, data = self.book(self.guest, listing["id"], d(70), d(72), 2)
        self.assertEqual(status, 201, data)
        bid = data["booking"]["id"]
        status, data = self.host.request("GET", "/api/me/listings")
        self.assertEqual(status, 200)
        found = [l for l in data["listings"] if l["id"] == listing["id"]]
        self.assertEqual(len(found), 1)
        self.assertIn("bookings", found[0])
        self.assertIn(bid, [b["id"] for b in found[0]["bookings"]])
        for b in found[0]["bookings"]:
            self.assertEqual(set(b.keys()), BOOKING_KEYS)

    def test_concurrent_booking(self):
        listing = self.make_listing(max_guests=4)
        lid = listing["id"]
        clients = [self.new_client()[0] for _ in range(6)]
        barrier = threading.Barrier(len(clients))
        results = []
        lock = threading.Lock()

        def worker(c):
            try:
                barrier.wait(timeout=30)
            except threading.BrokenBarrierError:
                pass
            status, _ = self.book(c, lid, d(80), d(83), 2)
            with lock:
                results.append(status)

        threads = [threading.Thread(target=worker, args=(c,)) for c in clients]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        self.assertEqual(len(results), 6, results)
        self.assertEqual(results.count(201), 1, results)
        self.assertEqual(results.count(409), 5, results)

    # ---------- server behavior ----------

    def test_wrong_content_type(self):
        status, data = Client(self.base).request(
            "POST", "/api/auth/login",
            json.dumps({"email": "guest@staynest.test", "password": "password123"}),
            content_type="text/plain",
        )
        self.assertEqual(status, 415)
        self.assertIn("error", data)

    def test_invalid_json(self):
        status, data = Client(self.base).request("POST", "/api/auth/login", "{not json")
        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_unknown_api(self):
        status, data = Client(self.base).request("GET", "/api/nope")
        self.assertEqual(status, 404)
        self.assertIn("error", data)

    def test_method_not_allowed(self):
        status, data = Client(self.base).request("DELETE", "/api/auth/me", {})
        self.assertEqual(status, 405)
        self.assertIn("error", data)

    def test_static_files(self):
        status, res, body = raw_get(self.port, "/static/app.js")
        self.assertEqual(status, 200)
        self.assertTrue(res.getheader("Content-Type", "").startswith("text/javascript"))
        status, res, body = raw_get(self.port, "/")
        self.assertEqual(status, 200)
        self.assertTrue(res.getheader("Content-Type", "").startswith("text/html"))
        self.assertIn(b"<html", body.lower())

    def test_path_traversal(self):
        for path in ("/static/../server.py", "/static/%2e%2e/server.py",
                     "/static/%2E%2E/server.py", "/static/..%2fserver.py",
                     "/static/..%5cserver.py"):
            status, res, body = raw_get(self.port, path)
            self.assertEqual(status, 404, path)
            self.assertNotIn(b"make_server", body)

    def test_security_headers(self):
        for path in ("/api/auth/me", "/", "/api/nope"):
            status, res, body = raw_get(self.port, path)
            self.assertEqual(res.getheader("X-Content-Type-Options"), "nosniff", path)
            self.assertIsNotNone(res.getheader("Content-Security-Policy"), path)

    # ---------- listing stats, filters and sorting ----------

    def test_listing_new_keys(self):
        listing = self.make_listing()
        self.assertIsNone(listing["rating_avg"])
        self.assertEqual(listing["review_count"], 0)
        self.assertIs(listing["is_favorite"], False)
        status, data = Client(self.base).request("GET", "/api/listings")
        self.assertEqual(status, 200)
        for l in data["listings"]:
            self.assertIsInstance(l["review_count"], int)
            self.assertIsInstance(l["is_favorite"], bool)
            self.assertTrue(l["rating_avg"] is None or isinstance(l["rating_avg"], float))
        status, data = self.host.request("GET", "/api/me/listings")
        self.assertEqual(status, 200)
        for l in data["listings"]:
            self.assertEqual(set(l.keys()), LISTING_KEYS | {"bookings"})

    def test_price_filter(self):
        cheap = self.make_listing(price_per_night=1234)["id"]
        pricey = self.make_listing(price_per_night=1236)["id"]
        anon = Client(self.base)

        status, data = anon.request("GET", "/api/listings?min_price=1234&max_price=1235")
        self.assertEqual(status, 200)
        ids = [l["id"] for l in data["listings"]]
        self.assertIn(cheap, ids)
        self.assertNotIn(pricey, ids)
        for l in data["listings"]:
            self.assertTrue(1234 <= l["price_per_night"] <= 1235)

        ids = self.listing_ids(anon, "?min_price=1236")
        self.assertIn(pricey, ids)
        self.assertNotIn(cheap, ids)
        ids = self.listing_ids(anon, "?max_price=1234")
        self.assertIn(cheap, ids)
        self.assertNotIn(pricey, ids)
        ids = self.listing_ids(anon, "?min_price=1236&max_price=1236")
        self.assertEqual(ids, [pricey])
        self.assertIn(cheap, self.listing_ids(anon, "?min_price=0&max_price=1234&sort=price_desc"))

        for query in ("?min_price=-1", "?max_price=abc", "?min_price=1.5",
                      "?min_price=10&max_price=5"):
            status, data = anon.request("GET", "/api/listings" + query)
            self.assertEqual(status, 400, query)
            self.assertIn("error", data)

    def test_sort_orders(self):
        anon = Client(self.base)
        ids = self.listing_ids(anon)
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(self.listing_ids(anon, "?sort=recommended"), ids)
        self.assertEqual(self.listing_ids(anon, "?sort=newest"), sorted(ids, reverse=True))

        status, data = anon.request("GET", "/api/listings?sort=price_asc")
        self.assertEqual(status, 200)
        keys = [(l["price_per_night"], l["id"]) for l in data["listings"]]
        self.assertEqual(keys, sorted(keys))

        status, data = anon.request("GET", "/api/listings?sort=price_desc")
        self.assertEqual(status, 200)
        keys = [(-l["price_per_night"], l["id"]) for l in data["listings"]]
        self.assertEqual(keys, sorted(keys))

        status, data = anon.request("GET", "/api/listings?sort=rating")
        self.assertEqual(status, 200)
        listings = data["listings"]
        keys = [
            (l["rating_avg"] is None, -(l["rating_avg"] or 0), -l["review_count"], l["id"])
            for l in listings
        ]
        self.assertEqual(keys, sorted(keys))
        self.assertIsNotNone(listings[0]["rating_avg"])
        self.assertIsNone(listings[-1]["rating_avg"])

        status, data = anon.request("GET", "/api/listings?sort=price_asc&city=lisbon")
        self.assertEqual(status, 200)
        for query in ("?sort=cheapest", "?sort=PRICE_ASC", "?sort=id"):
            status, data = anon.request("GET", "/api/listings" + query)
            self.assertEqual(status, 400, query)
            self.assertIn("error", data)

    def test_listing_detail_has_reviews(self):
        listing = self.make_listing()
        status, data = Client(self.base).request("GET", f"/api/listings/{listing['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(data["reviews"], [])

        status, data = Client(self.base).request("GET", "/api/listings?sort=rating")
        rated = data["listings"][0]
        self.assertGreater(rated["review_count"], 0)
        status, data = Client(self.base).request("GET", f"/api/listings/{rated['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["reviews"]), rated["review_count"])
        for r in data["reviews"]:
            self.assertEqual(set(r.keys()), REVIEW_KEYS)
            self.assertEqual(r["listing_id"], rated["id"])
        created = [r["created_at"] for r in data["reviews"]]
        self.assertEqual(created, sorted(created, reverse=True))

    def test_seeded_reviews(self):
        status, data = Client(self.base).request("GET", "/api/listings")
        self.assertEqual(status, 200)
        seeded = sorted(data["listings"], key=lambda l: l["id"])[:8]
        reviewed = [l for l in seeded if l["review_count"] > 0]
        unreviewed = [l for l in seeded if l["review_count"] == 0]
        self.assertGreaterEqual(len(reviewed), 5)
        self.assertGreaterEqual(len(unreviewed), 2)
        for l in unreviewed:
            self.assertIsNone(l["rating_avg"])
        for l in reviewed:
            status, detail = Client(self.base).request("GET", f"/api/listings/{l['id']}")
            self.assertEqual(status, 200)
            ratings = [r["rating"] for r in detail["reviews"]]
            self.assertEqual(len(ratings), l["review_count"])
            self.assertTrue(all(3 <= r <= 5 for r in ratings), ratings)
            self.assertEqual(l["rating_avg"], round(sum(ratings) / len(ratings), 2))
            for r in detail["reviews"]:
                self.assertGreaterEqual(len(r["comment"]), 3)

        lee = Client(self.base)
        status, data = lee.login("lee@staynest.test", "password123")
        self.assertEqual(status, 200, data)
        status, data = lee.request("GET", "/api/me/bookings")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data["bookings"]), 1)
        for b in data["bookings"]:
            self.assertEqual(set(b.keys()), BOOKING_KEYS)
            self.assertEqual(b["status"], "confirmed")
            self.assertLess(b["check_out"], d(0))
            self.assertIsNotNone(b["review_id"])
            self.assertIs(b["can_review"], False)
            self.assertGreaterEqual(b["nights"], 2)
            self.assertLessEqual(b["nights"], 5)
            price = [l for l in seeded if l["id"] == b["listing_id"]][0]["price_per_night"]
            self.assertEqual(b["total_price"], b["nights"] * price)

        status, data = self.guest.request("GET", "/api/me/bookings")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len([b for b in data["bookings"] if b["review_id"] is not None]), 1)

    # ---------- editing listings ----------

    def test_update_listing(self):
        listing = self.make_listing(price_per_night=100, city="Oldtown")
        lid = listing["id"]
        path = f"/api/listings/{lid}"

        status, data = self.host.request(
            "PATCH", path, {"title": "Renamed Cottage", "price_per_night": 140, "unknown": "x"}
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(set(data["listing"].keys()), LISTING_KEYS)
        self.assertEqual(data["listing"]["title"], "Renamed Cottage")
        self.assertEqual(data["listing"]["price_per_night"], 140)
        self.assertEqual(data["listing"]["city"], "Oldtown")

        status, data = Client(self.base).request("GET", path)
        self.assertEqual(data["listing"]["title"], "Renamed Cottage")
        self.assertEqual(data["listing"]["price_per_night"], 140)

        status, data = self.host.request("PATCH", path, {"max_guests": "6", "image_url": None})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["listing"]["max_guests"], 6)
        self.assertEqual(data["listing"]["image_url"], "")

        status, data = self.guest.request("PATCH", path, {"title": "Hijacked title"})
        self.assertEqual(status, 403)
        self.assertIn("error", data)
        status, data = Client(self.base).request("PATCH", path, {"title": "Anon title"})
        self.assertEqual(status, 401)
        status, data = self.host.request("PATCH", "/api/listings/99999999", {"title": "Nope nope"})
        self.assertEqual(status, 404)

        for body in ({"price_per_night": 0}, {"title": "x"}, {"bedrooms": True},
                     {"image_url": "javascript:alert(1)"}, {"description": None},
                     {"title": "Valid Title", "max_guests": 99}):
            status, data = self.host.request("PATCH", path, body)
            self.assertEqual(status, 400, body)
            self.assertIn("error", data)
        for body in ({}, {"foo": 1}, None):
            status, data = self.host.request("PATCH", path, body)
            self.assertEqual(status, 400, body)

        status, data = Client(self.base).request("GET", path)
        self.assertEqual(data["listing"]["title"], "Renamed Cottage")
        self.assertEqual(data["listing"]["max_guests"], 6)

        status, data = self.host.request(
            "PATCH", path, json.dumps({"title": "Plain text"}), content_type="text/plain"
        )
        self.assertEqual(status, 415)
        status, data = self.host.request("PATCH", "/api/me/listings", {"title": "Wrong route"})
        self.assertEqual(status, 405)

    # ---------- favorites ----------

    def test_favorites(self):
        c, _ = self.new_client()
        a = self.make_listing()["id"]
        b = self.make_listing()["id"]
        anon = Client(self.base)

        status, data = anon.request("POST", f"/api/listings/{a}/favorite", {})
        self.assertEqual(status, 401)
        status, data = anon.request("GET", "/api/me/favorites")
        self.assertEqual(status, 401)

        for _ in range(2):
            status, data = c.request("POST", f"/api/listings/{a}/favorite", {})
            self.assertEqual(status, 200, data)
            self.assertEqual(data, {"is_favorite": True})
        status, data = c.request("POST", f"/api/listings/{b}/favorite", {})
        self.assertEqual(status, 200)

        def favs(client):
            status, data = client.request("GET", "/api/listings")
            self.assertEqual(status, 200)
            return {l["id"]: l["is_favorite"] for l in data["listings"]}

        self.assertTrue(favs(c)[a])
        self.assertTrue(favs(c)[b])
        self.assertFalse(favs(anon)[a])
        self.assertFalse(favs(self.guest)[a])
        status, data = c.request("GET", f"/api/listings/{a}")
        self.assertIs(data["listing"]["is_favorite"], True)
        status, data = anon.request("GET", f"/api/listings/{a}")
        self.assertIs(data["listing"]["is_favorite"], False)
        status, data = self.guest.request("GET", f"/api/listings/{a}")
        self.assertIs(data["listing"]["is_favorite"], False)

        status, data = c.request("GET", "/api/me/favorites")
        self.assertEqual(status, 200)
        self.assertEqual([l["id"] for l in data["listings"]], [b, a])
        for l in data["listings"]:
            self.assertEqual(set(l.keys()), LISTING_KEYS)
            self.assertIs(l["is_favorite"], True)

        for _ in range(2):
            status, data = c.request("DELETE", f"/api/listings/{a}/favorite", {})
            self.assertEqual(status, 200, data)
            self.assertEqual(data, {"is_favorite": False})
        status, data = c.request("GET", "/api/me/favorites")
        self.assertEqual([l["id"] for l in data["listings"]], [b])
        self.assertFalse(favs(c)[a])

        status, data = self.guest.request("GET", "/api/me/favorites")
        self.assertEqual(status, 200)
        self.assertNotIn(b, [l["id"] for l in data["listings"]])

        status, data = c.request("POST", "/api/listings/99999999/favorite", {})
        self.assertEqual(status, 404)
        status, data = c.request("DELETE", "/api/listings/99999999/favorite", {})
        self.assertEqual(status, 404)

    # ---------- reviews ----------

    def test_review_flow(self):
        c, user = self.new_client(name="Rita Reviewer")
        listing = self.make_listing(price_per_night=100)
        lid = listing["id"]
        bid = self.insert_booking(lid, user["id"], d(-12), d(-9))

        booking = self.find_booking(c, bid)
        self.assertEqual(set(booking.keys()), BOOKING_KEYS)
        self.assertIs(booking["can_review"], True)
        self.assertIsNone(booking["review_id"])

        status, data = self.review(Client(self.base), bid)
        self.assertEqual(status, 401)
        status, data = self.review(self.guest, bid)
        self.assertEqual(status, 403)
        self.assertIn("error", data)
        status, data = self.review(c, 99999999)
        self.assertEqual(status, 404)
        for rating, comment in ((0, "Fine stay."), (6, "Fine stay."), (True, "Fine stay."),
                                (4.5, "Fine stay."), ("abc", "Fine stay."), (None, "Fine stay."),
                                (4, "hi"), (4, "   "), (4, None), (4, "x" * 1001)):
            status, data = self.review(c, bid, rating, comment)
            self.assertEqual(status, 400, (rating, comment))
            self.assertIn("error", data)

        status, data = self.review(c, bid, 4, "  Comfortable and quiet, great host.  ")
        self.assertEqual(status, 201, data)
        review = data["review"]
        self.assertEqual(set(review.keys()), REVIEW_KEYS)
        self.assertEqual(review["rating"], 4)
        self.assertEqual(review["comment"], "Comfortable and quiet, great host.")
        self.assertEqual(review["author_name"], "Rita Reviewer")
        self.assertEqual(review["listing_id"], lid)
        self.assertEqual(review["booking_id"], bid)

        status, data = self.review(c, bid, 5, "Trying to review twice.")
        self.assertEqual(status, 409)
        self.assertIn("error", data)

        booking = self.find_booking(c, bid)
        self.assertIs(booking["can_review"], False)
        self.assertEqual(booking["review_id"], review["id"])

        status, data = Client(self.base).request("GET", f"/api/listings/{lid}")
        self.assertEqual(data["listing"]["rating_avg"], 4.0)
        self.assertEqual(data["listing"]["review_count"], 1)
        self.assertEqual([r["id"] for r in data["reviews"]], [review["id"]])

        c2, user2 = self.new_client()
        bid2 = self.insert_booking(lid, user2["id"], d(-20), d(-17))
        status, data = self.review(c2, bid2, "5", "Spotless and very comfortable.")
        self.assertEqual(status, 201, data)
        rid2 = data["review"]["id"]
        status, data = Client(self.base).request("GET", f"/api/listings/{lid}")
        self.assertEqual(data["listing"]["rating_avg"], 4.5)
        self.assertEqual(data["listing"]["review_count"], 2)
        self.assertEqual(data["reviews"][0]["id"], rid2)
        status, data = Client(self.base).request("GET", "/api/listings")
        entry = [l for l in data["listings"] if l["id"] == lid][0]
        self.assertEqual((entry["rating_avg"], entry["review_count"]), (4.5, 2))

        status, data = self.book(c, lid, d(90), d(92), 1)
        self.assertEqual(status, 201, data)
        future_bid = data["booking"]["id"]
        self.assertIs(data["booking"]["can_review"], False)
        status, data = self.review(c, future_bid)
        self.assertEqual(status, 400)

        cancelled_bid = self.insert_booking(lid, user["id"], d(-30), d(-28), status="cancelled")
        self.assertIs(self.find_booking(c, cancelled_bid)["can_review"], False)
        status, data = self.review(c, cancelled_bid)
        self.assertEqual(status, 400)

        status, data = self.host.request("GET", "/api/me/listings")
        found = [l for l in data["listings"] if l["id"] == lid][0]
        self.assertEqual(found["review_count"], 2)
        by_id = {b["id"]: b for b in found["bookings"]}
        self.assertEqual(by_id[bid]["review_id"], review["id"])

    def test_concurrent_review(self):
        c, user = self.new_client()
        listing = self.make_listing()
        bid = self.insert_booking(listing["id"], user["id"], d(-8), d(-6))
        barrier = threading.Barrier(6)
        results = []
        lock = threading.Lock()

        def worker():
            try:
                barrier.wait(timeout=30)
            except threading.BrokenBarrierError:
                pass
            status, _ = self.review(c, bid)
            with lock:
                results.append(status)

        threads = [threading.Thread(target=worker) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        self.assertEqual(len(results), 6, results)
        self.assertEqual(results.count(201), 1, results)
        self.assertEqual(results.count(409), 5, results)

    # ---------- login rate limiting ----------

    def test_login_rate_limit_account(self):
        _, _, email = Client(self.base).signup()
        for _ in range(5):
            status, data = Client(self.base).login(email, "wrong-password")
            self.assertEqual(status, 401)
        status, data = Client(self.base).login(email, "password123")
        self.assertEqual(status, 429)
        self.assertIn("error", data)
        status, data = Client(self.base).login("guest@staynest.test", "password123")
        self.assertEqual(status, 200)
        auth.reset_login_limits()
        status, data = Client(self.base).login(email, "password123")
        self.assertEqual(status, 200)

    def test_login_success_clears_account_failures(self):
        _, _, email = Client(self.base).signup()
        for _ in range(4):
            status, _ = Client(self.base).login(email, "wrong-password")
            self.assertEqual(status, 401)
        status, _ = Client(self.base).login(email, "password123")
        self.assertEqual(status, 200)
        for _ in range(4):
            status, _ = Client(self.base).login(email, "wrong-password")
            self.assertEqual(status, 401)
        status, _ = Client(self.base).login(email, "password123")
        self.assertEqual(status, 200)

    def test_login_rate_limit_ip(self):
        for _ in range(30):
            status, _ = Client(self.base).login(
                f"nobody-{uuid.uuid4().hex}@example.test", "wrong-password"
            )
            self.assertEqual(status, 401)
        status, data = Client(self.base).login("guest@staynest.test", "password123")
        self.assertEqual(status, 429)
        self.assertIn("error", data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
