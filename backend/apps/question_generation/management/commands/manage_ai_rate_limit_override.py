from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.question_generation.models import QuestionGenerationRateLimitOverride

User = get_user_model()


class Command(BaseCommand):
    help = "Manage per-user AI question-generation rate-limit overrides."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--list",
            action="store_true",
            dest="list_overrides",
            help="List existing overrides.",
        )
        parser.add_argument("--email", type=str, help="Target user email.")
        parser.add_argument("--user-id", type=int, help="Target user ID.")
        parser.add_argument(
            "--disable",
            action="store_true",
            help="Disable override entry for the target user.",
        )
        parser.add_argument(
            "--bypass",
            choices=["on", "off"],
            help="Turn bypass mode on/off for the target user override.",
        )
        parser.add_argument(
            "--minute-limit",
            type=int,
            help="Custom per-minute limit (omit to keep current/default).",
        )
        parser.add_argument(
            "--day-limit",
            type=int,
            help="Custom per-day limit (omit to keep current/default).",
        )
        parser.add_argument(
            "--notes",
            type=str,
            default=None,
            help="Optional notes stored with override.",
        )

    def handle(self, *_args: Any, **options: Any) -> None:
        if options["list_overrides"]:
            self._handle_list()
            return

        email = options.get("email")
        user_id = options.get("user_id")
        if not email and not user_id:
            raise CommandError("Provide --email or --user-id, or use --list.")

        user = self._resolve_user(email=email, user_id=user_id)

        if options["disable"]:
            updated = QuestionGenerationRateLimitOverride.objects.filter(user=user).update(
                is_active=False
            )
            if updated == 0:
                self.stdout.write(self.style.WARNING("No override found to disable."))
            else:
                self.stdout.write(self.style.SUCCESS("Override disabled."))
            return

        minute_limit = options.get("minute_limit")
        day_limit = options.get("day_limit")
        if minute_limit is not None and minute_limit <= 0:
            raise CommandError("--minute-limit must be a positive integer.")
        if day_limit is not None and day_limit <= 0:
            raise CommandError("--day-limit must be a positive integer.")

        override, _created = QuestionGenerationRateLimitOverride.objects.get_or_create(
            user=user,
            defaults={"is_active": True},
        )
        override.is_active = True

        bypass = options.get("bypass")
        if bypass == "on":
            override.bypass_limits = True
        elif bypass == "off":
            override.bypass_limits = False

        if minute_limit is not None:
            override.minute_limit = minute_limit
        if day_limit is not None:
            override.day_limit = day_limit
        if options["notes"] is not None:
            override.notes = options["notes"]
        override.save()

        self.stdout.write(
            self.style.SUCCESS(
                "Override saved for "
                f"user={user.id} email={user.email} "
                f"active={override.is_active} bypass={override.bypass_limits} "
                f"minute_limit={override.minute_limit} day_limit={override.day_limit}"
            )
        )

    def _resolve_user(self, *, email: str | None, user_id: int | None) -> Any:
        try:
            if user_id is not None:
                return User.objects.get(id=user_id)
            if email is not None:
                return User.objects.get(email=email.strip().lower())
        except User.DoesNotExist as exc:
            raise CommandError("User not found.") from exc
        raise CommandError("Provide --email or --user-id.")

    def _handle_list(self) -> None:
        rows = QuestionGenerationRateLimitOverride.objects.select_related("user").order_by("user__id")
        if not rows.exists():
            self.stdout.write("No overrides found.")
            return
        for row in rows:
            self.stdout.write(
                f"user_id={row.user.pk} email={row.user.email} active={row.is_active} "
                f"bypass={row.bypass_limits} minute_limit={row.minute_limit} "
                f"day_limit={row.day_limit} notes={row.notes!r}"
            )
