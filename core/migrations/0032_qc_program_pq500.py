from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("core", "0031_assistant_provider_credential")]

    operations = [
        migrations.AlterField(
            model_name="run",
            name="qc_program",
            field=models.CharField(
                blank=True,
                choices=[("", "None"), ("hye", "HYE"), ("prtc", "PRTC"), ("pq500", "PQ500")],
                default="",
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="worklistentry",
            name="qc_program",
            field=models.CharField(
                blank=True,
                choices=[("", "None"), ("hye", "HYE"), ("prtc", "PRTC"), ("pq500", "PQ500")],
                default="",
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="run",
            name="file_role",
            field=models.CharField(
                choices=[
                    ("sample", "Sample"), ("qc", "QC"), ("hye", "HYE"), ("prtc", "PRTC"),
                    ("pq500", "PQ500"), ("library", "Library"), ("blank", "Blank"),
                    ("true_blank", "True blank"), ("wash", "Wash"), ("calibration", "Calibration"),
                ],
                default="sample",
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="rawfile",
            name="file_role",
            field=models.CharField(
                choices=[
                    ("sample", "Sample"), ("qc", "QC"), ("hye", "HYE"), ("prtc", "PRTC"),
                    ("pq500", "PQ500"), ("library", "Library"), ("blank", "Blank"),
                    ("true_blank", "True blank"), ("wash", "Wash"), ("calibration", "Calibration"),
                ],
                default="sample",
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="worklistentry",
            name="file_role",
            field=models.CharField(
                choices=[
                    ("sample", "Sample"), ("qc", "QC"), ("hye", "HYE"), ("prtc", "PRTC"),
                    ("pq500", "PQ500"), ("library", "Library"), ("blank", "Blank"),
                    ("true_blank", "True blank"), ("wash", "Wash"), ("calibration", "Calibration"),
                ],
                default="sample",
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="directuploadsession",
            name="file_role",
            field=models.CharField(
                choices=[
                    ("sample", "Sample"), ("qc", "QC"), ("hye", "HYE"), ("prtc", "PRTC"),
                    ("pq500", "PQ500"), ("library", "Library"), ("blank", "Blank"),
                    ("true_blank", "True blank"), ("wash", "Wash"), ("calibration", "Calibration"),
                ],
                default="sample",
                max_length=32,
            ),
        ),
    ]
