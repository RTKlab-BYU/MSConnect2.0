from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0036_diannpreset"),
    ]

    operations = [
        migrations.AddField(
            model_name="processingnode",
            name="diann_threads",
            field=models.PositiveSmallIntegerField(default=8),
        ),
    ]
