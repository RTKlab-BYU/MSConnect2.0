import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0039_project_assistant_experiment_scope")]

    operations = [
        migrations.CreateModel(
            name="HyeMatrixResult",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("a_finished_at", models.DateTimeField()),
                ("b_finished_at", models.DateTimeField()),
                ("result", models.JSONField()),
                (
                    "a_job",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="core.processingjob"),
                ),
                (
                    "b_job",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="core.processingjob"),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("a_job", "b_job"), name="uniq_hye_matrix_job_pair"),
                ],
            },
        ),
    ]
