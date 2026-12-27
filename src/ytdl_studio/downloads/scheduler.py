"""Retry policy and backoff scheduling helpers (pure, unit-testable)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    enabled: bool = True
    max_retries: int = 3
    base_delay: float = 5.0
    max_delay: float = 120.0

    def delay_for(self, attempt: int) -> float:
        """Exponential backoff before retry number ``attempt`` (1-based)."""

        attempt = max(1, int(attempt))
        return float(min(self.max_delay, self.base_delay * (2 ** (attempt - 1))))

    def should_retry(self, *, retryable: bool, retries_used: int) -> bool:
        return bool(self.enabled and retryable and retries_used < self.max_retries)

    @classmethod
    def from_settings(cls, auto_retry: bool, max_retries: int, *, base_delay: float = 5.0, max_delay: float = 120.0) -> "RetryPolicy":
        return cls(
            enabled=bool(auto_retry),
            max_retries=max(0, int(max_retries)),
            base_delay=max(0.0, float(base_delay)),
            max_delay=max(0.0, float(max_delay)),
        )
