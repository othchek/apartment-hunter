/* Apartment Hunter — page logic. Vanilla JS, no build step. */
(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const DEFAULT_AREA = window.HUNTER?.area || "";

  const KIND_LABELS = {
    not_interested: "Not interested",
    sale: "For sale",
    short_term: "Short-term / daily",
    room_or_shared: "Rooms & colocation",
    house_villa: "Houses & villas",
    wanted: "Wanted ads",
    not_apartment: "Not an apartment",
    out_of_area: "Outside Sala Al Jadida",
    bad_price: "Unrealistic price",
    duplicate: "Duplicates",
    stale: "No longer listed",
  };
  const CATEGORY_LABELS = {
    rental_monthly: "Monthly rental",
    sale: "For sale",
    short_term: "Short-term / daily",
    room_or_shared: "Room / colocation",
    house_villa: "House / villa",
    wanted: "Wanted ad (someone searching)",
    not_apartment: "Not an apartment (shop, office…)",
    out_of_area: "Outside Sala Al Jadida",
    bad_price: "Unrealistic price (under 1 000 MAD)",
    unknown: "Not sure",
  };
  const HIDDEN_CATEGORIES = ["sale", "short_term", "room_or_shared", "house_villa", "wanted", "not_apartment", "out_of_area", "bad_price"];
  const DEFAULTS = { area: DEFAULT_AREA, min_rooms: "2", sources: "avito,facebook", show: "visible" };
  const FIELDS = ["min_price", "max_price", "min_rooms", "min_surface", "furnished", "neighbourhood", "sources", "posted_within_days", "show", "user_status", "area"];
  const NOT_FILTERS = ["show", "user_status", "area"];  // view state, not sidebar filters
  const SORTS = ["price_asc", "price_desc"];
  const MY_LABELS = { favourite: "Favourites", contacted: "Contacted" };
  const STATUS_LABELS = { favourite: "Favourite", contacted: "Contacted", not_interested: "Not interested" };
  // models.AMENITIES, in that order
  const AMENITY_LABELS = {
    parking: "Parking", elevator: "Lift", airconditioner: "Air con", heater: "Heating", balcony: "Balcony",
    terrace: "Terrace", security: "Security", janitor: "Concierge", furnished_kitchen: "Fitted kitchen",
  };

  // ------------------------------------------------------------------ state
  const state = {};
  function readUrl() {
    const q = new URLSearchParams(location.search);
    for (const f of FIELDS) state[f] = q.get(f) ?? DEFAULTS[f] ?? "";
    state.drops = q.get("drops") === "1";  // client-side quick filter, never sent to the API
    state.sort = SORTS.includes(q.get("sort")) ? q.get("sort") : "";  // client-side too; "" = newest first
  }
  function writeUrl() {
    const q = new URLSearchParams();
    for (const f of FIELDS) {
      const v = state[f] ?? "";
      if (v !== "" && v !== (DEFAULTS[f] ?? "")) q.set(f, v);
    }
    if (state.drops) q.set("drops", "1");
    if (state.sort) q.set("sort", state.sort);
    const s = q.toString();
    history.replaceState(null, "", s ? `?${s}` : location.pathname);
  }
  function apiParams() {
    const q = new URLSearchParams();
    for (const f of FIELDS) {
      const v = state[f] ?? "";
      if (v !== "") q.set(f, v);
    }
    if (!state.sources) q.set("sources", "avito,facebook");
    return q;
  }
  const activeFilterCount = () =>
    FIELDS.filter((f) => !NOT_FILTERS.includes(f) && (state[f] ?? "") !== (DEFAULTS[f] ?? "")).length;

  // ------------------------------------------------------------------ formatting
  const nf = new Intl.NumberFormat("fr-FR");
  const fmtMAD = (n) => nf.format(n).replace(/ | /g, " ");
  const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
  function ago(iso) {
    if (!iso) return "";
    const s = (Date.now() - new Date(iso).getTime()) / 1000;
    const steps = [[60, "second"], [3600, "minute", 60], [86400, "hour", 3600], [604800, "day", 86400], [2629800, "week", 604800], [31557600, "month", 2629800], [Infinity, "year", 31557600]];
    if (s < 60) return "just now";
    for (const [lim, unit, div] of steps) if (s < lim) return rtf.format(-Math.floor(s / (div || 1)), unit);
    return "";
  }
  // the label above the big price on the photo
  const PER_LABELS = { "/ month": "Monthly rent", "/ night": "Per night", "/ week": "Per week", "": "Price" };
  function priceParts(l) {
    const fromText = l.price_mad == null && l.price_hint_mad != null;
    const amount = fromText ? l.price_hint_mad : l.price_mad;
    const period = fromText ? l.price_hint_period : l.price_period;
    if (amount == null) return ["Price on request", "", false];
    const cat = l.effective_category;
    let per = "/ month";
    if (period === "day") per = "/ night";
    else if (period === "week") per = "/ week";
    else if (period === "total" || cat === "sale" || cat === "short_term" || amount > 20000) per = "";
    return [`${fromText ? "≈ " : ""}${fmtMAD(amount)} MAD`, per, fromText];
  }

  // ------------------------------------------------------------------ filters UI
  const form = $("#filters");
  function syncForm() {
    for (const name of ["min_price", "max_price", "min_surface", "posted_within_days"]) form.elements[name].value = state[name] || "";
    for (const seg of $$(".segmented", form)) {
      const v = state[seg.dataset.name] ?? "";
      for (const b of $$("button", seg)) b.setAttribute("aria-checked", String(b.dataset.value === v));
    }
    const srcs = (state.sources || "").split(",");
    for (const b of $$('[data-name="sources"] .pill')) b.setAttribute("aria-pressed", String(srcs.includes(b.dataset.value)));
    const hoods = (state.neighbourhood || "").split(",").filter(Boolean);
    for (const b of $$("#hoods .pill")) b.setAttribute("aria-pressed", String(hoods.includes(b.dataset.value)));
    $("#hoods-clear").hidden = hoods.length === 0;
    const n = activeFilterCount();
    $("#filter-count").hidden = n === 0;
    $("#filter-count").textContent = n;
  }

  let debounceT;
  function changed({ debounce = false } = {}) {
    writeUrl();
    syncForm();
    clearTimeout(debounceT);
    if (debounce) debounceT = setTimeout(load, 280);
    else load();
  }

  for (const name of ["min_price", "max_price", "min_surface"]) {
    form.elements[name].addEventListener("input", (e) => { state[name] = e.target.value.trim(); changed({ debounce: true }); });
  }
  form.elements.posted_within_days.addEventListener("change", (e) => { state.posted_within_days = e.target.value; changed(); });
  $("#sort").addEventListener("change", (e) => {
    state.sort = e.target.value;
    writeUrl();
    if (lastData) render(lastData);  // no refetch needed
  });
  for (const seg of $$(".segmented", form)) {
    seg.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      state[seg.dataset.name] = b.dataset.value;
      changed();
    });
  }
  $('[data-name="sources"]').addEventListener("click", (e) => {
    const b = e.target.closest(".pill");
    if (!b) return;
    const set = new Set((state.sources || "").split(",").filter(Boolean));
    set.has(b.dataset.value) ? set.delete(b.dataset.value) : set.add(b.dataset.value);
    if (set.size === 0) { toast("Keep at least one source"); return; }
    state.sources = ["avito", "facebook"].filter((s) => set.has(s)).join(",");
    changed();
  });
  $("#hoods").addEventListener("click", (e) => {
    const b = e.target.closest(".pill");
    if (!b) return;
    const set = new Set((state.neighbourhood || "").split(",").filter(Boolean));
    set.has(b.dataset.value) ? set.delete(b.dataset.value) : set.add(b.dataset.value);
    state.neighbourhood = [...set].join(",");
    changed();
  });
  $("#hoods-clear").addEventListener("click", () => { state.neighbourhood = ""; changed(); });
  function resetFilters() {
    for (const f of FIELDS) if (!NOT_FILTERS.includes(f)) state[f] = DEFAULTS[f] ?? "";
    state.sort = "";  // it sits in the filter panel, so "Reset filters" resets it too
    changed();
  }
  $("#reset").addEventListener("click", resetFilters);
  $("#empty-reset").addEventListener("click", resetFilters);
  $("#back-to-visible").addEventListener("click", () => { state.show = "visible"; state.user_status = ""; changed(); });

  // Area switch: neighbourhoods differ per area, so the neighbourhood filter resets
  const areaButtons = () => $$("#area-switch [data-area]");
  function syncArea() {
    const known = areaButtons().map((b) => b.dataset.area);
    if (!known.includes(state.area)) state.area = DEFAULT_AREA;
    const b = areaButtons().find((x) => x.dataset.area === state.area);
    for (const x of areaButtons()) x.setAttribute("aria-checked", String(x === b));
    if (!b) return;
    const { label, city, scope } = b.dataset;
    $("#area-name").textContent = label;
    $("#area-city").textContent = scope === "city" ? " · whole city" : `, ${city}`;
    document.title = `Apartment Hunter · ${label}`;
    KIND_LABELS.out_of_area = `Outside ${label}`;
    CATEGORY_LABELS.out_of_area = `Outside ${label}`;
  }
  $("#area-switch").addEventListener("click", (e) => {
    const b = e.target.closest("[data-area]");
    if (!b || b.dataset.area === state.area) return;
    state.area = b.dataset.area;
    state.neighbourhood = "";
    if (state.show !== "visible") state.show = "visible";
    syncArea();
    changed();
    loadHoods();
  });

  // My list chips: switch user_status; clicking the active one clears it
  $("#my-list").addEventListener("click", (e) => {
    const b = e.target.closest(".my-pill");
    if (!b) return;
    state.user_status = state.user_status === b.dataset.status ? "" : b.dataset.status;
    if (state.user_status) state.show = "visible";
    changed();
    closeDrawer();
  });
  // Price drops quick chip: filters the current result client-side
  $("#drops-chip").addEventListener("click", () => {
    state.drops = !state.drops;
    writeUrl();
    if (lastData) render(lastData);
  });
  // Sidebar "Browse" rows: back to the main list, or the price-drops slice of it
  $("#nav-all").addEventListener("click", () => {
    state.show = "visible"; state.user_status = ""; state.drops = false;
    changed();
    closeDrawer();
  });
  $("#nav-drops").addEventListener("click", () => {
    if (state.show !== "visible" || state.user_status) {
      state.show = "visible"; state.user_status = ""; state.drops = true;
      changed();
    } else {
      state.drops = !state.drops;
      writeUrl();
      if (lastData) render(lastData);
    }
    closeDrawer();
  });
  // Phone/tablet: the filter bar folds away behind a "Filters" button
  const filtersToggle = $("#filters-toggle");
  filtersToggle.addEventListener("click", () => {
    const open = !document.body.classList.contains("filters-open");
    document.body.classList.toggle("filters-open", open);
    filtersToggle.setAttribute("aria-expanded", String(open));
  });

  async function loadHoods() {
    const box = $("#hoods");
    try {
      const hoods = await (await fetch(`/api/neighbourhoods?area=${encodeURIComponent(state.area)}`)).json();
      box.replaceChildren(...hoods.map((h) => {
        const b = document.createElement("button");
        b.type = "button"; b.className = "pill"; b.dataset.value = h; b.textContent = h;
        return b;
      }));
      if (!hoods.length) box.innerHTML = '<span class="muted small">None yet — run a scrape.</span>';
    } catch {
      box.innerHTML = '<span class="muted small">Could not load.</span>';
    }
    syncForm();
  }

  // ------------------------------------------------------------------ listings
  const grid = $("#grid");
  const tpl = $("#card-tpl");
  let reqSeq = 0;
  let lastCounts = null;

  function skeletons(n = 8) {
    grid.replaceChildren(...Array.from({ length: n }, () => {
      const el = document.createElement("article");
      el.className = "card skeleton";
      el.innerHTML = '<div class="photo"><div class="media"><div class="ph"></div></div></div><div class="body"><div class="sk-line w80"></div><div class="sk-line w60"></div><div class="sk-line w40"></div></div>';
      return el;
    }));
  }

  async function load({ quiet = false } = {}) {
    const seq = ++reqSeq;
    grid.setAttribute("aria-busy", "true");
    if (!quiet && !grid.children.length) skeletons();
    let data;
    try {
      const r = await fetch(`/api/listings?${apiParams()}`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      data = await r.json();
    } catch (err) {
      if (seq === reqSeq) toast(`Could not load listings (${err.message})`);
      return;
    }
    if (seq !== reqSeq) return; // a newer request superseded this one
    render(data);
  }

  let lastData = null;
  // Price sort, client-side. Listings without any price go last either way; ties keep
  // the server's newest-first order (Array.sort is stable). With a Furnished/Empty filter
  // the confirmed-vs-not-stated grouping is kept and each group is sorted on its own.
  const sortPrice = (l) => l.price_mad ?? l.price_hint_mad;
  function sortListings(list) {
    if (!state.sort) return list;
    const dir = state.sort === "price_desc" ? -1 : 1;
    return [...list].sort((a, b) => {
      if (state.furnished && !!a.furnished_known !== !!b.furnished_known) return a.furnished_known ? -1 : 1;
      const pa = sortPrice(a), pb = sortPrice(b);
      if (pa == null || pb == null) return (pa == null) - (pb == null);
      return dir * (pa - pb);
    });
  }

  function render(data) {
    lastData = data;
    const { hidden_counts, my_counts } = data;
    lastCounts = hidden_counts;
    renderHidden(hidden_counts);
    renderMyList(my_counts || {});
    const drops = data.listings.filter((l) => l.price_drop);
    const chip = $("#drops-chip");
    chip.setAttribute("aria-pressed", String(state.drops));
    $(".n", chip).textContent = drops.length || "";
    chip.disabled = !drops.length && !state.drops;
    const listings = sortListings(state.drops ? drops : data.listings);
    $("#sort").value = state.sort;
    const myView = !!state.user_status;
    const hiddenView = state.show !== "visible" && !myView;
    renderNavAndStats(data, drops, !myView && !hiddenView);
    document.body.classList.toggle("my-view", myView);
    $("#view-back").hidden = !hiddenView && !myView;
    const h2 = $("#result-title");
    h2.textContent = myView ? MY_LABELS[state.user_status] || "My list"
      : hiddenView ? KIND_LABELS[state.show] || state.show : "Monthly rentals";
    const c = document.createElement("span");
    c.className = "count";
    // With a Furnished/Empty filter the headline counts only CONFIRMED matches;
    // listings that don't state their furnishing are counted separately.
    const furnLabel = state.furnished === "true" ? "furnished" : state.furnished === "false" ? "unfurnished" : null;
    const confirmed = furnLabel ? listings.filter((l) => l.furnished_known).length : listings.length;
    const notStated = listings.length - confirmed;
    c.textContent = confirmed;
    h2.append(c);
    const fresh = listings.filter((l) => l.is_new).length;
    const parts = [];
    if (furnLabel && !hiddenView) parts.push(`${confirmed} confirmed ${furnLabel}`, `${notStated} not stated`);
    const order = state.sort === "price_asc" ? "cheapest first" : state.sort === "price_desc" ? "most expensive first" : "newest first";
    parts.push(fresh ? `${fresh} new in the last 24 h` : "Nothing new in the last 24 h", order);
    if (state.drops) parts.unshift("price drops only");
    $("#result-sub").textContent = myView
      ? "Everything you marked — sidebar filters don't apply here."
      : hiddenView
        ? state.show === "not_interested"
          ? "Listings you dismissed. Click ✕ on a card to bring it back."
          : "Hidden from your main view. Spot a real monthly rental? Use ⋯ on the card to move it back."
        : parts.join(" · ");

    $("#empty").hidden = listings.length > 0;
    const cards = listings.map((l, i) => card(l, i));
    // With a Furnished/Empty filter: confirmed matches first, then a divider before "not stated"
    const split = state.furnished ? listings.findIndex((l) => !l.furnished_known) : -1;
    if (split >= 0) {
      const div = document.createElement("div");
      div.className = "grid-divider";
      div.setAttribute("role", "separator");
      const label = document.createElement("span");
      label.textContent = split === 0
        ? `No listing here says it's ${furnLabel} · ${listings.length} don't say either way`
        : `Furnishing not stated · ${listings.length - split}`;
      div.append(label);
      cards.splice(split, 0, div);
    }
    grid.replaceChildren(...cards);
    grid.setAttribute("aria-busy", "false");
    markZeroCounts();
  }

  // Summary tiles + Browse counts describe the main list, so they only update there
  function renderNavAndStats(data, drops, mainView) {
    $("#stats").hidden = !mainView;
    $("#nav-all").setAttribute("aria-current", String(mainView && !state.drops));
    const navDrops = $("#nav-drops");
    navDrops.setAttribute("aria-pressed", String(mainView && state.drops));
    if (!mainView) return;
    const hiddenTotal = Object.values(data.hidden_counts || {}).reduce((a, b) => a + b, 0);
    $("#stat-total").textContent = data.listings.length;
    $("#stat-new").textContent = data.listings.filter((l) => l.is_new).length;
    $("#stat-drops").textContent = drops.length;
    $("#stat-hidden").textContent = hiddenTotal;
    $("#nav-all-n").textContent = data.listings.length;
    $("#nav-drops-n").textContent = drops.length;
    navDrops.disabled = !drops.length && !state.drops;
  }

  function renderMyList(counts) {
    for (const b of $$(".my-pill")) {
      $(".n", b).textContent = counts[b.dataset.status] ?? 0;
      b.setAttribute("aria-pressed", String(state.user_status === b.dataset.status));
    }
    markZeroCounts();
  }

  function renderHidden(counts) {
    const ul = $("#hidden-counts");
    const total = Object.values(counts).reduce((a, b) => a + b, 0);
    $("#hidden-total").textContent = total ? `${total} total` : "";
    $("#hidden-collapsed-n").textContent = total || "";
    ul.replaceChildren(...Object.keys(KIND_LABELS).map((k) => {
      const li = document.createElement("li");
      li.dataset.kind = k;
      const b = document.createElement("button");
      b.type = "button";
      b.innerHTML = '<span class="swatch"></span><span class="lbl"></span><span class="n"></span>';
      $(".lbl", b).textContent = KIND_LABELS[k];
      $(".n", b).textContent = counts[k] ?? 0;
      b.disabled = !counts[k] && state.show !== k;
      b.setAttribute("aria-current", String(state.show === k));
      b.addEventListener("click", () => {
        state.show = state.show === k ? "visible" : k;
        changed();
        closeDrawer();
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
      li.append(b);
      return li;
    }));
  }

  function badge(text, cls, tip) {
    const s = document.createElement("span");
    s.className = `badge ${cls}`;
    s.textContent = text;
    if (tip) { s.dataset.tip = JSON.stringify(tip); s.tabIndex = 0; }
    return s;
  }

  // Photo hosts this browser can't load (Avito's CDN refuses this machine): after 3 failures and no
  // success, draw those cards as "no photo" at once instead of requesting, failing and collapsing.
  // Retried after a day; any successful load clears the mark.
  const PHOTO_HOSTS_KEY = "hunter.blockedPhotoHosts";
  const photoHosts = (() => {
    try {
      const o = JSON.parse(localStorage.getItem(PHOTO_HOSTS_KEY) || "{}");
      for (const h in o) if (!o[h].since || Date.now() - o[h].since > 864e5) delete o[h];
      return o;
    } catch { return {}; }
  })();
  const loadedHosts = new Set();
  const hostOf = (u) => { try { return new URL(u).host; } catch { return ""; } };
  const hostBlocked = (u) => (photoHosts[hostOf(u)]?.fails || 0) >= 3;
  function notePhoto(u, ok) {
    const h = hostOf(u);
    if (!h) return;
    if (ok) { loadedHosts.add(h); if (!photoHosts[h]) return; delete photoHosts[h]; }
    else {
      if (loadedHosts.has(h)) return;  // one dead photo on a working host proves nothing
      const e = photoHosts[h] || (photoHosts[h] = { fails: 0, since: Date.now() });
      e.fails += 1;
    }
    try { localStorage.setItem(PHOTO_HOSTS_KEY, JSON.stringify(photoHosts)); } catch {}
  }

  function card(l, i) {
    const el = tpl.content.firstElementChild.cloneNode(true);
    el.style.setProperty("--i", Math.min(i, 8));
    el.dataset.id = l.id;

    const media = $(".media", el);
    const img = $("img", media);
    if (l.url) { media.href = l.url; $(".title", el).href = l.url; } // server only sends http(s) URLs
    $(".title", el).textContent = l.title;
    $(".title", el).title = l.title;

    // photos + carousel
    const photos = (l.photos || []).filter((u) => u && !hostBlocked(u));
    let idx = 0;
    const show = (n) => {
      idx = (n + photos.length) % photos.length;
      media.classList.remove("loaded");
      img.src = photos[idx];
      $(".counter", el).textContent = `${idx + 1} / ${photos.length}`;
    };
    img.addEventListener("load", () => { media.classList.add("loaded"); notePhoto(img.src, true); });
    img.addEventListener("error", () => { media.classList.add("nophoto"); media.classList.remove("loaded"); notePhoto(img.src, false); });
    if (photos.length) show(0); else media.classList.add("nophoto");
    if (photos.length > 1) {
      $(".nav", el).hidden = false;
      $(".prev", el).addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); show(idx - 1); });
      $(".next", el).addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); show(idx + 1); });
    }

    // price + source
    const [amount, per, fromText] = priceParts(l);
    const price = $(".price", el);
    if (fromText) price.title = "No price field — amount read from the listing text";
    const small = document.createElement("small");
    small.textContent = PER_LABELS[per] ?? "Price";
    const b = document.createElement("b");
    const m = amount.match(/^(.*) MAD$/);
    if (m) {
      b.textContent = m[1];
      const unit = document.createElement("span");
      unit.textContent = "MAD";
      b.append(unit);
    } else b.textContent = amount;
    price.append(small, b);
    const src = $(".src", el);
    src.classList.add(l.source);
    src.textContent = l.source === "facebook" ? "Marketplace" : "Avito";

    // badges
    const badges = $(".badges", el);
    if (l.is_new) badges.append(badge("New", "new"));
    if (l.reposted && l.posted_at) {
      const first = new Date(l.posted_at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
      badges.append(badge("Reposted", "reposted", {
        title: `First posted around ${first}`,
        reasons: [`Bumped back to the top ${ago(l.refreshed_at)} — an old ad, not a new offer`],
      }));
    }
    if (l.hidden_kind) badges.append(badge(KIND_LABELS[l.hidden_kind] || l.hidden_kind, "cat", { title: `Why: ${CATEGORY_LABELS[l.effective_category]}`, reasons: l.reasons }));
    else if (l.effective_category === "unknown") badges.append(badge("Check", "check cat", { title: "Couldn't tell if this is a monthly rental", reasons: l.reasons }));
    if (l.override_category) badges.append(badge("Corrected", "override", { title: `You marked this as: ${CATEGORY_LABELS[l.override_category]}`, reasons: [] }));
    if (state.user_status && l.area_label) badges.append(badge(l.area_label, "area-tag"));
    if (l.price_drop) {
      const when = l.price_changed_at ? new Date(l.price_changed_at).toLocaleDateString() : "";
      badges.append(badge(`↓ ${fmtMAD(l.price_drop)} MAD`, "drop",
        { title: `Was ${fmtMAD(l.prev_price)} MAD${when ? ` on ${when}` : ""}`, reasons: [] }));
    }

    // facts: one line — "3 bedrooms · 118 m² · Floor 3 · Furnished"; unknowns stay visible, greyed
    const facts = $(".facts", el);
    const fact = (text, { unknown = false, tip = "" } = {}) => {
      const span = document.createElement("span");
      span.textContent = text;
      if (unknown) span.className = "unk";
      if (tip) span.title = tip;
      facts.append(span);
    };
    const beds = (n, approx = "") => (n === 0 ? "Studio" : `${approx}${n} bedroom${n === 1 ? "" : "s"}`);
    if (l.effective_rooms != null) {
      const tip = l.bedrooms != null ? "" : `${l.rooms_pieces} pièces (bedrooms ≈ pièces − 1)`;
      fact(beds(l.effective_rooms), { tip });
    } else if (l.rooms_hint != null) {
      fact(beds(l.rooms_hint, "≈ "), { tip: "Estimated from the title" });
    } else fact("Bedrooms ?", { unknown: true, tip: "Room count not stated" });
    if (l.surface_m2) fact(`${l.surface_m2} m²`);
    else fact("m² ?", { unknown: true, tip: "Surface not stated in the ad" });
    if (l.floor != null) fact(`Floor ${l.floor}`, { tip: l.floor === 0 ? "Ground floor (rez-de-chaussée)" : "" });
    else fact("Floor ?", { unknown: true, tip: "Floor not stated in the ad" });
    if (l.furnished === true) fact("Furnished");
    else if (l.furnished === false) fact("Unfurnished");
    else fact("Furnishing ?", { unknown: true, tip: "Not stated in the ad" });

    // amenities the source ticked (Avito only), as quiet labels under the spec box
    const amen = $(".amenities", el);
    const shown = (l.amenities || []).filter((a) => AMENITY_LABELS[a]);
    amen.hidden = !shown.length;
    for (const a of shown) {
      const li = document.createElement("li");
      li.textContent = AMENITY_LABELS[a];
      amen.append(li);
    }

    // reasons visible inline on hidden views
    if (l.hidden_kind && l.reasons?.length) {
      const ul = document.createElement("ul");
      ul.className = "reasons";
      for (const r of l.reasons) { const li = document.createElement("li"); li.textContent = r; ul.append(li); }
      $(".meta", el).after(ul);
    }

    $(".place span", el).textContent = l.neighbourhood || l.city || "—";
    const when = l.posted_at || l.first_seen;
    const age = $(".age", el);
    age.textContent = ago(when);
    if (when) age.title = `${l.posted_at ? "Posted" : "First seen"} ${new Date(when).toLocaleString()}`;

    $(".menu-btn", el).addEventListener("click", (e) => { e.stopPropagation(); openMenu(el, l); });
    paintStatus(el, l);
    for (const b of $$(".act", el)) b.addEventListener("click", () => setStatus(el, l, b.dataset.status));
    paintNote(el, l);
    $(".add-note", el).addEventListener("click", () => openNote(el, l));
    $(".note-line", el).addEventListener("click", () => openNote(el, l));
    return el;
  }

  // ------------------------------------------------------------------ override menu
  let openMenuEl = null;
  function closeMenu() { openMenuEl?.remove(); openMenuEl = null; }
  document.addEventListener("click", (e) => { if (openMenuEl && !openMenuEl.contains(e.target)) closeMenu(); });

  function openMenu(cardEl, l) {
    const wrap = $(".menu-wrap", cardEl);
    if (openMenuEl && wrap.contains(openMenuEl)) { closeMenu(); return; }
    closeMenu();
    const m = document.createElement("div");
    m.className = "menu";
    m.setAttribute("role", "menu");
    const h = document.createElement("h4");
    h.textContent = "Wrong category? Mark as";
    m.append(h);
    for (const [cat, label] of Object.entries(CATEGORY_LABELS)) {
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("role", "menuitem");
      b.innerHTML = `<span class="swatch ${cat}"></span>`;
      b.append(label);
      b.setAttribute("aria-current", String(l.effective_category === cat));
      b.addEventListener("click", () => { closeMenu(); setOverride(cardEl, l, cat); });
      m.append(b);
    }
    if (l.override_category) {
      m.append(document.createElement("hr"));
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = "↺ Back to automatic";
      b.addEventListener("click", () => { closeMenu(); setOverride(cardEl, l, null); });
      m.append(b);
    }
    wrap.append(m);
    openMenuEl = m;
    m.querySelector("button")?.focus();
  }

  async function postOverride(id, category) {
    const r = await fetch(`/api/listings/${id}/override`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ category }),
    });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json();
  }

  async function setOverride(cardEl, l, category) {
    const previous = l.override_category;
    let updated;
    try { updated = await postOverride(l.id, category); } catch (e) { toast(`Could not save (${e.message})`); return; }
    const belongsHere = state.show === "visible" ? updated.hidden_kind == null : updated.hidden_kind === state.show;
    if (!belongsHere) {
      cardEl.classList.add("leaving");
      setTimeout(() => load({ quiet: true }), 280);
    } else load({ quiet: true });
    const where = category == null ? "automatic category" : CATEGORY_LABELS[category];
    toast(`Marked as ${where}`, {
      action: "Undo",
      onAction: async () => { await postOverride(l.id, previous); load({ quiet: true }); },
    });
  }

  // ------------------------------------------------------------------ my list: status + notes
  function paintStatus(el, l) {
    for (const b of $$(".act", el)) {
      const on = l.user_status === b.dataset.status;
      b.setAttribute("aria-pressed", String(on));
      b.title = on ? `${STATUS_LABELS[b.dataset.status]} — click to undo` : b.getAttribute("aria-label");
    }
    el.classList.toggle("is-fav", l.user_status === "favourite");
  }

  async function postJSON(url, body) {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json();
  }

  function bumpMyCounts(from, to) {
    const mc = lastData?.my_counts;
    if (!mc) return;
    if (from in mc) mc[from] = Math.max(0, mc[from] - 1);
    if (to in mc) mc[to] += 1;
    renderMyList(mc);
  }

  const belongsHere = (l) => state.user_status
    ? (state.user_status === "mine" ? ["favourite", "contacted"].includes(l.user_status) : l.user_status === state.user_status)
    : state.show === "visible" ? l.hidden_kind == null && l.user_status !== "not_interested"
      : state.show === "not_interested" ? l.user_status === "not_interested" : true;

  async function setStatus(el, l, clicked) {
    const previous = l.user_status ?? null;
    const next = previous === clicked ? null : clicked;
    // optimistic: paint now, roll back if the server says no
    l.user_status = next;
    paintStatus(el, l);
    bumpMyCounts(previous, next);
    const leaving = !belongsHere(l);
    if (leaving) el.classList.add("leaving");
    try {
      Object.assign(l, await postJSON(`/api/listings/${l.id}/status`, { status: next }));
    } catch (e) {
      l.user_status = previous;
      paintStatus(el, l);
      bumpMyCounts(next, previous);
      el.classList.remove("leaving");
      toast(`Could not save (${e.message})`);
      return;
    }
    if (leaving) setTimeout(() => load({ quiet: true }), 280);
    else if (next === "not_interested" || previous === "not_interested") load({ quiet: true });
    if (next === "not_interested" || (leaving && previous)) {
      const msg = next === "not_interested" ? "Hidden as not interested" : `Removed from ${STATUS_LABELS[previous]}`;
      toast(msg, {
        action: "Undo",
        onAction: async () => {
          try { await postJSON(`/api/listings/${l.id}/status`, { status: previous }); } catch (e) { toast(`Undo failed (${e.message})`); }
          load({ quiet: true });
        },
      });
    }
  }

  function paintNote(el, l) {
    const line = $(".note-line", el);
    line.hidden = !l.note;
    $("span", line).textContent = l.note || "";
    line.title = l.note ? `${l.note}\n\nClick to edit` : "";
    $(".add-note span", el).textContent = l.note ? "Edit note" : "Add note";
  }

  function openNote(el, l) {
    const box = $(".note-editor", el);
    const ta = $("textarea", box);
    const count = $(".note-count", box);
    if (!box.hidden) { ta.focus(); return; }
    box.hidden = false;
    $(".note-line", el).hidden = true;
    ta.value = l.note || "";
    const upd = () => { count.textContent = ta.value.length > 800 ? `${ta.value.length} / 1000` : ""; };
    upd();
    ta.oninput = upd;
    ta.focus();
    const close = () => { box.hidden = true; paintNote(el, l); };
    const save = async () => {
      const previous = l.note ?? null;
      const next = ta.value.trim() || null;
      l.note = next;  // optimistic
      close();
      try {
        Object.assign(l, await postJSON(`/api/listings/${l.id}/note`, { note: next }));
        paintNote(el, l);
      } catch (e) {
        l.note = previous;
        paintNote(el, l);
        toast(`Could not save the note (${e.message})`);
      }
    };
    $(".note-save", box).onclick = save;
    $(".note-cancel", box).onclick = close;
    ta.onkeydown = (e) => {
      if (e.key === "Escape") { e.stopPropagation(); close(); }
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) save();
    };
  }

  // ------------------------------------------------------------------ tooltips
  let tipEl = null;
  function showTip(target) {
    hideTip();
    const data = JSON.parse(target.dataset.tip);
    tipEl = document.createElement("div");
    tipEl.className = "tip";
    const t = document.createElement("strong");
    t.textContent = data.title;
    tipEl.append(t);
    if (data.reasons?.length) {
      const ul = document.createElement("ul");
      for (const r of data.reasons) { const li = document.createElement("li"); li.textContent = r; ul.append(li); }
      tipEl.append(ul);
    }
    document.body.append(tipEl);
    const r = target.getBoundingClientRect();
    const w = tipEl.offsetWidth;
    tipEl.style.left = `${Math.max(8, Math.min(innerWidth - w - 8, r.left))}px`;
    tipEl.style.top = `${r.bottom + 8}px`;
  }
  function hideTip() { tipEl?.remove(); tipEl = null; }
  document.addEventListener("mouseover", (e) => { const t = e.target.closest("[data-tip]"); if (t) showTip(t); });
  document.addEventListener("mouseout", (e) => { if (e.target.closest("[data-tip]")) hideTip(); });
  document.addEventListener("focusin", (e) => { const t = e.target.closest?.("[data-tip]"); if (t) showTip(t); });
  document.addEventListener("focusout", hideTip);
  window.addEventListener("scroll", hideTip, { passive: true });

  // ------------------------------------------------------------------ toasts
  function toast(msg, { action, onAction, ms = 4200 } = {}) {
    const el = document.createElement("div");
    el.className = "toast";
    const span = document.createElement("span");
    span.textContent = msg;
    el.append(span);
    const close = () => { el.classList.add("out"); setTimeout(() => el.remove(), 260); };
    if (action) {
      const b = document.createElement("button");
      b.textContent = action;
      b.addEventListener("click", () => { close(); onAction?.(); });
      el.append(b);
    }
    $("#toasts").append(el);
    setTimeout(close, ms);
  }

  // ------------------------------------------------------------------ status + refresh
  let lastFinished = null;
  async function loadStatus() {
    try {
      const s = await (await fetch("/api/status")).json();
      $("#banner").hidden = !s.facebook_login_required;
      const box = $("#run-status");
      box.replaceChildren(...(s.runs.length ? s.runs : [null]).map((r) => {
        const row = document.createElement("div");
        row.className = "row";
        if (!r) { row.textContent = "Never scraped yet"; return row; }
        const led = document.createElement("span");
        led.className = `led ${r.status === "ok" ? "" : "bad"}`;
        const name = r.source === "facebook" ? "Marketplace" : "Avito";
        const msg = r.status === "ok" ? `${r.count} seen` : r.status === "login_required" ? "login needed" : "error";
        row.append(led, `${name} · ${ago(r.finished_at)} · ${msg}`);
        row.title = r.error || `${name}: ${r.status} at ${new Date(r.finished_at).toLocaleString()}`;
        return row;
      }));
      return s.runs.map((r) => r.finished_at).sort().at(-1) || null;
    } catch { return null; }
  }

  const refreshBtn = $("#refresh");
  refreshBtn.addEventListener("click", async () => {
    if (refreshBtn.disabled) return;
    refreshBtn.disabled = true;
    refreshBtn.classList.add("busy");
    $("span", refreshBtn).textContent = "Scraping…";
    const before = await loadStatus();
    try {
      const r = await fetch("/api/scrape", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ sources: (state.sources || "avito,facebook").split(",") }) });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      toast("Scrape started — new listings will appear here");
    } catch (e) {
      toast(`Could not start scrape (${e.message})`);
      return doneRefreshing();
    }
    const started = Date.now();
    const poll = async () => {
      const latest = await loadStatus();
      if (latest && latest !== before) {
        await Promise.all([load({ quiet: true }), loadHoods()]);
        toast("Listings updated");
        return doneRefreshing();
      }
      if (Date.now() - started > 10 * 60 * 1000) { toast("Still scraping in the background…"); return doneRefreshing(); }
      setTimeout(poll, 4000);
    };
    setTimeout(poll, 3000);
  });
  function doneRefreshing() {
    refreshBtn.disabled = false;
    refreshBtn.classList.remove("busy");
    $("span", refreshBtn).textContent = "Refresh now";
  }

  // ------------------------------------------------------------------ theme + drawer
  $("#theme-toggle").addEventListener("click", () => {
    const root = document.documentElement;
    const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    root.dataset.theme = dark ? "light" : "dark";
    try { localStorage.setItem("hunter.theme", root.dataset.theme); } catch {}
  });

  const sidebar = $("#sidebar");
  const scrim = $("#scrim");
  function openDrawer() { sidebar.classList.add("open"); scrim.hidden = false; }
  function closeDrawer() { sidebar.classList.remove("open"); scrim.hidden = true; }
  $("#open-drawer").addEventListener("click", openDrawer);
  $("#close-drawer").addEventListener("click", closeDrawer);
  scrim.addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeMenu(); closeDrawer(); hideTip(); } });

  // ------------------------------------------------------------------ collapsible rail
  // Desktop only: the sidebar folds to an icon rail (comp 3.1). Remembered per browser.
  const railToggle = $("#rail-toggle");
  function setRail(collapsed) {
    document.documentElement.dataset.rail = collapsed ? "collapsed" : "open";
    railToggle.setAttribute("aria-expanded", String(!collapsed));
    const label = collapsed ? "Expand sidebar" : "Collapse sidebar";
    railToggle.setAttribute("aria-label", label);
    railToggle.title = label;
    try { localStorage.setItem("hunter.rail", collapsed ? "collapsed" : "open"); } catch {}
  }
  railToggle.addEventListener("click", () => setRail(document.documentElement.dataset.rail !== "collapsed"));
  $("#hidden-collapsed").addEventListener("click", () => setRail(false));
  setRail(document.documentElement.dataset.rail === "collapsed");
  // rail count badges: don't show a "0" bubble
  function markZeroCounts() {
    for (const n of $$(".sidebar .n")) n.classList.toggle("zero", !n.textContent.trim() || n.textContent.trim() === "0");
  }

  // ------------------------------------------------------------------ sliding toggles
  // Segmented controls (area switch, bedrooms, furnished) get one "thumb" that glides to the
  // checked option instead of the highlight jumping. Pure presentation: it watches aria-checked.
  function initThumbs() {
    for (const group of $$(".segmented, .area-switch")) {
      const thumb = document.createElement("span");
      thumb.className = "thumb";
      thumb.setAttribute("aria-hidden", "true");
      group.prepend(thumb);
      group.classList.add("has-thumb");
      const place = (animate) => {
        const on = group.querySelector('[aria-checked="true"]');
        if (!on || !on.offsetWidth) { thumb.style.opacity = "0"; return; }
        if (!animate) thumb.style.transition = "none";
        thumb.style.opacity = "1";
        thumb.style.width = `${on.offsetWidth}px`;
        thumb.style.height = `${on.offsetHeight}px`;
        thumb.style.transform = `translate(${on.offsetLeft}px, ${on.offsetTop}px)`;  // also glides between grid rows
        if (!animate) { void thumb.offsetWidth; thumb.style.transition = ""; }
      };
      place(false);
      new MutationObserver(() => place(true))
        .observe(group, { subtree: true, attributes: true, attributeFilter: ["aria-checked"] });
      new ResizeObserver(() => place(false)).observe(group);  // drawer/filters opening, fonts loading, resizes
      document.fonts?.ready.then(() => place(false));  // label widths change once the web font is in
    }
  }

  // ------------------------------------------------------------------ boot
  initThumbs();
  readUrl();
  // the summary row is visible from the first paint (no jump when data lands) — except in views without it
  $("#stats").hidden = !!state.user_status || state.show !== "visible";
  syncArea();
  syncForm();
  load();
  loadHoods();
  loadStatus();
  setInterval(() => { if (!document.hidden) loadStatus(); }, 60_000);
  window.addEventListener("popstate", () => { readUrl(); syncArea(); syncForm(); load(); loadHoods(); });
})();
