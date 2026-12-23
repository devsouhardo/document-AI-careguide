import json
from pathlib import Path
from typing import Any

import pytest
from evals import run as evals
from evals.files import every_file
from evals.score import Score

from app.extraction import gemini

ONE_PAGE = "fixtures/trap-text-for-the-ai.pdf"
WITH_A_SCAN = "fixtures/mixed-15.pdf"
REPLY = json.dumps({"invoices": []})
BUSY = gemini.Answer("error", problem="The AI's limit was reached", retry=True)


class FakeAI:
    def __init__(self, *answers: gemini.Answer) -> None:
        self.answers = list(answers)
        self.calls = 0

    def __call__(self, request: dict[str, Any]) -> gemini.Answer:
        self.calls += 1
        return self.answers.pop(0) if self.answers else gemini.Answer("ok", REPLY, None, False, 9)


@pytest.fixture(autouse=True)
def runs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(evals, "RUNS", tmp_path)
    monkeypatch.setattr(evals, "REPLIES", tmp_path / "replies")
    return tmp_path


def use(monkeypatch: pytest.MonkeyPatch, *answers: gemini.Answer) -> FakeAI:
    ai = FakeAI(*answers)
    monkeypatch.setattr(gemini, "ask", ai)
    return ai


def pages(name: str = ONE_PAGE) -> list[evals.Page]:
    return evals.read([one for one in every_file() if one.file == name])


def ask(some: list[evals.Page]) -> int:
    return evals.ask_missing(some, sleep=lambda seconds: None)


def test_a_second_run_makes_no_calls_and_scores_the_same(monkeypatch: pytest.MonkeyPatch) -> None:
    ai = use(monkeypatch)
    assert ask(pages()) == 1
    first = evals.score_pages("tuning", "c0ffee", pages())
    assert ask(pages()) == 0
    assert ai.calls == 1
    assert evals.score_pages("tuning", "c0ffee", pages()) == first


def test_a_busy_ai_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    ai = use(monkeypatch, BUSY, BUSY)
    ask(pages())
    assert ai.calls == 3


def test_a_run_stops_at_the_limit_and_goes_on_later(monkeypatch: pytest.MonkeyPatch) -> None:
    some = [*pages(), *pages("fixtures/trap-missing-tax.pdf")]
    use(monkeypatch)
    ask(some[:1])
    use(monkeypatch, *[BUSY] * 4)
    with pytest.raises(evals.Stopped, match="limit"):
        ask(some)
    ai = use(monkeypatch)
    assert ask(some) == 1
    assert ai.calls == 1


def test_a_refused_key_is_never_scored(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, gemini.Answer("error", problem="The AI couldn't answer"))
    with pytest.raises(evals.Stopped):
        ask(pages())


def test_pages_that_gave_nothing_are_named_and_count_as_missed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use(monkeypatch, gemini.Answer("cut_off", "{", "Too long", False, 9))
    some = pages(WITH_A_SCAN)
    ask(some)
    run = evals.score_pages("tuning", "c0ffee", some)
    assert sum(evals.NO_TEXT in page for page in run.unread) == 1
    assert sum("Too long" in page for page in run.unread) == 1
    assert {one.outcome for one in run.scores[WITH_A_SCAN]} == {"missed"}


def test_a_saved_run_compares_as_unchanged_with_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch)
    ask(pages())
    run = evals.score_pages("tuning", "c0ffee", pages())
    again = evals.load(evals.save(run))
    assert "\n0 values changed" in evals.compare(run, again)


def test_comparing_shows_each_value_that_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch)
    ask(pages())
    run = evals.score_pages("tuning", "c0ffee", pages())
    total = next(one for one in run.scores[ONE_PAGE] if one.field == "total")
    better = Score("total", "right", False, None, total.label, total.label)
    fixed = [better if one is total else one for one in run.scores[ONE_PAGE]]
    after = evals.Run(**{**vars(run), "scores": {ONE_PAGE: fixed}})
    text = evals.compare(run, after)
    assert "\n1 values changed" in text
    assert "total: missed (None, printed 977.40) -> right (977.40, printed 977.40)" in text


def test_unseen_mistakes_are_never_kept_or_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch)
    ask(pages())
    run = evals.score_pages("unseen", "c0ffee", pages())
    path = evals.save(run)
    assert "977.40" not in path.read_text()
    assert "Changed values aren't shown" in evals.compare(evals.load(path), evals.load(path))
