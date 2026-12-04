from django.db import migrations


def rename_acquisition_nodes(apps, schema_editor):
    ProcessingNode = apps.get_model("core", "ProcessingNode")
    ProcessingNode.objects.filter(node_type="watcher").update(node_type="acquisition_agent")


def restore_watcher_nodes(apps, schema_editor):
    ProcessingNode = apps.get_model("core", "ProcessingNode")
    ProcessingNode.objects.filter(node_type="acquisition_agent").update(node_type="watcher")


class Migration(migrations.Migration):
    dependencies = [("core", "0033_qc_standard_definitions")]

    operations = [migrations.RunPython(rename_acquisition_nodes, restore_watcher_nodes)]
