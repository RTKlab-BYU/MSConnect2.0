"""Render HYE plots from calculation rows stored in MSConnect's core database."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from core.models import HyeMatrixResult


SPECIES_ORDER = ("Homo sapiens", "Saccharomyces cerevisiae", "Escherichia coli")
SPECIES_LABELS = {
    "Homo sapiens": "Human",
    "Saccharomyces cerevisiae": "Yeast",
    "Escherichia coli": "Ecoli",
}
SPECIES_COLORS = {"Human": "#4F6BED", "Yeast": "#159D82", "Ecoli": "#DD6475"}
GRAPH_NAMES = (
    "boxplot_all_pairs.png",
    "boxplot_by_species.png",
    "protein_counts_by_pair.png",
    "peptide_counts_by_pair.png",
)


def _pair_rows():
    return list(
        HyeMatrixResult.objects.select_related(
            "a_job__run__sample__experiment__project",
            "b_job__run__sample__experiment__project",
        )
        .prefetch_related("protein_ratios")
        .order_by("acquisition_order", "id")
    )


def generate_core_hye_graphs(output_dir):
    """Refresh images using persisted ratios and counts; perform no HYE analysis."""
    output = Path(output_dir).expanduser()
    output.mkdir(parents=True, exist_ok=True)
    for filename in GRAPH_NAMES:
        (output / filename).unlink(missing_ok=True)
    results = _pair_rows()
    paths = []

    if results:
        paths.extend(_ratio_graphs(results, output))
        paths.extend(_count_graphs(results, output))
    else:
        for filename in GRAPH_NAMES:
            (output / filename).unlink(missing_ok=True)
    return {"db_path": "MSConnect core database", "graph_paths": [str(path) for path in paths]}


def _ratio_graphs(results, output):
    labels = [row.pair_label or f"QC Pair {index}" for index, row in enumerate(results, start=1)]
    rows_by_pair = []
    for result in results:
        rows_by_pair.append(list(result.protein_ratios.all()))

    def draw(group_by, filename, title, subtitle):
        if group_by == "pair":
            groups = list(range(len(results)))
            members = SPECIES_ORDER
            group_label = lambda index: labels[index]
        else:
            groups = list(range(len(SPECIES_ORDER)))
            members = [None]
            group_label = lambda index: SPECIES_LABELS[SPECIES_ORDER[index]]

        data, positions, colors, ticks = [], [], [], []
        group_count = max(1, len(members))
        box_width = 0.84 / group_count
        for group_index, group in enumerate(groups):
            center = group_index + 1
            ticks.append((center, group_label(group)))
            for member_index, member in enumerate(members):
                species = member if group_by == "pair" else SPECIES_ORDER[group_index]
                source_pair_indices = [group] if group_by == "pair" else range(len(results))
                ratios = [
                    ratio.log2_ratio
                    for pair_index in source_pair_indices
                    for ratio in rows_by_pair[pair_index]
                    if ratio.species == species and ratio.log2_ratio is not None
                ]
                if not ratios:
                    continue
                log_values = [-value for value in ratios]
                position = center + (member_index - (group_count - 1) / 2) * box_width
                positions.append(position)
                data.append(log_values)
                colors.append(SPECIES_LABELS[species])

        if not data:
            return None
        fig, ax = plt.subplots(figsize=(max(11.5, min(28, len(groups) * 1.8)), 7))
        _style_axes(ax)
        plot = ax.boxplot(data, positions=positions, widths=box_width * 0.8, patch_artist=True, showfliers=True)
        for box, species_label in zip(plot["boxes"], colors):
            box.set_facecolor(SPECIES_COLORS[species_label])
            box.set_alpha(0.82)
        ax.axhline(0, color="#AEB9C8", linestyle="--", linewidth=1)
        ax.set_xticks([position for position, _ in ticks], [label for _, label in ticks], rotation=45, ha="right")
        ax.set_ylabel("log2(HYEA/HYEB)")
        _heading(fig, title, subtitle)
        fig.tight_layout(rect=(0, 0.02, 1, 0.88))
        path = output / filename
        fig.savefig(path, dpi=180, bbox_inches="tight")
        plt.close(fig)
        return path

    all_pairs = draw("pair", GRAPH_NAMES[0], "Protein ratios by HYE pair", "Stored protein-level ratios, grouped by acquisition pair and species")
    by_species = draw("species", GRAPH_NAMES[1], "Protein ratios by species", "Stored protein-level ratios, grouped by species")
    return [path for path in (all_pairs, by_species) if path]


def _count_graphs(results, output):
    paths = []
    labels = [row.pair_label or f"QC Pair {index}" for index, row in enumerate(results, start=1)]
    for kind, filename, title in (
        ("protein", GRAPH_NAMES[2], "Protein counts by HYE pair"),
        ("peptide", GRAPH_NAMES[3], "Peptide counts by HYE pair"),
    ):
        values = {"HYEA": [], "Shared": [], "HYEB": []}
        for result in results:
            counts = (result.result or {}).get("counts", {})
            values["HYEA"].append(counts.get(f"{kind}_hyea_count", 0))
            values["Shared"].append(counts.get(f"{kind}_shared_count", 0))
            values["HYEB"].append(counts.get(f"{kind}_hyeb_count", 0))
        if not any(any(values[key]) for key in values):
            continue
        fig, ax = plt.subplots(figsize=(max(10, len(results) * 1.3), 6.5))
        _style_axes(ax)
        width = 0.25
        centers = list(range(len(results)))
        for offset, (key, color) in enumerate((("HYEA", "#4F6BED"), ("Shared", "#159D82"), ("HYEB", "#DD6475"))):
            x = [center + (offset - 1) * width for center in centers]
            ax.bar(x, values[key], width=width, color=color, label=key)
        ax.set_xticks(centers, labels, rotation=45, ha="right")
        ax.set_ylabel("Unique quantified entities")
        ax.legend(frameon=False, ncol=3, loc="upper right")
        _heading(fig, title, "Counts stored when the completed HYE pair was analyzed")
        fig.tight_layout(rect=(0, 0.02, 1, 0.88))
        path = output / filename
        fig.savefig(path, dpi=180, bbox_inches="tight")
        plt.close(fig)
        paths.append(path)
    return paths


def _style_axes(ax):
    ax.set_facecolor("white")
    ax.set_axisbelow(True)
    ax.yaxis.grid(True, color="#E7EBF2", linewidth=0.8)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#DCE2EC")
    ax.tick_params(axis="both", length=0, colors="#65748B", labelsize=9, pad=8)


def _heading(fig, title, subtitle):
    fig.text(0.08, 0.97, title, ha="left", va="top", fontsize=18, fontweight="bold", color="#17253D")
    fig.text(0.08, 0.91, subtitle, ha="left", va="top", fontsize=9, color="#65748B")
