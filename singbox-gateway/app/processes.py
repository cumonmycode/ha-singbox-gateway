"""Запуск фоновых процессов (sing-box, ByeDPI, dnsmasq) с перезапуском и общим журналом."""
import collections
import subprocess
import sys
import threading
import time
from typing import Any, Deque, Dict, List, Optional, Tuple

LOG_LINES = 1500
RESTART_DELAY = 3
STOP_TIMEOUT = 5


class LogBuffer:
    """Кольцевой журнал: строки с порядковым номером, чтобы интерфейс догружал только новое."""

    def __init__(self, size: int = LOG_LINES) -> None:
        self._lines: Deque[Tuple[int, float, str, str]] = collections.deque(maxlen=size)
        self._seq = 0
        self._lock = threading.Lock()

    def add(self, source: str, line: str) -> None:
        text = line.rstrip()
        with self._lock:
            self._seq += 1
            self._lines.append((self._seq, time.time(), source, text))
        # Дублируем в stdout — так строки видны и во вкладке «Журнал» дополнения в Home Assistant.
        print(f"[{source}] {text}", file=sys.stdout, flush=True)

    def since(self, seq: int) -> List[Dict[str, Any]]:
        with self._lock:
            return [{"seq": s, "time": t, "source": src, "line": text}
                    for s, t, src, text in self._lines if s > seq]


class Service:
    """Один процесс, который перезапускается, если упал."""

    def __init__(self, name: str, log: LogBuffer) -> None:
        self.name = name
        self.log = log
        self._argv: List[str] = []
        self._proc: Optional[subprocess.Popen] = None
        self._wanted = False
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self.started_at: Optional[float] = None
        self.restarts = 0

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def status(self) -> Dict[str, Any]:
        return {"running": self.running, "enabled": self._wanted,
                "since": self.started_at if self.running else None, "restarts": self.restarts}

    def _loop(self) -> None:
        while self._wanted:
            try:
                proc = subprocess.Popen(self._argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, bufsize=1)
            except OSError as exc:
                self.log.add(self.name, f"не удалось запустить: {exc}")
                time.sleep(RESTART_DELAY)
                continue
            self._proc = proc
            self.started_at = time.time()
            for line in proc.stdout:  # type: ignore[union-attr]
                self.log.add(self.name, line)
            code = proc.wait()
            if self._wanted:
                self.restarts += 1
                self.log.add(self.name, f"процесс завершился (код {code}), перезапуск через {RESTART_DELAY} с")
                time.sleep(RESTART_DELAY)

    def start(self, argv: List[str]) -> None:
        with self._lock:
            self._stop_locked()
            self._argv = list(argv)
            self._wanted = True
            self._thread = threading.Thread(target=self._loop, name=self.name, daemon=True)
            self._thread.start()

    def _stop_locked(self) -> None:
        self._wanted = False
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=STOP_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self._thread is not None:
            self._thread.join(timeout=STOP_TIMEOUT)
        self._proc = None

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()
