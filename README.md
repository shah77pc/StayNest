# StayNest

[![Python tests](https://github.com/shah77pc/StayNest/actions/workflows/python-tests.yml/badge.svg)](https://github.com/shah77pc/StayNest/actions/workflows/python-tests.yml)

StayNest is a local vacation-rental marketplace demo built with the Python standard library, SQLite, and a vanilla JavaScript single-page interface. Guests can search listings, reserve dates, manage trips, save favorites, and review completed stays. Hosts can create and maintain listings and inspect bookings. It runs as a local demo with seeded listings and accounts.

## Demo interface

| Desktop Explore page | Mobile Explore page |
| --- | --- |
| <img src="docs/staynest-desktop.png" alt="StayNest desktop Explore page with search and illustrated listings" width="720"> | <img src="docs/staynest-mobile.png" alt="StayNest mobile Explore page with responsive search and listing cards" width="250"> |

The demo uses synthetic listing and account data with original destination illustrations. The interface pairs a prominent search form with larger listing cards and a responsive mobile layout.
## Architecture and source map

| Path | Responsibility |
| --- | --- |
| `server.py` | `ThreadingHTTPServer`, route matching, JSON and static responses, cookie handling, body limits, security headers |
| `api.py` | Validation, listing/search, booking, favorite, review, host, and account handlers |
| `auth.py` | PBKDF2 password hashing, random sessions, cookie token lookup, login rate limiting |
| `db.py` | SQLite schema, connection setup, migrations through `CREATE TABLE IF NOT EXISTS`, and synthetic seed data |
| `static/` | Single-page HTML/CSS/JavaScript interface, original destination illustrations, and responsive styles |
| `test_api.py` | End-to-end HTTP tests against a temporary database and an ephemeral server port |
| `docs/USAGE.md` | Additional local usage and behavior notes |

```mermaid
flowchart LR
    B[Browser single-page app] -->|JSON over local HTTP| S[server.py routing and static files]
    S --> A[api.py validation and marketplace handlers]
    A --> H[auth.py sessions and login limits]
    A --> D[(SQLite database)]
    H --> D
    S -->|HTML, CSS, JavaScript| B
```
Each request gets its own SQLite connection. Connections use autocommit, a five-second busy timeout, foreign keys, and row objects. Database initialization enables WAL mode, creates missing tables and indexes, and seeds demo data only if the users table is empty. The seed includes synthetic accounts, eight listings, past bookings, and reviews.

## API conventions

All endpoints are under `/api`. Responses are JSON; a successful response is an object with the key shown below. Errors use `{"error":"message"}`. `POST`, `PATCH`, and `DELETE` require a `Content-Type` beginning with `application/json`, including actions with an empty body. A request body must be a JSON object; the server limits it to 1,000,000 bytes. An unmatched route returns 404, and a known path with the wrong method returns 405.

Authentication uses an `HttpOnly; SameSite=Lax` cookie named `staynest_session`, scoped to `/` for 14 days. Signup and login set it; logout clears it. Read-only listing endpoints work without a session. The server binds to `127.0.0.1` by default and serves the demo over local HTTP.

### Account routes

| Method and path | JSON input | Response | Notes |
| --- | --- | --- | --- |
| `POST /api/auth/signup` | `email`, `name`, `password` | 201 `{user}` and cookie | Lowercases email; name 1–80 characters; password 8–200 characters; duplicate email is 409 |
| `POST /api/auth/login` | `email`, `password` | 200 `{user}` and cookie | Invalid credentials are 401; rate limit is 429 |
| `POST /api/auth/logout` | Empty object | 200 `{ok:true}` and cleared cookie | Deletes the matching session if present |
| `GET /api/auth/me` | None | 200 `{user}` | `user` is null without a valid session |

Passwords use PBKDF2-HMAC-SHA256 with 200,000 iterations and a random 16-byte salt. Session tokens are generated with `secrets.token_urlsafe(32)`; only SHA-256 token hashes are stored in SQLite. Expired sessions are excluded from lookups and cleaned when creating a session. The in-memory sliding login window is 15 minutes: five failed or in-flight attempts per email and IP pair, or 30 per IP. A successful login clears the account counter. Counters reset when the process restarts.

### Listing routes

| Method and path | Input | Response | Notes |
| --- | --- | --- | --- |
| `GET /api/listings` | Optional query filters | 200 `{listings:[...]}` | Public listing search |
| `GET /api/listings/{id}` | Numeric ID | 200 `{listing,booked_ranges,reviews}` | Public detail; at most 50 newest reviews |
| `POST /api/listings` | Listing fields below | 201 `{listing}` | Requires a session; account becomes the host |
| `PATCH /api/listings/{id}` | Any editable listing fields | 200 `{listing}` | Host only; at least one recognized field required |
| `DELETE /api/listings/{id}` | Empty object | 200 `{ok:true}` | Host only; related bookings/reviews/favorites cascade in SQLite |
| `GET /api/me/listings` | None | 200 `{listings:[...]}` | Host's listings, each with a `bookings` array |

`GET /api/listings` accepts `city` (case-insensitive substring of city or country), `guests`, `check_in` plus `check_out`, `min_price`, `max_price`, and `sort`. `sort` is one of `recommended`, `price_asc`, `price_desc`, `rating`, or `newest`; the default is `recommended`. A date filter excludes confirmed bookings with overlapping half-open ranges. Both dates must be supplied together, with checkout after check-in. Prices are stored as nightly integer amounts.

Create requires `title` (3–100 characters), `description` (10–2,000), `city` and `country` (1–80 each), `price_per_night` (1–100,000), `max_guests` (1–16), and `bedrooms` (0–20). `image_url` is optional; it accepts an HTTPS URL of at most 500 characters or one of the built-in destination illustration paths. PATCH uses the same validators for provided fields. Listing responses include those fields plus IDs, host name, creation time, average rating, review count, and an `is_favorite` flag for the current viewer. Unrated listings have a null average rating.

### Bookings, favorites, and reviews

| Method and path | JSON input | Response | Rule |
| --- | --- | --- | --- |
| `POST /api/listings/{id}/bookings` | `check_in`, `check_out`, `guests` | 201 `{booking}` | Signed-in guest; cannot book own listing; no past check-in, overlap, or stay over 60 nights |
| `GET /api/me/bookings` | None | 200 `{bookings:[...]}` | Guest's bookings, newest check-in first |
| `POST /api/bookings/{id}/cancel` | Empty object | 200 `{booking}` | Guest only; booking must be confirmed and not started |
| `POST /api/listings/{id}/favorite` | Empty object | 200 `{is_favorite:true}` | Signed-in user; idempotent insert |
| `DELETE /api/listings/{id}/favorite` | Empty object | 200 `{is_favorite:false}` | Signed-in user; idempotent removal |
| `GET /api/me/favorites` | None | 200 `{listings:[...]}` | Saved listings, newest favorite first |
| `POST /api/bookings/{id}/review` | `rating`, `comment` | 201 `{review}` | Guest only; one review per completed confirmed booking |

Dates use strict `YYYY-MM-DD` format and UTC for current-day rules. Booking price is `nights × current price_per_night`; the price is re-read under a SQLite `BEGIN IMMEDIATE` write lock. The same transaction checks overlap against confirmed bookings and inserts the new booking, preventing concurrent double bookings. A conflicting reservation returns 409. A booking response includes listing and guest details, dates, nights, guest count, total, status, a review ID, and `can_review`.

Review creation also takes a `BEGIN IMMEDIATE` lock, rechecks the confirmed checkout and existing review, and inserts once. Ratings are whole numbers 1–5; comments are 3–1,000 characters. A unique index on `reviews.booking_id` reinforces the one-review rule. The listing detail returns each review's author, rating, comment, and timestamp.

## Database model

`users` owns sessions, listings, bookings, reviews, and favorites. `sessions` stores token hashes and expiry times. `listings` stores host ownership and stay attributes. `bookings` joins listings to guests with dates, guest count, integer total price, and `confirmed` or `cancelled` status. `reviews` joins one completed booking to its author and listing. `favorites` has a composite `(user_id, listing_id)` primary key. Foreign keys use cascades for dependent rows. Booking, session, and review lookups have supporting indexes. All SQL values are parameterized; the only dynamic sort and update column names come from fixed allowlists in source.

## Local operation and verification

Run `py -3 server.py` and open `http://127.0.0.1:8000`. `STAYNEST_DB` selects the SQLite path (default `staynest.db` beside the source); `STAYNEST_PORT` selects the port (default 8000). Developed and verified with Python 3.15 using standard-library modules.

Run `py -3 test_api.py`. The suite uses its own temporary database and server. The 39 tests pass, covering authentication and rate limits, listing queries and edits, booking and review concurrency, favorites, seed data, static files, path traversal, and security headers. Static responses restrict traversal and send CSP, frame, referrer, and content-type headers. The tests exercise the local HTTP application, destination illustration allowlist, and SQLite data flows. A separate browser smoke check covered desktop and mobile widths, listing search, detail navigation, and seeded host editing.
