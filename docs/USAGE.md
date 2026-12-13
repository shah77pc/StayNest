# StayNest

StayNest is a demo vacation-rental marketplace. You can browse, filter and sort stays, view a listing and its reviews, book dates, manage your trips, review stays you have completed, save favorites, and host and edit your own listings.

- **Backend:** Python 3.15 standard library only (`http.server` + `sqlite3`), serving a JSON API.
- **Frontend:** a vanilla-JS single-page app with hash routing. There is no build step, no CDN and no external fonts.

## Run

```
python server.py
```

Then open http://127.0.0.1:8000.

On first start the database is created and seeded with three users and 8 listings. The guest and Lee accounts have past stays on six of the listings, each with a review; the last two listings have no reviews yet. There are no upcoming bookings at first.

Upgrading an existing database is automatic: on start, the new `reviews` and `favorites` tables are created if they are missing, and existing data is kept. Demo data is only inserted into an empty database, so the demo reviews and the Lee account appear only on a fresh database. To reseed, stop the server, delete `staynest.db` (this erases all data in it), and start the server again.

## Test

```
python test_api.py
```

The suite works as follows:

- It starts a live server on an ephemeral port.
- It uses a temporary database, so your local `staynest.db` is never touched.
- It covers auth, login rate limiting, listings (filters, sorting, editing), favorites, reviews, booking rules, concurrency (no double-booking, one review per stay), seed data, static files, path traversal and security headers.

## Demo accounts

The local seed creates synthetic host and guest accounts for testing. Their fixture values are in `db.py`; do not reuse them in any deployed environment.

## Features

- **Search, filter and sort.** Filter listings by place, guests, dates and nightly price range. Sort by recommended, price (low or high first), rating or newest.
- **Ratings.** Every listing carries `rating_avg` (rounded to 2 decimals, or `null` with no reviews) and `review_count`.
- **Reviews.** A guest can review a confirmed booking once its check-out date has passed (UTC), once per booking. Ratings are whole numbers from 1 to 5; comments are 3-1000 characters. A listing's detail shows its 50 newest reviews.
- **Favorites.** Logged-in users can save listings. Every listing carries `is_favorite` for the current viewer (`false` when logged out).
- **Editing listings.** Hosts can update any subset of a listing's fields with the same validation as on create.
- **Login rate limiting.** Failed logins are counted in memory over a sliding 15-minute window: 5 per email from one IP address, and 30 per IP address in total. Past either limit, login returns 429 until older failures expire. A successful login clears the per-email count. The counts reset when the server restarts.

## Environment variables

| Variable        | Default                         | Meaning              |
|-----------------|---------------------------------|----------------------|
| `STAYNEST_DB`   | `staynest.db`     | SQLite database path |
| `STAYNEST_PORT` | `8000`                          | HTTP port (127.0.0.1)|

PowerShell example:

```
$env:STAYNEST_PORT = "8080"; python server.py
```

## File layout

```
./
  server.py         HTTP server: API routing, JSON/body/cookie handling, static files, security headers
  api.py            API handlers, validation, atomic booking and review checks
  db.py             SQLite connection helper, schema, seed data
  auth.py           PBKDF2 password hashing, cookie sessions (hashed tokens), login rate limiting
  test_api.py       End-to-end unittest suite
  README.md         This file
  static/
    index.html      SPA shell
    style.css       Styles (light/dark, responsive)
    app.js          Router, pages, API client, toasts
```

## API routes

All request and response bodies are JSON. POST, PATCH and DELETE requests must send `Content-Type: application/json`. Errors are returned as `{"error": "..."}`.

The session is stored in the HttpOnly cookie `staynest_session`.

| Method | Path                          | Auth | Description |
|--------|-------------------------------|------|-------------|
| POST   | `/api/auth/signup`            | –    | Body `{email, name, password}` → 201 `{user}`. Sets the session cookie. Returns 409 if the email is taken. |
| POST   | `/api/auth/login`             | –    | Body `{email, password}` → 200 `{user}`. Sets the session cookie. Returns 401 on bad credentials, 429 when rate limited. |
| POST   | `/api/auth/logout`            | –    | → 200 `{ok: true}`. Clears the session cookie. |
| GET    | `/api/auth/me`                | –    | → 200 `{user}`. `user` is `null` when logged out. |
| GET    | `/api/listings`               | –    | Optional query `city`, `guests`, `check_in`, `check_out`, `min_price`, `max_price`, `sort` → 200 `{listings}`. See below. |
| GET    | `/api/listings/{id}`          | –    | → 200 `{listing, booked_ranges, reviews}`. `reviews` holds up to 50 reviews, newest first. Returns 404 if the listing is missing. |
| POST   | `/api/listings`               | yes  | Body `{title, description, city, country, price_per_night, max_guests, bedrooms, image_url?}` → 201 `{listing}`. |
| PATCH  | `/api/listings/{id}`          | yes  | Host only. Body: any non-empty subset of the create fields → 200 `{listing}`. Unknown keys are ignored; a body with no known keys returns 400. Returns 403 if you are not the owner, 404 if the listing is missing. |
| DELETE | `/api/listings/{id}`          | yes  | Host only → 200 `{ok: true}`. Returns 403 if you are not the owner, 404 if the listing is missing. |
| POST   | `/api/listings/{id}/bookings` | yes  | Body `{check_in, check_out, guests}` → 201 `{booking}`. Returns 409 if the dates overlap an existing booking. |
| POST   | `/api/listings/{id}/favorite` | yes  | → 200 `{is_favorite: true}`. Idempotent. Returns 404 if the listing is missing. |
| DELETE | `/api/listings/{id}/favorite` | yes  | → 200 `{is_favorite: false}`. Idempotent. Returns 404 if the listing is missing. |
| GET    | `/api/me/bookings`            | yes  | → 200 `{bookings}`: your trips, newest check-in first. |
| POST   | `/api/bookings/{id}/cancel`   | yes  | Guest only → 200 `{booking}` with status `cancelled`. Only bookings that have not started can be cancelled. |
| POST   | `/api/bookings/{id}/review`   | yes  | Guest only. Body `{rating, comment}` → 201 `{review}`. Returns 400 unless the booking is confirmed and its check-out date has passed, 403 if it is not your booking, 404 if it is missing, 409 if it already has a review. |
| GET    | `/api/me/listings`            | yes  | → 200 `{listings}`. Each listing includes a `bookings` array. |
| GET    | `/api/me/favorites`           | yes  | → 200 `{listings}`: your favorites, most recently saved first. |

Listing search parameters:

- `check_in` and `check_out` must be given together; listings booked on those dates are excluded.
- `min_price` and `max_price` are whole numbers ≥ 0, with `min_price` ≤ `max_price`. They filter `price_per_night`, inclusive.
- `sort` is one of `recommended` (default, oldest listing first), `price_asc`, `price_desc`, `rating` (highest `rating_avg` first, unrated last, then most reviews) or `newest`.
- Invalid values return 400.

Response objects:

- **listing:** `id, host_id, host_name, title, description, city, country, price_per_night, max_guests, bedrooms, image_url, created_at, rating_avg, review_count, is_favorite`
- **booking:** `id, listing_id, listing_title, listing_city, listing_country, listing_image_url, guest_id, guest_name, check_in, check_out, nights, guests, total_price, status, created_at, review_id, can_review`. `review_id` is `null` until the stay is reviewed. `can_review` is true when the booking is confirmed, its check-out date has passed (UTC) and it has no review yet.
- **review:** `id, listing_id, booking_id, author_name, rating, comment, created_at`

Dates use the format `YYYY-MM-DD`, and `check_out` is exclusive. A booking's `total_price` is `nights × price_per_night`.
