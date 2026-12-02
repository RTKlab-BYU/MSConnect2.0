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

MSConnect enables matrix output for paired HYE worklist entries sent to a DIA-NN worker. The `hye-worker` service checks every 30 seconds for completed HYE-A and HYE-B jobs with both matrix artifacts recorded for each job. It pairs runs using their worklist and pair label, then stages the four files in a temporary directory and calls the same `capabilities.hye.main.main("ingest")` used by manual ingestion.

The worker saves the counts and species ratios in the MSConnect database. The project-linked QC charts read those results when the pair is ready. The worker uses an isolated analysis database for each pair, so manual ingest and graph generation can run separately. It retries analysis failures on the next pass and logs the source job IDs. Existing DIA-NN jobs can be picked up once their recorded matrix files are accessible.

The service needs the same Django database as the web service and read access to its `RESULTS_ROOT` mount. SQLite deployments use the shared database path in `.env` (normally `SQLITE_PATH=/app/data/db.sqlite3`). Start `hye-worker` with the updated web image, or run `python manage.py process_hye_matrices` from the server environment for one pass.

## Run history

Configure the MSConnect service with either:

- `HYE_DB_PATH=/absolute/path/to/protein_analysis.db`, or
- `HYE_BASE_DIR=/path/to/HYE/data/root` when the database lives at `HYE/protein_analysis_results/protein_analysis.db` below that root.

The source database is opened in SQLite read-only mode. The HYE screen displays an unconfigured state until one of these values points to an existing analysis database. Date and time filters use the acquisition timestamp stored in `run_info`.
