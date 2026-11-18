# HYE analysis and run history

This capability includes the matrix ingestion and graph generation workflow from the standalone HYE project, plus a read-only, filtered run history for the HYE QC screen. It derives run health from paired `pair_statistics` records.

## Matrix pipeline

The source HYE workflow modules live in this package. `command_line.py` is intentionally not part of MSConnect. The authenticated endpoint calls `capabilities.hye.main.main` for one stage at a time:

- `POST /api/capabilities/hye/pipeline/` with `{"stage":"ingest"}` combines the DIA-NN matrices in `HYE_INPUT_DIR`, analyzes the pairs, and writes SQLite data and `combined.tsv` to `HYE_OUTPUT_DIR`.
- `POST /api/capabilities/hye/pipeline/` with `{"stage":"graphs"}` creates plots from the configured analysis database. Optional `start_time` and `end_time` values filter the graphs.

Only administrators and PIs can run the pipeline. `reset_db: true` is restricted to administrators. Configure the input and output paths in the web container and mount them to the appropriate host directories; the output path must be persistent if results should survive container replacement. The endpoint does not accept arbitrary filesystem paths.

The pipeline needs `HYE_Metadata.txt` and the `.pg_matrix` / `.pr_matrix` TSV files under `HYE_INPUT_DIR`. `HYE_TARGET_CONCENTRATIONS` defaults to `5ng,250pg,10ng`.

## Run history

Configure the MSConnect service with either:

- `HYE_DB_PATH=/absolute/path/to/protein_analysis.db`, or
- `HYE_BASE_DIR=/path/to/HYE/data/root` when the database lives at `HYE/protein_analysis_results/protein_analysis.db` below that root.

The source database is opened in SQLite read-only mode. The HYE screen displays an unconfigured state until one of these values points to an existing analysis database. Date and time filters use the acquisition timestamp stored in `run_info`.
