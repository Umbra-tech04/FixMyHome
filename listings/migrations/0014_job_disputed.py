from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("listings", "0013_reference_image"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="job",
            name="listings_job_status_valid",
        ),
        migrations.AlterField(
            model_name="job",
            name="status",
            field=models.CharField(
                choices=[
                    ("assigned", "Elvállalva"),
                    ("in_progress", "Folyamatban"),
                    ("done", "Lezárva"),
                    ("disputed", "Vitatott"),
                ],
                default="assigned",
                max_length=20,
                verbose_name="állapot",
            ),
        ),
        migrations.AddConstraint(
            model_name="job",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ["assigned", "in_progress", "done", "disputed"])
                ),
                name="listings_job_status_valid",
                violation_error_message="Érvénytelen állapot.",
            ),
        ),
    ]
