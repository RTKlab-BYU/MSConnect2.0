from django.db import migrations


def seed_builtin_standards(apps, schema_editor):
    QcStandard = apps.get_model("core", "QcStandard")
    standards = [
        {
            "code": "hye",
            "name": "HYE Standard",
            "description": "Human, yeast, and E. coli protein mixture for DIA-NN ratio monitoring.",
            "material_type": "synthetic_peptide_mix",
            "application": "system_suitability",
            "sample_mode": "separate_injection",
            "quantification_method": "DIA-NN protein abundance",
            "analysis_type": "hye_ratio",
            "processing_stage": "after_quantification",
            "acceptance_criteria": {
                "targets": {
                    "Homo sapiens": {"a": 0.65, "b": 0.65},
                    "Saccharomyces cerevisiae": {"a": 0.30, "b": 0.15},
                    "Escherichia coli": {"a": 0.05, "b": 0.20},
                },
                "pass_relative_error": 0.20,
                "warning_relative_error": 0.50,
            },
            "worklist_policy": {"pair_labels_required": True, "sample_names": ["HYE-A", "HYE-B"]},
        },
        {
            "code": "prtc",
            "name": "PRTC System Suitability",
            "description": "Pierce retention time calibration mixture monitored with the configured Skyline method.",
            "material_type": "synthetic_peptide_mix",
            "application": "system_suitability",
            "sample_mode": "separate_injection",
            "quantification_method": "Skyline peak area and retention time",
            "analysis_type": "skyline_prtc",
            "processing_stage": "combined",
            "diann_required": True,
            "downstream_tool": "skyline",
            "acceptance_criteria": {"pass_relative_error": 0.20, "warning_relative_error": 0.50},
            "processing_config": {"adapter": "skyline_prtc"},
        },
        {
            "code": "pq500",
            "name": "PQ500 Quantitative Standard",
            "description": "Matrix matched quantitative protein standard for absolute abundance monitoring.",
            "material_type": "matrix_matched",
            "application": "absolute_quantification",
            "sample_mode": "in_sample",
            "quantification_method": "DIA-NN protein abundance",
            "analysis_type": "generic",
            "processing_stage": "after_quantification",
            "acceptance_criteria": {"pass_relative_error": 0.20, "warning_relative_error": 0.50},
        },
    ]
    for standard in standards:
        QcStandard.objects.get_or_create(code=standard["code"], version="1.0", defaults=standard)


def remove_builtin_standards(apps, schema_editor):
    QcStandard = apps.get_model("core", "QcStandard")
    QcStandard.objects.filter(code__in=("hye", "prtc", "pq500"), version="1.0").delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0034_rename_watcher_node_type")]

    operations = [migrations.RunPython(seed_builtin_standards, remove_builtin_standards)]
