"""HYE ingestion and database-backed graph generation entry points."""

from pathlib import Path

import config
from run_analysis import run_analysis
from write_to_db_class import WriteToDBClass


def ingest_hye_matrices(input_dir=None, output_dir=None, target_concentrations=None, reset_db=False):
    """Combine individual matrices, analyze them, and store measurements in SQLite."""
    from create_combined_file import create_combined_file

    input_dir = Path(input_dir or config.INPUT_DIR).expanduser().resolve()
    output_dir = Path(output_dir or config.OUTPUT_DIR).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    metadata_path = input_dir / "HYE_Metadata.txt"

    combined_path = create_combined_file(input_dir, output_dir / "combined.tsv", metadata_path)
    analysis = run_analysis(
        metadata_dir=input_dir,
        data_dir=input_dir,
        output_dir=output_dir,
        target_concentrations=target_concentrations or config.TARGET_CONCENTRATIONS,
        reset_db=reset_db,
    )
    stored_rows = WriteToDBClass(analysis["db_path"]).replace_matrix_abundance(
        combined_path, metadata_path
    )
    return {
        "combined_file": combined_path,
        "db_path": analysis["db_path"],
        "stored_matrix_rows": stored_rows,
        "analysis": analysis["results"],
        "quality_metrics": analysis["quality_metrics"],
        "output_dir": str(output_dir),
    }


def create_hye_graphs(db_path=None, output_dir=None, start_time=None, end_time=None):
    """Generate the selected HYE graphs using database contents only."""
    output_dir = Path(output_dir or config.OUTPUT_DIR).expanduser().resolve()
    db_path = Path(db_path or config.DB_PATH).expanduser().resolve()

    # Import plotting libraries only for this graphing stage.
    from run_plot import generate_plots

    graph_paths = generate_plots(
        db_path=str(db_path),
        output_dir=str(output_dir),
        start_time=start_time,
        end_time=end_time,
    )
    return {"db_path": str(db_path), "graph_paths": graph_paths}


def main(stage, *, input_dir=None, output_dir=None, db_path=None,
         target_concentrations=None, reset_db=False, start_time=None, end_time=None):
    """Run exactly one pipeline stage: ``ingest`` or ``graphs``."""
    if stage == "ingest":
        return ingest_hye_matrices(
            input_dir=input_dir,
            output_dir=output_dir,
            target_concentrations=target_concentrations,
            reset_db=reset_db,
        )
    if stage == "graphs":
        return create_hye_graphs(
            db_path=db_path,
            output_dir=output_dir,
            start_time=start_time,
            end_time=end_time,
        )
    raise ValueError("stage must be either 'ingest' or 'graphs'")
