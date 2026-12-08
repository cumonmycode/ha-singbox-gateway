"""Резерв на случай отказа VPN: сайты из VPN-списков временно идут напрямую.

Решение принимает чистая функция step(): так его легко проверить, а шлюз только
выполняет её действия — переключает селектор «proxy» sing-box.
"""
from dataclasses import dataclass, replace
from typing import Optional, Tuple

CHECK_INTERVAL = 30  # секунд между проверками серверов
FAIL_THRESHOLD = 2  # неудачных проверок подряд до перехода напрямую
RECOVER_THRESHOLD = 2  # удачных проверок подряд до возврата на VPN
DIRECT = "direct"

FALLBACK = "fallback"
RESTORE = "restore"


@dataclass(frozen=True)
class FailoverState:
    active: bool = False
    failures: int = 0
    successes: int = 0
    since: Optional[float] = None


def step(state: FailoverState, healthy: bool, now: float) -> Tuple[FailoverState, Optional[str]]:
    """Новое состояние и действие: FALLBACK, RESTORE или None."""
    if healthy:
        if not state.active:
            return FailoverState(), None
        if state.successes + 1 >= RECOVER_THRESHOLD:
            return FailoverState(), RESTORE
        return replace(state, successes=state.successes + 1), None
    if state.active:
        return replace(state, successes=0), None
    if state.failures + 1 >= FAIL_THRESHOLD:
        return FailoverState(active=True, since=now), FALLBACK
    return replace(state, failures=state.failures + 1), None
