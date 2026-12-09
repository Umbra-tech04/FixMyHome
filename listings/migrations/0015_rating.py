import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("listings", "0014_job_disputed"),
    ]

    operations = [
        migrations.CreateModel(
            name="Rating",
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
                ("stars", models.PositiveSmallIntegerField(verbose_name="csillag")),
                ("comment", models.TextField(blank=True, verbose_name="vélemény")),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True, verbose_name="mikor"),
                ),
                (
                    "job",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="rating",
                        to="listings.job",
                        verbose_name="munka",
                    ),
                ),
            ],
            options={
                "verbose_name": "értékelés",
                "verbose_name_plural": "értékelések",
                "ordering": ["-created_at", "-pk"],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("stars__gte", 1), ("stars__lte", 5)),
                        name="listings_rating_stars_range",
                        violation_error_message="Az értékelés 1 és 5 csillag között lehet.",
                    )
                ],
            },
        ),
    ]
