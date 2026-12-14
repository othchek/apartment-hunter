from datetime import datetime, timedelta

from hunter import config, pipeline, storage
from hunter.models import ListingFilter, RawListing, ScrapeResult

AREA = config.Area("sala-al-jadida", "Sala Al Jadida", "Salé", "", "")


def L(sid, title, price, **kw):
    return RawListing(source=kw.pop("source", "avito"), source_id=sid, area=AREA.slug,
                      url=f"https://x/{sid}", title=title, price_mad=price, **kw)


class Fake:
    def __init__(self, source, result):
        self.source = source
        self._result = result
        self.known_ids = None

    def scrape(self, area):
        return self._result() if callable(self._result) else self._result


def test_pipeline_classifies_and_dedups_new_rows(tmp_path):
    conn = storage.connect(tmp_path / "db")
    rows = [
        L("1", "Appartement 2 chambres à louer", 4500, bedrooms=2, surface_m2=85),
        L("2", "Appartement à vendre", 950000, bedrooms=2),
        L("3", "Appartement meublé 350 dh la nuit", 350, bedrooms=2),
    ]
    pipeline.run_scrape(conn, "avito", AREA, Fake("avito", ScrapeResult(rows, "ok")))
    fb = [L("9", "Appartement 2 chambres a louer", 4500, bedrooms=2, surface_m2=85, source="facebook")]
    pipeline.run_scrape(conn, "facebook", AREA, Fake("facebook", ScrapeResult(fb, "ok")))
    by = {r.source_id: r for r in storage.all_rows(conn)}
    assert by["1"].category == "rental_monthly" and by["1"].classified
    assert by["2"].category == "sale"
    assert by["3"].category == "short_term"
    assert by["9"].duplicate_of == by["1"].id
    visible, counts = storage.query(conn, ListingFilter())
    assert [r.source_id for r in visible] == ["1"]
    assert counts["duplicate"] == 1


def test_duplicate_mark_cleared_when_no_longer_duplicate(tmp_path):
    conn = storage.connect(tmp_path / "db")
    a = L("1", "Appartement 2 chambres à louer", 4500, bedrooms=2, surface_m2=85)
    b = L("2", "Appartement 2 chambres à louer", 4500, bedrooms=2, surface_m2=85)
    pipeline.run_scrape(conn, "avito", AREA, Fake("avito", ScrapeResult([a, b], "ok")))
    assert storage.all_rows(conn)[1].duplicate_of is not None
    b2 = L("2", "Grand appartement 4 chambres à louer", 9000, bedrooms=4, surface_m2=160)
    pipeline.run_scrape(conn, "avito", AREA, Fake("avito", ScrapeResult([a, b2], "ok")))
    assert storage.all_rows(conn)[1].duplicate_of is None


def test_override_survives_full_pipeline(tmp_path):
    conn = storage.connect(tmp_path / "db")
    r = L("1", "Appartement à louer", 4500, bedrooms=2)
    pipeline.run_scrape(conn, "avito", AREA, Fake("avito", ScrapeResult([r], "ok")))
    row = storage.all_rows(conn)[0]
    storage.set_override(conn, row.id, "sale")
    r2 = L("1", "Appartement à louer, prix baissé", 4200, bedrooms=2)
    pipeline.run_scrape(conn, "avito", AREA, Fake("avito", ScrapeResult([r2], "ok")))
    row = storage.get_row(conn, row.id)
    assert row.price_mad == 4200 and row.classified
    assert row.effective_category == "sale"


def test_login_required_run_keeps_partial_results(tmp_path):
    conn = storage.connect(tmp_path / "db")
    part = [L("f1", "Appartement à louer", 4000, source="facebook")]
    res = pipeline.run_scrape(conn, "facebook", AREA,
                              Fake("facebook", ScrapeResult(part, "login_required", "login wall")))
    assert res.status == "login_required"
    assert len(storage.all_rows(conn)) == 1
    assert storage.last_runs(conn)[0]["status"] == "login_required"


def test_crashing_scraper_records_error(tmp_path):
    conn = storage.connect(tmp_path / "db")

    def boom():
        raise RuntimeError("network down")

    res = pipeline.run_scrape(conn, "avito", AREA, Fake("avito", boom))
    assert res.status == "error" and "network down" in res.error
    assert storage.last_runs(conn)[0]["status"] == "error"


def test_scraper_gets_known_ids(tmp_path):
    conn = storage.connect(tmp_path / "db")
    rows = [L("1", "Appartement à louer", 4000, description="2 chambres"), L("2", "Appartement à louer", 4100)]
    pipeline.run_scrape(conn, "avito", AREA, Fake("avito", ScrapeResult(rows, "ok")))
    f = Fake("avito", ScrapeResult([], "ok"))
    pipeline.run_scrape(conn, "avito", AREA, f)
    assert f.known_ids == {"1"}


def test_scheduler_due_sources():
    s = pipeline.Scheduler(db_path=None, intervals={"avito": timedelta(hours=3), "facebook": timedelta(hours=12)},
                           facebook_ready=lambda: True)
    now = datetime(2026, 11, 11, 12)
    assert s.due(now) == ["avito", "facebook"]
    s.last_started = {"avito": now - timedelta(hours=1), "facebook": now - timedelta(hours=13)}
    assert s.due(now) == ["facebook"]
    s.facebook_ready = lambda: False
    assert s.due(now) == []


def test_scheduler_runs_one_scrape_at_a_time(tmp_path):
    calls = []
    s = pipeline.Scheduler(db_path=tmp_path / "db", intervals={}, facebook_ready=lambda: True,
                           runner=lambda conn, src: calls.append(src))
    s.trigger(["avito", "facebook"])
    s.trigger(["avito"])  # queued while busy; must not run concurrently, dedup in queue
    s.drain()
    assert calls == ["avito", "facebook"]


def test_scheduler_remembers_last_runs_across_restarts(tmp_path):
    db = tmp_path / "db"
    conn = storage.connect(db)
    t = datetime.now() - timedelta(hours=1)
    storage.record_run(conn, "facebook", AREA.slug, "ok", set(), t)
    storage.record_run(conn, "avito", AREA.slug, "ok", set(), t - timedelta(hours=5))
    s = pipeline.Scheduler(db_path=db, facebook_ready=lambda: True)
    assert s.due(datetime.now()) == ["avito"]


def test_manual_facebook_trigger_respects_min_gap(tmp_path):
    calls = []
    s = pipeline.Scheduler(db_path=tmp_path / "db", intervals={}, facebook_ready=lambda: True,
                           runner=lambda conn, src: calls.append(src))
    s.last_started["facebook"] = datetime.now() - timedelta(minutes=10)
    s.trigger(["avito", "facebook"])
    s.drain()
    assert calls == ["avito"]


def test_trigger_without_background_thread_still_runs(tmp_path):
    import threading
    done = threading.Event()
    s = pipeline.Scheduler(db_path=tmp_path / "db", intervals={}, facebook_ready=lambda: True,
                           runner=lambda conn, src: done.set())
    s.run_now(["avito"])
    assert done.wait(5)


def test_scheduler_survives_runner_and_connect_errors(tmp_path):
    calls = []

    def runner(conn, src):
        calls.append(src)
        raise RuntimeError("boom")

    s = pipeline.Scheduler(db_path=tmp_path / "nope" / "\0bad", intervals={}, facebook_ready=lambda: True,
                           runner=runner)
    s.trigger(["avito"])
    s.drain()  # must not raise even though connect fails
    s.db_path = tmp_path / "db"
    s.trigger(["avito"])
    s.drain()
    assert calls == ["avito"]


def test_connect_uses_wal(tmp_path):
    conn = storage.connect(tmp_path / "db")
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_refresh_reclassifies_rows_when_classifier_changes(tmp_path, monkeypatch):
    conn = storage.connect(tmp_path / "db")
    pipeline.run_scrape(conn, "avito", AREA, Fake("avito", ScrapeResult([L("1", "Appartement à louer", 4000)], "ok")))
    from hunter.models import Classification
    monkeypatch.setattr(pipeline, "classify", lambda r: Classification("sale", ["new rule"]))
    pipeline.refresh_annotations(conn)
    assert storage.all_rows(conn)[0].category == "sale"


def test_areas_for_skips_areas_without_url(monkeypatch):
    a = config.Area("a", "A", "X", avito_url="https://avito/a", facebook_url="")
    b = config.Area("b", "B", "Y", avito_url="https://avito/b", facebook_url="https://fb/b")
    monkeypatch.setattr(config, "AREAS", {"a": a, "b": b})
    assert [x.slug for x in pipeline.areas_for("avito")] == ["a", "b"]
    assert [x.slug for x in pipeline.areas_for("facebook")] == ["b"]


def test_default_runner_scrapes_every_area(tmp_path, monkeypatch):
    a = config.Area("a", "A", "X", avito_url="https://avito/a", facebook_url="")
    b = config.Area("b", "B", "Y", avito_url="https://avito/b", facebook_url="")
    monkeypatch.setattr(config, "AREAS", {"a": a, "b": b})
    seen = []
    monkeypatch.setattr(pipeline, "run_scrape", lambda conn, src, area, scraper=None: seen.append((src, area.slug)))
    s = pipeline.Scheduler(db_path=tmp_path / "db", intervals={}, facebook_ready=lambda: True)
    s.trigger(["avito"])
    s.drain()
    assert seen == [("avito", "a"), ("avito", "b")]


def test_kenitra_area_configured():
    k = config.AREAS["kenitra"]
    assert k.scope == "city" and k.city == "Kénitra"
    assert "kenitra" in k.aliases and "القنيطرة" in k.aliases
    assert config.AREAS["sala-al-jadida"].scope == "district"


def test_rabat_area_configured():
    r = config.AREAS["rabat"]
    assert r.scope == "city" and r.city == "Rabat" and r.label == "Rabat"
    assert "rabat" in r.aliases and "الرباط" in r.aliases
    assert list(config.AREAS)[0] == "sala-al-jadida"  # default area unchanged


def test_temara_area_configured():
    t = config.AREAS["temara"]
    assert t.scope == "city" and t.city == "Témara" and t.label == "Témara"
    assert {"temara", "تمارة"} <= set(t.aliases)
    assert list(config.AREAS) == ["sala-al-jadida", "kenitra", "rabat", "temara"]


def test_idle_scheduler_loop_sleeps_between_ticks(tmp_path):
    """Regression: trigger() set the wake event even with nothing queued, so the loop's
    wait(tick) returned at once and the scheduler thread spun at 100% CPU."""
    import time
    s = pipeline.Scheduler(db_path=tmp_path / "db", intervals={"avito": timedelta(hours=3)},
                           facebook_ready=lambda: True, runner=lambda conn, src: None, tick_seconds=60)
    s.last_started["avito"] = datetime.now()  # nothing due
    checks = []
    real_due = s.due
    s.due = lambda now: checks.append(now) or real_due(now)
    s.start()
    time.sleep(0.5)
    s.stop()
    assert len(checks) <= 2


def test_manual_trigger_still_wakes_a_sleeping_loop(tmp_path):
    import threading
    import time
    done = threading.Event()
    s = pipeline.Scheduler(db_path=tmp_path / "db", intervals={"avito": timedelta(hours=3)},
                           facebook_ready=lambda: True, runner=lambda conn, src: done.set(), tick_seconds=60)
    s.last_started["avito"] = datetime.now()
    s.start()
    time.sleep(0.2)  # loop is now asleep in wait(60)
    s.run_now(["avito"])
    assert done.wait(2)
    s.stop()


class BudgetFake:
    """Facebook-like scraper: one detail budget for its lifetime, optional per-area share."""

    source = "facebook"

    def __init__(self, demand):
        self.demand, self.max_details, self.details_used, self.per_area = demand, 30, 0, None
        self.shares: list[int | None] = []
        self.known_ids = set()

    def scrape(self, area):
        self.shares.append(self.per_area)
        left = self.max_details - self.details_used
        self.details_used += min(self.demand[area.slug], left, self.per_area if self.per_area is not None else left)
        return ScrapeResult([], "error", "no listings in fake")


def test_facebook_run_shares_one_30_page_budget_across_areas(tmp_path, monkeypatch):
    areas = {s: config.Area(s, s, s, avito_url="", facebook_url=f"https://fb/{s}") for s in ("a", "b", "c")}
    monkeypatch.setattr(config, "AREAS", areas)
    fake = BudgetFake({"a": 4, "b": 50, "c": 50})
    made = []
    monkeypatch.setattr(pipeline, "_make_scraper", lambda src: made.append(src) or fake)
    conn = storage.connect(tmp_path / "db")
    results = pipeline.run_all_areas(conn, "facebook")
    assert len(results) == 3 and made == ["facebook"]  # ONE scraper (one budget) for the whole run
    assert fake.shares == [10, 13, 13]  # fair split; what an area doesn't use rolls over
    assert fake.details_used == 30


def test_next_run_gets_a_fresh_budget(tmp_path, monkeypatch):
    areas = {s: config.Area(s, s, s, avito_url="", facebook_url=f"https://fb/{s}") for s in ("a", "b")}
    monkeypatch.setattr(config, "AREAS", areas)
    fakes = []
    monkeypatch.setattr(pipeline, "_make_scraper", lambda src: fakes.append(BudgetFake({"a": 99, "b": 99})) or fakes[-1])
    conn = storage.connect(tmp_path / "db")
    pipeline.run_all_areas(conn, "facebook")
    pipeline.run_all_areas(conn, "facebook")
    assert [f.details_used for f in fakes] == [30, 30]


def test_configured_facebook_areas_share_30_pages_without_starving_any(tmp_path, monkeypatch):
    # the real AREAS (Sala Al Jadida, Kénitra, Rabat, Témara): every area wants more than it can get
    fake = BudgetFake({s: 50 for s in config.AREAS})
    monkeypatch.setattr(pipeline, "_make_scraper", lambda src: fake)
    conn = storage.connect(tmp_path / "db")
    results = pipeline.run_all_areas(conn, "facebook")
    assert len(results) == 4
    assert fake.shares == [8, 8, 7, 7]  # ceil(left / areas left): the 4th area still gets its share
    assert fake.details_used == 30
