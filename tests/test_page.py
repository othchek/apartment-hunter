from fastapi.testclient import TestClient

from hunter.web.app import create_app


def test_index_serves_html_with_sidebar_and_grid(tmp_path):
    c = TestClient(create_app(tmp_path / "h.db"))
    r = c.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    for el_id in ('id="filters"', 'id="grid"', 'id="hidden-counts"'):
        assert el_id in r.text
    assert "Sala Al Jadida" in r.text


def test_static_assets_served(tmp_path):
    c = TestClient(create_app(tmp_path / "h.db"))
    assert c.get("/static/app.js").status_code == 200
    css = c.get("/static/style.css")
    assert css.status_code == 200 and "prefers-color-scheme" in css.text


def test_index_has_sort_control(tmp_path):
    c = TestClient(create_app(tmp_path / "h.db"))
    r = c.get("/")
    assert 'id="sort"' in r.text
    for v in ('value="price_asc"', 'value="price_desc"'):
        assert v in r.text
