"""Adapt stored MSConnect QC results for the shared Python image renderer."""
import math
from django.utils import timezone
from core.models import HyeMatrixResult
from .plot_renderer import PairPlotData, generate_graphs


def _pair_rows():
    return list(HyeMatrixResult.objects.select_related(
        "a_run_info", "b_run_info", "a_job__raw_file", "b_job__raw_file",
        "a_job__run", "b_job__run",
    ).prefetch_related("protein_ratios").order_by("acquisition_order", "id"))


def _pair_days(result):
    days = set()
    for role in ("a", "b"):
        info = getattr(result, f"{role}_run_info", None)
        job = getattr(result, f"{role}_job", None)
        raw = getattr(job, "raw_file", None)
        run = getattr(job, "run", None)
        acquired = (getattr(info, "acquisition_timestamp", None)
                    or getattr(raw, "acquired_at", None)
                    or getattr(run, "acquisition_started_at", None)
                    or getattr(run, "acquisition_ended_at", None))
        if acquired is not None:
            if timezone.is_aware(acquired):
                acquired = timezone.localtime(acquired)
            days.add(acquired.date().isoformat())
    return sorted(days)


def _plot_data(result):
    ratios = {}
    for row in result.protein_ratios.all():
        if row.log2_ratio is not None and math.isfinite(row.log2_ratio):
            ratios.setdefault(row.species, []).append(-row.log2_ratio)
    return PairPlotData(
        key=str(result.pk), acquisition_days=tuple(_pair_days(result)),
        log2_ratios=ratios, counts=(result.result or {}).get("counts", {}),
        acquisition_order=result.acquisition_order,
    )


def generate_core_hye_graphs(output_dir):
    paths = generate_graphs([_plot_data(row) for row in _pair_rows()], output_dir)
    return {"db_path": "MSConnect core database", "graph_paths": paths}
