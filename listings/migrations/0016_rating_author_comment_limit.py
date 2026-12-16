import django.core.validators
import django.db.models.deletion
import django.db.models.functions
from django.conf import settings
from django.db import migrations, models


def fill_author(apps, schema_editor):
    Rating = apps.get_model("listings", "Rating")
    for rating in Rating.objects.filter(author__isnull=True).select_related("job__ad"):
        rating.author_id = rating.job.ad.owner_id
        rating.save(update_fields=["author"])


class Migration(migrations.Migration):
    dependencies = [
        ("listings", "0015_rating"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="rating",
            name="author",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="ratings_written",
                to=settings.AUTH_USER_MODEL,
                verbose_name="értékelő",
            ),
        ),
        migrations.RunPython(fill_author, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="rating",
            name="stars",
            field=models.PositiveSmallIntegerField(
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(5),
                ],
                verbose_name="csillag",
            ),
        ),
        migrations.AlterField(
            model_name="rating",
            name="comment",
            field=models.TextField(
                blank=True,
                validators=[django.core.validators.MaxLengthValidator(500)],
                verbose_name="vélemény",
            ),
        ),
        migrations.AddConstraint(
            model_name="rating",
            constraint=models.CheckConstraint(
                condition=models.lookups.LessThanOrEqual(
                    django.db.models.functions.Length("comment"), 500
                ),
                name="listings_rating_comment_max_length",
                violation_error_message="A vélemény legfeljebb 500 karakter lehet.",
            ),
        ),
    ]
