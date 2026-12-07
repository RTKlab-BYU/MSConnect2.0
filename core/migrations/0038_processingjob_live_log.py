from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0037_processingnode_diann_threads"),
    ]

    operations = [
        migrations.AddField(
            model_name="processingjob",
            name="live_log",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="processingjob",
            name="live_log_sequence",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="processingjob",
            name="live_log_updated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
