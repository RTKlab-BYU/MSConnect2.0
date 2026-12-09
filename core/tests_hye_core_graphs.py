from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from capabilities.hye import core_graphs as graphs


def pair(pk, day):
    ratios = [SimpleNamespace(species=species, log2_ratio=value)
              for species, value in zip(graphs.SPECIES_ORDER, (0.0, -1.0, 2.0))]
    return SimpleNamespace(
        pk=pk, acquisition_order=pk, pair_label=f"Saved pair {pk}",
        a_run_info=SimpleNamespace(acquisition_timestamp=datetime(2026, 12, day, 12)) if day else None,
        b_run_info=None, a_job=None, b_job=None,
        protein_ratios=SimpleNamespace(all=lambda: ratios),
        result={"counts": {f"{kind}_{role}_count": value
                for kind in ("protein", "peptide")
                for role, value in (("hyea", 100), ("shared", 60), ("hyeb", 90))}},
    )


class HyeCoreGraphTests(SimpleTestCase):
    def test_pairs_sort_by_day_with_missing_dates_last(self):
        rows = [pair(1, None), pair(2, 9), pair(3, 8), pair(4, 8)]
        self.assertEqual([row.pk for row in graphs._ordered_results(rows)], [3, 4, 2, 1])

    def test_four_styled_plots_use_points_and_one_box_per_pair_species(self):
        captured = {}
        save = graphs._save

        def inspect(fig, path):
            ax = fig.axes[0]
            if "counts" in path.name:
                self.assertEqual(len(ax.collections), 3)
                self.assertEqual([list(group.get_offsets()[:, 1]) for group in ax.collections],
                                 [[100, 100], [60, 60], [90, 90]])
                self.assertIn("QC Pair 1", [text.get_text() for text in ax.texts])
                self.assertIn("2026-12-08", [text.get_text() for text in ax.texts])
                shared = [text for text in ax.get_xticklabels() if text.get_text() == "Shared"]
                self.assertTrue(all(text.get_position()[1] < 0 for text in shared))
            else:
                self.assertEqual(ax.get_ylim(), (-5, 5))
                date_labels = [text for text in ax.texts if text.get_text() == "2026-12-08"]
                self.assertEqual(len(date_labels), 3 if "by_species" in path.name else 1)
                self.assertTrue(all(text.get_position()[1] < 0 for text in date_labels))
            captured[path.name] = True
            return save(fig, path)

        original_boxplot = graphs.plt.Axes.boxplot
        box_sizes = []

        def boxplot(ax, data, *args, **kwargs):
            box_sizes.append(len(data))
            return original_boxplot(ax, data, *args, **kwargs)

        with TemporaryDirectory() as output, patch.object(graphs, "_pair_rows", return_value=[pair(2, 9), pair(1, 8)]), \
             patch.object(graphs, "_save", side_effect=inspect), \
             patch.object(graphs.plt.Axes, "bar", side_effect=AssertionError("Count bars must not return")), \
             patch.object(graphs.plt.Axes, "boxplot", new=boxplot):
            result = graphs.generate_core_hye_graphs(output)
            self.assertEqual(set(captured), set(graphs.GRAPH_NAMES))
            self.assertEqual(box_sizes, [6, 6])
            self.assertTrue(all(Path(path).is_file() for path in result["graph_paths"]))

    def test_day_labels_span_adjacent_pairs_and_show_unknown_dates(self):
        fig, ax = graphs.plt.subplots()
        try:
            graphs._day_labels(ax, [pair(1, 8), pair(2, 8), pair(3, None)], [1, 2, 3], 0.42, -0.15)
            self.assertEqual([text.get_text() for text in ax.texts], ["2026-12-08", "Date not set"])
            self.assertEqual(ax.texts[0].get_position()[0], 1.5)
        finally:
            graphs.plt.close(fig)
