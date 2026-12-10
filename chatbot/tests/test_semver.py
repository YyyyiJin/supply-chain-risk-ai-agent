from app.semver import osv_range_affects, satisfies


def test_npm_ranges():
    assert satisfies("0.21.5", "^0.21.3")
    assert not satisfies("0.25.0", "^0.21.3")
    assert satisfies("4.18.0", "^4.17.21")
    assert satisfies("1.2.3", "1.x || >=2.5.0")
    assert not satisfies("2.4.0", "1.x || >=2.5.0")
    assert satisfies("1.2.9", "~1.2.0") and not satisfies("1.3.0", "~1.2.0")
    assert not satisfies("1.2.4-beta.1", "^1.2.3")
    assert satisfies("2.9.9", "1.0.0 - 2.x") and not satisfies("3.0.0", "1.0.0 - 2.x")
    assert satisfies("5.0.0", ">= 4")
    assert not satisfies("1.0.0", "git+https://github.com/a/b.git")


def test_osv_ranges():
    events = [{"introduced": "0"}, {"fixed": "0.25.0"}]
    assert osv_range_affects("0.21.5", events) == (True, "0.25.0")
    assert osv_range_affects("0.28.2", events) == (False, None)
    assert osv_range_affects("1.5.0", [{"introduced": "1.0.0"}, {"last_affected": "1.4.0"}]) == (False, None)
    assert osv_range_affects("1.4.0", [{"introduced": "1.0.0"}, {"last_affected": "1.4.0"}]) == (True, None)
