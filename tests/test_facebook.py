from hunter.scrapers.facebook import is_logged_in_cookies


def test_logged_in_cookie_detection():
    assert is_logged_in_cookies([{"name": "datr", "value": "x"}, {"name": "c_user", "value": "123"}])
    assert not is_logged_in_cookies([{"name": "datr", "value": "x"}])
    assert not is_logged_in_cookies([{"name": "c_user", "value": ""}])


def test_login_not_complete_while_on_checkpoint_or_login_page():
    from hunter.scrapers.facebook import login_complete

    ok = [{"name": "c_user", "value": "123"}]
    assert login_complete(ok, "https://www.facebook.com/")
    assert not login_complete(ok, "https://www.facebook.com/checkpoint/?next=x")
    assert not login_complete(ok, "https://www.facebook.com/two_step_verification/two_factor/")
    assert not login_complete(ok, "https://www.facebook.com/login/?next=x")
    assert not login_complete([], "https://www.facebook.com/")
