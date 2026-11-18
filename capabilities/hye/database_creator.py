"""
Database creation module for HYE protein analysis system.
Creates SQLite database with all required tables and schema.
"""

import sqlite3
import os


class DatabaseCreator:
    """Handles creation and initialization of the protein analysis database"""

    def __init__(self, db_path):
        self.db_path = db_path
        self.connection = None

    def create_database(self, reset=False):
        """
        Create the database with all required tables.

        Parameters
        ----------
        reset : bool, default False
            If True, drop existing tables and recreate them.
            If False, keep existing tables and only create missing ones.
        """
        try:
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)

            self.connection = sqlite3.connect(self.db_path)
            cursor = self.connection.cursor()

            if reset:
                print("Reset requested: dropping existing tables...")
                cursor.execute("DROP TABLE IF EXISTS protein_ratios")
                cursor.execute("DROP TABLE IF EXISTS matrix_abundance")
                cursor.execute("DROP TABLE IF EXISTS pair_statistics")
                cursor.execute("DROP TABLE IF EXISTS run_pairs")
                cursor.execute("DROP TABLE IF EXISTS run_info")
                cursor.execute("DROP TABLE IF EXISTS quality_metrics")

            # Create run_info table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS run_info (
                    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sample_name TEXT NOT NULL,
                    hye_tag TEXT NOT NULL,
                    concentration TEXT,
                    acquisition_timestamp DATETIME,
                    file_path TEXT,
                    created_date DATETIME DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(sample_name, hye_tag)
                )
            """)

            # Create run_pairs table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS run_pairs (
                    pair_id TEXT PRIMARY KEY,
                    hyea_file TEXT NOT NULL,
                    hyeb_file TEXT NOT NULL,
                    hyea_matrix_run TEXT,
                    hyeb_matrix_run TEXT,
                    concentration TEXT NOT NULL,
                    acquisition_order INTEGER NOT NULL,
                    created_date TEXT DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (hyea_file) REFERENCES run_info(sample_name),
                    FOREIGN KEY (hyeb_file) REFERENCES run_info(sample_name)
                )
            """)

            # Add matrix-run mapping columns to databases created by older code.
            cursor.execute("PRAGMA table_info(run_pairs)")
            run_pair_columns = {row[1] for row in cursor.fetchall()}
            if "hyea_matrix_run" not in run_pair_columns:
                cursor.execute("ALTER TABLE run_pairs ADD COLUMN hyea_matrix_run TEXT")
            if "hyeb_matrix_run" not in run_pair_columns:
                cursor.execute("ALTER TABLE run_pairs ADD COLUMN hyeb_matrix_run TEXT")

            # Create pair_statistics table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS pair_statistics (
                    stat_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pair_id TEXT NOT NULL,
                    species TEXT NOT NULL,
                    n_proteins INTEGER NOT NULL,
                    min_ratio REAL NOT NULL,
                    q1_ratio REAL NOT NULL,
                    median_ratio REAL NOT NULL,
                    q3_ratio REAL NOT NULL,
                    max_ratio REAL NOT NULL,
                    iqr REAL NOT NULL,
                    mean_ratio REAL NOT NULL,
                    std_ratio REAL NOT NULL,
                    cv_percentage REAL NOT NULL,
                    created_date TEXT DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (pair_id) REFERENCES run_pairs(pair_id),
                    UNIQUE(pair_id, species)
                )
            """)

            # Create protein_ratios table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS protein_ratios (
                    ratio_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pair_id TEXT NOT NULL,
                    species TEXT NOT NULL,
                    protein_group TEXT,
                    protein_accessions TEXT,
                    genes TEXT,
                    ratio REAL NOT NULL,
                    log2_ratio REAL,
                    created_date TEXT DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (pair_id) REFERENCES run_pairs(pair_id)
                )
            """)

            # Original measured values from the combined peptide/protein TSV.
            # One row stores one entity's abundance for one HYE sample.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS matrix_abundance (
                    matrix_type TEXT NOT NULL CHECK (matrix_type IN ('peptide', 'protein')),
                    entity_id TEXT NOT NULL,
                    count_id TEXT NOT NULL,
                    sample_name TEXT NOT NULL,
                    abundance REAL,
                    source_matrix TEXT,
                    attributes_json TEXT,
                    PRIMARY KEY (matrix_type, entity_id, sample_name)
                )
            """)

            # Create quality_metrics table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS quality_metrics (
                    metric_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    species TEXT NOT NULL,
                    mean_ratio REAL,
                    median_ratio REAL,
                    std_ratio REAL,
                    cv_percentage REAL,
                    n_proteins REAL,
                    deviation_from_ideal REAL,
                    consistency_score REAL,
                    pair_count INTEGER,
                    created_date TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)

            self.connection.commit()

            print("Creating indexes if missing...")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_pair_statistics_pair_id ON pair_statistics(pair_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_pair_statistics_species ON pair_statistics(species)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_protein_ratios_pair_id ON protein_ratios(pair_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_protein_ratios_species ON protein_ratios(species)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_matrix_abundance_lookup ON matrix_abundance(matrix_type, sample_name, abundance)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_run_info_concentration ON run_info(concentration)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_run_pairs_concentration ON run_pairs(concentration)")

            self.connection.commit()
            print(f"Database ready at: {self.db_path}")
            return True

        except Exception as e:
            print(f"Error creating database: {e}")
            return False

        finally:
            if self.connection:
                self.connection.close()
