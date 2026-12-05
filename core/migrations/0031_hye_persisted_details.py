import django.db.models.deletion
from django.db import migrations, models


def mark_existing_hye_results_for_detail_backfill(apps, schema_editor):
    result = apps.get_model("core", "HyeMatrixResult")
    result.objects.all().update(calculation_version=1)


class Migration(migrations.Migration):
    dependencies = [("core", "0030_hyematrixresult")]

    operations = [
        migrations.AddField(
            model_name="run",
            name="hye_concentration",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="worklistentry",
            name="hye_concentration",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="hyematrixresult",
            name="pair_label",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="hyematrixresult",
            name="concentration",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="hyematrixresult",
            name="acquisition_order",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="hyematrixresult",
            name="calculation_version",
            field=models.PositiveIntegerField(default=2),
        ),
        migrations.RunPython(mark_existing_hye_results_for_detail_backfill, migrations.RunPython.noop),
        migrations.AddField(
            model_name="hyematrixresult",
            name="target_profile_snapshot",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="hyematrixresult",
            name="target_profile",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="matrix_results", to="core.hyetargetprofile"),
        ),
        migrations.CreateModel(
            name="HyeMatrixAbundance",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("matrix_type", models.CharField(max_length=16)),
                ("entity_id", models.TextField()),
                ("count_id", models.TextField()),
                ("abundance", models.FloatField(blank=True, null=True)),
                ("source_matrix", models.TextField(blank=True)),
                ("attributes", models.JSONField(blank=True, default=dict)),
                ("job", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="hye_matrix_values", to="core.processingjob")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("job", "matrix_type", "entity_id"), name="uniq_hye_matrix_value_per_job")],
                "indexes": [models.Index(fields=["job", "matrix_type", "count_id"], name="hye_matrix_count_lookup")],
            },
        ),
        migrations.CreateModel(
            name="HyeProteinRatio",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("row_number", models.PositiveIntegerField()),
                ("species", models.CharField(max_length=128)),
                ("protein_group", models.TextField(blank=True)),
                ("protein_accessions", models.TextField(blank=True)),
                ("genes", models.TextField(blank=True)),
                ("ratio", models.FloatField()),
                ("log2_ratio", models.FloatField(blank=True, null=True)),
                ("percent_error", models.FloatField(blank=True, null=True)),
                ("result", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="protein_ratios", to="core.hyematrixresult")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("result", "row_number"), name="uniq_hye_ratio_row_per_pair")],
                "indexes": [models.Index(fields=["result", "species"], name="hye_ratio_species_lookup")],
            },
        ),
        migrations.CreateModel(
            name="HyePairStatistic",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("species", models.CharField(max_length=128)),
                ("n_proteins", models.PositiveIntegerField()),
                ("min_ratio", models.FloatField()),
                ("q1_ratio", models.FloatField()),
                ("median_ratio", models.FloatField()),
                ("q3_ratio", models.FloatField()),
                ("max_ratio", models.FloatField()),
                ("iqr", models.FloatField()),
                ("mean_ratio", models.FloatField()),
                ("std_ratio", models.FloatField(blank=True, null=True)),
                ("cv_percentage", models.FloatField(blank=True, null=True)),
                ("result", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="pair_statistics", to="core.hyematrixresult")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("result", "species"), name="uniq_hye_statistic_per_pair_species")],
            },
        ),
    ]
