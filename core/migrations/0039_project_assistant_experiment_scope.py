import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0038_processingjob_live_log"),
    ]

    operations = [
        migrations.AddField(
            model_name="projectassistantthread",
            name="experiment",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="assistant_threads",
                to="core.experiment",
            ),
        ),
    ]
