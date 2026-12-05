"""Read plot data from the SQLite output of the shared HYE pipeline."""

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

from .main import main
from .query_class import QueryClass


ORGANISMS = {
    "Human": "Homo sapiens",
    "Yeast": "Saccharomyces cerevisiae",
    "Ecoli": "Escherichia coli",
}


def read_matrix_results(db_path, include_details=False):
    query = QueryClass(db_path)
    try:
        pair = query.get_run_pairs().iloc[0]
        runs = [pair["hyea_file"], pair["hyeb_file"]]
        counts = {}
        for kind in ("protein", "peptide"):
            entities = query.get_entity_sets_by_run(kind, runs)
            a, b = (entities.get(run, set()) for run in runs)
            counts.update({
                f"{kind}_hyea_count": len(a),
                f"{kind}_shared_count": len(a & b),
                f"{kind}_hyeb_count": len(b),
            })

        ratio_frame = query.get_protein_ratios()
        ratios = defaultdict(list)
        protein_ratios = []
        for row in ratio_frame.itertuples(index=False):
            if row.species in ORGANISMS and math.isfinite(row.ratio) and row.ratio > 0:
                ratios[ORGANISMS[row.species]].append(-math.log2(row.ratio))
                protein_ratios.append({
                    "species": ORGANISMS[row.species],
                    "protein_group": _string_value(getattr(row, "protein_group", None)),
                    "protein_accessions": _string_value(getattr(row, "protein_accessions", None)),
                    "genes": _string_value(getattr(row, "genes", None)),
                    "ratio": float(row.ratio),
                    "log2_ratio": float(row.log2_ratio) if math.isfinite(row.log2_ratio) else None,
                    "percent_error": _finite_float(getattr(row, "percent_error", None)),
                })

        statistic_rows = []
        statistics = {}
        for row in query.get_pair_statistics().itertuples(index=False):
            if row.species not in ORGANISMS:
                continue
            stat = {
                "species": ORGANISMS[row.species],
                "n_proteins": int(row.n_proteins),
                "min_ratio": _finite_float(row.min_ratio),
                "q1_ratio": _finite_float(row.q1_ratio),
                "median_ratio": _finite_float(row.median_ratio),
                "q3_ratio": _finite_float(row.q3_ratio),
                "max_ratio": _finite_float(row.max_ratio),
                "iqr": _finite_float(row.iqr),
                "mean_ratio": _finite_float(row.mean_ratio),
                "std_ratio": _finite_float(row.std_ratio),
                "cv_percentage": _finite_float(row.cv_percentage),
            }
            statistic_rows.append(stat)
            if stat["median_ratio"] is not None:
                statistics[stat["species"]] = stat["median_ratio"]

        placeholders = ",".join("?" for _ in runs)
        abundance_source_rows = query.conn.execute(
            f"""SELECT matrix_type, entity_id, count_id, sample_name, abundance,
                       source_matrix, attributes_json
                FROM matrix_abundance
                WHERE sample_name IN ({placeholders})""",
            runs,
        ).fetchall()
        abundance_rows = []
        for row in abundance_source_rows:
            abundance_rows.append({
                "matrix_type": str(row[0]),
                "entity_id": str(row[1]),
                "count_id": str(row[2]),
                "sample_name": str(row[3]),
                "abundance": _finite_float(row[4]),
                "source_matrix": str(row[5] or ""),
                "attributes": _json_object(row[6]),
            })

        summary = {
            "counts": counts,
            "log2_ratios": dict(ratios),
            "median_b_over_a": statistics,
        }
        if include_details:
            summary.update({
                "hyea_file": str(pair["hyea_file"]),
                "hyeb_file": str(pair["hyeb_file"]),
                "protein_ratios": protein_ratios,
                "pair_statistics": statistic_rows,
                "matrix_abundance": abundance_rows,
            })
        return summary
    finally:
        query.close()


def _finite_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _string_value(value):
    if value is None:
        return ""
    try:
        if math.isnan(value):
            return ""
    except TypeError:
        pass
    return str(value)


def _json_object(value):
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


if __name__ == "__main__":
    # The worker gives this process its own HYE_DB_PATH and input directory.
    input_dir, output_dir, result_file = sys.argv[1:]
    result = main("ingest", input_dir=input_dir, output_dir=output_dir, target_concentrations=["worklist"])
    Path(result_file).write_text(json.dumps(read_matrix_results(result["db_path"], include_details=True)), encoding="utf-8")
