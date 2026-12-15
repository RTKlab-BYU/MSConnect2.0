import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0040_hyematrixresult")]

    operations = [
        migrations.AddField(
            model_name="hyematrixresult",
            name="experiment",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="hye_matrix_results", to="core.experiment"),
        ),
        migrations.AddField(
            model_name="hyematrixresult",
            name="worklist",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="hye_matrix_results", to="core.acquisitionworklist"),
        ),
        migrations.AddField(model_name="hyematrixresult", name="pair_label", field=models.CharField(blank=True, default="", max_length=64)),
        migrations.AddField(model_name="hyematrixresult", name="qc_standard_snapshot", field=models.JSONField(blank=True, default=dict)),
        migrations.AddField(model_name="hyematrixresult", name="target_profile_snapshot", field=models.JSONField(blank=True, default=dict)),
    ]
