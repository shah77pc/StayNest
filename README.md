# StayNest

StayNest is a local vacation-rental marketplace demo. It combines a Python standard-library JSON API, SQLite storage, and a vanilla JavaScript single-page interface. The interface supports browsing stays, filtering and sorting listings, managing bookings, saving favorites, posting reviews, and maintaining host listings.

## What it does

| Area | Behavior |
| --- | --- |
| Listings | Search by place, guest count, date, and price; sort by recommendation, price, rating, or recency |
| Booking | Create and cancel trips with date and overlap checks; concurrent requests cannot double-book a listing |
| Reviews | Guests can review a completed confirmed stay once; ratings and comments are validated |
| Favorites | Signed-in guests can save listings and browse their saved set |
| Hosting | Hosts can create, edit, and remove their own listings |
| Accounts | Signup, login, logout, password hashing, session handling, and in-memory login rate limiting |

## Architecture

`server.py` serves the frontend and routes JSON API requests. `api.py` implements the marketplace operations and validation. `auth.py` handles password and session functions. `db.py` creates the SQLite schema and synthetic demo seed. `static/` contains the single-page frontend and responsive styles. There is no frontend build step or CDN dependency.

The database is created locally on first run. Its seed contains synthetic demo accounts, listings, bookings, and reviews. No live database, uploaded photos, user data, or generated caches are in this repository. The demo account values in the seed are test fixtures and should not be reused in a deployed service.

## Run and test

Python 3.15 was used for the local verification. Start the local server with `py -3 server.py`, then open `http://127.0.0.1:8000`. Set `STAYNEST_DB` to choose a database path and `STAYNEST_PORT` to change the local port.

Run the API suite with `py -3 test_api.py`. It starts a server on an ephemeral port and uses a temporary SQLite database. All 38 tests passed during publication. They cover authentication, rate limiting, listings, bookings, favorites, reviews, concurrent booking and review rules, static files, path traversal, and security headers. The test result describes this local demo; no hosted production service is claimed.

Further setup details and behavior notes are in [docs/USAGE.md](docs/USAGE.md).
