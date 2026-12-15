# HYE analysis and run history

This capability includes the matrix ingestion and graph generation workflow from the standalone HYE project, plus a read-only, filtered run history for the HYE QC screen. It derives run health from paired `pair_statistics` records.

## Matrix pipeline

The source HYE workflow modules live in this package. `command_line.py` is intentionally not part of MSConnect. The authenticated endpoint calls `capabilities.hye.main.main` for one stage at a time:

- `POST /api/capabilities/hye/pipeline/` with `{"stage":"ingest"}` combines the DIA-NN matrices in `HYE_INPUT_DIR`, analyzes the pairs, and writes SQLite data and `combined.tsv` to `HYE_OUTPUT_DIR`.
- `POST /api/capabilities/hye/pipeline/` with `{"stage":"graphs"}` creates plots from the configured analysis database. Optional `start_time` and `end_time` values filter the graphs.
- `GET /api/capabilities/hye/graphs/` lists available plots, and `GET /api/capabilities/hye/graphs/<filename>/` serves one generated PNG to the browser.

Graph generation produces four plots: protein ratios grouped by HYE pair, protein ratios grouped by species (one box per pair), protein counts, and peptide counts. Box plot axes span -5 to +5 without filtering values from their statistics. Count plots use compact A/Shared/B triplets, staggered Shared captions, exact totals, and pair/day label tiers.

The HYE QC page uses the run-history API and displays these plots for administrators and PIs. Plot images are served from the configured output directory through an allowlist; arbitrary files in that directory are not exposed.

Only administrators and PIs can run the pipeline. `reset_db: true` is restricted to administrators. Configure the input and output paths in the web container and mount them to the appropriate host directories; the output path must be persistent if results should survive container replacement. The endpoint does not accept arbitrary filesystem paths.

The pipeline needs `HYE_Metadata.txt` and the `.pg_matrix` / `.pr_matrix` TSV files under `HYE_INPUT_DIR`. `HYE_TARGET_CONCENTRATIONS` defaults to `5ng,250pg,10ng`.

## Live worklists

The acquisition worklist supplies the project, experiment, expected filenames, HYE tags, and pair membership. Assign one active `HYE-A` entry and one active `HYE-B` entry the same HYE pair label in that worklist. Inactive entries are ignored, and a label with duplicate or invalid active members is not analyzed.

1. The acquisition watcher matches the acquisition to its worklist entry and submits it for processing. MSConnect enables DIA-NN matrix export for tagged HYE entries. The processor registers the PG and PR files under the completed job in `RESULTS_ROOT`.
2. Every five minutes, `hye-worker` checks for complete HYE pairs with both files registered for each job. It stages the four matrices in a temporary workspace and calls the same `capabilities.hye.main.main("ingest")` as manual ingestion. The worker saves the counts and species ratios in MSConnect and links the result to both source jobs. Failed analyses are retried on the next pass and logged with both job IDs.
3. Open the project's **QC** tab to see the protein ratios grouped by pair and by species, plus the protein and peptide counts. The experiment's **QC** tab shows the same charts for that experiment. MSConnect renders these charts from the saved results when the page loads or refreshes.

For deployment, apply the Django migration, update the web and DIA-NN worker code, and start the Compose `hye-worker` service with the updated web image. The HYE worker needs the same Django database as the web service and read access to its `RESULTS_ROOT` mount. SQLite deployments use the shared database path in `.env` (normally `SQLITE_PATH=/app/data/db.sqlite3`). Run `python manage.py process_hye_matrices` from the server environment for a single check. A pilot worklist containing one HYE pair can verify the full handoff from the four recorded files to the charts in its project.

## Run history

Configure the MSConnect service with either:

- `HYE_DB_PATH=/absolute/path/to/protein_analysis.db`, or
- `HYE_BASE_DIR=/path/to/HYE/data/root` when the database lives at `HYE/protein_analysis_results/protein_analysis.db` below that root.

The source database is opened in SQLite read-only mode. The HYE screen displays an unconfigured state until one of these values points to an existing analysis database. Date and time filters use the acquisition timestamp stored in `run_info`.
