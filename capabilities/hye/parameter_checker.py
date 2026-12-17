import os

import pandas as pd
from database_creator import DatabaseCreator


class ParameterChecker:
    """Parameter validation and metadata processing class"""

    def __init__(self, base_dir, input_dir, output_dir, target_concentrations):
        self.BASE_DIR = base_dir
        self.INPUT_DIR = input_dir
        self.OUTPUT_DIR = output_dir
        self.METADATA_PATH = os.path.join(input_dir, "HYE_Metadata.txt")
        self.DB_PATH = os.environ.get("HYE_DB_PATH") or os.path.join(output_dir, "protein_analysis.db")
        self.TARGET_CONCENTRATIONS = target_concentrations

        self.SPECIES_MAPPING = {
            "HUMAN": "Human",
            "YEAST": "Yeast",
            "SACE": "Yeast",
            "SACCE": "Yeast",
            "SC": "Yeast",
            "ECOLI": "Ecoli",
            "ECO": "Ecoli",
            "ECOL": "Ecoli",
        }

        self.IDEAL_RATIOS = {
            "Human": 1.0,
            "Yeast": 2.0,
            "Ecoli": 0.25,
        }

        self.db_creator = DatabaseCreator(self.DB_PATH)
        self.validation_results = {}

        os.makedirs(self.OUTPUT_DIR, exist_ok=True)

    def validate_parameters(self):
        """Comprehensive parameter validation"""
        validation_checks = {}

        validation_checks["input_dir_exists"] = os.path.exists(self.INPUT_DIR)
        validation_checks["output_dir_created"] = os.path.exists(self.OUTPUT_DIR)
        validation_checks["metadata_file_exists"] = os.path.exists(self.METADATA_PATH)

        validation_checks["target_concentrations_valid"] = (
            len(self.TARGET_CONCENTRATIONS) > 0
            and all(isinstance(conc, str) for conc in self.TARGET_CONCENTRATIONS)
        )

        validation_checks["db_path_valid"] = (
            self.DB_PATH.endswith(".db")
            and len(os.path.basename(self.DB_PATH)) > 3
        )

        validation_checks["species_mapping_valid"] = (
            len(self.SPECIES_MAPPING) > 0
            and all(key in self.SPECIES_MAPPING for key in ["HUMAN", "YEAST", "ECOLI"])
        )

        self.validation_results = validation_checks
        return all(validation_checks.values())

    def get_validation_report(self):
        """Generate detailed validation report"""
        if not self.validation_results:
            self.validate_parameters()

        report = ["=== PARAMETER VALIDATION REPORT ==="]

        for check_name, status in self.validation_results.items():
            status_symbol = "PASS" if status else "FAIL"
            report.append(f"{status_symbol} {check_name}: {status}")

        report.append("")
        report.append("Configuration Summary:")
        report.append(f"  Input Directory: {self.INPUT_DIR}")
        report.append(f"  Output Directory: {self.OUTPUT_DIR}")
        report.append(f"  Database Path: {self.DB_PATH}")
        report.append(f"  Target Concentrations: {self.TARGET_CONCENTRATIONS}")
        report.append(f"  Species Mapping: {len(self.SPECIES_MAPPING)} entries")

        return "\n".join(report)

    def initialize_database(self, reset=False):
        """Initialize the database schema"""
        print("Initializing database...")
        success = self.db_creator.create_database(reset=reset)
        if success:
            print("Database initialized successfully")
            return True
        else:
            print("Failed to initialize database")
            return False

    def load_and_validate_metadata(self):
        """Load and validate metadata - return raw data for analysis"""
        print("Loading and validating metadata...")

        if not os.path.exists(self.METADATA_PATH):
            raise FileNotFoundError(f"Metadata file not found: {self.METADATA_PATH}")

        encodings = ["utf-8", "latin-1", "windows-1252", "cp1252", "iso-8859-1"]
        meta_df = None

        for encoding in encodings:
            try:
                meta_df = pd.read_csv(self.METADATA_PATH, sep="\t", encoding=encoding)
                print(f"Successfully read metadata with {encoding} encoding")
                break
            except Exception:
                continue

        if meta_df is None:
            raise ValueError("Failed to read metadata file with supported encodings.")

        required_columns = ["Name"]
        missing_columns = [col for col in required_columns if col not in meta_df.columns]
        if missing_columns:
            raise ValueError(f"Missing required columns in metadata: {missing_columns}")

        # Accept both legacy names (HYEA_5ng...) and instrument names such as
        # PostBlank_HYE_A_10ng_rep3.raw.
        extraction_results = meta_df["Name"].astype(str).str.extract(
            r"HYE[_ ]?([AB])[_ ]([^_]+)", flags=0, expand=True
        )
        meta_df["Type"] = "HYE" + extraction_results[0].str.upper()
        meta_df["Concentration"] = extraction_results[1]

        # Individual matrix exports use an instrument raw-file name in their
        # measurement column (for example 80004.raw). The optional MatrixRun
        # metadata column maps that column back to this logical HYE sample.
        matrix_run_col = next(
            (col for col in meta_df.columns
             if str(col).strip().lower().replace("_", "").replace(" ", "")
             in {"matrixrun", "rawfile", "matrixrawfile"}),
            None,
        )
        if matrix_run_col:
            meta_df["MatrixRun"] = meta_df[matrix_run_col].where(
                meta_df[matrix_run_col].notna() & meta_df[matrix_run_col].astype(str).str.strip().ne(""),
                meta_df["Name"],
            )
        else:
            meta_df["MatrixRun"] = meta_df["Name"]

        if "Acquisition" not in meta_df.columns:
            meta_df["Acquisition"] = pd.NaT

        if meta_df["Type"].isna().any():
            print("Warning: Some sample names do not match HYE_A/HYE_B naming patterns")

        original_count = len(meta_df)
        meta_df = meta_df[meta_df["Concentration"].isin(self.TARGET_CONCENTRATIONS)].copy()
        filtered_count = len(meta_df)

        print(f"Filtered from {original_count} to {filtered_count} rows based on target concentrations")

        meta_df["Acquisition"] = pd.to_datetime(
            meta_df["Acquisition"].astype(str).str.replace('"', "", regex=False),
            errors="coerce",
        )

        meta_df = meta_df.dropna(subset=["Type", "Concentration"]).copy()
        if meta_df["Acquisition"].notna().any():
            missing_acquisition = meta_df["Acquisition"].isna()
            if missing_acquisition.any():
                print(f"Dropping {int(missing_acquisition.sum())} metadata rows without acquisition times")
                meta_df = meta_df[~missing_acquisition].copy()
            meta_df = meta_df.sort_values("Acquisition").reset_index(drop=True)
        else:
            print("No acquisition times supplied; sample pairing will follow metadata row order")
            meta_df = meta_df.reset_index(drop=True)

        return meta_df

    def get_database_config(self):
        """Get database configuration for other classes"""
        return {
            "db_path": self.DB_PATH,
            "input_dir": self.INPUT_DIR,
            "output_dir": self.OUTPUT_DIR,
            "species_mapping": self.SPECIES_MAPPING,
            "ideal_ratios": self.IDEAL_RATIOS,
            "target_concentrations": self.TARGET_CONCENTRATIONS,
        }
