from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.question_generation.models import QuestionGenerationRateLimitOverride
from apps.question_generation.services.rate_limits import (
    GeminiRateLimitExceeded,
    enforce_gemini_rate_limit,
)

User = get_user_model()


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    QUESTION_GENERATION_RATE_LIMIT_ENABLED=True,
)
class GeminiRateLimitServiceTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(
            email="instructor@example.com",
            password="pass123",
            first_name="In",
            last_name="Structor",
            role="instructor",
        )
        cache.clear()

    @override_settings(
        QUESTION_GENERATION_GLOBAL_LIMIT_PER_MINUTE=2,
        QUESTION_GENERATION_GLOBAL_LIMIT_PER_DAY=200,
        QUESTION_GENERATION_USER_LIMIT_PER_MINUTE=10,
        QUESTION_GENERATION_USER_LIMIT_PER_DAY=100,
    )
    def test_global_limit_is_enforced(self) -> None:
        enforce_gemini_rate_limit(user=self.user)
        enforce_gemini_rate_limit(user=self.user)
        with self.assertRaises(GeminiRateLimitExceeded) as ctx:
            enforce_gemini_rate_limit(user=self.user)
        self.assertEqual(ctx.exception.scope, "global")
        self.assertEqual(ctx.exception.window, "minute")

    @override_settings(
        QUESTION_GENERATION_GLOBAL_LIMIT_PER_MINUTE=100,
        QUESTION_GENERATION_GLOBAL_LIMIT_PER_DAY=1000,
        QUESTION_GENERATION_USER_LIMIT_PER_MINUTE=2,
        QUESTION_GENERATION_USER_LIMIT_PER_DAY=100,
    )
    def test_user_limit_is_enforced(self) -> None:
        enforce_gemini_rate_limit(user=self.user)
        enforce_gemini_rate_limit(user=self.user)
        with self.assertRaises(GeminiRateLimitExceeded) as ctx:
            enforce_gemini_rate_limit(user=self.user)
        self.assertEqual(ctx.exception.scope, "user")
        self.assertEqual(ctx.exception.window, "minute")

    @override_settings(
        QUESTION_GENERATION_GLOBAL_LIMIT_PER_MINUTE=100,
        QUESTION_GENERATION_GLOBAL_LIMIT_PER_DAY=1000,
        QUESTION_GENERATION_USER_LIMIT_PER_MINUTE=2,
        QUESTION_GENERATION_USER_LIMIT_PER_DAY=5,
    )
    def test_bypass_override_skips_user_limit(self) -> None:
        QuestionGenerationRateLimitOverride.objects.create(
            user=self.user,
            is_active=True,
            bypass_limits=True,
        )
        for _ in range(10):
            enforce_gemini_rate_limit(user=self.user)

    @override_settings(
        QUESTION_GENERATION_GLOBAL_LIMIT_PER_MINUTE=100,
        QUESTION_GENERATION_GLOBAL_LIMIT_PER_DAY=1000,
        QUESTION_GENERATION_USER_LIMIT_PER_MINUTE=10,
        QUESTION_GENERATION_USER_LIMIT_PER_DAY=100,
    )
    def test_custom_override_limit_is_used(self) -> None:
        QuestionGenerationRateLimitOverride.objects.create(
            user=self.user,
            is_active=True,
            minute_limit=1,
            day_limit=50,
        )
        enforce_gemini_rate_limit(user=self.user)
        with self.assertRaises(GeminiRateLimitExceeded) as ctx:
            enforce_gemini_rate_limit(user=self.user)
        self.assertEqual(ctx.exception.scope, "user")
        self.assertEqual(ctx.exception.limit, 1)

    @override_settings(
        QUESTION_GENERATION_GLOBAL_LIMIT_PER_MINUTE=1,
        QUESTION_GENERATION_GLOBAL_LIMIT_PER_DAY=1000,
        QUESTION_GENERATION_USER_LIMIT_PER_MINUTE=1,
        QUESTION_GENERATION_USER_LIMIT_PER_DAY=1000,
    )
    def test_global_limit_precedence_when_both_would_fail(self) -> None:
        enforce_gemini_rate_limit(user=self.user)
        with self.assertRaises(GeminiRateLimitExceeded) as ctx:
            enforce_gemini_rate_limit(user=self.user)
        self.assertEqual(ctx.exception.scope, "global")
