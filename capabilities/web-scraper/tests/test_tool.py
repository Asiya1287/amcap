from tools.web_scraper import run


def test_run() -> None:
    assert run({}) == {'ok': True}
