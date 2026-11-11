from hunter.scrapers.facebook import is_logged_in_cookies


def test_logged_in_cookie_detection():
    assert is_logged_in_cookies([{"name": "datr", "value": "x"}, {"name": "c_user", "value": "123"}])
    assert not is_logged_in_cookies([{"name": "datr", "value": "x"}])
    assert not is_logged_in_cookies([{"name": "c_user", "value": ""}])
