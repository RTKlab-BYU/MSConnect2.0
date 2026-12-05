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
    HyePairStatistic,
    HyeMatrixResult,
    HyeProteinRatio,
    HyeMatrixAbundance,
    HyeRunInfo,
    HyeTargetProfile,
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


def _get_run_info(entry, job, concentration):
    run = entry.run
    sample_name = run.expected_filename or run.run_name
    hye_tag = run.sample.name.strip().upper().replace("-", "")
    raw = job.raw_file
    defaults = {
        "run": run,
        "processing_job": job,
        "worklist": entry.worklist,
        "sample_name": sample_name,
        "hye_tag": hye_tag,
        "concentration": str(concentration or ""),
        "acquisition_timestamp": run.acquisition_ended_at or run.acquisition_started_at,
        "file_path": (raw.source_path or raw.storage_path) if raw else "",
        "batch_label": entry.worklist.name,
    }
    info = HyeRunInfo.objects.filter(run=run).first() or HyeRunInfo.objects.filter(
        sample_name=sample_name, hye_tag=hye_tag
    ).first()
    if info:
        for name, value in defaults.items():
            setattr(info, name, value)
        info.source_key = f"msconnect-run:{run.pk}"
        info.save()
        return info
    info, _ = HyeRunInfo.objects.update_or_create(
        source_key=f"msconnect-run:{run.pk}", defaults=defaults
    )
    return info


def publish_ready_pairs():
    entries = WorklistEntry.objects.filter(
        Q(file_role__in=(RunFileRole.HYE, RunFileRole.QC)) | Q(qc_program=QcProgram.HYE),
        is_active=True,
    ).exclude(hye_pair_label="").select_related("run__sample", "worklist")
    pairs = [
        (members["HYE-A"][0], members["HYE-B"][0])
        for members in group_worklist_pairs(entries).values()
        if is_complete_pair(members)
    ]
    run_ids = {entry.run_id for pair in pairs for entry in pair}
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
    for a_entry, b_entry in pairs:
        a_job, b_job = jobs_by_run.get(a_entry.run_id), jobs_by_run.get(b_entry.run_id)
        if not a_job or not b_job:
            continue
        if any(set(paths[job.pk]) != {"pg", "pr"} for job in (a_job, b_job)):
            continue
        sources = {a_job.pk: a_job.finished_at, b_job.pk: b_job.finished_at}
        concentration = (
            a_entry.hye_concentration
            or a_entry.run.hye_concentration
            or (a_entry.metadata or {}).get("concentration")
            or (a_entry.run.metadata or {}).get("concentration")
            or (a_entry.run.sample.metadata or {}).get("concentration")
            or b_entry.hye_concentration
            or b_entry.run.hye_concentration
            or (b_entry.metadata or {}).get("concentration")
            or (b_entry.run.metadata or {}).get("concentration")
            or (b_entry.run.sample.metadata or {}).get("concentration")
            or ""
        )
        profile_snapshot = (a_entry.worklist.metadata or {}).get("hye_target_profile") or {}
        target_profile = None
        if profile_snapshot.get("name") and profile_snapshot.get("version"):
            target_profile = HyeTargetProfile.objects.filter(
                name=profile_snapshot["name"], version=profile_snapshot["version"]
            ).first()
        if target_profile is None:
            target_profile = HyeTargetProfile.objects.filter(active=True).order_by("name", "-created_at").first()
        if not profile_snapshot and target_profile:
            profile_snapshot = {
                "name": target_profile.name,
                "version": target_profile.version,
                "targets": target_profile.targets,
            }

        existing = HyeMatrixResult.objects.filter(
            a_job=a_job,
            b_job=b_job,
            a_finished_at=a_job.finished_at,
            b_finished_at=b_job.finished_at,
            calculation_version=2,
        ).first()
        if existing:
            updates = {
                "pair_label": a_entry.hye_pair_label.strip(),
                "concentration": str(concentration or ""),
                "acquisition_order": min(a_entry.position, b_entry.position),
                "target_profile": target_profile,
                "target_profile_snapshot": profile_snapshot,
            }
            if any(getattr(existing, key) != value for key, value in updates.items()):
                HyeMatrixResult.objects.filter(pk=existing.pk).update(**updates)
            continue
        try:
            calculated = _analyze_pair(a_job, b_job, paths)
            summary = {key: calculated[key] for key in ("counts", "log2_ratios", "median_b_over_a")}
            with transaction.atomic():
                current = dict(
                    ProcessingJob.objects.select_for_update()
                    .filter(pk__in=sources, status=ProcessingStatus.COMPLETE)
                    .order_by("pk")
                    .values_list("pk", "finished_at")
                )
                if current == sources:
                    a_run_info = _get_run_info(a_entry, a_job, concentration)
                    b_run_info = _get_run_info(b_entry, b_job, concentration)
                    pair_result = HyeMatrixResult.objects.filter(a_job=a_job, b_job=b_job).first()
                    if pair_result is None:
                        pair_result = HyeMatrixResult.objects.filter(
                            a_run_info=a_run_info, b_run_info=b_run_info
                        ).first()
                    if pair_result is None:
                        pair_result = HyeMatrixResult()
                    pair_result.a_job = a_job
                    pair_result.b_job = b_job
                    pair_result.a_run_info = a_run_info
                    pair_result.b_run_info = b_run_info
                    pair_result.source_key = f"msconnect-pair:{a_job.pk}:{b_job.pk}"
                    pair_result.a_finished_at = a_job.finished_at
                    pair_result.b_finished_at = b_job.finished_at
                    pair_result.pair_label = a_entry.hye_pair_label.strip()
                    pair_result.concentration = str(concentration or "")
                    pair_result.acquisition_order = min(a_entry.position, b_entry.position)
                    pair_result.calculation_version = 2
                    pair_result.target_profile = target_profile
                    pair_result.target_profile_snapshot = profile_snapshot
                    pair_result.result = summary
                    pair_result.save()
                    HyeProteinRatio.objects.filter(result=pair_result).delete()
                    HyePairStatistic.objects.filter(result=pair_result).delete()
                    HyeProteinRatio.objects.bulk_create(
                        [
                            HyeProteinRatio(
                                result=pair_result,
                                row_number=index,
                                species=row["species"],
                                protein_group=row.get("protein_group", ""),
                                protein_accessions=row.get("protein_accessions", ""),
                                genes=row.get("genes", ""),
                                ratio=row["ratio"],
                                log2_ratio=row.get("log2_ratio"),
                                percent_error=row.get("percent_error"),
                            )
                            for index, row in enumerate(calculated.get("protein_ratios", []), start=1)
                        ],
                        batch_size=1000,
                    )
                    HyePairStatistic.objects.bulk_create(
                        [
                            HyePairStatistic(result=pair_result, **row)
                            for row in calculated.get("pair_statistics", [])
                        ],
                        batch_size=1000,
                    )
                    HyeMatrixAbundance.objects.filter(
                        Q(job__in=(a_job, b_job)) | Q(run_info__in=(a_run_info, b_run_info))
                    ).delete()
                    matrix_rows = []
                    source_to_run = {
                        calculated["hyea_file"]: (a_job, a_run_info),
                        calculated["hyeb_file"]: (b_job, b_run_info),
                    }
                    for row in calculated.get("matrix_abundance", []):
                        source = source_to_run.get(row["sample_name"])
                        if source is None:
                            continue
                        source_job, source_run = source
                        matrix_rows.append(
                            HyeMatrixAbundance(
                                job=source_job,
                                run_info=source_run,
                                matrix_type=row["matrix_type"],
                                entity_id=row["entity_id"],
                                count_id=row["count_id"],
                                abundance=row.get("abundance"),
                                source_matrix=row.get("source_matrix", ""),
                                attributes=row.get("attributes") or {},
                            )
                        )
                    HyeMatrixAbundance.objects.bulk_create(matrix_rows, batch_size=1000)
                    published += 1
        except (OSError, ValueError, RuntimeError) as exc:
            logger.warning("HYE matrix analysis failed for jobs %s/%s: %s", a_job.pk, b_job.pk, exc)
            failed += 1
    return published, failed
