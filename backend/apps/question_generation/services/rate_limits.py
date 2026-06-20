"""Rate-limit helpers for Gemini-backed question-generation operations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from django.conf import settings
from django.core.cache import cache

from apps.question_generation.models import QuestionGenerationRateLimitOverride

WindowName = Literal["minute", "day"]
ScopeName = Literal["global", "user"]


class GeminiRateLimitExceeded(RuntimeError):
    """Raised when a Gemini-backed operation exceeds configured limits."""

    def __init__(
        self,
        *,
        scope: ScopeName,
        window: WindowName,
        limit: int,
        retry_after_seconds: int,
    ) -> None:
        self.scope = scope
        self.window = window
        self.limit = limit
        self.retry_after_seconds = max(1, retry_after_seconds)
        super().__init__(
            f"{scope} {window} limit exceeded ({limit}); retry in {self.retry_after_seconds}s."
        )


@dataclass(frozen=True)
class EffectiveUserLimit:
    bypass_limits: bool
    minute_limit: int
    day_limit: int


def _window_bucket(now: datetime, window: WindowName) -> tuple[str, int]:
    if window == "minute":
        minute = now.replace(second=0, microsecond=0, tzinfo=UTC)
        ttl = max(1, int((minute + timedelta(minutes=1) - now).total_seconds()))
        return minute.strftime("%Y%m%d%H%M"), ttl

    day = now.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=UTC)
    ttl = max(1, int((day + timedelta(days=1) - now).total_seconds()))
    return day.strftime("%Y%m%d"), ttl


def _cache_key(*, scope: ScopeName, window: WindowName, bucket: str, user_id: int | None = None) -> str:
    if scope == "global":
        return f"qg:gemini:global:{window}:{bucket}"
    return f"qg:gemini:user:{user_id}:{window}:{bucket}"


def _increment_or_create(*, key: str, ttl_seconds: int) -> int:
    created = cache.add(key, 1, timeout=ttl_seconds)
    if created:
        return 1
    current = cache.incr(key)
    return int(current)


def _consume_limit(
    *,
    scope: ScopeName,
    user_id: int | None,
    window: WindowName,
    limit: int,
    now: datetime,
) -> None:
    bucket, ttl_seconds = _window_bucket(now, window)
    key = _cache_key(scope=scope, window=window, bucket=bucket, user_id=user_id)
    current = _increment_or_create(key=key, ttl_seconds=ttl_seconds)
    if current > limit:
        raise GeminiRateLimitExceeded(
            scope=scope,
            window=window,
            limit=limit,
            retry_after_seconds=ttl_seconds,
        )


def _coerce_user_pk(user: Any) -> int:
    value = getattr(user, "pk", None)
    if value is None:
        value = getattr(user, "id", None)
    if value is None:
        raise ValueError("Authenticated user id is required for rate limiting.")
    return int(value)


def _user_effective_limit(*, user_pk: int) -> EffectiveUserLimit:
    minute_default = int(getattr(settings, "QUESTION_GENERATION_USER_LIMIT_PER_MINUTE", 2))
    day_default = int(getattr(settings, "QUESTION_GENERATION_USER_LIMIT_PER_DAY", 50))

    override = (
        QuestionGenerationRateLimitOverride.objects.filter(user_id=user_pk, is_active=True)
        .only("bypass_limits", "minute_limit", "day_limit")
        .first()
    )
    if override is None:
        return EffectiveUserLimit(
            bypass_limits=False,
            minute_limit=minute_default,
            day_limit=day_default,
        )

    return EffectiveUserLimit(
        bypass_limits=bool(override.bypass_limits),
        minute_limit=int(override.minute_limit or minute_default),
        day_limit=int(override.day_limit or day_default),
    )


def enforce_gemini_rate_limit(*, user: Any) -> None:
    """Apply global and per-user quota checks for one Gemini-backed operation."""
    if not bool(getattr(settings, "QUESTION_GENERATION_RATE_LIMIT_ENABLED", True)):
        return

    now = datetime.now(tz=UTC)
    user_pk = _coerce_user_pk(user)

    global_minute = int(getattr(settings, "QUESTION_GENERATION_GLOBAL_LIMIT_PER_MINUTE", 15))
    global_day = int(getattr(settings, "QUESTION_GENERATION_GLOBAL_LIMIT_PER_DAY", 500))
    _consume_limit(
        scope="global",
        user_id=None,
        window="minute",
        limit=global_minute,
        now=now,
    )
    _consume_limit(
        scope="global",
        user_id=None,
        window="day",
        limit=global_day,
        now=now,
    )

    effective = _user_effective_limit(user_pk=user_pk)
    if effective.bypass_limits:
        return

    _consume_limit(
        scope="user",
        user_id=user_pk,
        window="minute",
        limit=effective.minute_limit,
        now=now,
    )
    _consume_limit(
        scope="user",
        user_id=user_pk,
        window="day",
        limit=effective.day_limit,
        now=now,
    )
