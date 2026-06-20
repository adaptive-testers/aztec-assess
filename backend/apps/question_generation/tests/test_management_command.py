from __future__ import annotations

from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from apps.question_generation.models import QuestionGenerationRateLimitOverride

User = get_user_model()


class ManageAiRateLimitOverrideCommandTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(
            email="override-user@example.com",
            password="pass123",
            first_name="Override",
            last_name="User",
            role="instructor",
        )

    def test_command_upserts_override(self) -> None:
        out = StringIO()
        call_command(
            "manage_ai_rate_limit_override",
            "--email",
            self.user.email,
            "--minute-limit",
            "7",
            "--day-limit",
            "80",
            "--bypass",
            "off",
            stdout=out,
        )
        override = QuestionGenerationRateLimitOverride.objects.get(user=self.user)
        self.assertTrue(override.is_active)
        self.assertEqual(override.minute_limit, 7)
        self.assertEqual(override.day_limit, 80)
        self.assertFalse(override.bypass_limits)

    def test_command_disables_override(self) -> None:
        QuestionGenerationRateLimitOverride.objects.create(user=self.user, is_active=True)
        call_command(
            "manage_ai_rate_limit_override",
            "--user-id",
            str(self.user.id),
            "--disable",
        )
        override = QuestionGenerationRateLimitOverride.objects.get(user=self.user)
        self.assertFalse(override.is_active)

    def test_command_lists_overrides(self) -> None:
        QuestionGenerationRateLimitOverride.objects.create(
            user=self.user,
            is_active=True,
            minute_limit=5,
            day_limit=60,
        )
        out = StringIO()
        call_command("manage_ai_rate_limit_override", "--list", stdout=out)
        self.assertIn("override-user@example.com", out.getvalue())
