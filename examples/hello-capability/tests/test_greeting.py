from tools.greeting import greet


def test_greet_returns_message() -> None:
    assert greet({"name": "AMCAP"}) == {"message": "Hello, AMCAP!"}


def test_greet_trims_name() -> None:
    assert greet({"name": "  Ada  "}) == {"message": "Hello, Ada!"}
