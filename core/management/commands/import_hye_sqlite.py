import hashlib
import json
import math
import sqlite3
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from capabilities.hye import config
from core.models import (
    HyeMatrixAbundance,
    HyeMatrixResult,
    HyePairStatistic,
    HyeProteinRatio,
    HyeRunInfo,
    HyeTargetProfile,
    ProcessingJob,
    ProcessingStatus,
    Run,
)


SPECIES_NAMES = {
    "Human": "Homo sapiens",
    "Yeast": "Saccharomyces cerevisiae",
    "Ecoli": "Escherichia coli",
}


def _finite(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _run_key(value):
    name = str(value or "").replace("\\", "/").rsplit("/", 1)[-1].strip().casefold()
    return name.rsplit(".", 1)[0] if "." in name else name


def _json_object(value):
    try:
        result = json.loads(value) if value else {}
    except (TypeError, json.JSONDecodeError):
        return {}
    return result if isinstance(result, dict) else {}


class Command(BaseCommand):
    help = "Import HYE run and calculation rows from the standalone SQLite database into MSConnect."

    def add_arguments(self, parser):
        parser.add_argument("--db", default=config.DB_PATH, help="Path to the standalone HYE SQLite database.")

    def handle(self, *args, **options):
        path = Path(options["db"]).expanduser().resolve()
        if not path.is_file():
            raise CommandError(f"HYE SQLite database does not exist: {path}")
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            present = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"run_info", "run_pairs", "protein_ratios", "pair_statistics", "matrix_abundance"}
            if missing := required - present:
                raise CommandError(f"HYE SQLite database is missing tables: {', '.join(sorted(missing))}")
            run_infos = self._import_run_info(connection, path)
            pair_count, ratio_count, statistic_count = self._import_pairs(connection, path, run_infos)
            abundance_count = self._import_abundances(connection, run_infos)
        finally:
            connection.close()

        self.stdout.write(self.style.SUCCESS(
            f"Imported HYE data into MSConnect: {len(run_infos)} runs, {pair_count} pairs, "
            f"{ratio_count} protein ratios, {statistic_count} pair statistics, "
            f"{abundance_count} matrix values."
        ))

    def _run_lookup(self):
        lookup = {}
        for run in Run.objects.select_related("sample").prefetch_related("raw_files"):
            names = [run.run_name, run.expected_filename]
            names.extend(raw.filename for raw in run.raw_files.all())
            names.extend(raw.source_path for raw in run.raw_files.all())
            for value in names:
                key = _run_key(value)
                if key:
                    lookup.setdefault(key, []).append(run)
        return lookup

    def _import_run_info(self, connection, path):
        path_key = hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:20]
        run_lookup = self._run_lookup()
        rows = connection.execute("SELECT * FROM run_info ORDER BY run_id").fetchall()
        imported = {}
        for row in rows:
            sample_name = str(row["sample_name"])
            hye_tag = str(row["hye_tag"]).upper().replace("-", "")
            candidates = run_lookup.get(_run_key(sample_name), [])
            linked_run = next(
                (run for run in candidates if run.sample.name.strip().upper().replace("-", "") == hye_tag),
                None,
            )
            job = None
            worklist = None
            if linked_run:
                job = ProcessingJob.objects.filter(run=linked_run, status=ProcessingStatus.COMPLETE).order_by("-finished_at", "-id").first()
                worklist = getattr(getattr(linked_run, "worklist_entry", None), "worklist", None)
            source_key = f"sqlite:{path_key}:run:{row['run_id']}"
            info = HyeRunInfo.objects.filter(run=linked_run).first() if linked_run else None
            if info is None:
                info = HyeRunInfo.objects.filter(sample_name=sample_name, hye_tag=hye_tag).first()
            defaults = {
                "run": linked_run,
                "processing_job": job,
                "worklist": worklist,
                "sample_name": sample_name,
                "hye_tag": hye_tag,
                "concentration": str(row["concentration"] or ""),
                "acquisition_timestamp": row["acquisition_timestamp"],
                "file_path": str(row["file_path"] or ""),
                "batch_label": "Standalone HYE import",
                "metadata": {"legacy_run_id": row["run_id"], "legacy_created_date": row["created_date"]},
            }
            if info:
                for field, value in defaults.items():
                    setattr(info, field, value)
                if not info.source_key.startswith("msconnect-run:"):
                    info.source_key = source_key
                info.save()
            else:
                info = HyeRunInfo.objects.create(source_key=source_key, **defaults)
            imported[sample_name] = info
        return imported

    def _import_pairs(self, connection, path, run_infos):
        path_key = hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:20]
        default_profile = HyeTargetProfile.objects.filter(name="HYE Standard", active=True).order_by("-created_at").first()
        pair_rows = connection.execute("SELECT * FROM run_pairs ORDER BY acquisition_order, pair_id").fetchall()
        result_count = ratio_count = statistic_count = 0
        for pair in pair_rows:
            a_info = run_infos.get(pair["hyea_file"])
            b_info = run_infos.get(pair["hyeb_file"])
            if not a_info or not b_info:
                self.stderr.write(self.style.WARNING(f"Skipped HYE pair {pair['pair_id']}: missing A or B run metadata."))
                continue
            pair_key = f"sqlite:{path_key}:pair:{pair['pair_id']}"
            counts = self._counts(connection, pair["hyea_file"], pair["hyeb_file"])
            ratio_rows = connection.execute(
                "SELECT species, protein_group, protein_accessions, genes, ratio, log2_ratio "
                "FROM protein_ratios WHERE pair_id=? ORDER BY ratio_id",
                (pair["pair_id"],),
            ).fetchall()
            statistic_rows = connection.execute(
                "SELECT species, n_proteins, min_ratio, q1_ratio, median_ratio, q3_ratio, max_ratio, "
                "iqr, mean_ratio, std_ratio, cv_percentage FROM pair_statistics WHERE pair_id=? ORDER BY species",
                (pair["pair_id"],),
            ).fetchall()
            log2_by_species = {}
            medians = {}
            for ratio in ratio_rows:
                species = SPECIES_NAMES.get(ratio["species"], ratio["species"])
                value = _finite(ratio["ratio"])
                if value is not None and value > 0:
                    log2_by_species.setdefault(species, []).append(-math.log2(value))
            for stat in statistic_rows:
                species = SPECIES_NAMES.get(stat["species"], stat["species"])
                median = _finite(stat["median_ratio"])
                if median is not None:
                    medians[species] = median
            summary = {"counts": counts, "log2_ratios": log2_by_species, "median_b_over_a": medians}
            job_a = a_info.processing_job
            job_b = b_info.processing_job
            if not job_a or not job_b:
                job_a = job_b = None
            existing = HyeMatrixResult.objects.filter(source_key=pair_key).first()
            if existing is None:
                existing = HyeMatrixResult.objects.filter(a_run_info=a_info, b_run_info=b_info).first()
            if existing is None and job_a and job_b:
                existing = HyeMatrixResult.objects.filter(a_job=job_a, b_job=job_b).first()
            a_timestamp = a_info.acquisition_timestamp or (job_a.finished_at if job_a else None)
            b_timestamp = b_info.acquisition_timestamp or (job_b.finished_at if job_b else None)
            profile_snapshot = {}
            if default_profile:
                profile_snapshot = {
                    "name": default_profile.name,
                    "version": default_profile.version,
                    "targets": default_profile.targets,
                }
            defaults = {
                "a_job": job_a,
                "b_job": job_b,
                "a_run_info": a_info,
                "b_run_info": b_info,
                "a_finished_at": a_timestamp,
                "b_finished_at": b_timestamp,
                "source_key": pair_key,
                "legacy_pair_id": str(pair["pair_id"]),
                "pair_label": str(pair["pair_id"]),
                "concentration": str(pair["concentration"] or ""),
                "acquisition_order": pair["acquisition_order"],
                "calculation_version": 2,
                "target_profile": default_profile,
                "target_profile_snapshot": profile_snapshot,
                "result": summary,
            }
            with transaction.atomic():
                if existing:
                    for field, value in defaults.items():
                        setattr(existing, field, value)
                    existing.save()
                    result = existing
                else:
                    result = HyeMatrixResult.objects.create(**defaults)
                HyeProteinRatio.objects.filter(result=result).delete()
                HyePairStatistic.objects.filter(result=result).delete()
                HyeProteinRatio.objects.bulk_create(
                    [
                        HyeProteinRatio(
                            result=result,
                            row_number=index,
                            species=SPECIES_NAMES.get(ratio["species"], ratio["species"]),
                            protein_group=str(ratio["protein_group"] or ""),
                            protein_accessions=str(ratio["protein_accessions"] or ""),
                            genes=str(ratio["genes"] or ""),
                            ratio=_finite(ratio["ratio"]),
                            log2_ratio=_finite(ratio["log2_ratio"]),
                        )
                        for index, ratio in enumerate(ratio_rows, start=1)
                        if _finite(ratio["ratio"]) is not None
                    ],
                    batch_size=1000,
                )
                HyePairStatistic.objects.bulk_create(
                    [
                        HyePairStatistic(
                            result=result,
                            species=SPECIES_NAMES.get(stat["species"], stat["species"]),
                            n_proteins=int(stat["n_proteins"]),
                            min_ratio=_finite(stat["min_ratio"]),
                            q1_ratio=_finite(stat["q1_ratio"]),
                            median_ratio=_finite(stat["median_ratio"]),
                            q3_ratio=_finite(stat["q3_ratio"]),
                            max_ratio=_finite(stat["max_ratio"]),
                            iqr=_finite(stat["iqr"]),
                            mean_ratio=_finite(stat["mean_ratio"]),
                            std_ratio=_finite(stat["std_ratio"]),
                            cv_percentage=_finite(stat["cv_percentage"]),
                        )
                        for stat in statistic_rows
                    ],
                    batch_size=1000,
                )
            result_count += 1
            ratio_count += len(ratio_rows)
            statistic_count += len(statistic_rows)
        return result_count, ratio_count, statistic_count

    @staticmethod
    def _counts(connection, a_name, b_name):
        samples = (a_name, b_name)
        placeholders = ",".join("?" for _ in samples)
        by_run = {name: {} for name in samples}
        for matrix_type, sample_name, count_id in connection.execute(
            f"SELECT matrix_type, sample_name, count_id FROM matrix_abundance "
            f"WHERE abundance > 0 AND sample_name IN ({placeholders}) GROUP BY matrix_type, sample_name, count_id",
            samples,
        ):
            by_run[sample_name].setdefault(matrix_type, set()).add(str(count_id))
        counts = {}
        for kind in ("protein", "peptide"):
            a = by_run[a_name].get(kind, set())
            b = by_run[b_name].get(kind, set())
            counts.update({
                f"{kind}_hyea_count": len(a),
                f"{kind}_shared_count": len(a & b),
                f"{kind}_hyeb_count": len(b),
            })
        return counts

    def _import_abundances(self, connection, run_infos):
        imported = 0
        for sample_name, info in run_infos.items():
            HyeMatrixAbundance.objects.filter(run_info=info, job__isnull=True).delete()
            cursor = connection.execute(
                "SELECT matrix_type, entity_id, count_id, abundance, source_matrix, attributes_json "
                "FROM matrix_abundance WHERE sample_name=?",
                (sample_name,),
            )
            while rows := cursor.fetchmany(2000):
                objects = [
                    HyeMatrixAbundance(
                        run_info=info,
                        matrix_type=row[0],
                        entity_id=str(row[1]),
                        count_id=str(row[2]),
                        abundance=_finite(row[3]),
                        source_matrix=str(row[4] or ""),
                        attributes=_json_object(row[5]),
                    )
                    for row in rows
                ]
                HyeMatrixAbundance.objects.bulk_create(objects, batch_size=2000)
                imported += len(objects)
        return imported
