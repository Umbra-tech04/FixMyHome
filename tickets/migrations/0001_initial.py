import django.db.models.deletion
import listings.models
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("listings", "0013_reference_image"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Ticket",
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
                ("subject", models.CharField(max_length=150, verbose_name="tárgy")),
                ("description", models.TextField(verbose_name="leírás")),
                (
                    "image",
                    models.ImageField(
                        blank=True,
                        upload_to="tickets/",
                        validators=[listings.models.validate_image_upload],
                        verbose_name="kép",
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("new", "Új"),
                            ("in_progress", "Folyamatban"),
                            ("closed", "Lezárva"),
                        ],
                        default="new",
                        max_length=20,
                        verbose_name="állapot",
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True, verbose_name="beküldve"),
                ),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True, verbose_name="módosítva"),
                ),
                (
                    "author",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="tickets",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="küldte",
                    ),
                ),
                (
                    "job",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="tickets",
                        to="listings.job",
                        verbose_name="munka",
                    ),
                ),
            ],
            options={
                "verbose_name": "hibajegy",
                "verbose_name_plural": "hibajegyek",
                "ordering": ["-created_at", "-pk"],
            },
        ),
        migrations.CreateModel(
            name="TicketMessage",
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
                ("body", models.TextField(verbose_name="üzenet")),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True, verbose_name="mikor"),
                ),
                (
                    "author",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="írta",
                    ),
                ),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="messages",
                        to="tickets.ticket",
                        verbose_name="hibajegy",
                    ),
                ),
            ],
            options={
                "verbose_name": "hibajegy-üzenet",
                "verbose_name_plural": "hibajegy-üzenetek",
                "ordering": ["created_at", "pk"],
            },
        ),
        migrations.AddIndex(
            model_name="ticket",
            index=models.Index(
                fields=["status", "-created_at"], name="ticket_status_created_idx"
            ),
        ),
        migrations.AddConstraint(
            model_name="ticket",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["new", "in_progress", "closed"])),
                name="tickets_ticket_status_valid",
                violation_error_message="Érvénytelen állapot.",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticket",
            constraint=models.CheckConstraint(
                condition=models.Q(("subject", ""), _negated=True),
                name="tickets_ticket_subject_not_empty",
                violation_error_message="A tárgy nem lehet üres.",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticket",
            constraint=models.CheckConstraint(
                condition=models.Q(("description", ""), _negated=True),
                name="tickets_ticket_description_not_empty",
                violation_error_message="A leírás nem lehet üres.",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketmessage",
            constraint=models.CheckConstraint(
                condition=models.Q(("body", ""), _negated=True),
                name="tickets_ticketmessage_body_not_empty",
                violation_error_message="Az üzenet nem lehet üres.",
            ),
        ),
    ]
