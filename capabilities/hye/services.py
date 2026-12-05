"""Read HYE run history and saved metrics from MSConnect's permanent tables."""

from django.db.models import Q

from core.models import HyeMatrixResult, HyeRunInfo


IDEAL_RATIOS = {"Human": 1.0, "Yeast": 2.0, "Ecoli": 0.25}
SPECIES_LABELS = {
    "Homo sapiens": "Human",
    "Saccharomyces cerevisiae": "Yeast",
    "Escherichia coli": "Ecoli",
}


def get_run_history(*, start="", end="", time_from="", time_to="", tag="", concentration="", search="", project_ids=None):
    runs = HyeRunInfo.objects.all().select_related("run__sample__experiment__project")
    if project_ids is not None:
        if not project_ids:
            runs = runs.filter(run__isnull=True)
        else:
            runs = runs.filter(Q(run__isnull=True) | Q(run__sample__experiment__project_id__in=project_ids))

    results = HyeMatrixResult.objects.select_related("a_run_info", "b_run_info").prefetch_related("pair_statistics")
    pair_by_run = {}
    for result in results:
        if result.a_run_info_id and result.b_run_info_id:
            pair_by_run[result.a_run_info_id] = (result, result.a_run_info, result.b_run_info)
            pair_by_run[result.b_run_info_id] = (result, result.a_run_info, result.b_run_info)

    rows = []
    concentrations = set()
    for run in runs.order_by("-acquisition_timestamp", "-id"):
        sample_name = run.sample_name
        hye_tag = run.hye_tag.upper().replace("-", "")
        if hye_tag not in {"HYEA", "HYEB"}:
            continue
        acquired = run.acquisition_timestamp
        acquired_date = acquired.date().isoformat() if acquired else ""
        acquired_time = acquired.strftime("%H:%M") if acquired else ""
        if start and (not acquired_date or acquired_date < start):
            continue
        if end and (not acquired_date or acquired_date > end):
            continue
        if time_from and (not acquired_time or acquired_time < time_from):
            continue
        if time_to and (not acquired_time or acquired_time > time_to):
            continue
        if tag and hye_tag != tag:
            continue

        run_concentration = (
            run.concentration
            or (run.run.hye_concentration if run.run_id else "")
            or ((run.run.metadata or {}).get("concentration") if run.run_id else "")
            or ((run.run.sample.metadata or {}).get("concentration") if run.run_id else "")
            or ""
        )
        if concentration and run_concentration != concentration:
            continue
        file_path = run.file_path
        run_name = run.run.run_name if run.run_id else run.sample_name
        if search and search.casefold() not in " ".join((run_name, run.sample_name, file_path, run_concentration)).casefold():
            continue

        linked = pair_by_run.get(run.id)
        result, a_run, b_run = linked if linked else (None, None, None)
        metrics = []
        worst_error = None
        if result:
            for stat in result.pair_statistics.all():
                species = SPECIES_LABELS.get(stat.species, stat.species)
                ideal = IDEAL_RATIOS.get(species)
                error = abs(stat.median_ratio - ideal) / ideal if ideal else None
                if error is not None:
                    worst_error = max(worst_error or 0, error)
                metrics.append({
                    "species": species,
                    "n_proteins": stat.n_proteins,
                    "median_ratio": stat.median_ratio,
                    "mean_ratio": stat.mean_ratio,
                    "cv_percentage": stat.cv_percentage,
                    "ideal_ratio": ideal,
                    "relative_error": error,
                })
        if worst_error is None:
            health_status = "incomplete"
        elif worst_error <= 0.2:
            health_status = "pass"
        elif worst_error <= 0.5:
            health_status = "warning"
        else:
            health_status = "failed"

        if run_concentration:
            concentrations.add(str(run_concentration))
        rows.append({
            "run_id": run.id,
            "sample_name": run_name,
            "hye_tag": hye_tag,
            "concentration": str(run_concentration),
            "acquisition_timestamp": acquired.isoformat() if acquired else None,
            "file_path": file_path,
            "pair_id": str(result.id) if result else None,
            "pair_order": result.acquisition_order if result else None,
            "hyea_file": a_run.sample_name if a_run else None,
            "hyeb_file": b_run.sample_name if b_run else None,
            "health_status": health_status,
            "health_score": round(max(0, 100 * (1 - worst_error)), 1) if worst_error is not None else None,
            "worst_relative_error": round(worst_error, 4) if worst_error is not None else None,
            "metrics": metrics,
        })

    return {
        "configured": True,
        "database_path": "MSConnect core database",
        "summary": _summary(rows),
        "runs": rows,
        "concentrations": sorted(concentrations),
    }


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
        "complete_pair_count": sum(
            1 for members in pairs.values()
            if {item["hye_tag"] for item in members} >= {"HYEA", "HYEB"}
        ),
        "healthy_run_count": statuses.count("pass"),
        "warning_run_count": statuses.count("warning"),
        "failed_run_count": statuses.count("failed"),
        "incomplete_run_count": statuses.count("incomplete"),
        "average_health_score": round(sum(scores) / len(scores), 1) if scores else None,
        "latest_acquisition": max(
            (run["acquisition_timestamp"] for run in runs if run.get("acquisition_timestamp")),
            default=None,
        ),
    }
