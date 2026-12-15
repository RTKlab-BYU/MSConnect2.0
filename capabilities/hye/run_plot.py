"""Generate HYE plots from an analysis database."""

import argparse
import os
import sqlite3

import config
from visualization_class import ProteinVisualizer


def generate_plots(db_path, output_dir, data_dir=None, start_time=None, end_time=None):
    """Save the existing HYE visualizations and return paths to created images."""
    if not os.path.isfile(db_path):
        raise FileNotFoundError(f"Analysis database not found: {db_path}")
    with sqlite3.connect(db_path) as conn:
        required = {"run_pairs", "pair_statistics", "protein_ratios", "matrix_abundance"}
        present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = required - present
        if missing:
            raise RuntimeError(f"Database is missing required tables: {sorted(missing)}")

    visualizer = ProteinVisualizer(db_path, output_dir)
    print("=== Generating HYE visualizations ===")
    plot_paths = [
        visualizer.create_all_pair_boxplots(start_time, end_time),
        visualizer.create_species_grouped_boxplots(start_time, end_time),
        visualizer.create_peptide_count_plot(start_time, end_time),
        visualizer.create_protein_count_plot(start_time, end_time),
        # visualizer.create_longitudinal_plot_like_example(start_time, end_time),
        # visualizer.create_concentration_comparison(start_time, end_time),
    ]
    return [path for path in plot_paths if path]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=config.DB_PATH)
    parser.add_argument("--data-dir", default=config.INPUT_DIR)
    parser.add_argument("--output-dir", default=config.OUTPUT_DIR)
    parser.add_argument("--start")
    parser.add_argument("--end")
    args = parser.parse_args(argv)
    return generate_plots(args.db, args.output_dir, args.data_dir, args.start, args.end)


if __name__ == "__main__":
    main()
