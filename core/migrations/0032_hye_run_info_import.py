import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0031_hye_persisted_details")]

    operations = [
        migrations.CreateModel(
            name="HyeRunInfo",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("source_key", models.CharField(max_length=255, unique=True)),
                ("sample_name", models.CharField(max_length=255)),
                ("hye_tag", models.CharField(max_length=16)),
                ("concentration", models.CharField(blank=True, max_length=64)),
                ("acquisition_timestamp", models.DateTimeField(blank=True, null=True)),
                ("file_path", models.TextField(blank=True)),
                ("batch_label", models.CharField(blank=True, max_length=255)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("processing_job", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="hye_run_infos", to="core.processingjob")),
                ("run", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="hye_run_info", to="core.run")),
                ("worklist", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="hye_run_infos", to="core.acquisitionworklist")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("sample_name", "hye_tag"), name="uniq_hye_sample_tag")],
                "indexes": [models.Index(fields=["hye_tag", "acquisition_timestamp"], name="hye_run_date_lookup")],
            },
        ),
        migrations.AlterField(
            model_name="hyematrixresult",
            name="a_job",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="+", to="core.processingjob"),
        ),
        migrations.AlterField(
            model_name="hyematrixresult",
            name="b_job",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="+", to="core.processingjob"),
        ),
        migrations.AlterField(
            model_name="hyematrixresult",
            name="a_finished_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="hyematrixresult",
            name="b_finished_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="hyematrixresult",
            name="source_key",
            field=models.CharField(blank=True, max_length=255, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="hyematrixresult",
            name="legacy_pair_id",
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.AddField(
            model_name="hyematrixresult",
            name="a_run_info",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="as_hye_pair", to="core.hyeruninfo"),
        ),
        migrations.AddField(
            model_name="hyematrixresult",
            name="b_run_info",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="as_hye_pair_b", to="core.hyeruninfo"),
        ),
        migrations.AddConstraint(
            model_name="hyematrixresult",
            constraint=models.UniqueConstraint(condition=models.Q(("a_run_info__isnull", False), ("b_run_info__isnull", False)), fields=("a_run_info", "b_run_info"), name="uniq_hye_matrix_run_pair"),
        ),
        migrations.AlterField(
            model_name="hyematrixabundance",
            name="job",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="hye_matrix_values", to="core.processingjob"),
        ),
        migrations.AddField(
            model_name="hyematrixabundance",
            name="run_info",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="matrix_values", to="core.hyeruninfo"),
        ),
        migrations.AddConstraint(
            model_name="hyematrixabundance",
            constraint=models.UniqueConstraint(condition=models.Q(("run_info__isnull", False)), fields=("run_info", "matrix_type", "entity_id"), name="uniq_hye_matrix_value_per_run"),
        ),
    ]
