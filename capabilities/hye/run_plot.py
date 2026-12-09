"""Generate QC images with the shared renderer and standalone SQLite adapter."""
import argparse
import os
import sqlite3

try:
    from . import config
    from .plot_renderer import generate_graphs
    from .sqlite_plot_data import load_plot_data
except ImportError:
    import config
    from plot_renderer import generate_graphs
    from sqlite_plot_data import load_plot_data


def generate_plots(db_path, output_dir, data_dir=None, start_time=None, end_time=None):
    if not os.path.isfile(db_path):
        raise FileNotFoundError(f"Analysis database not found: {db_path}")
    with sqlite3.connect(db_path) as conn:
        required = {"run_pairs", "pair_statistics", "protein_ratios", "matrix_abundance"}
        present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if required - present:
            raise RuntimeError(f"Database is missing required tables: {sorted(required - present)}")
    return generate_graphs(load_plot_data(db_path, start_time, end_time), output_dir)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default=config.DB_PATH)
    parser.add_argument('--data-dir', default=config.INPUT_DIR)
    parser.add_argument('--output-dir', default=config.OUTPUT_DIR)
    parser.add_argument('--start')
    parser.add_argument('--end')
    args = parser.parse_args(argv)
    return generate_plots(args.db, args.output_dir, args.data_dir, args.start, args.end)


if __name__ == '__main__':
    main()
