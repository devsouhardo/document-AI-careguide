from app.worker import run


def test_worker_reaches_the_database_and_exits() -> None:
    assert run() == 0
