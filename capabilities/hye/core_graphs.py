"""Render the styled HYE charts from persisted MSConnect calculations."""

import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MaxNLocator
from django.utils import timezone

from core.models import HyeMatrixResult


SPECIES_ORDER = ("Homo sapiens", "Saccharomyces cerevisiae", "Escherichia coli")
SPECIES_LABELS = {"Homo sapiens": "Human", "Saccharomyces cerevisiae": "Yeast", "Escherichia coli": "E. coli"}
SPECIES_COLORS = {"Homo sapiens": "#4F6BED", "Saccharomyces cerevisiae": "#159D82", "Escherichia coli": "#DD6475"}
GRAPH_NAMES = ("boxplot_all_pairs.png", "boxplot_by_species.png", "protein_counts_by_pair.png", "peptide_counts_by_pair.png")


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


def _ordered_results(results):
    return sorted(results, key=lambda row: (
        _pair_days(row) or ["9999-99-99"],
        row.acquisition_order if row.acquisition_order is not None else math.inf,
        row.pk,
    ))


def generate_core_hye_graphs(output_dir):
    """Refresh all four images from stored values without rerunning analysis."""
    output = Path(output_dir).expanduser()
    output.mkdir(parents=True, exist_ok=True)
    results = _ordered_results(_pair_rows())
    paths = []
    if results:
        paths.extend(_ratio_graphs(results, output))
        paths.extend(_count_graphs(results, output))
    generated = {path.name for path in paths}
    for filename in GRAPH_NAMES:
        if filename not in generated:
            (output / filename).unlink(missing_ok=True)
    return {"db_path": "MSConnect core database", "graph_paths": [str(path) for path in paths]}


def _day_labels(ax, results, centers, half_width, y, fontsize=10):
    """One day tier below the pair captions, spanning adjacent same-day pairs."""
    groups = []
    for index, result in enumerate(results):
        label = " / ".join(_pair_days(result)) or "Date not set"
        if groups and groups[-1][0] == label:
            groups[-1][2] = index
        else:
            groups.append([label, index, index])
    for label, first, last in groups:
        ax.plot([centers[first] - half_width, centers[last] + half_width], [y, y],
                transform=ax.get_xaxis_transform(), color="#DCE2EC", linewidth=1, clip_on=False)
        ax.text((centers[first] + centers[last]) / 2, y - 0.04, label.replace(" / ", "\n"),
                transform=ax.get_xaxis_transform(), ha="center", va="top",
                fontsize=fontsize, color="#65748B", clip_on=False)


def _ratio_graphs(results, output):
    rows_by_pair = [list(result.protein_ratios.all()) for result in results]

    def draw(by_species, filename):
        groups = SPECIES_ORDER if by_species else range(len(results))
        member_count = len(results) if by_species else len(SPECIES_ORDER)
        box_width = 0.84 / member_count
        data, positions, colors, pair_labels = [], [], [], []
        for group_index, group in enumerate(groups):
            for member_index in range(member_count):
                pair_index = member_index if by_species else group
                species = group if by_species else SPECIES_ORDER[member_index]
                # Stored values are log2(B/A); display log2(A/B), as before.
                values = [-row.log2_ratio for row in rows_by_pair[pair_index]
                          if row.species == species and row.log2_ratio is not None
                          and math.isfinite(row.log2_ratio)]
                if not values:
                    continue
                data.append(values)
                positions.append(group_index + 1 + (member_index - (member_count - 1) / 2) * box_width)
                colors.append(SPECIES_COLORS[species])
                pair_labels.append(f"QC Pair {pair_index + 1}")
        if not data:
            return None
        fig, ax = plt.subplots(figsize=(max(12, min(28, len(results) * (1.8 if by_species else 0.8))), 7))
        _style_axes(ax)
        for index in range(len(groups)):
            if index % 2 == 0:
                ax.axvspan(index + 0.52, index + 1.48, color="#F4F7FC", linewidth=0, zorder=0)
        ax.axhline(0, color="#B2BED0", linestyle="--", linewidth=1, zorder=1)
        plot = ax.boxplot(data, positions=positions, widths=box_width * 0.8, patch_artist=True,
                          showfliers=True, flierprops=dict(marker="o", markerfacecolor="#7D8BA1",
                          markersize=2.5, alpha=0.25, markeredgecolor="none"))
        for box, color in zip(plot["boxes"], colors):
            box.set_facecolor(color)
            box.set_edgecolor(color)
            box.set_alpha(0.8)
            box.set_linewidth(1.2)
        for median in plot["medians"]:
            median.set_color("#17253D")
            median.set_linewidth(1.5)
        for line in plot["whiskers"] + plot["caps"]:
            line.set_color("#7D8BA1")
            line.set_linewidth(1.1)
        if by_species:
            ax.set_xticks(positions, pair_labels, rotation=45, ha="right")
            for index, species in enumerate(SPECIES_ORDER):
                centers = [index + 1 + (i - (member_count - 1) / 2) * box_width
                           for i in range(len(results))]
                _day_labels(ax, results, centers, box_width * 0.42, -0.27, fontsize=9)
                ax.text(index + 1, -0.48, SPECIES_LABELS[species], transform=ax.get_xaxis_transform(),
                        ha="center", va="top", fontsize=11, fontweight="bold", color="#263750", clip_on=False)
        else:
            ax.set_xticks(range(1, len(results) + 1), [f"QC Pair {i + 1}" for i in range(len(results))])
            _day_labels(ax, results, list(range(1, len(results) + 1)), 0.42, -0.15)
        ax.set_ylabel("log2(HYEA/HYEB)", fontsize=12)
        ax.set_ylim(-5, 5)
        ax.set_yticks(range(-5, 6))
        _heading(fig, "Protein ratios by species" if by_species else "Protein ratios by QC pair",
                 "Protein log2(A / B) distributions · One box per pair and species")
        handles = [plt.Line2D([0], [0], color=SPECIES_COLORS[s], linewidth=8, alpha=0.8,
                             label=SPECIES_LABELS[s]) for s in SPECIES_ORDER]
        ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1.05), frameon=False,
                  ncol=3, fontsize=10, borderaxespad=0, labelcolor="#65748B")
        fig.subplots_adjust(left=0.09, right=0.97, top=0.76, bottom=0.37 if by_species else 0.25)
        return _save(fig, output / filename)

    return [path for path in (draw(False, GRAPH_NAMES[0]), draw(True, GRAPH_NAMES[1])) if path]


def _count_graphs(results, output):
    paths = []
    roles = (("hyea", "A", "HYEA", "#4F6BED", "o", -0.28),
             ("shared", "Shared", "Shared", "#159D82", "D", 0),
             ("hyeb", "B", "HYEB", "#DD6475", "^", 0.28))
    for kind, filename in (("protein", GRAPH_NAMES[2]), ("peptide", GRAPH_NAMES[3])):
        fig, ax = plt.subplots(figsize=(max(11.5, len(results) * 2.6), 7))
        _style_axes(ax)
        _heading(fig, f"{kind.capitalize()} counts", "Totals for each QC pair · Shared counts are detected in both A and B")
        ticks, labels, values = [], [], []
        for index in range(len(results)):
            center = index * 3 + 1
            ax.axvspan(center - 1.15, center + 1.15, color="#F4F7FC", linewidth=0, zorder=0)
        for key, caption, legend, color, marker, offset in roles:
            x = [index * 3 + 1 + offset for index in range(len(results))]
            counts = [(row.result or {}).get("counts", {}).get(f"{kind}_{key}_count", 0) for row in results]
            ax.scatter(x, counts, color=color, marker=marker, s=105, edgecolors="white",
                       linewidths=1.5, label=legend, zorder=3)
            for position, count in zip(x, counts):
                ax.annotate(f"{count:,}", (position, count), xytext=(0, 12), textcoords="offset points",
                            ha="center", va="bottom", fontsize=10, fontweight="bold", color="#263750")
            ticks.extend(x)
            labels.extend([caption] * len(x))
            values.extend(counts)
        ax.set_ylim(0, max(1, max(values)) * 1.18)
        ax.set_xlim(-0.4, (len(results) - 1) * 3 + 2.4)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:,.0f}"))
        ax.set_xticks(ticks, labels)
        for label in ax.get_xticklabels():
            if label.get_text() == "Shared":
                label.set_y(-0.055)
        for index in range(len(results)):
            ax.text(index * 3 + 1, -0.21, f"QC Pair {index + 1}", transform=ax.get_xaxis_transform(),
                    ha="center", va="top", fontsize=11, fontweight="bold", color="#263750", clip_on=False)
        _day_labels(ax, results, [index * 3 + 1 for index in range(len(results))], 1.15, -0.31)
        ax.set_ylabel(f"{kind.capitalize()} total")
        ax.legend(loc="lower left", bbox_to_anchor=(0, 1.07), ncol=3, frameon=False, fontsize=10,
                  handletextpad=0.4, columnspacing=1.8, borderaxespad=0, labelcolor="#65748B")
        fig.subplots_adjust(left=0.09, right=0.97, top=0.75, bottom=0.30)
        paths.append(_save(fig, output / filename))
    return paths


def _save(fig, path):
    try:
        fig.savefig(path, dpi=180, bbox_inches="tight", facecolor="white")
    finally:
        plt.close(fig)
    return path


def _style_axes(ax):
    ax.figure.set_facecolor("white")
    ax.set_facecolor("white")
    ax.set_axisbelow(True)
    ax.grid(False)
    ax.yaxis.grid(True, color="#E7EBF2", linewidth=0.8)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#DCE2EC")
    ax.tick_params(axis="both", which="both", length=0, colors="#65748B", labelsize=10, pad=10)
    ax.yaxis.label.set_color("#65748B")
    ax.yaxis.labelpad = 14


def _heading(fig, title, subtitle):
    fig.text(0.09, 0.96, title, ha="left", va="top", fontsize=19, fontweight="bold", color="#17253D")
    fig.text(0.09, 0.907, subtitle, ha="left", va="top", fontsize=10, color="#65748B")
