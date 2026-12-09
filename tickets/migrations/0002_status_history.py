import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("tickets", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="TicketStatusChange",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "old_status",
                    models.CharField(
                        choices=[
                            ("new", "Új"),
                            ("in_progress", "Folyamatban"),
                            ("closed", "Lezárva"),
                        ],
                        max_length=20,
                        verbose_name="régi állapot",
                    ),
                ),
                (
                    "new_status",
                    models.CharField(
                        choices=[
                            ("new", "Új"),
                            ("in_progress", "Folyamatban"),
                            ("closed", "Lezárva"),
                        ],
                        max_length=20,
                        verbose_name="új állapot",
                    ),
                ),
                ("reason", models.TextField(blank=True, verbose_name="indoklás")),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True, verbose_name="mikor"),
                ),
                (
                    "changed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="módosította",
                    ),
                ),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="status_changes",
                        to="tickets.ticket",
                        verbose_name="hibajegy",
                    ),
                ),
            ],
            options={
                "verbose_name": "állapotváltás",
                "verbose_name_plural": "állapotváltások",
                "ordering": ["created_at", "pk"],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            ("old_status__in", ["new", "in_progress", "closed"])
                        ),
                        name="tickets_statuschange_old_status_valid",
                        violation_error_message="Érvénytelen állapot.",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("new_status__in", ["new", "in_progress", "closed"])
                        ),
                        name="tickets_statuschange_new_status_valid",
                        violation_error_message="Érvénytelen állapot.",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("old_status", models.F("new_status")), _negated=True
                        ),
                        name="tickets_statuschange_changes_status",
                        violation_error_message="Az új állapot nem lehet ugyanaz, mint a régi.",
                    ),
                ],
            },
        ),
    ]
