import uuid
from dataclasses import dataclass, field
from datetime import date

from app.services.schedule import build_week, is_scheduled

MONDAY = date(2026, 11, 16)


@dataclass
class FakeTask:
    name: str
    weekdays: list[int]
    starts_on: date = date(2026, 1, 1)
    active: bool = True
    category: str | None = None
    id: uuid.UUID = field(default_factory=uuid.uuid4)


def test_task_only_falls_on_its_weekdays():
    lixo = FakeTask("Descer o lixo", weekdays=[0, 2, 4])
    assert is_scheduled(lixo, date(2026, 11, 16))  # segunda
    assert not is_scheduled(lixo, date(2026, 11, 17))  # terça


def test_task_does_not_count_before_it_starts():
    academia = FakeTask("Academia", weekdays=[3, 4], starts_on=date(2026, 11, 20))
    assert not is_scheduled(academia, date(2026, 11, 19))  # quinta, antes do início
    assert is_scheduled(academia, date(2026, 11, 20))  # sexta


def _week_with(done: int, total: int):
    """Semana com `total` tarefas na segunda, `done` delas feitas."""
    tasks = [FakeTask(f"t{i}", weekdays=[0]) for i in range(total)]
    checks = {(t.id, MONDAY): uuid.uuid4() for t in tasks[:done]}
    return build_week(MONDAY, tasks, checks)


def test_week_counts_from_85_percent():
    # 17 de 20 = 85% exatos: já vale.
    week = _week_with(17, 20)
    assert (week.total, week.done, week.percent) == (20, 17, 85)
    assert week.complete

    # 20 de 20 = 100%: vale, claro.
    assert _week_with(20, 20).complete


def test_week_just_below_85_percent_does_not_count():
    # 16 de 19 = 84,2%: não vale.
    week = _week_with(16, 19)
    assert week.percent == 84
    assert not week.complete


def test_week_84_6_percent_does_not_count_even_if_rounded_up():
    # 11 de 13 = 84,6%. Com round() viraria 85 e valeria por engano; a conta
    # em inteiros (11*100 = 1100 < 85*13 = 1105) não deixa.
    week = _week_with(11, 13)
    assert round(11 / 13 * 100) == 85
    assert not week.complete


def test_empty_week_is_not_complete():
    assert not build_week(MONDAY, [], {}).complete


def test_percent_rounds_down():
    tasks = [FakeTask("Leitura", weekdays=list(range(7)))]
    checks = {(tasks[0].id, MONDAY.replace(day=16 + i)): uuid.uuid4() for i in range(6)}
    # 6/7 = 85,7% -> 85, nunca arredonda para cima
    assert build_week(MONDAY, tasks, checks).percent == 85
