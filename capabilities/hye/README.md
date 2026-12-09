# HYE analysis and run history

HYE acquisition context and calculated results are stored in MSConnect's main database. The run and worklist tables identify the HYE injections and their A/B pairing. `HyeMatrixResult` stores the pair, source processing jobs, calculation version, profile snapshot, and chart summary. `HyeMatrixAbundance`, `HyeProteinRatio`, and `HyePairStatistic` retain the per-run matrix values, per-protein ratios, and species-level statistics as durable related rows.

## Calculation and graph flow

The active acquisition worklist is the source of truth for HYE pairing. A pair is eligible when it has exactly one active HYE-A entry and one active HYE-B entry with the same pair label.

1. The acquisition watcher matches each run to its worklist entry and submits it for processing. MSConnect enables DIA-NN matrix export for tagged HYE entries, and the processor registers PG and PR matrix files as job artifacts.
2. The `hye-worker` finds complete pairs with both matrix types. It calculates each pair when its source jobs are new or have changed, then writes the results into MSConnect's main database. Calculation-version metadata causes older summary-only HYE results to be upgraded once with detailed rows.
3. The **Generate / refresh graphs** action reads saved `HyeMatrixResult`, `HyeProteinRatio`, and count summaries. It renders plot images only; it does not rerun HYE calculations.
4. The HYE run-history screen reads runs and species statistics from the same MSConnect database.

The stored run matrix rows preserve protein and peptide entity identifiers, counts, abundances, source matrix, and source attributes. The ratio rows preserve species, protein group/accessions/genes, ratio, log2 ratio, and percent error. Pair statistics preserve the distribution summary used for QC.

Apply the Django migrations, deploy the updated web and DIA-NN worker code, and start the Compose `hye-worker` service with the updated web image. The worker needs the same Django database as the web service and read access to its `RESULTS_ROOT` mount. Run `python manage.py process_hye_matrices` from the server environment for a single processing pass.

## Standalone analysis tools

The standalone HYE CLI remains available for offline analysis. Its SQLite database is not the source of truth for MSConnect run history or graph refresh. The authenticated MSConnect pipeline endpoint processes ready worklist pairs into the main application database; `reset_db` is rejected so these stored records cannot be cleared through the endpoint.


## Shared graph renderer

`plot_renderer.py` is the same file in standalone `Projects/HYE` and this package.
It accepts `PairPlotData` (unique entity counts, acquisition days, and protein
log2(A/B) distributions) and produces the four PNGs. Change chart styling here,
then synchronize this file to both projects. `run_plot.py` and
`sqlite_plot_data.py` are also identical in both projects; they adapt standalone
SQLite data. `core_graphs.py` adapts the general MSConnect QC tables.

Project QC screens use authenticated PNGs from
`GET /api/capabilities/hye/project-graphs/?project=<id>` with the existing
experiment, worklist, instrument and date filters. Project permissions and filters
come from the QC details query. The project QC workspace and the QC section inside
projects both show those images, without a separate browser chart renderer.
Images are cached by filtered data and renderer version. Every image request
rechecks project access, including revoked shares. A graph refresh renders stored
results; it does not rerun matrix analysis.
