"""StayNest database helpers: connection setup, exact schema, initialization and seed data.

Python stdlib only. All SQL is parameterized.
"""

import sqlite3
from datetime import datetime, timedelta, timezone

import auth


SCHEMA = """CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS listings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  host_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  description TEXT NOT NULL,
  city TEXT NOT NULL,
  country TEXT NOT NULL,
  price_per_night INTEGER NOT NULL,
  max_guests INTEGER NOT NULL,
  bedrooms INTEGER NOT NULL,
  image_url TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS bookings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
  guest_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  check_in TEXT NOT NULL,
  check_out TEXT NOT NULL,
  guests INTEGER NOT NULL,
  total_price INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed','cancelled')),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_bookings_listing ON bookings(listing_id, status, check_in);
CREATE INDEX IF NOT EXISTS idx_bookings_guest ON bookings(guest_id);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE TABLE IF NOT EXISTS reviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id INTEGER NOT NULL UNIQUE REFERENCES bookings(id) ON DELETE CASCADE,
  listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
  author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
  comment TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_reviews_listing ON reviews(listing_id);
CREATE TABLE IF NOT EXISTS favorites (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (user_id, listing_id)
);
"""


# (title, description, city, country, price_per_night, max_guests, bedrooms)
_SEED_LISTINGS = [
    (
        "Sunlit Alfama Apartment with River Views",
        "A bright two-bedroom flat on a cobbled lane in Alfama, with tiled floors, "
        "a small balcony overlooking the Tagus and a short walk to the tram 28 line.",
        "Lisbon", "Portugal", 120, 4, 2,
    ),
    (
        "Quiet Machiya Townhouse near Gion",
        "A restored wooden townhouse with tatami rooms, a tiny inner garden and a deep "
        "cedar bath, tucked on a calm street minutes from Gion and the Kamo River.",
        "Kyoto", "Japan", 210, 4, 2,
    ),
    (
        "Table Mountain Garden Cottage",
        "A leafy cottage on the slopes below Table Mountain with a private deck, "
        "plunge pool and easy access to hiking trails and the city bowl's cafes.",
        "Cape Town", "South Africa", 95, 3, 1,
    ),
    (
        "Roma Norte Loft with Rooftop Terrace",
        "An airy loft in Roma Norte with high ceilings, local art and a shared rooftop "
        "terrace, surrounded by tree-lined avenues, taquerias and coffee roasters.",
        "Mexico City", "Mexico", 85, 2, 1,
    ),
    (
        "Harbourside Nordic Home with Sauna",
        "A warm, minimalist house near the old harbour with a wood-fired sauna, big "
        "windows for spotting the northern lights and a fully equipped kitchen.",
        "Reykjavik", "Iceland", 260, 6, 3,
    ),
    (
        "Kitsilano Beach Suite",
        "A garden-level suite two blocks from Kits Beach with a cozy fireplace, bikes "
        "to borrow and quick transit to downtown, Granville Island and the mountains.",
        "Vancouver", "Canada", 150, 3, 1,
    ),
    (
        "Medina Riad with Courtyard Pool",
        "A traditional riad inside the medina walls with carved plaster, a tiled "
        "courtyard plunge pool, rooftop breakfasts and four calm, shaded bedrooms.",
        "Marrakesh", "Morocco", 340, 8, 4,
    ),
    (
        "Battery Point Sandstone Cottage",
        "A heritage sandstone cottage in historic Battery Point with a wood stove, "
        "a walled garden and an easy stroll to Salamanca Market and the waterfront.",
        "Hobart", "Australia", 175, 4, 2,
    ),
]


# Past stays with reviews. Listings 7 and 8 are intentionally left unreviewed.
# (listing number, reviewer, check-in days ago, nights, guests, rating, comment)
_SEED_STAYS = [
    (1, "guest", 64, 4, 2, 5,
     "Waking up to the river view from the balcony never got old. The flat is spotless, "
     "the tiles are gorgeous and the tram stop is right around the corner."),
    (1, "lee", 31, 3, 2, 4,
     "Lovely, characterful apartment in the heart of Alfama. The hill is steep with "
     "luggage, but the evening light makes up for it."),
    (2, "lee", 78, 5, 2, 5,
     "The cedar bath alone was worth the trip. Quiet, beautifully kept and an easy "
     "walk to Gion at night."),
    (3, "guest", 47, 3, 2, 4,
     "Great base for hiking Table Mountain, and the plunge pool was perfect after long "
     "days on the trails. The kitchen is small but has everything you need."),
    (3, "lee", 86, 2, 1, 3,
     "Pretty garden and a friendly host, but street noise carried into the bedroom at "
     "night. Fine for a short stay."),
    (4, "guest", 23, 3, 2, 4,
     "Stylish loft on a leafy street with endless food options nearby. The rooftop "
     "terrace was our favourite spot for morning coffee."),
    (5, "lee", 55, 4, 4, 5,
     "We saw the northern lights from the living room window on our second night! The "
     "sauna and the well-stocked kitchen made it feel like home."),
    (5, "guest", 89, 3, 3, 4,
     "The sauna was a treat after a cold day of sightseeing. Check-in instructions "
     "could have been clearer, but the host replied quickly."),
    (6, "guest", 36, 3, 2, 5,
     "A cozy suite steps from the beach. Borrowing the bikes for a ride around the "
     "seawall was a highlight."),
]


def connect(path: str) -> sqlite3.Connection:
    """Open an autocommit SQLite connection with Row factory and foreign keys on."""
    conn = sqlite3.connect(path, isolation_level=None, timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def seed(conn: sqlite3.Connection) -> None:
    """Insert demo users, listings, past bookings and reviews in a single transaction."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = conn.execute(
            "INSERT INTO users (email, name, password_hash) VALUES (?, ?, ?)",
            ("host@staynest.test", "Maya Host", auth.hash_password("password123")),
        )
        host_id = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO users (email, name, password_hash) VALUES (?, ?, ?)",
            ("guest@staynest.test", "Sam Guest", auth.hash_password("password123")),
        )
        reviewers = {"guest": cur.lastrowid}
        cur = conn.execute(
            "INSERT INTO users (email, name, password_hash) VALUES (?, ?, ?)",
            ("lee@staynest.test", "Lee Traveler", auth.hash_password("password123")),
        )
        reviewers["lee"] = cur.lastrowid
        listing_ids = {}
        prices = {}
        for n, (title, description, city, country, price, max_guests, bedrooms) in enumerate(
            _SEED_LISTINGS, start=1
        ):
            cur = conn.execute(
                "INSERT INTO listings (host_id, title, description, city, country, "
                "price_per_night, max_guests, bedrooms, image_url) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    host_id,
                    title,
                    description,
                    city,
                    country,
                    price,
                    max_guests,
                    bedrooms,
                    "/static/destinations/" + (
                        "lisbon", "kyoto", "cape-town", "mexico-city",
                        "reykjavik", "vancouver", "marrakesh", "hobart",
                    )[n - 1] + ".svg",
                ),
            )
            listing_ids[n] = cur.lastrowid
            prices[n] = price
        today = datetime.now(timezone.utc).date()
        for n, who, days_ago, nights, guests, rating, comment in _SEED_STAYS:
            check_in = today - timedelta(days=days_ago)
            check_out = check_in + timedelta(days=nights)
            booked_at = check_in - timedelta(days=21)
            reviewed_at = check_out + timedelta(days=1)
            cur = conn.execute(
                "INSERT INTO bookings (listing_id, guest_id, check_in, check_out, guests, "
                "total_price, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'confirmed', ?)",
                (
                    listing_ids[n],
                    reviewers[who],
                    check_in.isoformat(),
                    check_out.isoformat(),
                    guests,
                    nights * prices[n],
                    f"{booked_at.isoformat()} 14:05:00",
                ),
            )
            conn.execute(
                "INSERT INTO reviews (booking_id, listing_id, author_id, rating, comment, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    cur.lastrowid,
                    listing_ids[n],
                    reviewers[who],
                    rating,
                    comment,
                    f"{reviewed_at.isoformat()} 10:30:00",
                ),
            )
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise


def init_db(path: str) -> None:
    """Create the schema if needed and seed demo data into an empty database."""
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if count == 0:
            seed(conn)
    finally:
        conn.close()
