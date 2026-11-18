"""Run the HYE protein analysis workflow."""

import argparse
import os

import config
from analysis_class import AnalysisClass
from parameter_checker import ParameterChecker
from write_to_db_class import WriteToDBClass


def run_analysis(metadata_dir, data_dir, output_dir, target_concentrations=None, reset_db=False):
    """Run analysis and return its in-memory results plus database location."""
    concentrations = target_concentrations or config.TARGET_CONCENTRATIONS
    checker = ParameterChecker(os.path.abspath(metadata_dir), os.path.abspath(metadata_dir),
                              os.path.abspath(output_dir), concentrations)
    if not checker.validate_parameters():
        raise ValueError("HYE parameter validation failed: " + checker.get_validation_report())
    print(checker.get_validation_report())
    if not checker.initialize_database(reset=reset_db):
        raise RuntimeError("Failed to initialize the HYE analysis database")

    meta_df = checker.load_and_validate_metadata()
    db_config = checker.get_database_config()
    analyzer = AnalysisClass(os.path.abspath(data_dir), db_config["species_mapping"], db_config["ideal_ratios"])

    print("\n=== Creating sample pairs ===")
    pair_df = analyzer.create_sample_pairs(meta_df)
    if pair_df.empty:
        raise ValueError("No HYEA/HYEB pairs were formed from HYE_Metadata.txt")

    print("\n=== Processing protein matrices ===")
    results = analyzer.process_protein_files(pair_df)
    if not results["protein_ratios"]:
        raise ValueError("No protein ratios were calculated; check that each MatrixRun has a protein matrix")
    quality_metrics = analyzer.calculate_quality_metrics(results["pair_statistics"])

    writer = WriteToDBClass(db_config["db_path"])
    writer.clear_analysis_data()
    writer.insert_run_info(meta_df)
    writer.insert_run_pairs(results["sample_pairs"])
    writer.insert_pair_statistics(results["pair_statistics"])
    writer.insert_protein_ratios(results["protein_ratios"])
    writer.insert_quality_metrics(quality_metrics)
    print(f"Analysis complete: {len(results['sample_pairs'])} pair(s), "
          f"{len(results['protein_ratios'])} protein ratios")
    return {"results": results, "quality_metrics": quality_metrics, "db_path": db_config["db_path"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata-dir", default=config.INPUT_DIR)
    parser.add_argument("--data-dir", default=config.INPUT_DIR)
    parser.add_argument("--output-dir", default=config.OUTPUT_DIR)
    parser.add_argument("--reset-db", action="store_true")
    args = parser.parse_args(argv)
    return run_analysis(args.metadata_dir, args.data_dir, args.output_dir,
                        config.TARGET_CONCENTRATIONS, args.reset_db)


if __name__ == "__main__":
    main()
