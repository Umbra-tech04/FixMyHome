# Hand-written data migration: gives the ads that were already in progress or done a Job (listings 0007 made
# the table). It only reads ads and only adds Job rows, so no existing row can break a rule and there is
# nothing to check beforehand (config.migration_checks has nothing to look at: the table is new).
#
# Ad "in progress" -> Job "assigned" (nobody recorded whether the master had started), ad "done" -> Job "done"
# with closed_at empty (the time was never stored). Ads without a chosen master get no Job: open and withdrawn
# ads never had one, and an in-progress or done ad whose master's account was deleted has nobody to give it to.
#
# Safe to run again (an ad that has a Job is skipped). Undoing it does nothing on purpose: it cannot tell the
# jobs it made from the ones made later, and undoing 0007 drops the whole table anyway.

from django.db import migrations

JOB_STATUS_BY_AD_STATUS = {"in_progress": "assigned", "done": "done"}


def backfill_jobs(apps, schema_editor):
    Ad = apps.get_model("listings", "Ad")
    Job = apps.get_model("listings", "Job")
    ads = (
        Ad._default_manager
        .filter(status__in=JOB_STATUS_BY_AD_STATUS, chosen_master__isnull=False, job__isnull=True)
        .order_by("pk")
    )
    Job._default_manager.bulk_create([
        Job(ad_id=ad.pk, master_id=ad.chosen_master_id, status=JOB_STATUS_BY_AD_STATUS[ad.status])
        for ad in ads
    ])


class Migration(migrations.Migration):

    dependencies = [
        ('listings', '0007_job'),
    ]

    operations = [
        migrations.RunPython(backfill_jobs, migrations.RunPython.noop),
    ]
