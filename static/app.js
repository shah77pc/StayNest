"use strict";

(function () {
  // ---------- State ----------
  let currentUser = null;
  let ready = false;
  let renderSeq = 0;
  let toastTimer = null;
  let lastPath = null;

  const AUTH_PAGES = ["/trips", "/host", "/saved"];
  const SIZE_CLASSES = ["card-img", "detail-img", "thumb"];
  const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const MAX_NIGHTS = 60;
  const SORTS = [
    { value: "recommended", label: "Recommended" },
    { value: "price_asc", label: "Price: low to high" },
    { value: "price_desc", label: "Price: high to low" },
    { value: "rating", label: "Top rated" },
    { value: "newest", label: "Newest" },
  ];
  const STAR_WORDS = ["Choose 1–5 stars", "1 – Poor", "2 – Fair", "3 – Good", "4 – Very good", "5 – Excellent"];
  const HEART_SVG =
    '<svg class="fav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
    '<path d="M12 20.4l-1.2-1.1C6.3 15.2 3 12.3 3 8.8 3 6 5.2 3.9 7.9 3.9c1.6 0 3.1.7 4.1 1.9 1-1.2 2.5-1.9 4.1-1.9C18.8 3.9 21 6 21 8.8c0 3.5-3.3 6.4-7.8 10.5L12 20.4z"/>' +
    "</svg>";

  // Listing form rules, mirroring the server's validation.
  const LISTING_RULES = [
    { key: "title", label: "Title", type: "text", min: 3, max: 100 },
    { key: "description", label: "Description", type: "text", min: 10, max: 2000 },
    { key: "city", label: "City", type: "text", min: 1, max: 80 },
    { key: "country", label: "Country", type: "text", min: 1, max: 80 },
    { key: "price_per_night", label: "Price per night", type: "int", min: 1, max: 100000 },
    { key: "max_guests", label: "Max guests", type: "int", min: 1, max: 16 },
    { key: "bedrooms", label: "Bedrooms", type: "int", min: 0, max: 20 },
    { key: "image_url", label: "Image URL", type: "url", min: 0, max: 500 },
  ];

  // ---------- Utilities ----------
  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function pad2(n) {
    return String(n).padStart(2, "0");
  }

  function todayLocal() {
    const d = new Date();
    return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate());
  }

  function parseYmd(s) {
    if (typeof s !== "string" || !DATE_RE.test(s)) return null;
    const parts = s.split("-").map(Number);
    const t = Date.UTC(parts[0], parts[1] - 1, parts[2]);
    const d = new Date(t);
    if (d.getUTCFullYear() !== parts[0] || d.getUTCMonth() !== parts[1] - 1 || d.getUTCDate() !== parts[2]) {
      return null;
    }
    return t;
  }

  function addDays(ymd, n) {
    const t = parseYmd(ymd);
    if (t === null) return "";
    const d = new Date(t + n * 86400000);
    return d.getUTCFullYear() + "-" + pad2(d.getUTCMonth() + 1) + "-" + pad2(d.getUTCDate());
  }

  function nightsBetween(a, b) {
    const ta = parseYmd(a);
    const tb = parseYmd(b);
    if (ta === null || tb === null) return 0;
    return Math.round((tb - ta) / 86400000);
  }

  // "2026-12-03" (or "2026-12-03 10:00:00") -> "Dec 3, 2026"
  function formatDate(value) {
    const s = typeof value === "string" ? value.slice(0, 10) : "";
    const t = parseYmd(s);
    if (t === null) return String(value == null ? "" : value);
    const d = new Date(t);
    return MONTHS[d.getUTCMonth()] + " " + d.getUTCDate() + ", " + d.getUTCFullYear();
  }

  function timeHtml(value, text) {
    const s = typeof value === "string" ? value.slice(0, 10) : "";
    const label = text == null ? formatDate(value) : text;
    if (!DATE_RE.test(s)) return esc(label);
    return '<time datetime="' + esc(s) + '">' + esc(label) + "</time>";
  }

  // "Dec 3 – Dec 7, 2026", or with both years when they differ.
  function rangeHtml(a, b) {
    const ta = parseYmd(a);
    const tb = parseYmd(b);
    if (ta !== null && tb !== null && new Date(ta).getUTCFullYear() === new Date(tb).getUTCFullYear()) {
      const da = new Date(ta);
      return timeHtml(a, MONTHS[da.getUTCMonth()] + " " + da.getUTCDate()) + " – " + timeHtml(b);
    }
    return timeHtml(a) + " – " + timeHtml(b);
  }

  function money(n) {
    return "$" + Number(n || 0).toLocaleString("en-US");
  }

  function plural(n, word) {
    return n + " " + word + (Number(n) === 1 ? "" : "s");
  }

  function charCount(s) {
    return Array.from(String(s || "")).length;
  }

  function firstLetter(text) {
    const chars = Array.from(String(text || "").trim());
    return chars.length ? chars[0].toUpperCase() : "?";
  }

  function validDateParam(v) {
    return v && DATE_RE.test(v) ? v : "";
  }

  function validIntParam(v) {
    return v && /^\d{1,3}$/.test(v) ? v : "";
  }

  function validPriceParam(v) {
    return v && /^\d{1,6}$/.test(v) ? String(Number(v)) : "";
  }

  function validSortParam(v) {
    return SORTS.some(function (s) {
      return s.value === v;
    })
      ? v
      : "recommended";
  }

  function imageHtml(url, title, sizeClass, alt) {
    const letter = firstLetter(title);
    const localArt = typeof url === "string" && /^\/static\/destinations\/[a-z-]+\.svg$/.test(url);
    if (typeof url !== "string" || (!url.startsWith("https://") && !localArt)) {
      return '<div class="' + sizeClass + ' img-placeholder" aria-hidden="true">' + esc(letter) + "</div>";
    }
    return (
      '<img class="' + sizeClass + '" src="' + esc(url) + '" alt="' + esc(alt || "") +
      '" loading="lazy" referrerpolicy="no-referrer" data-fallback="' + esc(letter) + '">'
    );
  }

  function badgeHtml(status) {
    const cls = status === "confirmed" ? "badge-confirmed" : "badge-cancelled";
    return '<span class="badge ' + cls + '">' + esc(status) + "</span>";
  }

  function emptyHtml(title, text, actionHtml) {
    return (
      '<div class="empty">' +
      '<p class="empty-title">' + esc(title) + "</p>" +
      (text ? '<p class="empty-text">' + esc(text) + "</p>" : "") +
      (actionHtml ? '<p class="empty-action">' + actionHtml + "</p>" : "") +
      "</div>"
    );
  }

  function errorHtml(message) {
    return '<p class="error" role="alert">' + esc(message) + "</p>";
  }

  function appEl() {
    return document.getElementById("app");
  }

  function focusEl(el) {
    if (!el) return;
    try {
      el.focus({ preventScroll: false });
    } catch (e) {
      el.focus();
    }
  }

  function setBusy(btn, busy, busyText) {
    if (!btn) return;
    if (busy) {
      if (btn.dataset.idleLabel == null) btn.dataset.idleLabel = btn.textContent;
      btn.disabled = true;
      btn.classList.add("is-busy");
      if (busyText) btn.textContent = busyText;
    } else {
      btn.disabled = false;
      btn.classList.remove("is-busy");
      if (btn.dataset.idleLabel != null) btn.textContent = btn.dataset.idleLabel;
      delete btn.dataset.idleLabel;
    }
  }

  function showError(el, message) {
    if (!el) return;
    el.textContent = message;
    el.hidden = false;
  }

  // ---------- Ratings ----------
  function ratingInfo(l) {
    const count = Math.max(0, parseInt(l && l.review_count, 10) || 0);
    const raw = l ? l.rating_avg : null;
    const avg = raw != null && isFinite(Number(raw)) ? Number(raw) : null;
    return { count: count, avg: count > 0 && avg !== null ? avg : null };
  }

  // Short: "★ 4.67 (3)". Long: "★ 4.67 · 3 reviews".
  function ratingHtml(l, long) {
    const r = ratingInfo(l);
    if (r.avg === null) {
      return (
        '<span class="rating rating-new">' +
        (long ? 'New<span class="rating-sep" aria-hidden="true"> · </span><span class="rating-count">No reviews yet</span>' : "New") +
        "</span>"
      );
    }
    const avg = r.avg.toFixed(2);
    const visible = long ? avg + " · " + plural(r.count, "review") : avg + " (" + r.count + ")";
    return (
      '<span class="rating">' +
      '<span class="rating-star" aria-hidden="true">★</span>' +
      '<span aria-hidden="true">' + esc(visible) + "</span>" +
      '<span class="sr-only">Rated ' + esc(avg) + " out of 5 from " + esc(plural(r.count, "review")) + "</span>" +
      "</span>"
    );
  }

  function starsHtml(n) {
    const r = Math.min(5, Math.max(0, Math.round(Number(n) || 0)));
    return (
      '<span class="stars" aria-hidden="true">' +
      '<span class="star-on">' + "★".repeat(r) + "</span>" +
      '<span class="star-off">' + "★".repeat(5 - r) + "</span>" +
      "</span>" +
      '<span class="sr-only">' + esc(r + " out of 5 stars") + "</span>"
    );
  }

  // ---------- Favorites ----------
  function favButtonHtml(l, extraClass) {
    const on = !!(l && l.is_favorite === true);
    return (
      '<button type="button" class="fav-btn' + (extraClass ? " " + extraClass : "") + '" data-fav="' + esc(l.id) +
      '" aria-pressed="' + (on ? "true" : "false") + '" aria-label="' + (on ? "Remove from favorites" : "Save to favorites") + '">' +
      HEART_SVG +
      "</button>"
    );
  }

  function setFavState(id, on) {
    document.querySelectorAll("button[data-fav]").forEach(function (b) {
      if (b.dataset.fav !== String(id)) return;
      b.setAttribute("aria-pressed", on ? "true" : "false");
      b.setAttribute("aria-label", on ? "Remove from favorites" : "Save to favorites");
    });
  }

  function removeSavedCard(btn) {
    const grid = document.getElementById("saved-grid");
    const card = btn.closest(".card");
    if (!grid || !card || !grid.contains(card)) return;
    const next = card.nextElementSibling || card.previousElementSibling;
    card.remove();
    const left = grid.querySelectorAll(".card").length;
    const countEl = document.getElementById("saved-count");
    if (countEl) countEl.textContent = left ? plural(left, "saved stay") : "";
    if (!left) {
      const box = document.getElementById("saved");
      if (box) box.innerHTML = savedEmptyHtml();
      focusEl(document.querySelector("#app h1"));
    } else if (next) {
      focusEl(next.querySelector(".card-link"));
    }
  }

  async function onFavClick(ev) {
    const btn = ev.target && ev.target.closest ? ev.target.closest("button[data-fav]") : null;
    if (!btn) return;
    ev.preventDefault();
    if (!currentUser) {
      go("#/login?next=" + encodeURIComponent(location.hash || "#/"));
      return;
    }
    if (btn.dataset.busy === "1") return;
    const id = btn.dataset.fav;
    const was = btn.getAttribute("aria-pressed") === "true";
    const want = !was;
    btn.dataset.busy = "1";
    btn.setAttribute("aria-busy", "true");
    setFavState(id, want);
    try {
      const data = await api(want ? "POST" : "DELETE", "/api/listings/" + encodeURIComponent(id) + "/favorite", {});
      const isFav = typeof data.is_favorite === "boolean" ? data.is_favorite : want;
      setFavState(id, isFav);
      toast(isFav ? "Saved to favorites" : "Removed from favorites");
      if (!isFav && parseHash().path === "/saved") removeSavedCard(btn);
    } catch (e) {
      setFavState(id, was);
      if (e.redirected) return;
      if (e.status === 401) {
        currentUser = null;
        renderNav();
        loginRedirect();
        return;
      }
      toast(e.message || "Could not update favorites", true);
    } finally {
      btn.dataset.busy = "";
      btn.removeAttribute("aria-busy");
    }
  }

  // ---------- Cards & skeletons ----------
  function cardHtml(l, carryStr, headingTag) {
    const tag = headingTag || "h3";
    const href = "#/listing/" + encodeURIComponent(l.id) + (carryStr ? "?" + carryStr : "");
    return (
      '<article class="card">' +
      '<a class="card-link" href="' + esc(href) + '">' +
      imageHtml(l.image_url, l.title, "card-img", "") +
      '<div class="card-body">' +
      '<p class="card-sub">' + esc(l.city) + ", " + esc(l.country) + "</p>" +
      '<div class="card-head">' +
      "<" + tag + ' class="card-title">' + esc(l.title) + "</" + tag + ">" +
      "</div>" +
      '<p class="card-meta">Up to ' + esc(plural(l.max_guests, "guest")) + " &middot; " + esc(plural(l.bedrooms, "bedroom")) + "</p>" +
      '<div class="card-bottom"><p class="price"><strong>' + esc(money(l.price_per_night)) + "</strong> / night</p>" + ratingHtml(l, false) + "</div>" +
      "</div>" +
      "</a>" +
      favButtonHtml(l, "card-fav") +
      "</article>"
    );
  }

  function skeletonGrid(n, label) {
    let cards = "";
    for (let i = 0; i < n; i++) {
      cards +=
        '<div class="card skeleton-card">' +
        '<div class="card-img skeleton"></div>' +
        '<div class="card-body">' +
        '<div class="skeleton skeleton-line skeleton-line-mid"></div>' +
        '<div class="skeleton skeleton-line skeleton-line-short"></div>' +
        '<div class="skeleton skeleton-line skeleton-line-short"></div>' +
        "</div></div>";
    }
    return '<p class="sr-only">' + esc(label || "Loading…") + '</p><div class="grid" aria-hidden="true">' + cards + "</div>";
  }

  function skeletonList(n, label) {
    let items = "";
    for (let i = 0; i < n; i++) {
      items +=
        '<li class="list-item"><div class="list-row">' +
        '<div class="thumb skeleton"></div>' +
        '<div class="list-body">' +
        '<div class="skeleton skeleton-line skeleton-line-mid"></div>' +
        '<div class="skeleton skeleton-line skeleton-line-short"></div>' +
        '<div class="skeleton skeleton-line skeleton-line-short"></div>' +
        "</div></div></li>";
    }
    return '<p class="sr-only">' + esc(label || "Loading…") + '</p><ul class="list" aria-hidden="true">' + items + "</ul>";
  }

  function skeletonDetail() {
    return (
      '<p class="sr-only">Loading stay…</p>' +
      '<div class="detail" aria-hidden="true">' +
      '<div class="detail-main">' +
      '<div class="detail-img skeleton"></div>' +
      '<div class="skeleton skeleton-line skeleton-line-title"></div>' +
      '<div class="skeleton skeleton-line skeleton-line-mid"></div>' +
      '<div class="skeleton skeleton-line"></div>' +
      '<div class="skeleton skeleton-line"></div>' +
      '<div class="skeleton skeleton-line skeleton-line-short"></div>' +
      "</div>" +
      '<div class="booking-box">' +
      '<div class="skeleton skeleton-line skeleton-line-mid"></div>' +
      '<div class="skeleton skeleton-block"></div>' +
      '<div class="skeleton skeleton-block"></div>' +
      "</div>" +
      "</div>"
    );
  }

  // ---------- Routing helpers ----------
  function parseHash() {
    let h = location.hash || "";
    if (h.startsWith("#")) h = h.slice(1);
    if (!h) h = "/";
    const qi = h.indexOf("?");
    const path = qi >= 0 ? h.slice(0, qi) : h;
    const query = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : "");
    return { path: path || "/", query: query };
  }

  function go(hash) {
    if (location.hash === hash) {
      route();
    } else {
      location.hash = hash;
    }
  }

  function loginRedirect() {
    const current = location.hash || "#/";
    go("#/login?next=" + encodeURIComponent(current));
  }

  function safeNext(next) {
    if (typeof next !== "string" || !next.startsWith("#/")) return "#/";
    if (next.startsWith("#/login") || next.startsWith("#/signup")) return "#/";
    return next;
  }

  // ---------- API client ----------
  async function api(method, path, body) {
    const isGet = method === "GET";
    const opts = {
      method: method,
      credentials: "same-origin",
      headers: isGet ? {} : { "Content-Type": "application/json" },
      body: isGet ? undefined : JSON.stringify(body ?? {}),
    };
    let res;
    try {
      res = await fetch(path, opts);
    } catch (e) {
      const err = new Error("Network error. Please try again.");
      err.status = 0;
      throw err;
    }
    let data = null;
    try {
      data = await res.json();
    } catch (e) {
      data = null;
    }
    if (!res.ok) {
      const err = new Error((data && data.error) || res.statusText || "Request failed");
      err.status = res.status;
      if (res.status === 401 && AUTH_PAGES.indexOf(parseHash().path) >= 0) {
        currentUser = null;
        renderNav();
        err.redirected = true;
        loginRedirect();
      }
      throw err;
    }
    return data || {};
  }

  // ---------- Toast ----------
  function toast(message, isError) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = String(message);
    el.classList.toggle("toast-error", !!isError);
    el.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      el.hidden = true;
      toastTimer = null;
    }, 3200);
  }

  // ---------- Nav ----------
  function setNavOpen(open) {
    const bar = document.querySelector(".topbar");
    const toggle = document.getElementById("nav-toggle");
    if (bar) bar.classList.toggle("nav-open", !!open);
    if (toggle) toggle.setAttribute("aria-expanded", open ? "true" : "false");
  }

  function renderNav() {
    const nav = document.getElementById("nav");
    if (!nav) return;
    const path = parseHash().path;
    function link(href, label, routePath) {
      const active = path === routePath;
      return (
        '<a class="nav-link' + (active ? " active" : "") + '" href="' + href + '"' +
        (active ? ' aria-current="page"' : "") + ">" + esc(label) + "</a>"
      );
    }
    let html =
      link("#/", "Explore", "/") +
      link("#/saved", "Saved", "/saved") +
      link("#/trips", "Trips", "/trips") +
      link("#/host", "Host", "/host");
    if (currentUser) {
      html +=
        '<span class="nav-user">Hi, ' + esc(currentUser.name) + "</span>" +
        '<button type="button" class="link-btn nav-logout" id="logout-btn">Log out</button>';
    } else {
      html += link("#/login", "Log in", "/login") + link("#/signup", "Sign up", "/signup");
    }
    nav.innerHTML = html;
    const btn = document.getElementById("logout-btn");
    if (btn) {
      btn.addEventListener("click", async function () {
        btn.disabled = true;
        try {
          await api("POST", "/api/auth/logout", {});
        } catch (e) {
          // Session is cleared client-side regardless.
        }
        currentUser = null;
        renderNav();
        toast("Logged out");
        go("#/");
      });
    }
  }

  // ---------- Two-step buttons ----------
  function armTwoStep(btn, confirmText) {
    if (btn.dataset.armed === "1") return true;
    btn.dataset.armed = "1";
    btn.dataset.label = btn.textContent;
    btn.textContent = confirmText;
    setTimeout(function () {
      if (btn.isConnected && btn.dataset.armed === "1" && !btn.disabled) {
        btn.dataset.armed = "";
        btn.textContent = btn.dataset.label || "";
      }
    }, 4000);
    return false;
  }

  function disarmTwoStep(btn, fallback) {
    if (!btn.isConnected) return;
    btn.disabled = false;
    btn.dataset.armed = "";
    btn.textContent = btn.dataset.label || fallback;
  }

  // ---------- Pages ----------
  async function renderExplore(query, isCurrent) {
    const app = appEl();
    const city = (query.get("city") || "").slice(0, 80);
    const checkIn = validDateParam(query.get("check_in"));
    const checkOut = validDateParam(query.get("check_out"));
    const guests = validIntParam(query.get("guests"));
    const minPrice = validPriceParam(query.get("min_price"));
    const maxPrice = validPriceParam(query.get("max_price"));
    const sort = validSortParam(query.get("sort"));
    const filtered = !!(city || checkIn || guests || minPrice || maxPrice);
    const today = todayLocal();
    document.title = "StayNest";

    const sortOptions = SORTS.map(function (s) {
      return '<option value="' + esc(s.value) + '"' + (s.value === sort ? " selected" : "") + ">" + esc(s.label) + "</option>";
    }).join("");

    app.innerHTML =
      '<section class="explore-hero" aria-labelledby="explore-title">' +
      '<div class="hero-text">' +
      '<p class="hero-kicker">STAYNEST / EXPLORE</p>' +
      '<h1 class="hero-title" id="explore-title">A place for every kind of getaway.</h1>' +
      '<p class="hero-lede">Discover stays that fit the way you travel, from a long weekend to a longer escape.</p>' +
      '</div>' +
      '<div class="hero-art" aria-hidden="true"><span class="hero-orbit hero-orbit-one"></span><span class="hero-orbit hero-orbit-two"></span><span class="hero-orbit hero-orbit-three"></span><span class="hero-art-word">GO</span></div>' +
      '</section>' +
      '<form class="search-bar form" id="search-form" role="search" aria-label="Search stays" novalidate>' +
      '<div class="search-intro"><span>Plan your stay</span><p>Start with a place, then make the trip your own.</p></div>' +
      '<div class="form-row">' +
      '<label class="field field-grow"><span class="field-label">Where</span>' +
      '<input type="text" name="city" maxlength="80" placeholder="City or country" value="' + esc(city) + '"></label>' +
      '<label class="field"><span class="field-label">Check in</span>' +
      '<input type="date" name="check_in" min="' + today + '" value="' + esc(checkIn) + '"></label>' +
      '<label class="field"><span class="field-label">Check out</span>' +
      '<input type="date" name="check_out" min="' + esc(checkIn ? addDays(checkIn, 1) : addDays(today, 1)) + '" value="' + esc(checkOut) + '"></label>' +
      '<label class="field field-small"><span class="field-label">Guests</span>' +
      '<input type="number" name="guests" min="1" max="16" inputmode="numeric" placeholder="Any" value="' + esc(guests) + '"></label>' +
      "</div>" +
      '<div class="form-row">' +
      '<label class="field field-price"><span class="field-label">Min price ($)</span>' +
      '<input type="number" name="min_price" min="0" max="100000" step="1" inputmode="numeric" placeholder="No min" value="' + esc(minPrice) + '"></label>' +
      '<label class="field field-price"><span class="field-label">Max price ($)</span>' +
      '<input type="number" name="max_price" min="0" max="100000" step="1" inputmode="numeric" placeholder="No max" value="' + esc(maxPrice) + '"></label>' +
      '<label class="field field-sort"><span class="field-label">Sort by</span>' +
      '<select name="sort">' + sortOptions + "</select></label>" +
      '<div class="search-actions">' +
      '<button type="submit" class="btn btn-primary">Search</button>' +
      (filtered || sort !== "recommended" ? '<a class="btn btn-ghost" href="#/">Reset</a>' : "") +
      "</div>" +
      "</div>" +
      '<p class="error" id="search-error" role="alert" hidden></p>' +
      "</form>" +
      '<section class="section" aria-labelledby="results-title">' +
      '<div class="section-head">' +
      '<div class="results-heading"><p class="results-kicker">PLACES TO STAY</p><h2 class="section-title" id="results-title">' + (filtered ? "Search results" : "Explore the stays") + "</h2></div>" +
      '<p class="result-count" id="result-count" aria-live="polite"></p>' +
      "</div>" +
      '<div id="results" aria-busy="true">' + skeletonGrid(6, "Loading stays…") + "</div>" +
      "</section>";

    const form = document.getElementById("search-form");
    const inEl = form.elements.namedItem("check_in");
    const outEl = form.elements.namedItem("check_out");
    const sortEl = form.elements.namedItem("sort");
    inEl.addEventListener("change", function () {
      if (inEl.value) {
        outEl.min = addDays(inEl.value, 1);
        if (outEl.value && outEl.value <= inEl.value) outEl.value = addDays(inEl.value, 1);
      }
    });
    sortEl.addEventListener("change", function () {
      if (typeof form.requestSubmit === "function") form.requestSubmit();
    });
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      const errEl = document.getElementById("search-error");
      errEl.hidden = true;
      const vals = {
        city: form.elements.namedItem("city").value.trim(),
        check_in: inEl.value,
        check_out: outEl.value,
        guests: form.elements.namedItem("guests").value.trim(),
        min_price: form.elements.namedItem("min_price").value.trim(),
        max_price: form.elements.namedItem("max_price").value.trim(),
        sort: sortEl.value === "recommended" ? "" : validSortParam(sortEl.value),
      };
      if ((vals.check_in && !vals.check_out) || (!vals.check_in && vals.check_out)) {
        showError(errEl, "Please choose both a check-in and a check-out date.");
        return;
      }
      if (vals.check_in && vals.check_out && vals.check_out <= vals.check_in) {
        showError(errEl, "Check-out must be after check-in.");
        return;
      }
      if (vals.guests && !validIntParam(vals.guests)) {
        showError(errEl, "Guests must be a whole number.");
        return;
      }
      if ((vals.min_price && !validPriceParam(vals.min_price)) || (vals.max_price && !validPriceParam(vals.max_price))) {
        showError(errEl, "Prices must be whole numbers.");
        return;
      }
      if (vals.min_price) vals.min_price = validPriceParam(vals.min_price);
      if (vals.max_price) vals.max_price = validPriceParam(vals.max_price);
      if (vals.min_price && vals.max_price && Number(vals.min_price) > Number(vals.max_price)) {
        showError(errEl, "Min price cannot be higher than max price.");
        return;
      }
      const params = new URLSearchParams();
      Object.keys(vals).forEach(function (k) {
        if (vals[k]) params.set(k, vals[k]);
      });
      const qs = params.toString();
      go(qs ? "#/?" + qs : "#/");
    });

    const apiParams = new URLSearchParams();
    if (city) apiParams.set("city", city);
    if (guests) apiParams.set("guests", guests);
    if (checkIn) apiParams.set("check_in", checkIn);
    if (checkOut) apiParams.set("check_out", checkOut);
    if (minPrice) apiParams.set("min_price", minPrice);
    if (maxPrice) apiParams.set("max_price", maxPrice);
    if (sort !== "recommended") apiParams.set("sort", sort);
    const carry = new URLSearchParams();
    if (checkIn) carry.set("check_in", checkIn);
    if (checkOut) carry.set("check_out", checkOut);
    if (guests) carry.set("guests", guests);
    const carryStr = carry.toString();

    let data;
    try {
      const qs = apiParams.toString();
      data = await api("GET", "/api/listings" + (qs ? "?" + qs : ""));
    } catch (e) {
      if (!isCurrent()) return;
      const box = document.getElementById("results");
      box.innerHTML = errorHtml(e.message);
      box.setAttribute("aria-busy", "false");
      return;
    }
    if (!isCurrent()) return;
    const results = document.getElementById("results");
    const countEl = document.getElementById("result-count");
    const listings = Array.isArray(data.listings) ? data.listings : [];
    results.setAttribute("aria-busy", "false");
    countEl.textContent = plural(listings.length, "stay");
    if (!listings.length) {
      results.innerHTML = filtered
        ? emptyHtml(
            "No stays match your search",
            "Try other dates, fewer guests or a wider price range.",
            '<a class="btn btn-primary btn-small" href="#/">Clear filters</a>'
          )
        : emptyHtml("No stays listed yet", "Check back soon, or list your own place.", '<a class="btn btn-primary btn-small" href="#/host">Become a host</a>');
      return;
    }
    results.innerHTML =
      '<div class="grid">' +
      listings
        .map(function (l) {
          return cardHtml(l, carryStr, "h3");
        })
        .join("") +
      "</div>";
  }

  async function renderDetail(id, query, isCurrent) {
    const app = appEl();
    app.innerHTML = skeletonDetail();
    let data;
    try {
      data = await api("GET", "/api/listings/" + encodeURIComponent(id));
    } catch (e) {
      if (!isCurrent()) return;
      if (e.status === 404) {
        document.title = "Not found · StayNest";
        app.innerHTML =
          '<h1 class="page-title">Listing not found</h1>' +
          emptyHtml("This stay may have been removed", "", '<a class="btn btn-primary btn-small" href="#/">Back to Explore</a>');
      } else {
        app.innerHTML = '<h1 class="page-title">Something went wrong</h1>' + errorHtml(e.message);
      }
      return;
    }
    if (!isCurrent()) return;
    const l = data.listing;
    const ranges = Array.isArray(data.booked_ranges) ? data.booked_ranges : [];
    const reviews = Array.isArray(data.reviews) ? data.reviews : [];
    const today = todayLocal();
    document.title = l.title + " · StayNest";

    const maxGuests = Math.max(1, Number(l.max_guests) || 1);
    let qGuests = parseInt(validIntParam(query.get("guests")) || "1", 10);
    if (!(qGuests >= 1)) qGuests = 1;
    if (qGuests > maxGuests) qGuests = maxGuests;
    const qIn = validDateParam(query.get("check_in"));
    const qOut = validDateParam(query.get("check_out"));
    const isOwner = !!(currentUser && currentUser.id === l.host_id);

    let options = "";
    for (let i = 1; i <= maxGuests; i++) {
      options += '<option value="' + i + '"' + (i === qGuests ? " selected" : "") + ">" + esc(plural(i, "guest")) + "</option>";
    }

    let boxInner;
    if (isOwner) {
      boxInner =
        '<p class="muted">This is your listing.</p>' +
        '<p><a class="btn btn-ghost btn-small" href="#/host">Manage or edit listing</a></p>';
    } else {
      boxInner =
        '<form class="form" id="book-form" novalidate>' +
        '<div class="form-row">' +
        '<label class="field"><span class="field-label">Check in</span>' +
        '<input type="date" name="check_in" required min="' + today + '" value="' + esc(qIn) + '"></label>' +
        '<label class="field"><span class="field-label">Check out</span>' +
        '<input type="date" name="check_out" required min="' + esc(qIn ? addDays(qIn, 1) : addDays(today, 1)) + '" value="' + esc(qOut) + '"></label>' +
        "</div>" +
        '<label class="field"><span class="field-label">Guests</span><select name="guests">' + options + "</select></label>" +
        '<div class="price-summary" id="price-summary" aria-live="polite"></div>' +
        '<p class="error" id="book-error" role="alert" hidden></p>' +
        '<button type="submit" class="btn btn-primary">' + (currentUser ? "Reserve" : "Log in to reserve") + "</button>" +
        (currentUser ? '<p class="fine-print">You will not be charged yet.</p>' : "") +
        "</form>";
    }

    const bookedHtml = ranges.length
      ? '<ul class="booked-list">' +
        ranges
          .map(function (r) {
            return "<li>" + rangeHtml(r.check_in, r.check_out) + "</li>";
          })
          .join("") +
        "</ul>" +
        '<p class="fine-print">Check-out days are free to book.</p>'
      : '<p class="muted">No dates booked yet.</p>';

    const reviewsHtml = reviews.length
      ? '<ul class="review-list">' +
        reviews
          .map(function (r) {
            return (
              '<li class="review">' +
              '<div class="review-head">' +
              '<span class="avatar" aria-hidden="true">' + esc(firstLetter(r.author_name)) + "</span>" +
              '<div class="review-who">' +
              '<span class="review-author">' + esc(r.author_name) + "</span>" +
              '<span class="review-date">' + timeHtml(r.created_at) + "</span>" +
              "</div>" +
              '<span class="review-stars">' + starsHtml(r.rating) + "</span>" +
              "</div>" +
              '<p class="review-comment">' + esc(r.comment) + "</p>" +
              "</li>"
            );
          })
          .join("") +
        "</ul>"
      : emptyHtml("No reviews yet", "Guests can leave a review after their stay.", "");

    app.innerHTML =
      '<p class="back-row"><a href="#/" class="btn btn-ghost btn-small">← Back to Explore</a></p>' +
      '<div class="detail">' +
      '<div class="detail-main">' +
      imageHtml(l.image_url, l.title, "detail-img", l.title) +
      '<div class="detail-head">' +
      '<h1 class="page-title">' + esc(l.title) + "</h1>" +
      favButtonHtml(l, "fav-btn-lg") +
      "</div>" +
      '<p class="detail-meta">' + ratingHtml(l, true) +
      '<span class="meta-sep" aria-hidden="true">·</span><span>' + esc(l.city) + ", " + esc(l.country) + "</span></p>" +
      '<ul class="facts">' +
      "<li>Up to " + esc(plural(l.max_guests, "guest")) + "</li>" +
      "<li>" + esc(plural(l.bedrooms, "bedroom")) + "</li>" +
      "</ul>" +
      '<p class="host-line">Hosted by ' + esc(l.host_name) + "</p>" +
      '<div class="description">' + esc(l.description) + "</div>" +
      '<section class="section" aria-labelledby="reviews-title">' +
      '<div class="section-head">' +
      '<h2 class="section-title" id="reviews-title">Reviews</h2>' +
      (ratingInfo(l).avg !== null ? '<p class="result-count">' + ratingHtml(l, true) + "</p>" : "") +
      "</div>" +
      reviewsHtml +
      "</section>" +
      "</div>" +
      '<aside class="booking-box" aria-label="Booking">' +
      '<p class="price"><strong>' + esc(money(l.price_per_night)) + "</strong> / night</p>" +
      boxInner +
      '<h2 class="section-title">Booked dates</h2>' +
      bookedHtml +
      "</aside>" +
      "</div>";

    if (isOwner) return;

    const form = document.getElementById("book-form");
    const inEl = form.elements.namedItem("check_in");
    const outEl = form.elements.namedItem("check_out");
    const guestsEl = form.elements.namedItem("guests");
    const summaryEl = document.getElementById("price-summary");
    const errEl = document.getElementById("book-error");
    const price = Number(l.price_per_night) || 0;

    function overlapsBooked(a, b) {
      return ranges.some(function (r) {
        return r.check_in < b && a < r.check_out;
      });
    }

    function updateTotal() {
      const n = nightsBetween(inEl.value, outEl.value);
      if (!(n > 0)) {
        summaryEl.innerHTML = '<p class="summary-hint">Select dates to see the total.</p>';
        return;
      }
      let warn = "";
      if (n > MAX_NIGHTS) warn = "Stays are limited to " + MAX_NIGHTS + " nights.";
      else if (overlapsBooked(inEl.value, outEl.value)) warn = "Those dates overlap a booked stay.";
      summaryEl.innerHTML =
        '<p class="summary-dates">' + rangeHtml(inEl.value, outEl.value) + "</p>" +
        '<dl class="price-breakdown">' +
        '<div class="pb-row"><dt>' + esc(money(price)) + " × " + esc(plural(n, "night")) + "</dt><dd>" + esc(money(n * price)) + "</dd></div>" +
        '<div class="pb-row pb-total"><dt>Total</dt><dd>' + esc(money(n * price)) + "</dd></div>" +
        "</dl>" +
        (warn ? '<p class="summary-warn">' + esc(warn) + "</p>" : "");
    }
    inEl.addEventListener("change", function () {
      if (inEl.value) {
        outEl.min = addDays(inEl.value, 1);
        if (!outEl.value || outEl.value <= inEl.value) outEl.value = addDays(inEl.value, 1);
      }
      updateTotal();
    });
    inEl.addEventListener("input", updateTotal);
    outEl.addEventListener("change", updateTotal);
    outEl.addEventListener("input", updateTotal);
    updateTotal();

    form.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      const btn = form.querySelector("button[type=submit]");
      if (btn.disabled) return;
      errEl.hidden = true;
      if (!currentUser) {
        loginRedirect();
        return;
      }
      if (!inEl.value || !outEl.value) {
        showError(errEl, "Please choose check-in and check-out dates.");
        return;
      }
      if (outEl.value <= inEl.value) {
        showError(errEl, "Check-out must be after check-in.");
        return;
      }
      if (nightsBetween(inEl.value, outEl.value) > MAX_NIGHTS) {
        showError(errEl, "Stays are limited to " + MAX_NIGHTS + " nights.");
        return;
      }
      setBusy(btn, true, "Reserving…");
      try {
        await api("POST", "/api/listings/" + encodeURIComponent(l.id) + "/bookings", {
          check_in: inEl.value,
          check_out: outEl.value,
          guests: Number(guestsEl.value),
        });
        toast("Booked! Enjoy your stay.");
        go("#/trips");
      } catch (e) {
        if (e.status === 401) {
          currentUser = null;
          renderNav();
          loginRedirect();
          return;
        }
        if (!form.isConnected) return;
        showError(errEl, e.message);
        setBusy(btn, false);
      }
    });
  }

  function renderAuth(mode, query) {
    const app = appEl();
    const next = safeNext(query.get("next") || "");
    if (currentUser) {
      go(next);
      return;
    }
    const isSignup = mode === "signup";
    document.title = (isSignup ? "Sign up" : "Log in") + " · StayNest";
    const nextQs = query.get("next") ? "?next=" + encodeURIComponent(next) : "";
    app.innerHTML =
      '<div class="auth-card">' +
      '<h1 class="page-title">' + (isSignup ? "Create your account" : "Welcome back") + "</h1>" +
      '<form class="form" id="auth-form" novalidate>' +
      (isSignup
        ? '<label class="field"><span class="field-label">Name</span><input type="text" name="name" autocomplete="name" maxlength="80" required></label>'
        : "") +
      '<label class="field"><span class="field-label">Email</span><input type="email" name="email" autocomplete="email" maxlength="254" required></label>' +
      '<label class="field"><span class="field-label">Password</span><input type="password" name="password" autocomplete="' +
      (isSignup ? "new-password" : "current-password") + '" minlength="8" maxlength="200" required></label>' +
      '<p class="error" id="auth-error" role="alert" hidden></p>' +
      '<button type="submit" class="btn btn-primary">' + (isSignup ? "Sign up" : "Log in") + "</button>" +
      "</form>" +
      '<p class="auth-switch">' +
      (isSignup
        ? 'Already have an account? <a href="#/login' + esc(nextQs) + '">Log in</a>'
        : 'New to StayNest? <a href="#/signup' + esc(nextQs) + '">Sign up</a>') +
      "</p>" +
      (isSignup ? "" : '<p class="muted auth-demo">Demo: guest@staynest.test / password123</p>') +
      "</div>";

    const form = document.getElementById("auth-form");
    const errEl = document.getElementById("auth-error");
    form.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      const btn = form.querySelector("button[type=submit]");
      if (btn.disabled) return;
      errEl.hidden = true;
      const body = {
        email: form.elements.namedItem("email").value.trim(),
        password: form.elements.namedItem("password").value,
      };
      if (isSignup) body.name = form.elements.namedItem("name").value.trim();
      if (!body.email || !body.password || (isSignup && !body.name)) {
        showError(errEl, "Please fill in all fields.");
        return;
      }
      if (isSignup && body.password.length < 8) {
        showError(errEl, "Password must be at least 8 characters.");
        return;
      }
      setBusy(btn, true, isSignup ? "Creating account…" : "Logging in…");
      try {
        const data = await api("POST", isSignup ? "/api/auth/signup" : "/api/auth/login", body);
        currentUser = data.user || null;
        renderNav();
        toast(isSignup ? "Welcome to StayNest!" : "Logged in");
        go(next);
      } catch (e) {
        if (!form.isConnected) return;
        // 429 (too many attempts) and 401 both carry a server message.
        showError(errEl, e.message);
        setBusy(btn, false);
      }
    });
  }

  async function renderSaved(isCurrent) {
    const app = appEl();
    if (!currentUser) {
      loginRedirect();
      return;
    }
    document.title = "Saved · StayNest";
    app.innerHTML =
      '<div class="page-head">' +
      '<h1 class="page-title">Saved stays</h1>' +
      '<p class="result-count" id="saved-count" aria-live="polite"></p>' +
      "</div>" +
      '<div id="saved" aria-busy="true">' + skeletonGrid(3, "Loading saved stays…") + "</div>";
    let data;
    try {
      data = await api("GET", "/api/me/favorites");
    } catch (e) {
      if (e.redirected || !isCurrent()) return;
      const box = document.getElementById("saved");
      box.innerHTML = errorHtml(e.message);
      box.setAttribute("aria-busy", "false");
      return;
    }
    if (!isCurrent()) return;
    const box = document.getElementById("saved");
    const listings = Array.isArray(data.listings) ? data.listings : [];
    box.setAttribute("aria-busy", "false");
    if (!listings.length) {
      box.innerHTML = savedEmptyHtml();
      return;
    }
    document.getElementById("saved-count").textContent = plural(listings.length, "saved stay");
    box.innerHTML =
      '<div class="grid" id="saved-grid">' +
      listings
        .map(function (l) {
          return cardHtml(Object.assign({}, l, { is_favorite: true }), "", "h2");
        })
        .join("") +
      "</div>";
  }

  function savedEmptyHtml() {
    return emptyHtml(
      "No saved stays yet",
      "Tap the heart on any stay to keep it here for later.",
      '<a class="btn btn-primary btn-small" href="#/">Explore stays</a>'
    );
  }

  // ----- Trips -----
  function tripStatusHtml(b, today) {
    if (b.status === "confirmed" && b.check_out <= today) {
      return '<span class="badge badge-completed">completed</span>';
    }
    return badgeHtml(b.status);
  }

  function reviewFormHtml(b) {
    const id = esc(b.id);
    let stars = "";
    for (let i = 1; i <= 5; i++) {
      const rid = "rv-" + id + "-" + i;
      stars +=
        '<input class="sr-only star-radio" type="radio" name="rating" value="' + i + '" id="' + rid + '">' +
        '<label class="star-option" for="' + rid + '"><span aria-hidden="true">★</span><span class="sr-only">' + esc(plural(i, "star")) + "</span></label>";
    }
    return (
      '<form class="form panel review-form" id="review-form-' + id + '" data-review-form="' + id + '" novalidate hidden>' +
      '<h3 class="panel-title">Review your stay</h3>' +
      '<fieldset class="star-input">' +
      '<legend class="field-label">Your rating</legend>' +
      '<div class="star-row"><div class="star-options">' + stars + "</div>" +
      '<span class="star-word" aria-hidden="true">' + esc(STAR_WORDS[0]) + "</span></div>" +
      "</fieldset>" +
      '<label class="field"><span class="field-label">Your review</span>' +
      '<textarea name="comment" rows="4" minlength="3" maxlength="1000" required placeholder="What did you love? Anything future guests should know?"></textarea>' +
      '<span class="char-count" aria-hidden="true">0 / 1000</span></label>' +
      '<p class="error" role="alert" hidden></p>' +
      '<div class="form-actions">' +
      '<button type="submit" class="btn btn-primary">Submit review</button>' +
      '<button type="button" class="btn btn-ghost" data-review-cancel="' + id + '">Cancel</button>' +
      "</div>" +
      "</form>"
    );
  }

  function tripItemHtml(b, today) {
    const id = esc(b.id);
    const canCancel = b.status === "confirmed" && b.check_in > today;
    const reviewed = b.review_id != null;
    const canReview = b.can_review === true && !reviewed;
    return (
      '<li class="list-item" data-trip="' + id + '">' +
      '<div class="list-row">' +
      imageHtml(b.listing_image_url, b.listing_title, "thumb", "") +
      '<div class="list-body">' +
      '<h2 class="list-title"><a href="#/listing/' + esc(encodeURIComponent(b.listing_id)) + '">' + esc(b.listing_title) + "</a></h2>" +
      '<p class="muted">' + esc(b.listing_city) + ", " + esc(b.listing_country) + "</p>" +
      "<p>" + rangeHtml(b.check_in, b.check_out) + " · " + esc(plural(b.nights, "night")) + "</p>" +
      "<p>" + esc(plural(b.guests, "guest")) + " · " + esc(money(b.total_price)) + " total</p>" +
      '<p class="badges">' + tripStatusHtml(b, today) +
      (reviewed ? '<span class="badge badge-reviewed">Reviewed</span>' : "") +
      "</p>" +
      "</div>" +
      '<div class="list-actions">' +
      (canReview
        ? '<button type="button" class="btn btn-primary btn-small" data-review-toggle="' + id +
          '" aria-expanded="false" aria-controls="review-form-' + id + '">Leave a review</button>'
        : "") +
      (canCancel ? '<button type="button" class="btn btn-danger btn-small" data-cancel="' + id + '">Cancel</button>' : "") +
      "</div>" +
      "</div>" +
      (canReview ? reviewFormHtml(b) : "") +
      "</li>"
    );
  }

  function resetReviewForm(form) {
    form.reset();
    const word = form.querySelector(".star-word");
    if (word) word.textContent = STAR_WORDS[0];
    const counter = form.querySelector(".char-count");
    if (counter) counter.textContent = "0 / 1000";
    const err = form.querySelector(".error");
    if (err) err.hidden = true;
  }

  async function renderTrips(isCurrent) {
    const app = appEl();
    if (!currentUser) {
      loginRedirect();
      return;
    }
    document.title = "Trips · StayNest";
    app.innerHTML = '<h1 class="page-title">Your trips</h1><div id="trips" aria-busy="true">' + skeletonList(3, "Loading trips…") + "</div>";
    const box = document.getElementById("trips");

    async function load() {
      let data;
      try {
        data = await api("GET", "/api/me/bookings");
      } catch (e) {
        if (e.redirected || !isCurrent()) return false;
        box.innerHTML = errorHtml(e.message);
        box.setAttribute("aria-busy", "false");
        return false;
      }
      if (!isCurrent()) return false;
      const bookings = Array.isArray(data.bookings) ? data.bookings : [];
      box.setAttribute("aria-busy", "false");
      if (!bookings.length) {
        box.innerHTML = emptyHtml(
          "No trips yet",
          "When you book a stay, it will show up here.",
          '<a class="btn btn-primary btn-small" href="#/">Explore stays</a>'
        );
        return true;
      }
      const today = todayLocal();
      box.innerHTML =
        '<ul class="list">' +
        bookings
          .map(function (b) {
            return tripItemHtml(b, today);
          })
          .join("") +
        "</ul>";
      return true;
    }

    function focusTrip(id) {
      const li = box.querySelector('[data-trip="' + CSS.escape(String(id)) + '"]');
      focusEl(li ? li.querySelector(".list-title a") : null);
    }

    box.addEventListener("click", async function (ev) {
      const toggle = ev.target.closest("button[data-review-toggle]");
      if (toggle && box.contains(toggle)) {
        const form = document.getElementById("review-form-" + toggle.dataset.reviewToggle);
        if (!form) return;
        const open = form.hidden;
        form.hidden = !open;
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
        if (open) {
          focusEl(form.querySelector("input[name=rating]"));
        } else {
          resetReviewForm(form);
        }
        return;
      }
      const cancelForm = ev.target.closest("button[data-review-cancel]");
      if (cancelForm && box.contains(cancelForm)) {
        const id = cancelForm.dataset.reviewCancel;
        const form = document.getElementById("review-form-" + id);
        const t = box.querySelector('button[data-review-toggle="' + CSS.escape(id) + '"]');
        if (form) {
          resetReviewForm(form);
          form.hidden = true;
        }
        if (t) {
          t.setAttribute("aria-expanded", "false");
          focusEl(t);
        }
        return;
      }
      const btn = ev.target.closest("button[data-cancel]");
      if (!btn || !box.contains(btn) || btn.disabled) return;
      if (!armTwoStep(btn, "Confirm cancel")) return;
      btn.disabled = true;
      const id = btn.dataset.cancel;
      try {
        await api("POST", "/api/bookings/" + encodeURIComponent(id) + "/cancel", {});
        toast("Booking cancelled");
        if (isCurrent() && (await load())) focusTrip(id);
      } catch (e) {
        if (e.redirected) return;
        toast(e.message, true);
        disarmTwoStep(btn, "Cancel");
      }
    });

    box.addEventListener("change", function (ev) {
      const radio = ev.target;
      if (!radio || radio.name !== "rating") return;
      const form = radio.closest("form");
      const word = form && form.querySelector(".star-word");
      const n = Number(radio.value);
      if (word && n >= 1 && n <= 5) word.textContent = STAR_WORDS[n];
    });

    box.addEventListener("input", function (ev) {
      const ta = ev.target;
      if (!ta || ta.name !== "comment") return;
      const counter = ta.parentElement && ta.parentElement.querySelector(".char-count");
      if (counter) counter.textContent = charCount(ta.value) + " / 1000";
    });

    box.addEventListener("submit", async function (ev) {
      const form = ev.target.closest("form[data-review-form]");
      if (!form) return;
      ev.preventDefault();
      const btn = form.querySelector("button[type=submit]");
      if (btn.disabled) return;
      const errEl = form.querySelector(".error");
      errEl.hidden = true;
      const id = form.dataset.reviewForm;
      const rating = Number(form.elements.namedItem("rating").value || 0);
      const comment = form.elements.namedItem("comment").value.trim();
      if (!(rating >= 1 && rating <= 5)) {
        showError(errEl, "Please choose a rating from 1 to 5 stars.");
        focusEl(form.querySelector("input[name=rating]"));
        return;
      }
      const len = charCount(comment);
      if (len < 3 || len > 1000) {
        showError(errEl, "Your review must be 3–1000 characters.");
        focusEl(form.elements.namedItem("comment"));
        return;
      }
      setBusy(btn, true, "Submitting…");
      try {
        await api("POST", "/api/bookings/" + encodeURIComponent(id) + "/review", { rating: rating, comment: comment });
        toast("Thanks for your review!");
        if (isCurrent() && (await load())) focusTrip(id);
      } catch (e) {
        if (e.redirected || !form.isConnected) return;
        showError(errEl, e.message);
        setBusy(btn, false);
      }
    });

    await load();
  }

  // ----- Host -----
  function listingFieldsHtml(v) {
    const vals = v || {};
    function val(k) {
      return esc(vals[k] == null ? "" : vals[k]);
    }
    return (
      '<label class="field"><span class="field-label">Title</span><input type="text" name="title" minlength="3" maxlength="100" required value="' + val("title") + '"></label>' +
      '<label class="field"><span class="field-label">Description</span><textarea name="description" rows="5" minlength="10" maxlength="2000" required>' + val("description") + "</textarea></label>" +
      '<div class="form-row">' +
      '<label class="field"><span class="field-label">City</span><input type="text" name="city" maxlength="80" required value="' + val("city") + '"></label>' +
      '<label class="field"><span class="field-label">Country</span><input type="text" name="country" maxlength="80" required value="' + val("country") + '"></label>' +
      "</div>" +
      '<div class="form-row">' +
      '<label class="field"><span class="field-label">Price per night ($)</span><input type="number" name="price_per_night" min="1" max="100000" step="1" inputmode="numeric" required value="' + val("price_per_night") + '"></label>' +
      '<label class="field"><span class="field-label">Max guests</span><input type="number" name="max_guests" min="1" max="16" step="1" inputmode="numeric" required value="' + val("max_guests") + '"></label>' +
      '<label class="field"><span class="field-label">Bedrooms</span><input type="number" name="bedrooms" min="0" max="20" step="1" inputmode="numeric" required value="' + val("bedrooms") + '"></label>' +
      "</div>" +
      '<label class="field"><span class="field-label">Image URL (optional)</span><input type="text" name="image_url" maxlength="500" placeholder="https:// or built-in illustration" value="' + val("image_url") + '"></label>'
    );
  }

  // Reads and validates a listing form. Returns {values} or {error, field}.
  function readListingForm(form) {
    const values = {};
    for (let i = 0; i < LISTING_RULES.length; i++) {
      const rule = LISTING_RULES[i];
      const el = form.elements.namedItem(rule.key);
      const raw = el ? String(el.value).trim() : "";
      if (rule.type === "text") {
        const n = charCount(raw);
        if (n < rule.min || n > rule.max) {
          return { error: rule.label + " must be " + rule.min + "–" + rule.max + " characters.", field: el };
        }
        values[rule.key] = raw;
      } else if (rule.type === "int") {
        if (!/^\d{1,6}$/.test(raw) || Number(raw) < rule.min || Number(raw) > rule.max) {
          return { error: rule.label + " must be a whole number from " + rule.min + " to " + rule.max + ".", field: el };
        }
        values[rule.key] = Number(raw);
      } else {
        const localArt = /^\/static\/destinations\/(lisbon|kyoto|cape-town|mexico-city|reykjavik|vancouver|marrakesh|hobart)\.svg$/.test(raw);
        if (raw && !localArt && (!raw.startsWith("https://") || raw.length <= 8 || raw.length > rule.max || /[\s"'<>\\`]/.test(raw))) {
          return { error: "Use an https:// image URL or a built-in destination illustration.", field: el };
        }
        values[rule.key] = raw;
      }
    }
    return { values: values };
  }

  function normalizeListingValue(rule, value) {
    if (rule.type === "int") return Number(value);
    return value == null ? "" : String(value);
  }

  function hostItemHtml(l) {
    const id = esc(l.id);
    const bookings = Array.isArray(l.bookings) ? l.bookings : [];
    const sub = bookings.length
      ? '<ul class="sub-list" aria-label="Bookings">' +
        bookings
          .map(function (b) {
            return (
              "<li><span>" + esc(b.guest_name) + "</span><span>" + rangeHtml(b.check_in, b.check_out) + "</span>" +
              "<span>" + esc(plural(b.guests, "guest")) + " · " + esc(money(b.total_price)) + "</span> " + badgeHtml(b.status) + "</li>"
            );
          })
          .join("") +
        "</ul>"
      : '<p class="muted">No bookings yet</p>';
    return (
      '<li class="list-item" data-host-item="' + id + '">' +
      '<div class="list-row">' +
      imageHtml(l.image_url, l.title, "thumb", "") +
      '<div class="list-body">' +
      '<h3 class="list-title"><a href="#/listing/' + esc(encodeURIComponent(l.id)) + '">' + esc(l.title) + "</a></h3>" +
      '<p class="muted">' + esc(l.city) + ", " + esc(l.country) + "</p>" +
      '<p class="price"><strong>' + esc(money(l.price_per_night)) + "</strong> / night</p>" +
      '<p class="host-rating">' + ratingHtml(l, true) + "</p>" +
      sub +
      "</div>" +
      '<div class="list-actions">' +
      '<button type="button" class="btn btn-small" data-edit="' + id + '" aria-expanded="false" aria-controls="edit-form-' + id + '">Edit</button>' +
      '<button type="button" class="btn btn-danger btn-small" data-delete="' + id + '">Delete</button>' +
      "</div>" +
      "</div>" +
      '<form class="form panel edit-form" id="edit-form-' + id + '" data-edit-form="' + id + '" novalidate hidden>' +
      '<h4 class="panel-title">Edit listing</h4>' +
      listingFieldsHtml(l) +
      '<p class="error" role="alert" hidden></p>' +
      '<div class="form-actions">' +
      '<button type="submit" class="btn btn-primary">Save changes</button>' +
      '<button type="button" class="btn btn-ghost" data-edit-cancel="' + id + '">Cancel</button>' +
      "</div>" +
      "</form>" +
      "</li>"
    );
  }

  async function renderHost(isCurrent) {
    const app = appEl();
    if (!currentUser) {
      loginRedirect();
      return;
    }
    document.title = "Host · StayNest";
    app.innerHTML =
      '<h1 class="page-title">Host your place</h1>' +
      '<section class="section" aria-labelledby="yours-title">' +
      '<div class="section-head">' +
      '<h2 class="section-title" id="yours-title">Your listings</h2>' +
      '<p class="result-count" id="host-count"></p>' +
      "</div>" +
      '<div id="my-listings" aria-busy="true">' + skeletonList(2, "Loading your listings…") + "</div>" +
      "</section>" +
      '<section class="section" aria-labelledby="new-title">' +
      '<h2 class="section-title" id="new-title">New listing</h2>' +
      '<form class="form panel" id="listing-form" novalidate>' +
      listingFieldsHtml({}) +
      '<p class="error" id="listing-error" role="alert" hidden></p>' +
      '<div class="form-actions"><button type="submit" class="btn btn-primary">Create listing</button></div>' +
      "</form>" +
      "</section>";

    const form = document.getElementById("listing-form");
    const errEl = document.getElementById("listing-error");
    form.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      const btn = form.querySelector("button[type=submit]");
      if (btn.disabled) return;
      errEl.hidden = true;
      const read = readListingForm(form);
      if (read.error) {
        showError(errEl, read.error);
        focusEl(read.field);
        return;
      }
      setBusy(btn, true, "Creating…");
      try {
        await api("POST", "/api/listings", read.values);
        toast("Listing created");
        if (isCurrent()) route();
      } catch (e) {
        if (e.redirected || !form.isConnected) return;
        showError(errEl, e.message);
        setBusy(btn, false);
      }
    });

    const box = document.getElementById("my-listings");
    const byId = new Map();

    box.addEventListener("click", async function (ev) {
      const editBtn = ev.target.closest("button[data-edit]");
      if (editBtn && box.contains(editBtn)) {
        const ef = document.getElementById("edit-form-" + editBtn.dataset.edit);
        if (!ef) return;
        const open = ef.hidden;
        if (!open) ef.reset();
        ef.hidden = !open;
        editBtn.setAttribute("aria-expanded", open ? "true" : "false");
        const err = ef.querySelector(".error");
        if (err) err.hidden = true;
        if (open) focusEl(ef.elements.namedItem("title"));
        return;
      }
      const cancelBtn = ev.target.closest("button[data-edit-cancel]");
      if (cancelBtn && box.contains(cancelBtn)) {
        const id = cancelBtn.dataset.editCancel;
        const ef = document.getElementById("edit-form-" + id);
        if (ef) {
          ef.reset();
          ef.hidden = true;
        }
        const t = box.querySelector('button[data-edit="' + CSS.escape(id) + '"]');
        if (t) {
          t.setAttribute("aria-expanded", "false");
          focusEl(t);
        }
        return;
      }
      const btn = ev.target.closest("button[data-delete]");
      if (!btn || !box.contains(btn) || btn.disabled) return;
      if (!armTwoStep(btn, "Confirm delete")) return;
      btn.disabled = true;
      try {
        await api("DELETE", "/api/listings/" + encodeURIComponent(btn.dataset.delete), {});
        toast("Listing deleted");
        if (isCurrent()) route();
      } catch (e) {
        if (e.redirected) return;
        toast(e.message, true);
        disarmTwoStep(btn, "Delete");
      }
    });

    box.addEventListener("submit", async function (ev) {
      const ef = ev.target.closest("form[data-edit-form]");
      if (!ef) return;
      ev.preventDefault();
      const btn = ef.querySelector("button[type=submit]");
      if (btn.disabled) return;
      const err = ef.querySelector(".error");
      err.hidden = true;
      const id = ef.dataset.editForm;
      const orig = byId.get(id);
      if (!orig) return;
      const read = readListingForm(ef);
      if (read.error) {
        showError(err, read.error);
        focusEl(read.field);
        return;
      }
      const patch = {};
      LISTING_RULES.forEach(function (rule) {
        if (read.values[rule.key] !== normalizeListingValue(rule, orig[rule.key])) {
          patch[rule.key] = read.values[rule.key];
        }
      });
      if (!Object.keys(patch).length) {
        showError(err, "No changes to save.");
        return;
      }
      setBusy(btn, true, "Saving…");
      try {
        const data = await api("PATCH", "/api/listings/" + encodeURIComponent(id), patch);
        if (!isCurrent()) return;
        const merged = Object.assign({}, orig, data.listing || patch, { bookings: orig.bookings });
        byId.set(id, merged);
        const li = ef.closest("li[data-host-item]");
        if (li) {
          li.outerHTML = hostItemHtml(merged);
          const t = box.querySelector('button[data-edit="' + CSS.escape(id) + '"]');
          focusEl(t);
        }
        toast("Listing updated");
      } catch (e) {
        if (e.redirected || !ef.isConnected) return;
        showError(err, e.message);
        setBusy(btn, false);
      }
    });

    let data;
    try {
      data = await api("GET", "/api/me/listings");
    } catch (e) {
      if (e.redirected || !isCurrent()) return;
      box.innerHTML = errorHtml(e.message);
      box.setAttribute("aria-busy", "false");
      return;
    }
    if (!isCurrent()) return;
    const listings = Array.isArray(data.listings) ? data.listings : [];
    box.setAttribute("aria-busy", "false");
    if (!listings.length) {
      box.innerHTML = emptyHtml("You have not listed any places yet", "Fill in the form below to publish your first stay.", "");
      return;
    }
    document.getElementById("host-count").textContent = plural(listings.length, "listing");
    listings.forEach(function (l) {
      byId.set(String(l.id), l);
    });
    box.innerHTML =
      '<ul class="list">' +
      listings
        .map(function (l) {
          return hostItemHtml(l);
        })
        .join("") +
      "</ul>";
  }

  function renderNotFound() {
    document.title = "Page not found · StayNest";
    appEl().innerHTML =
      '<h1 class="page-title">Page not found</h1>' +
      emptyHtml("We could not find that page", "", '<a class="btn btn-primary btn-small" href="#/">Go home</a>');
  }

  // ---------- Router ----------
  function focusMain() {
    const app = appEl();
    if (!app) return;
    const h = app.querySelector("h1");
    const target = h || app;
    if (h && !h.hasAttribute("tabindex")) h.setAttribute("tabindex", "-1");
    try {
      target.focus({ preventScroll: true });
    } catch (e) {
      target.focus();
    }
  }

  async function route() {
    if (!ready) return;
    const seq = ++renderSeq;
    const isCurrent = function () {
      return seq === renderSeq;
    };
    const parsed = parseHash();
    const path = parsed.path;
    const query = parsed.query;
    setNavOpen(false);
    renderNav();
    const app = appEl();
    if (!app) return;
    if (path !== lastPath) {
      lastPath = path;
      window.scrollTo(0, 0);
    }

    try {
      let m;
      if (path === "/" || path === "") {
        await renderExplore(query, isCurrent);
      } else if ((m = path.match(/^\/listing\/(\d+)$/))) {
        await renderDetail(m[1], query, isCurrent);
      } else if (path === "/login") {
        renderAuth("login", query);
      } else if (path === "/signup") {
        renderAuth("signup", query);
      } else if (path === "/saved") {
        await renderSaved(isCurrent);
      } else if (path === "/trips") {
        await renderTrips(isCurrent);
      } else if (path === "/host") {
        await renderHost(isCurrent);
      } else {
        renderNotFound();
      }
    } catch (e) {
      if (isCurrent()) {
        app.innerHTML = '<h1 class="page-title">Something went wrong</h1>' + errorHtml((e && e.message) || "Something went wrong");
      }
    }

    if (isCurrent()) focusMain();
  }

  // ---------- Image fallback ----------
  document.addEventListener(
    "error",
    function (ev) {
      const t = ev.target;
      if (!t || t.tagName !== "IMG" || !t.hasAttribute("data-fallback")) return;
      const size = SIZE_CLASSES.find(function (c) {
        return t.classList.contains(c);
      });
      const div = document.createElement("div");
      div.className = (size ? size + " " : "") + "img-placeholder";
      div.setAttribute("aria-hidden", "true");
      div.textContent = firstLetter(t.getAttribute("data-fallback") || "?");
      t.replaceWith(div);
    },
    true
  );

  // ---------- Global UI handlers ----------
  document.addEventListener("click", function (ev) {
    if (ev.target && ev.target.closest && ev.target.closest("button[data-fav]")) {
      onFavClick(ev);
      return;
    }
    if (ev.target && ev.target.closest && ev.target.closest("#nav-toggle")) {
      const bar = document.querySelector(".topbar");
      setNavOpen(!(bar && bar.classList.contains("nav-open")));
      return;
    }
    if (ev.target && ev.target.closest && ev.target.closest("#skip-link")) {
      focusMain();
    }
  });

  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape") return;
    const bar = document.querySelector(".topbar");
    if (bar && bar.classList.contains("nav-open")) {
      setNavOpen(false);
      focusEl(document.getElementById("nav-toggle"));
    }
  });

  // ---------- Startup ----------
  async function start() {
    try {
      const data = await api("GET", "/api/auth/me");
      currentUser = data.user || null;
    } catch (e) {
      currentUser = null;
    }
    ready = true;
    renderNav();
    route();
  }

  window.addEventListener("hashchange", function () {
    route();
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
