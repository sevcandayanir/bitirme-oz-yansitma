"""Parola denemesi sınırı: bir takma ada kısa sürede çok sayıda hatalı giriş yapılamaz.

Sayaç bellekte tutulur: uygulama yeniden başlayınca sıfırlanır ve birden çok süreçle çalıştırılırsa
her sürecin sayacı ayrıdır. Takma adın kayıtlı olup olmadığı belli olmasın diye olmayan adlar da
sayılır. Bilinen sınır: başkası, adını bildiği hesabın girişini geçici olarak kilitleyebilir.
"""

import time
from collections.abc import Callable
from threading import Lock


class LoginLimiter:
    def __init__(
        self, max_failures: int, window_seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.max_failures = max_failures
        self.window = window_seconds
        self.clock = clock
        self._failures: dict[str, list[float]] = {}
        self._lock = Lock()

    def try_acquire(self, nickname: str) -> bool:
        """Denemeyi baştan hatalı sayar; giriş başarılıysa `reset` siler. Böylece aynı anda gelen
        istekler sınırı aşamaz. Sınır dolduysa False döner."""
        now = self.clock()
        with self._lock:
            # Süresi dolan kayıtlar silinir; sözlük sürekli büyümez.
            for name, times in list(self._failures.items()):
                recent = [t for t in times if now - t < self.window]
                if recent:
                    self._failures[name] = recent
                else:
                    del self._failures[name]
            times = self._failures.setdefault(nickname, [])
            if len(times) >= self.max_failures:
                return False
            times.append(now)
            return True

    def reset(self, nickname: str) -> None:
        with self._lock:
            self._failures.pop(nickname, None)
