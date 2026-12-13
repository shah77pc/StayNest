"""StayNest JSON API handlers.

Every handler takes a Ctx and returns a Resp, or raises ApiError for client
errors. All SQL is parameterized. This module imports only `auth` among the
project modules; the server does routing, body parsing and cookie handling.
"""

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Callable

import auth


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class Ctx:
    conn: sqlite3.Connection
    user: sqlite3.Row | None
    params: dict[str, str]
    query: dict[str, str]
    body: dict
    token: str | None
    ip: str = "127.0.0.1"


@dataclass
class Resp:
    status: int
    data: object
    set_cookie: str | None = None


# A well-formed hash that never matches; used so that logins for unknown
# emails take about as long as logins with a wrong password.
_DUMMY_HASH = "pbkdf2_sha256$200000$" + "00" * 16 + "$" + "00" * 32

MAX_NIGHTS = 60
MAX_REVIEWS_SHOWN = 50
MAX_PRICE_FILTER = 999_999_999_999

# The first placeholder is the viewer's user id (or None when logged out);
# it drives is_favorite. Rating stats come from indexed correlated subqueries,
# so list endpoints stay a single query.
LISTING_SELECT = (
    "SELECT l.id, l.host_id, u.name AS host_name, l.title, l.description, "
    "l.city, l.country, l.price_per_night, l.max_guests, l.bedrooms, "
    "l.image_url, l.created_at, "
    "(SELECT ROUND(AVG(r.rating), 2) FROM reviews r WHERE r.listing_id = l.id) AS rating_avg, "
    "(SELECT COUNT(*) FROM reviews r WHERE r.listing_id = l.id) AS review_count, "
    "EXISTS (SELECT 1 FROM favorites f WHERE f.user_id = ? AND f.listing_id = l.id) AS is_favorite "
    "FROM listings l JOIN users u ON u.id = l.host_id"
)

BOOKING_SELECT = (
    "SELECT b.id, b.listing_id, l.title AS listing_title, l.city AS listing_city, "
    "l.country AS listing_country, l.image_url AS listing_image_url, "
    "b.guest_id, g.name AS guest_name, b.check_in, b.check_out, b.guests, "
    "b.total_price, b.status, b.created_at, rv.id AS review_id "
    "FROM bookings b "
    "JOIN listings l ON l.id = b.listing_id "
    "JOIN users g ON g.id = b.guest_id "
    "LEFT JOIN reviews rv ON rv.booking_id = b.id"
)

REVIEW_SELECT = (
    "SELECT r.id, r.listing_id, r.booking_id, a.name AS author_name, r.rating, "
    "r.comment, r.created_at "
    "FROM reviews r JOIN users a ON a.id = r.author_id"
)

# sort value -> ORDER BY clause (constant SQL, never built from the request).
# For "rating" the IS NULL term keeps unrated listings last explicitly.
LISTING_SORTS = {
    "recommended": "l.id",
    "price_asc": "l.price_per_night, l.id",
    "price_desc": "l.price_per_night DESC, l.id",
    "rating": "rating_avg IS NULL, rating_avg DESC, review_count DESC, l.id",
    "newest": "l.id DESC",
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _today() -> date:
    return datetime.now(timezone.utc).date()


def _require_user(ctx: Ctx) -> sqlite3.Row:
    if ctx.user is None:
        raise ApiError(401, "Login required")
    return ctx.user


def _body(ctx: Ctx) -> dict:
    return ctx.body if isinstance(ctx.body, dict) else {}


def _viewer_id(ctx: Ctx) -> int | None:
    return ctx.user["id"] if ctx.user is not None else None


def _user_json(row) -> dict | None:
    if row is None:
        return None
    return {"id": row["id"], "email": row["email"], "name": row["name"]}


def _listing_json(row) -> dict:
    return {
        "id": row["id"],
        "host_id": row["host_id"],
        "host_name": row["host_name"],
        "title": row["title"],
        "description": row["description"],
        "city": row["city"],
        "country": row["country"],
        "price_per_night": row["price_per_night"],
        "max_guests": row["max_guests"],
        "bedrooms": row["bedrooms"],
        "image_url": row["image_url"],
        "created_at": row["created_at"],
        "rating_avg": round(float(row["rating_avg"]), 2) if row["rating_avg"] is not None else None,
        "review_count": int(row["review_count"]),
        "is_favorite": bool(row["is_favorite"]),
    }


def _nights(check_in: str, check_out: str) -> int:
    try:
        return (date.fromisoformat(check_out) - date.fromisoformat(check_in)).days
    except (TypeError, ValueError):
        return 0


def _booking_json(row) -> dict:
    return {
        "id": row["id"],
        "listing_id": row["listing_id"],
        "listing_title": row["listing_title"],
        "listing_city": row["listing_city"],
        "listing_country": row["listing_country"],
        "listing_image_url": row["listing_image_url"],
        "guest_id": row["guest_id"],
        "guest_name": row["guest_name"],
        "check_in": row["check_in"],
        "check_out": row["check_out"],
        "nights": _nights(row["check_in"], row["check_out"]),
        "guests": row["guests"],
        "total_price": row["total_price"],
        "status": row["status"],
        "created_at": row["created_at"],
        "review_id": row["review_id"],
        "can_review": (
            row["status"] == "confirmed"
            and row["check_out"] <= _today().isoformat()
            and row["review_id"] is None
        ),
    }


def _review_json(row) -> dict:
    return {
        "id": row["id"],
        "listing_id": row["listing_id"],
        "booking_id": row["booking_id"],
        "author_name": row["author_name"],
        "rating": row["rating"],
        "comment": row["comment"],
        "created_at": row["created_at"],
    }


def _get_listing(conn, listing_id: int, viewer_id: int | None = None):
    return conn.execute(LISTING_SELECT + " WHERE l.id = ?", (viewer_id, listing_id)).fetchone()


def _require_listing(conn, listing_id: int) -> None:
    if conn.execute("SELECT 1 FROM listings WHERE id = ?", (listing_id,)).fetchone() is None:
        raise ApiError(404, "Listing not found")


def _get_booking(conn, booking_id: int):
    return conn.execute(BOOKING_SELECT + " WHERE b.id = ?", (booking_id,)).fetchone()


def _param_id(ctx: Ctx) -> int:
    raw = ctx.params.get("id", "")
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdigit() or len(raw) > 18:
        raise ApiError(404, "Not found")
    return int(raw)


def _parse_int(value, name: str, lo: int, hi: int) -> int:
    if isinstance(value, bool):
        raise ApiError(400, f"{name} must be a whole number")
    if isinstance(value, int):
        n = value
    elif isinstance(value, str):
        s = value.strip()
        if not s or len(s) > 12 or not s.isascii() or not s.isdigit():
            raise ApiError(400, f"{name} must be a whole number")
        n = int(s)
    else:
        raise ApiError(400, f"{name} must be a whole number")
    if n < lo or n > hi:
        raise ApiError(400, f"{name} must be between {lo} and {hi}")
    return n


def _parse_text(value, name: str, lo: int, hi: int) -> str:
    if not isinstance(value, str):
        raise ApiError(400, f"{name} is required")
    s = value.strip()
    if len(s) < lo or len(s) > hi:
        raise ApiError(400, f"{name} must be {lo}-{hi} characters")
    if "\x00" in s:
        raise ApiError(400, f"{name} contains invalid characters")
    return s


def _parse_date(value, name: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise ApiError(400, f"{name} must be a date in YYYY-MM-DD format")
    try:
        d = date.fromisoformat(value)
    except ValueError:
        raise ApiError(400, f"{name} must be a date in YYYY-MM-DD format")
    if d.isoformat() != value:
        raise ApiError(400, f"{name} must be a date in YYYY-MM-DD format")
    return d


LOCAL_ILLUSTRATIONS = frozenset(
    "/static/destinations/" + name + ".svg"
    for name in ("lisbon", "kyoto", "cape-town", "mexico-city", "reykjavik",
                 "vancouver", "marrakesh", "hobart")
)


def _parse_image_url(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ApiError(400, "image_url must be a string")
    s = value.strip()
    if s == "" or s in LOCAL_ILLUSTRATIONS:
        return s
    if len(s) > 500 or not s.startswith("https://") or len(s) <= len("https://"):
        raise ApiError(400, "image_url must be an https:// URL or built-in destination illustration")
    for ch in s:
        if ord(ch) < 33 or ord(ch) == 127 or ch in "\"'<>\\`":
            raise ApiError(400, "image_url contains invalid characters")
    return s


def _valid_email(email: str) -> bool:
    if not email or len(email) > 254:
        return False
    if any(c.isspace() for c in email):
        return False
    at = email.rfind("@")
    if at <= 0:
        return False
    domain = email[at + 1:]
    dot = domain.find(".")
    return dot > 0 and dot < len(domain) - 1


# column -> validator, shared by create and update so the rules stay identical.
# Update SQL takes its column names from these keys, never from the request.
LISTING_FIELDS: dict[str, Callable] = {
    "title": lambda v: _parse_text(v, "Title", 3, 100),
    "description": lambda v: _parse_text(v, "Description", 10, 2000),
    "city": lambda v: _parse_text(v, "City", 1, 80),
    "country": lambda v: _parse_text(v, "Country", 1, 80),
    "price_per_night": lambda v: _parse_int(v, "price_per_night", 1, 100000),
    "max_guests": lambda v: _parse_int(v, "max_guests", 1, 16),
    "bedrooms": lambda v: _parse_int(v, "bedrooms", 0, 20),
    "image_url": _parse_image_url,
}


def _query_int(q: dict, name: str, lo: int, hi: int) -> int | None:
    raw = q.get(name)
    if raw is None or raw.strip() == "":
        return None
    return _parse_int(raw, name, lo, hi)


# ---------------------------------------------------------------------------
# auth
# ---------------------------------------------------------------------------

def signup(ctx: Ctx) -> Resp:
    body = _body(ctx)
    raw_email = body.get("email")
    if not isinstance(raw_email, str):
        raise ApiError(400, "A valid email is required")
    email = raw_email.strip().lower()
    if not _valid_email(email):
        raise ApiError(400, "A valid email is required")
    name = _parse_text(body.get("name"), "Name", 1, 80)
    password = body.get("password")
    if not isinstance(password, str) or len(password) < 8 or len(password) > 200:
        raise ApiError(400, "Password must be 8-200 characters")

    existing = ctx.conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    if existing is not None:
        raise ApiError(409, "An account with that email already exists")
    pw_hash = auth.hash_password(password)
    try:
        cur = ctx.conn.execute(
            "INSERT INTO users (email, name, password_hash) VALUES (?, ?, ?)",
            (email, name, pw_hash),
        )
    except sqlite3.IntegrityError:
        raise ApiError(409, "An account with that email already exists")
    user_id = cur.lastrowid
    token = auth.create_session(ctx.conn, user_id)
    return Resp(201, {"user": {"id": user_id, "email": email, "name": name}}, token)


def login(ctx: Ctx) -> Resp:
    body = _body(ctx)
    raw_email = body.get("email")
    password = body.get("password")
    if not isinstance(raw_email, str) or not isinstance(password, str):
        raise ApiError(400, "Email and password are required")
    email = raw_email.strip().lower()
    # Counted as a failure until the password checks out.
    attempt = auth.begin_login_attempt(ctx.ip, email)
    if attempt is None:
        raise ApiError(429, "Too many login attempts. Try again in a few minutes.")
    row = ctx.conn.execute(
        "SELECT id, email, name, password_hash FROM users WHERE email = ?", (email,)
    ).fetchone()
    if row is None:
        auth.verify_password(password, _DUMMY_HASH)
        raise ApiError(401, "Invalid email or password")
    if not auth.verify_password(password, row["password_hash"]):
        raise ApiError(401, "Invalid email or password")
    auth.login_succeeded(ctx.ip, email, attempt)
    token = auth.create_session(ctx.conn, row["id"])
    return Resp(200, {"user": _user_json(row)}, token)


def logout(ctx: Ctx) -> Resp:
    auth.delete_session(ctx.conn, ctx.token)
    return Resp(200, {"ok": True}, "")


def me(ctx: Ctx) -> Resp:
    return Resp(200, {"user": _user_json(ctx.user)})


# ---------------------------------------------------------------------------
# listings
# ---------------------------------------------------------------------------

def list_listings(ctx: Ctx) -> Resp:
    q = ctx.query or {}
    where = []
    args: list = []

    city = q.get("city")
    if city is not None:
        city = city.strip()
        if len(city) > 80:
            raise ApiError(400, "city is too long")
        if city:
            where.append(
                "(instr(lower(l.city), lower(?)) > 0 OR instr(lower(l.country), lower(?)) > 0)"
            )
            args.extend([city, city])

    guests = q.get("guests")
    if guests is not None and guests.strip() != "":
        g = _parse_int(guests, "guests", 1, 1000)
        where.append("l.max_guests >= ?")
        args.append(g)

    ci_raw = q.get("check_in")
    co_raw = q.get("check_out")
    ci_raw = ci_raw.strip() if isinstance(ci_raw, str) else ""
    co_raw = co_raw.strip() if isinstance(co_raw, str) else ""
    if ci_raw or co_raw:
        if not ci_raw or not co_raw:
            raise ApiError(400, "Both check_in and check_out are required")
        ci = _parse_date(ci_raw, "check_in")
        co = _parse_date(co_raw, "check_out")
        if co <= ci:
            raise ApiError(400, "check_out must be after check_in")
        where.append(
            "NOT EXISTS (SELECT 1 FROM bookings b WHERE b.listing_id = l.id "
            "AND b.status = 'confirmed' AND b.check_in < ? AND ? < b.check_out)"
        )
        args.extend([co.isoformat(), ci.isoformat()])

    min_price = _query_int(q, "min_price", 0, MAX_PRICE_FILTER)
    max_price = _query_int(q, "max_price", 0, MAX_PRICE_FILTER)
    if min_price is not None and max_price is not None and min_price > max_price:
        raise ApiError(400, "min_price cannot be greater than max_price")
    if min_price is not None:
        where.append("l.price_per_night >= ?")
        args.append(min_price)
    if max_price is not None:
        where.append("l.price_per_night <= ?")
        args.append(max_price)

    sort = q.get("sort")
    sort = sort.strip() if isinstance(sort, str) else ""
    if not sort:
        sort = "recommended"
    if sort not in LISTING_SORTS:
        raise ApiError(400, "sort must be one of: " + ", ".join(LISTING_SORTS))

    sql = LISTING_SELECT
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY " + LISTING_SORTS[sort]
    rows = ctx.conn.execute(sql, [_viewer_id(ctx), *args]).fetchall()
    return Resp(200, {"listings": [_listing_json(r) for r in rows]})


def get_listing(ctx: Ctx) -> Resp:
    listing_id = _param_id(ctx)
    row = _get_listing(ctx.conn, listing_id, _viewer_id(ctx))
    if row is None:
        raise ApiError(404, "Listing not found")
    ranges = ctx.conn.execute(
        "SELECT check_in, check_out FROM bookings WHERE listing_id = ? "
        "AND status = 'confirmed' AND check_out > ? ORDER BY check_in",
        (listing_id, _today().isoformat()),
    ).fetchall()
    reviews = ctx.conn.execute(
        REVIEW_SELECT + " WHERE r.listing_id = ? ORDER BY r.created_at DESC, r.id DESC LIMIT ?",
        (listing_id, MAX_REVIEWS_SHOWN),
    ).fetchall()
    return Resp(200, {
        "listing": _listing_json(row),
        "booked_ranges": [{"check_in": r["check_in"], "check_out": r["check_out"]} for r in ranges],
        "reviews": [_review_json(r) for r in reviews],
    })


def create_listing(ctx: Ctx) -> Resp:
    user = _require_user(ctx)
    body = _body(ctx)
    v = {name: parse(body.get(name)) for name, parse in LISTING_FIELDS.items()}
    cur = ctx.conn.execute(
        "INSERT INTO listings (host_id, title, description, city, country, "
        "price_per_night, max_guests, bedrooms, image_url) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            user["id"], v["title"], v["description"], v["city"], v["country"],
            v["price_per_night"], v["max_guests"], v["bedrooms"], v["image_url"],
        ),
    )
    row = _get_listing(ctx.conn, cur.lastrowid, user["id"])
    return Resp(201, {"listing": _listing_json(row)})


def update_listing(ctx: Ctx) -> Resp:
    user = _require_user(ctx)
    listing_id = _param_id(ctx)
    row = ctx.conn.execute("SELECT id, host_id FROM listings WHERE id = ?", (listing_id,)).fetchone()
    if row is None:
        raise ApiError(404, "Listing not found")
    if row["host_id"] != user["id"]:
        raise ApiError(403, "Not your listing")
    body = _body(ctx)
    changes = {name: parse(body[name]) for name, parse in LISTING_FIELDS.items() if name in body}
    if not changes:
        raise ApiError(400, "No editable fields provided")
    assignments = ", ".join(f"{name} = ?" for name in changes)
    cur = ctx.conn.execute(
        f"UPDATE listings SET {assignments} WHERE id = ? AND host_id = ?",
        (*changes.values(), listing_id, user["id"]),
    )
    updated = _get_listing(ctx.conn, listing_id, user["id"]) if cur.rowcount else None
    if updated is None:
        raise ApiError(404, "Listing not found")
    return Resp(200, {"listing": _listing_json(updated)})


def delete_listing(ctx: Ctx) -> Resp:
    user = _require_user(ctx)
    listing_id = _param_id(ctx)
    row = ctx.conn.execute("SELECT id, host_id FROM listings WHERE id = ?", (listing_id,)).fetchone()
    if row is None:
        raise ApiError(404, "Listing not found")
    if row["host_id"] != user["id"]:
        raise ApiError(403, "Not your listing")
    ctx.conn.execute("DELETE FROM listings WHERE id = ? AND host_id = ?", (listing_id, user["id"]))
    return Resp(200, {"ok": True})


# ---------------------------------------------------------------------------
# favorites
# ---------------------------------------------------------------------------

def add_favorite(ctx: Ctx) -> Resp:
    user = _require_user(ctx)
    listing_id = _param_id(ctx)
    _require_listing(ctx.conn, listing_id)
    try:
        ctx.conn.execute(
            "INSERT OR IGNORE INTO favorites (user_id, listing_id) VALUES (?, ?)",
            (user["id"], listing_id),
        )
    except sqlite3.IntegrityError:
        # The listing was deleted after the existence check.
        raise ApiError(404, "Listing not found")
    return Resp(200, {"is_favorite": True})


def remove_favorite(ctx: Ctx) -> Resp:
    user = _require_user(ctx)
    listing_id = _param_id(ctx)
    _require_listing(ctx.conn, listing_id)
    ctx.conn.execute(
        "DELETE FROM favorites WHERE user_id = ? AND listing_id = ?", (user["id"], listing_id)
    )
    return Resp(200, {"is_favorite": False})


def my_favorites(ctx: Ctx) -> Resp:
    user = _require_user(ctx)
    rows = ctx.conn.execute(
        LISTING_SELECT + " JOIN favorites fav ON fav.listing_id = l.id AND fav.user_id = ? "
        "ORDER BY fav.created_at DESC, l.id DESC",
        (user["id"], user["id"]),
    ).fetchall()
    return Resp(200, {"listings": [_listing_json(r) for r in rows]})


# ---------------------------------------------------------------------------
# bookings
# ---------------------------------------------------------------------------

def create_booking(ctx: Ctx) -> Resp:
    user = _require_user(ctx)
    listing_id = _param_id(ctx)
    body = _body(ctx)

    listing = _get_listing(ctx.conn, listing_id)
    if listing is None:
        raise ApiError(404, "Listing not found")
    if listing["host_id"] == user["id"]:
        raise ApiError(400, "You cannot book your own listing")

    ci = _parse_date(body.get("check_in"), "check_in")
    co = _parse_date(body.get("check_out"), "check_out")
    if ci < _today():
        raise ApiError(400, "check_in cannot be in the past")
    if co <= ci:
        raise ApiError(400, "check_out must be after check_in")
    nights = (co - ci).days
    if nights > MAX_NIGHTS:
        raise ApiError(400, f"Stays are limited to {MAX_NIGHTS} nights")
    guests = _parse_int(body.get("guests"), "guests", 1, listing["max_guests"])

    ci_s, co_s = ci.isoformat(), co.isoformat()
    conn = ctx.conn
    conn.execute("BEGIN IMMEDIATE")
    try:
        # Re-read the price inside the write lock so it is consistent.
        cur_listing = conn.execute(
            "SELECT price_per_night FROM listings WHERE id = ?", (listing_id,)
        ).fetchone()
        if cur_listing is None:
            raise ApiError(404, "Listing not found")
        clash = conn.execute(
            "SELECT 1 FROM bookings WHERE listing_id = ? AND status = 'confirmed' "
            "AND check_in < ? AND ? < check_out LIMIT 1",
            (listing_id, co_s, ci_s),
        ).fetchone()
        if clash is not None:
            raise ApiError(409, "Those dates are not available")
        total = nights * cur_listing["price_per_night"]
        cur = conn.execute(
            "INSERT INTO bookings (listing_id, guest_id, check_in, check_out, guests, total_price) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (listing_id, user["id"], ci_s, co_s, guests, total),
        )
        booking_id = cur.lastrowid
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise

    row = _get_booking(conn, booking_id)
    return Resp(201, {"booking": _booking_json(row)})


def my_bookings(ctx: Ctx) -> Resp:
    user = _require_user(ctx)
    rows = ctx.conn.execute(
        BOOKING_SELECT + " WHERE b.guest_id = ? ORDER BY b.check_in DESC, b.id DESC",
        (user["id"],),
    ).fetchall()
    return Resp(200, {"bookings": [_booking_json(r) for r in rows]})


def cancel_booking(ctx: Ctx) -> Resp:
    user = _require_user(ctx)
    booking_id = _param_id(ctx)
    row = ctx.conn.execute(
        "SELECT id, guest_id, check_in, status FROM bookings WHERE id = ?", (booking_id,)
    ).fetchone()
    if row is None:
        raise ApiError(404, "Booking not found")
    if row["guest_id"] != user["id"]:
        raise ApiError(403, "Not your booking")
    if row["status"] == "cancelled":
        raise ApiError(400, "Booking is already cancelled")
    if row["check_in"] <= _today().isoformat():
        raise ApiError(400, "Cannot cancel a booking that has started")
    cur = ctx.conn.execute(
        "UPDATE bookings SET status = 'cancelled' WHERE id = ? AND guest_id = ? AND status = 'confirmed'",
        (booking_id, user["id"]),
    )
    if cur.rowcount == 0:
        raise ApiError(400, "Booking is already cancelled")
    updated = _get_booking(ctx.conn, booking_id)
    return Resp(200, {"booking": _booking_json(updated)})


def my_listings(ctx: Ctx) -> Resp:
    user = _require_user(ctx)
    rows = ctx.conn.execute(
        LISTING_SELECT + " WHERE l.host_id = ? ORDER BY l.id DESC", (user["id"], user["id"])
    ).fetchall()
    # One query for the bookings of all of the host's listings, grouped here.
    brows = ctx.conn.execute(
        BOOKING_SELECT + " WHERE l.host_id = ? ORDER BY b.check_in, b.id", (user["id"],)
    ).fetchall()
    by_listing: dict[int, list] = {}
    for b in brows:
        by_listing.setdefault(b["listing_id"], []).append(_booking_json(b))
    result = []
    for r in rows:
        item = _listing_json(r)
        item["bookings"] = by_listing.get(r["id"], [])
        result.append(item)
    return Resp(200, {"listings": result})


# ---------------------------------------------------------------------------
# reviews
# ---------------------------------------------------------------------------

def create_review(ctx: Ctx) -> Resp:
    user = _require_user(ctx)
    booking_id = _param_id(ctx)
    conn = ctx.conn
    booking = conn.execute(
        "SELECT id, guest_id FROM bookings WHERE id = ?", (booking_id,)
    ).fetchone()
    if booking is None:
        raise ApiError(404, "Booking not found")
    if booking["guest_id"] != user["id"]:
        raise ApiError(403, "Not your booking")
    body = _body(ctx)
    rating = _parse_int(body.get("rating"), "rating", 1, 5)
    comment = _parse_text(body.get("comment"), "Comment", 3, 1000)

    conn.execute("BEGIN IMMEDIATE")
    try:
        # Re-check state inside the write lock so a stay is reviewed at most once.
        cur_booking = conn.execute(
            "SELECT listing_id, status, check_out FROM bookings WHERE id = ?", (booking_id,)
        ).fetchone()
        if cur_booking is None:
            raise ApiError(404, "Booking not found")
        if cur_booking["status"] != "confirmed" or cur_booking["check_out"] > _today().isoformat():
            raise ApiError(400, "Only completed stays can be reviewed")
        existing = conn.execute(
            "SELECT 1 FROM reviews WHERE booking_id = ?", (booking_id,)
        ).fetchone()
        if existing is not None:
            raise ApiError(409, "You have already reviewed this stay")
        cur = conn.execute(
            "INSERT INTO reviews (booking_id, listing_id, author_id, rating, comment) "
            "VALUES (?, ?, ?, ?, ?)",
            (booking_id, cur_booking["listing_id"], user["id"], rating, comment),
        )
        review_id = cur.lastrowid
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise

    row = conn.execute(REVIEW_SELECT + " WHERE r.id = ?", (review_id,)).fetchone()
    return Resp(201, {"review": _review_json(row)})


ROUTES: list[tuple[str, str, Callable[[Ctx], Resp]]] = [
    ("POST", "/api/auth/signup", signup),
    ("POST", "/api/auth/login", login),
    ("POST", "/api/auth/logout", logout),
    ("GET", "/api/auth/me", me),
    ("GET", "/api/listings", list_listings),
    ("POST", "/api/listings", create_listing),
    ("GET", "/api/listings/{id}", get_listing),
    ("PATCH", "/api/listings/{id}", update_listing),
    ("DELETE", "/api/listings/{id}", delete_listing),
    ("POST", "/api/listings/{id}/bookings", create_booking),
    ("POST", "/api/listings/{id}/favorite", add_favorite),
    ("DELETE", "/api/listings/{id}/favorite", remove_favorite),
    ("GET", "/api/me/bookings", my_bookings),
    ("POST", "/api/bookings/{id}/cancel", cancel_booking),
    ("POST", "/api/bookings/{id}/review", create_review),
    ("GET", "/api/me/listings", my_listings),
    ("GET", "/api/me/favorites", my_favorites),
]
