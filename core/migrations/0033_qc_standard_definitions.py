import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("core", "0032_qc_program_pq500")]

    operations = [
        migrations.CreateModel(
            name="QcStandard",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("code", models.SlugField(max_length=64)),
                ("name", models.CharField(max_length=128)),
                ("version", models.CharField(default="1.0", max_length=32)),
                ("description", models.TextField(blank=True)),
                ("material_type", models.CharField(
                    choices=[("synthetic_peptide_mix", "Synthetic peptide mix"), ("protein_mix", "Protein mix"),
                             ("matrix_matched", "Matrix matched"), ("other", "Other")],
                    default="other", max_length=32)),
                ("matrix", models.CharField(blank=True, max_length=128)),
                ("application", models.CharField(
                    choices=[("system_suitability", "System suitability"), ("relative_quantification", "Relative quantification"),
                             ("absolute_quantification", "Absolute quantification"), ("process_control", "Process control"),
                             ("other", "Other")],
                    default="other", max_length=32)),
                ("sample_mode", models.CharField(choices=[("in_sample", "Spiked into sample"), ("separate_injection", "Separate injection"), ("either", "Either")], default="either", max_length=32)),
                ("quantification_method", models.CharField(blank=True, max_length=64)),
                ("analysis_type", models.CharField(default="generic", max_length=64)),
                ("processing_stage", models.CharField(
                    choices=[("after_diann", "After DIA-NN identification"),
                             ("after_quantification", "After DIA-NN quantification"),
                             ("combined", "DIA-NN plus downstream analysis")],
                    default="after_quantification", max_length=32)),
                ("diann_required", models.BooleanField(default=True)),
                ("downstream_tool", models.CharField(blank=True, max_length=64)),
                ("analytes", models.JSONField(blank=True, default=list)),
                ("acceptance_criteria", models.JSONField(blank=True, default=dict)),
                ("processing_config", models.JSONField(blank=True, default=dict)),
                ("worklist_policy", models.JSONField(blank=True, default=dict)),
                ("active", models.BooleanField(db_index=True, default=True)),
            ],
            options={"ordering": ("name", "version")},
        ),
        migrations.AddConstraint(
            model_name="qcstandard",
            constraint=models.UniqueConstraint(fields=("code", "version"), name="uniq_qc_standard_code_version"),
        ),
        migrations.AddField(
            model_name="run",
            name="qc_standard",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="runs", to="core.qcstandard"),
        ),
        migrations.AddField(
            model_name="worklistentry",
            name="qc_standard",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="worklist_entries", to="core.qcstandard"),
        ),
    ]
