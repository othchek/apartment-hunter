from datetime import datetime
from pathlib import Path

import pytest

from hunter import cli, storage
from hunter.models import RawListing, ScrapeResult


def _l(sid: str, source: str = "avito") -> RawListing:
    return RawListing(source=source, source_id=sid, area="sala-al-jadida", url=f"https://x/{sid}", title=f"Appart {sid}")


class FakeScraper:
    def __init__(self, source: str, result: ScrapeResult):
        self.source = source
        self.result = result
        self.areas: list[str] = []

    def scrape(self, area):
        self.areas.append(area.slug)
        return self.result


@pytest.fixture
def db(tmp_path) -> Path:
    return tmp_path / "hunter.db"


def test_scrape_command_stores_listings(monkeypatch, db, capsys):
    fake = FakeScraper("avito", ScrapeResult([_l("1"), _l("2")], "ok"))
    monkeypatch.setattr(cli, "SCRAPERS", {"avito": lambda _: fake})
    assert cli.main(["--db", str(db), "scrape", "--area", "sala-al-jadida", "--source", "avito"]) == 0
    assert "avito: 2 listings, 2 new, status=ok" in capsys.readouterr().out
    conn = storage.connect(db)
    assert {r.source_id for r in storage.all_rows(conn)} == {"1", "2"}
    assert storage.last_runs(conn)[0]["status"] == "ok"
    assert fake.areas == ["sala-al-jadida"]

    assert cli.main(["--db", str(db), "scrape", "--source", "avito"]) == 0
    assert "avito: 2 listings, 0 new, status=ok" in capsys.readouterr().out


def test_scrape_without_source_runs_every_scraper(monkeypatch, db, capsys):
    a = FakeScraper("avito", ScrapeResult([_l("1")], "ok"))
    f = FakeScraper("facebook", ScrapeResult([_l("9", "facebook")], "ok"))
    monkeypatch.setattr(cli, "SCRAPERS", {"avito": lambda _: a, "facebook": lambda _: f})
    assert cli.main(["--db", str(db), "scrape"]) == 0
    out = capsys.readouterr().out
    assert "avito: 1 listings" in out and "facebook: 1 listings" in out


def test_scrape_login_required_keeps_partial_and_fails(monkeypatch, db, capsys):
    f = FakeScraper("facebook", ScrapeResult([_l("9", "facebook")], "login_required", "checkpoint"))
    monkeypatch.setattr(cli, "SCRAPERS", {"facebook": lambda _: f})
    assert cli.main(["--db", str(db), "scrape", "--source", "facebook"]) != 0
    out = capsys.readouterr().out
    assert "status=login_required" in out and "login-facebook" in out
    conn = storage.connect(db)
    assert [r.source_id for r in storage.all_rows(conn)] == ["9"]
    run = storage.last_runs(conn)[0]
    assert run["status"] == "login_required" and run["error"] == "checkpoint"


def test_scraper_crash_is_recorded_as_error(monkeypatch, db, capsys):
    class Boom:
        source = "avito"

        def scrape(self, area):
            raise RuntimeError("kaput")

    monkeypatch.setattr(cli, "SCRAPERS", {"avito": lambda _: Boom()})
    assert cli.main(["--db", str(db), "scrape", "--source", "avito"]) != 0
    assert "status=error" in capsys.readouterr().out
    run = storage.last_runs(storage.connect(db))[0]
    assert run["status"] == "error" and "kaput" in run["error"]


def test_scrape_passes_detailed_ids_to_scrapers_that_want_them(monkeypatch, db):
    conn = storage.connect(db)
    from datetime import datetime

    described = _l("old", "facebook")
    described.description = "full text from the detail page"
    storage.upsert_listings(conn, [described, _l("search-only", "facebook")], datetime.now())
    f = FakeScraper("facebook", ScrapeResult([], "ok"))
    f.detailed_ids = frozenset()
    monkeypatch.setattr(cli, "SCRAPERS", {"facebook": lambda _: f})
    cli.main(["--db", str(db), "scrape", "--source", "facebook", "--area", "sala-al-jadida"])
    assert f.detailed_ids == {"old"}


def test_unknown_area_is_rejected(db):
    with pytest.raises(SystemExit):
        cli.main(["--db", str(db), "scrape", "--area", "atlantis"])


def test_login_facebook_uses_profile_dir(monkeypatch, tmp_path):
    called = []
    import hunter.scrapers.facebook as fb

    monkeypatch.setattr(fb, "login_interactive", lambda p: called.append(p))
    assert cli.main(["login-facebook", "--profile-dir", str(tmp_path / "prof")]) == 0
    assert called == [tmp_path / "prof"]


def test_login_facebook_defaults_to_config_profile_dir(monkeypatch):
    called = []
    import hunter.scrapers.facebook as fb
    from hunter import config

    monkeypatch.setattr(fb, "login_interactive", lambda p: called.append(p))
    cli.main(["login-facebook"])
    assert called == [config.PROFILE_DIR]


def test_scrape_facebook_uses_profile_dir_option(db, tmp_path, capsys):
    missing = tmp_path / "no-profile"
    assert cli.main(["--db", str(db), "scrape", "--source", "facebook", "--profile-dir", str(missing)]) != 0
    out = capsys.readouterr().out
    assert "status=login_required" in out and str(missing) in out


def _serve_once(tmp_status: int = 200):
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(tmp_status)
            self.end_headers()
            self.wfile.write(b'{"runs": []}')

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_status_prints_last_run_per_source(db, capsys, monkeypatch):
    from datetime import datetime

    conn = storage.connect(db)
    storage.record_run(conn, "avito", "sala-al-jadida", "ok", {"1", "2", "3"}, datetime(2026, 11, 11, 9, 30))
    storage.record_run(
        conn, "facebook", "sala-al-jadida", "login_required", {"9"}, datetime(2026, 11, 11, 10, 15), "checkpoint"
    )
    monkeypatch.setattr(cli, "_service_reachable", lambda port: False)
    assert cli.main(["--db", str(db), "status"]) == 0
    out = capsys.readouterr().out
    avito = next(line for line in out.splitlines() if line.startswith("avito"))
    fb = next(line for line in out.splitlines() if line.startswith("facebook"))
    assert "2026-11-11 09:30" in avito and "ok" in avito and "3 listings" in avito
    assert "2026-11-11 10:15" in fb and "login_required" in fb and "checkpoint" in fb
    assert "login-facebook" in out
    assert "not reachable" in out and "8765" in out


def test_status_with_no_runs(db, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_service_reachable", lambda port: False)
    assert cli.main(["--db", str(db), "status"]) == 0
    assert "no scrapes yet" in capsys.readouterr().out


def test_status_reports_running_service(db, capsys):
    srv = _serve_once()
    try:
        port = srv.server_address[1]
        assert cli.main(["--db", str(db), "status", "--port", str(port)]) == 0
    finally:
        srv.shutdown()
    out = capsys.readouterr().out
    assert f"running on http://127.0.0.1:{port}" in out


def test_service_reachable_false_when_nothing_listens():
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    assert cli._service_reachable(port) is False


def test_scrape_all_areas_uses_one_scraper_per_source(monkeypatch, db):
    made = []
    fake = FakeScraper("facebook", ScrapeResult([_l("9", "facebook")], "ok"))
    monkeypatch.setattr(cli, "SCRAPERS", {"facebook": lambda _: made.append(1) or fake})
    from hunter import config

    with_url = [a.slug for a in config.AREAS.values() if a.facebook_url]
    cli.main(["--db", str(db), "scrape", "--source", "facebook"])
    assert len(made) == 1 and fake.areas == with_url and len(with_url) >= 2


def test_avito_anchors_prints_newest_id_per_day(db, capsys):
    from hunter.models import RawListing
    conn = storage.connect(db)
    for sid, t in (("59000100", datetime(2026, 11, 1, 9)), ("58100000", datetime(2026, 11, 1, 18))):
        storage.upsert_listings(conn, [RawListing(source="avito", source_id=sid, area="sala-al-jadida",
                                                  url=f"https://www.avito.ma/{sid}.htm", title="t",
                                                  refreshed_at=t)], t)
    assert cli.main(["--db", str(db), "avito-anchors"]) == 0
    assert '("2026-11-01", 59_000_100),' in capsys.readouterr().out
