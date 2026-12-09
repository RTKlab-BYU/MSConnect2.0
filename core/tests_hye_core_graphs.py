from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from capabilities.hye import plot_renderer as graphs


def pair(pk, day):
    return graphs.PairPlotData(key=str(pk), acquisition_order=pk,
        acquisition_days=(f"2026-12-{day:02d}",) if day else (),
        log2_ratios={species: [value] for species, value in zip(graphs.SPECIES_ORDER, (0.0, 1.0, -2.0))},
        counts={f"{kind}_{role}_count": value for kind in ("protein", "peptide")
                for role, value in (("hyea", 100), ("shared", 60), ("hyeb", 90))})


class HyeCoreGraphTests(SimpleTestCase):
    def test_pairs_sort_by_day_with_missing_dates_last(self):
        rows = [pair(1, None), pair(2, 9), pair(3, 8), pair(4, 8)]
        self.assertEqual([row.key for row in graphs._ordered_results(rows)], ["3", "4", "2", "1"])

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

        with TemporaryDirectory() as output, \
             patch.object(graphs, "_save", side_effect=inspect), \
             patch.object(graphs.plt.Axes, "bar", side_effect=AssertionError("Count bars must not return")), \
             patch.object(graphs.plt.Axes, "boxplot", new=boxplot):
            result = graphs.generate_graphs([pair(2, 9), pair(1, 8)], output)
            self.assertEqual(set(captured), set(graphs.GRAPH_NAMES))
            self.assertEqual(box_sizes, [6, 6])
            self.assertTrue(all(Path(path).is_file() for path in result))

    def test_day_labels_span_adjacent_pairs_and_show_unknown_dates(self):
        fig, ax = graphs.plt.subplots()
        try:
            graphs._day_labels(ax, [pair(1, 8), pair(2, 8), pair(3, None)], [1, 2, 3], 0.42, -0.15)
            self.assertEqual([text.get_text() for text in ax.texts], ["2026-12-08", "Date not set"])
            self.assertEqual(ax.texts[0].get_position()[0], 1.5)
        finally:
            graphs.plt.close(fig)

    def test_core_adapter_preserves_log_ratio_direction(self):
        from capabilities.hye.core_graphs import _plot_data
        source = SimpleNamespace(pk=7, acquisition_order=1,
            a_run_info=None, b_run_info=None, a_job=None, b_job=None,
            protein_ratios=SimpleNamespace(all=lambda: [SimpleNamespace(species="Homo sapiens", log2_ratio=2.0)]),
            result={"counts": {"protein_hyea_count": 10}})
        data = _plot_data(source)
        self.assertEqual(data.log2_ratios["Homo sapiens"], [-2.0])
        self.assertEqual(data.counts["protein_hyea_count"], 10)

    def test_sqlite_adapter_counts_shared_ids_and_preserves_ratio_direction(self):
        import sqlite3
        from capabilities.hye.sqlite_plot_data import load_plot_data
        with TemporaryDirectory() as output:
            path = Path(output) / 'test.db'
            with sqlite3.connect(path) as conn:
                conn.executescript('''
                    CREATE TABLE run_info (sample_name TEXT, acquisition_timestamp TEXT);
                    INSERT INTO run_info VALUES ('A', '2026-12-08T12:00:00'), ('B', '2026-12-08T13:00:00');
                    CREATE TABLE run_pairs (pair_id TEXT, hyea_file TEXT, hyeb_file TEXT, concentration TEXT, acquisition_order INTEGER);
                    INSERT INTO run_pairs VALUES ('p1','A','B','10ng',1);
                    CREATE TABLE protein_ratios (pair_id TEXT, species TEXT, ratio REAL);
                    INSERT INTO protein_ratios VALUES ('p1','Human',4);
                    CREATE TABLE matrix_abundance (matrix_type TEXT, sample_name TEXT, count_id TEXT, abundance REAL);
                    INSERT INTO matrix_abundance VALUES
                        ('protein','A','shared',10), ('protein','B','shared',20),
                        ('protein','A','only-a',5), ('protein','B','zero',0),
                        ('peptide','A','seq',10), ('peptide','A','seq',5), ('peptide','B','seq',5);
                ''')
            data = load_plot_data(str(path))
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0].log2_ratios['Homo sapiens'], [-2.0])
        self.assertEqual(data[0].counts['protein_hyea_count'], 2)
        self.assertEqual(data[0].counts['protein_shared_count'], 1)
        self.assertEqual(data[0].counts['protein_hyeb_count'], 1)
        self.assertEqual(data[0].counts['peptide_hyea_count'], 1)
        self.assertEqual(data[0].counts['peptide_shared_count'], 1)
        self.assertEqual(data[0].acquisition_days, ('2026-12-08',))
