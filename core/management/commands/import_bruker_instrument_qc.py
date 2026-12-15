from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import (
    AcquisitionWorklist,
    Experiment,
    LabMembership,
    Project,
    RawFile,
    RawFileStatus,
    Run,
    RunFileRole,
    RunStatus,
    Sample,
    WorklistEntry,
    WorklistStatus,
)
from ingest.bruker_qc import read_bruker_qc
from ingest.services import hash_path


class Command(BaseCommand):
    help = "Register a Bruker acquisition bundle as a general instrument QC run."

    def add_arguments(self, parser):
        parser.add_argument("--path", required=True, help="Acquisition bundle directory inside managed raw storage.")
        parser.add_argument("--original-source", default="", help="Original source path, for provenance only.")
        parser.add_argument("--project-code", default="QC-INSTRUMENT-DEMO")

    def handle(self, *args, **options):
        path = Path(options["path"]).resolve()
        storage_root = Path(settings.RAW_FILE_STORAGE_ROOT).resolve()
        if not path.is_dir() or not (path / "chromatography-data.sqlite").is_file():
            raise CommandError("Path must be a Bruker acquisition bundle with chromatography-data.sqlite.")
        if not path.is_relative_to(storage_root):
            raise CommandError("Place the acquisition bundle under RAW_FILE_STORAGE_ROOT before importing it.")

        try:
            qc_data = read_bruker_qc(path)
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        sample_metadata = self._sample_metadata(path)
        checksum, size_bytes = hash_path(path)

        lab_membership = (
            LabMembership.objects.filter(
                active=True,
                lab__active=True,
            )
            .select_related("lab", "user")
            .order_by("lab_id", "user_id")
            .first()
        )
        if not lab_membership:
            raise CommandError("No active lab membership is available for the QC demo project.")

        label = path.name
        sample_name = sample_metadata.get("sample_name") or label
        acquired_at = self._parse_datetime(sample_metadata.get("acquired_at"))
        instrument = qc_data.get("instrument") or {}
        instrument_label = sample_metadata.get("instrument_label") or instrument.get("label") or "Bruker timsTOF Ultra 2"
        instrument_key = sample_metadata.get("instrument_key") or instrument.get("key") or "bruker:timsTOF-ultra-2"
        run_metadata = {
            "instrument_name": instrument_label,
            "instrument_key": instrument_key,
            "qc_category": "instrument",
            "sample_position": sample_metadata.get("position", ""),
            "acquisition_software": qc_data.get("acquisition_software", {}),
        }
        qc_data["instrument"] = {**instrument, "key": instrument_key, "label": instrument_label}
        qc_data["sample_position"] = sample_metadata.get("position", "")
        qc_data["sample_name"] = sample_name

        with transaction.atomic():
            lab = lab_membership.lab
            project_pi = lab.pi or lab_membership.user
            project, _ = Project.objects.update_or_create(
                lab=lab,
                code=options["project_code"],
                defaults={
                    "title": "Instrument QC examples",
                    "pi": project_pi,
                    "description": "General instrument QC acquisitions with chromatogram previews.",
                    "metadata": {"demo_data": True, "qc_category": "instrument"},
                },
            )
            experiment, _ = Experiment.objects.update_or_create(
                project=project,
                name="Bruker HeLa 2 ng QC",
                defaults={"created_by": lab_membership.user, "metadata": {"qc_category": "instrument"}},
            )
            sample, _ = Sample.objects.update_or_create(
                experiment=experiment,
                name=sample_name,
                defaults={
                    "species": "Homo sapiens",
                    "matrix": "HeLa digest",
                    "metadata": {"sample_position": sample_metadata.get("position", "")},
                },
            )
            run, _ = Run.objects.update_or_create(
                sample=sample,
                run_name=label,
                defaults={
                    "status": RunStatus.ACQUIRED,
                    "file_role": RunFileRole.SAMPLE,
                    "expected_filename": label,
                    "acquisition_started_at": acquired_at,
                    "acquisition_ended_at": acquired_at,
                    "metadata": run_metadata,
                },
            )
            worklist, _ = AcquisitionWorklist.objects.update_or_create(
                experiment=experiment,
                name="HeLa 2 ng instrument QC",
                defaults={
                    "status": WorklistStatus.COMPLETE,
                    "generated_by": lab_membership.user,
                    "notes": "Single-run instrument QC example; BPC/TIC traces are read from the Bruker acquisition bundle.",
                    "metadata": {"qc_category": "instrument"},
                },
            )
            WorklistEntry.objects.update_or_create(
                worklist=worklist,
                position=1,
                defaults={
                    "run": run,
                    "file_role": RunFileRole.SAMPLE,
                    "expected_filename": label,
                    "metadata": {"qc_category": "instrument"},
                },
            )
            raw_file, _ = RawFile.objects.update_or_create(
                checksum_sha256=checksum,
                defaults={
                    "run": run,
                    "source_path": options["original_source"] or str(path),
                    "storage_path": str(path),
                    "filename": label,
                    "size_bytes": size_bytes,
                    "acquired_at": acquired_at,
                    "imported_at": timezone.now(),
                    "status": RawFileStatus.IMPORTED,
                    "file_role": RunFileRole.SAMPLE,
                    "metadata": {
                        "importer": "import_bruker_instrument_qc",
                        "instrument_qc": qc_data,
                    },
                },
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {raw_file.filename} as instrument QC: project={project.code}, run={run.id}, traces={len(qc_data['traces'])}."
            )
        )

    def _sample_metadata(self, path: Path) -> dict:
        sample_info = path / "SampleInfo.xml"
        if not sample_info.is_file():
            return {}
        try:
            root = ElementTree.parse(sample_info).getroot()
        except ElementTree.ParseError:
            return {}
        values = {}
        keys = {
            "SampleID": "sample_name",
            "Position": "position",
            "CreationDateTime": "acquired_at",
            "Instrument": "instrument_label",
            "InstrumentName": "instrument_label",
            "SerialNumber": "serial_number",
        }
        for element in root.iter():
            for source_key, target_key in keys.items():
                if element.get(source_key) and target_key not in values:
                    values[target_key] = element.get(source_key)
        if values.get("serial_number"):
            label = values.get("instrument_label") or "Bruker timsTOF Ultra 2"
            values["instrument_label"] = f"{label} ({values['serial_number']})"
        if values.get("instrument_label"):
            values["instrument_key"] = values["instrument_label"].lower().replace(" ", "_")
        return values

    def _parse_datetime(self, value: str | None):
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if timezone.is_naive(parsed):
            return timezone.make_aware(parsed)
        return parsed
