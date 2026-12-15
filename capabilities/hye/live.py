"""Find newly completed HYE pairs and publish their matrix results."""

import csv
import json
import logging
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q

from core.models import (
    AcquisitionWorklist,
    HyeMatrixResult,
    ProcessingJob,
    ProcessingJobArtifact,
    ProcessingStatus,
    QcProgram,
    RunFileRole,
    WorklistEntry,
)
from core.processing.diann import DIA_NN_MATRIX_FILENAME

from .worklists import group_worklist_pairs, is_complete_pair

logger = logging.getLogger(__name__)
ACQUISITION_SUFFIXES = {".raw", ".d", ".mzml", ".mzmlb", ".mzxml", ".wiff"}


def matrix_artifacts():
    return ProcessingJobArtifact.objects.filter(
        Q(path__icontains=".pg_matrix") | Q(path__icontains=".pr_matrix"),
        Q(job__started_at__isnull=True) | Q(updated_at__gte=F("job__started_at")),
        retained=True,
        path__iendswith=".tsv",
    )


def _run_column_key(value):
    name = PureWindowsPath(value.strip()).name
    suffix = Path(name).suffix
    return (name[:-len(suffix)] if suffix.lower() in ACQUISITION_SUFFIXES else name).casefold()


def _stage_matrix(source, destination, job, alias):
    results_root = Path(settings.RESULTS_ROOT).resolve()
    source = source.resolve()
    if not source.is_relative_to(results_root):
        raise ValueError(f"Matrix is outside RESULTS_ROOT: {source}")

    raw = job.raw_file
    names = {raw.filename, raw.storage_path, *raw.derivatives.values_list("path", flat=True)}
    run_keys = {_run_column_key(name) for name in names if name}
    with source.open(encoding="utf-8-sig", newline="") as input_file:
        header = next(csv.reader(input_file, delimiter="\t"), [])
        columns = [index for index, value in enumerate(header) if _run_column_key(value) in run_keys]
        if len(columns) != 1:
            raise ValueError(f"Expected one matrix column for {raw.filename} in {source.name}; found {len(columns)}")

        # The standalone reader expects a single abundance column ending in .raw.
        # Keep all annotations and the selected quantity column from the original export.
        selected = columns[0]
        acquisition_columns = {
            index for index, value in enumerate(header)
            if Path(PureWindowsPath(value).name).suffix.lower() in ACQUISITION_SUFFIXES
        }
        keep = [index for index in range(len(header)) if index == selected or index not in acquisition_columns]
        header[selected] = alias
        with destination.open("w", encoding="utf-8", newline="") as output_file:
            writer = csv.writer(output_file, delimiter="\t")
            writer.writerow([header[index] for index in keep])
            for row in csv.reader(input_file, delimiter="\t"):
                if row:
                    writer.writerow([row[index] if index < len(row) else "" for index in keep])


def _analyze_pair(a_job, b_job, artifacts):
    with TemporaryDirectory(prefix="msconnect-hye-") as temporary:
        root = Path(temporary)
        output = root / "output"
        with (root / "HYE_Metadata.txt").open("w", encoding="utf-8", newline="") as handle:
            metadata = csv.writer(handle, delimiter="\t")
            metadata.writerow(("Name", "MatrixRun"))
            # The worklist has already paired these two runs. A common label
            # lets the standalone pipeline ingest them without inferring dates or loads.
            for mix, job in (("A", a_job), ("B", b_job)):
                alias = f"hye-{mix}.raw"
                metadata.writerow((f"HYE_{mix}_worklist_rep1.raw", alias))
                for kind, paths in artifacts[job.pk].items():
                    if len(paths) != 1:
                        raise ValueError(f"Job {job.pk} has multiple {kind} matrix outputs")
                    _stage_matrix(next(iter(paths)), root / f"{mix}.{kind}_matrix.tsv", job, alias)

        result_file = root / "results.json"
        worker = subprocess.run(
            [sys.executable, "-m", "capabilities.hye.matrix_results", str(root), str(output), str(result_file)],
            cwd=settings.BASE_DIR,
            env={**os.environ, "HYE_DB_PATH": str(output / "protein_analysis.db")},
            capture_output=True,
            text=True,
        )
        if worker.returncode:
            raise RuntimeError(worker.stderr.strip() or worker.stdout.strip())
        return json.loads(result_file.read_text(encoding="utf-8"))


def publish_ready_pairs():
    entries = WorklistEntry.objects.filter(
        Q(file_role__in=(RunFileRole.HYE, RunFileRole.QC))
        | Q(qc_program=QcProgram.HYE)
        | Q(qc_standard__analysis_type="hye_ratio"),
        is_active=True,
    ).exclude(hye_pair_label="").select_related("run__sample", "qc_standard")
    worklist_ids = set(entries.values_list("worklist_id", flat=True))
    worklists = {
        row.id: row
        for row in AcquisitionWorklist.objects.filter(id__in=worklist_ids).select_related("experiment")
    }
    pairs = []
    for (worklist_id, label), members in group_worklist_pairs(entries).items():
        if not is_complete_pair(members):
            continue
        a_entry, b_entry = members["HYE-A"][0], members["HYE-B"][0]
        standard = a_entry.qc_standard or b_entry.qc_standard
        worklist = worklists.get(worklist_id)
        if not worklist:
            continue
        target_profile = (worklist.metadata or {}).get("hye_target_profile") or {}
        if not target_profile.get("targets") and standard:
            criteria = standard.acceptance_criteria or {}
            targets = criteria.get("targets") or criteria.get("organism_targets")
            if targets:
                target_profile = {
                    "id": standard.id,
                    "name": standard.name,
                    "version": standard.version,
                    "targets": targets,
                }
        pairs.append({
            "worklist_id": worklist_id,
            "experiment_id": worklist.experiment_id,
            "pair_label": label,
            "a_run_id": a_entry.run_id,
            "b_run_id": b_entry.run_id,
            "qc_standard_snapshot": standard.snapshot() if standard else {},
            "target_profile_snapshot": target_profile,
        })
    run_ids = {pair[key] for pair in pairs for key in ("a_run_id", "b_run_id")}
    jobs = (
        ProcessingJob.objects.filter(
            status=ProcessingStatus.COMPLETE,
            finished_at__isnull=False,
            run_id__in=run_ids,
            pk__in=matrix_artifacts().values("job_id"),
        )
        .select_related("raw_file")
        .order_by("-finished_at", "-pk")
    )
    jobs_by_run = {}
    for job in jobs:
        if (job.metadata or {}).get("job_kind") != "experiment_rollup":
            jobs_by_run.setdefault(job.run_id, job)

    paths = defaultdict(lambda: defaultdict(set))
    job_ids = [job.pk for job in jobs_by_run.values()]
    for job_id, path in matrix_artifacts().filter(job_id__in=job_ids).values_list("job_id", "path"):
        match = DIA_NN_MATRIX_FILENAME.search(Path(path).name)
        if match:
            paths[job_id][match[1].lower()].add(Path(path))

    published = failed = 0
    for pair in pairs:
        a_run_id, b_run_id = pair["a_run_id"], pair["b_run_id"]
        a_job, b_job = jobs_by_run.get(a_run_id), jobs_by_run.get(b_run_id)
        if not a_job or not b_job:
            continue
        if any(set(paths[job.pk]) != {"pg", "pr"} for job in (a_job, b_job)):
            continue
        sources = {a_job.pk: a_job.finished_at, b_job.pk: b_job.finished_at}
        existing = HyeMatrixResult.objects.filter(
            a_job=a_job, b_job=b_job, a_finished_at=a_job.finished_at, b_finished_at=b_job.finished_at
        ).first()
        if existing:
            snapshot_values = {
                "experiment_id": pair["experiment_id"],
                "worklist_id": pair["worklist_id"],
                "pair_label": pair["pair_label"],
                "qc_standard_snapshot": pair["qc_standard_snapshot"],
                "target_profile_snapshot": pair["target_profile_snapshot"],
            }
            changed = [field for field, value in snapshot_values.items() if getattr(existing, field) != value]
            if changed:
                for field, value in snapshot_values.items():
                    setattr(existing, field, value)
                existing.save(update_fields=[*snapshot_values, "updated_at"])
            continue
        try:
            result = _analyze_pair(a_job, b_job, paths)
            with transaction.atomic():
                current = dict(
                    ProcessingJob.objects.select_for_update()
                    .filter(pk__in=sources, status=ProcessingStatus.COMPLETE)
                    .order_by("pk")
                    .values_list("pk", "finished_at")
                )
                if current == sources:
                    HyeMatrixResult.objects.update_or_create(
                        a_job=a_job,
                        b_job=b_job,
                        defaults={
                            "experiment_id": pair["experiment_id"],
                            "worklist_id": pair["worklist_id"],
                            "pair_label": pair["pair_label"],
                            "qc_standard_snapshot": pair["qc_standard_snapshot"],
                            "target_profile_snapshot": pair["target_profile_snapshot"],
                            "a_finished_at": a_job.finished_at,
                            "b_finished_at": b_job.finished_at,
                            "result": result,
                        },
                    )
                    published += 1
        except (OSError, ValueError, RuntimeError) as exc:
            logger.warning("HYE matrix analysis failed for jobs %s/%s: %s", a_job.pk, b_job.pk, exc)
            failed += 1
    return published, failed
