"""Read-only adapter for the SQLite database produced by Desktop/HYE."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path


IDEAL_RATIOS = {"Human": 1.0, "Yeast": 2.0, "Ecoli": 0.25}


def database_path() -> Path | None:
    configured = os.environ.get("HYE_DB_PATH")
    if configured:
        return Path(configured).expanduser()
    output_dir = os.environ.get("HYE_OUTPUT_DIR")
    if output_dir:
        return Path(output_dir).expanduser() / "protein_analysis.db"
    base_dir = os.environ.get("HYE_BASE_DIR")
    if base_dir:
        return Path(base_dir).expanduser() / "HYE" / "protein_analysis_results" / "protein_analysis.db"
    return None


def get_run_history(*, start="", end="", time_from="", time_to="", tag="", concentration="", search=""):
    path = database_path()
    if path is None:
        return {"configured": False, "database_path": "", "summary": _summary([]), "runs": [], "concentrations": []}
    if not path.is_file():
        return {"configured": True, "database_path": str(path), "summary": _summary([]), "runs": [], "concentrations": []}

    try:
        connection = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "run_info" not in tables:
                return {"configured": True, "database_path": str(path), "summary": _summary([]), "runs": [], "concentrations": []}
            run_rows = _query_runs(connection, tables, start, end, time_from, time_to, tag, concentration, search)
            concentrations = [row[0] for row in connection.execute(
                "SELECT DISTINCT concentration FROM run_info WHERE concentration IS NOT NULL AND concentration != '' ORDER BY concentration"
            )]
            return {
                "configured": True,
                "database_path": str(path),
                "summary": _summary(run_rows),
                "runs": run_rows,
                "concentrations": concentrations,
            }
        finally:
            connection.close()
    except sqlite3.Error as exc:
        return {
            "configured": True,
            "database_path": str(path),
            "summary": _summary([]),
            "runs": [],
            "concentrations": [],
            "error": f"Could not read the HYE analysis database: {exc}",
        }


def _query_runs(connection, tables, start, end, time_from, time_to, tag, concentration, search):
    conditions = []
    params = []
    if start:
        conditions.append("date(ri.acquisition_timestamp) >= date(?)")
        params.append(start)
    if end:
        conditions.append("date(ri.acquisition_timestamp) <= date(?)")
        params.append(end)
    if time_from:
        conditions.append("time(ri.acquisition_timestamp) >= time(?)")
        params.append(time_from)
    if time_to:
        conditions.append("time(ri.acquisition_timestamp) <= time(?)")
        params.append(time_to)
    if tag:
        conditions.append("upper(ri.hye_tag) = upper(?)")
        params.append(tag)
    if concentration:
        conditions.append("ri.concentration = ?")
        params.append(concentration)
    if search:
        conditions.append("(ri.sample_name LIKE ? OR ri.file_path LIKE ? OR ri.concentration LIKE ?)")
        params.extend([f"%{search}%"] * 3)
    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    pair_join = """
        LEFT JOIN run_pairs rp ON (rp.hyea_file = ri.sample_name OR rp.hyeb_file = ri.sample_name)
    """ if "run_pairs" in tables else ""
    pair_fields = ", rp.pair_id, rp.hyea_file, rp.hyeb_file, rp.acquisition_order" if pair_join else ", NULL AS pair_id, NULL AS hyea_file, NULL AS hyeb_file, NULL AS acquisition_order"
    rows = connection.execute(
        f"""SELECT ri.run_id, ri.sample_name, ri.hye_tag, ri.concentration, ri.acquisition_timestamp,
                   ri.file_path{pair_fields}
            FROM run_info ri {pair_join} {where_clause}
            ORDER BY ri.acquisition_timestamp DESC, ri.run_id DESC""",
        params,
    ).fetchall()

    stats_map = {}
    if "pair_statistics" in tables:
        pair_ids = sorted({row["pair_id"] for row in rows if row["pair_id"]})
        if pair_ids:
            placeholders = ",".join("?" for _ in pair_ids)
            for stat in connection.execute(
                f"SELECT pair_id, species, n_proteins, median_ratio, mean_ratio, cv_percentage FROM pair_statistics WHERE pair_id IN ({placeholders})",
                pair_ids,
            ):
                stats_map.setdefault(stat["pair_id"], []).append(dict(stat))

    result = []
    for row in rows:
        stats = stats_map.get(row["pair_id"], []) if row["pair_id"] else []
        ratio_metrics = []
        for stat in stats:
            ideal = IDEAL_RATIOS.get(stat["species"])
            observed = stat["median_ratio"]
            relative_error = abs(observed - ideal) / ideal if observed is not None and ideal else None
            ratio_metrics.append({**stat, "ideal_ratio": ideal, "relative_error": relative_error})
        known_errors = [metric["relative_error"] for metric in ratio_metrics if metric["relative_error"] is not None]
        worst_error = max(known_errors) if known_errors else None
        if worst_error is None:
            health_status = "incomplete"
        elif worst_error <= 0.2:
            health_status = "pass"
        elif worst_error <= 0.5:
            health_status = "warning"
        else:
            health_status = "failed"
        result.append({
            "run_id": row["run_id"], "sample_name": row["sample_name"], "hye_tag": row["hye_tag"],
            "concentration": row["concentration"], "acquisition_timestamp": row["acquisition_timestamp"],
            "file_path": row["file_path"], "pair_id": row["pair_id"], "pair_order": row["acquisition_order"],
            "hyea_file": row["hyea_file"], "hyeb_file": row["hyeb_file"], "health_status": health_status,
            "health_score": round(max(0, 100 * (1 - worst_error)), 1) if worst_error is not None else None,
            "worst_relative_error": round(worst_error, 4) if worst_error is not None else None,
            "metrics": ratio_metrics,
        })
    return result


def _summary(runs):
    pairs = {}
    for run in runs:
        if run.get("pair_id"):
            pairs.setdefault(run["pair_id"], []).append(run)
    statuses = [run["health_status"] for run in runs]
    scores = [run["health_score"] for run in runs if run.get("health_score") is not None]
    return {
        "run_count": len(runs),
        "pair_count": len(pairs),
        "complete_pair_count": sum(1 for members in pairs.values() if {item["hye_tag"].upper() for item in members} >= {"HYEA", "HYEB"}),
        "healthy_run_count": statuses.count("pass"),
        "warning_run_count": statuses.count("warning"),
        "failed_run_count": statuses.count("failed"),
        "incomplete_run_count": statuses.count("incomplete"),
        "average_health_score": round(sum(scores) / len(scores), 1) if scores else None,
        "latest_acquisition": max((run["acquisition_timestamp"] for run in runs if run.get("acquisition_timestamp")), default=None),
    }
