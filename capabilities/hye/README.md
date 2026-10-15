# HYE run history

This capability reads the SQLite database written by the Desktop/HYE analysis workflow. It serves a read-only, filtered run history to the HYE QC screen and derives per-run health from the paired `pair_statistics` records.

Configure the MSConnect service with either:

- `HYE_DB_PATH=/absolute/path/to/protein_analysis.db`, or
- `HYE_BASE_DIR=/path/to/HYE/data/root` when the database lives at `HYE/protein_analysis_results/protein_analysis.db` below that root.

The source database is opened in SQLite read-only mode. The HYE screen displays an unconfigured state until one of these values points to an existing analysis database. Date and time filters use the acquisition timestamp stored in `run_info`.
