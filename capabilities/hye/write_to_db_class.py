"""
Database writing class for HYE protein analysis system.
Handles all write operations to the SQLite database.
"""
import sqlite3
import json
import math
import re
import pandas as pd
import numpy as np  

class WriteToDBClass:
    """Handles all database write operations for protein analysis data"""
    
    def __init__(self, db_path):
        self.db_path = db_path
        
    def _get_connection(self):
        """Get database connection with error handling"""
        try:
            conn = sqlite3.connect(self.db_path)
            return conn
        except Exception as e:
            print(f"Database connection error: {e}")
            raise
            
    def insert_run_info(self, meta_df):
        """
        Insert individual run information into run_info table
        """
        if meta_df is None or len(meta_df) == 0:
            return 0
            
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            insert_sql = '''
                INSERT OR REPLACE INTO run_info 
                (sample_name, hye_tag, concentration, acquisition_timestamp)
                VALUES (?, ?, ?, ?)
            '''
            
            data_tuples = []
            for _, row in meta_df.iterrows():
                data_tuples.append((
                    row['Name'],
                    row['Type'],
                    row['Concentration'],
                    row['Acquisition'].isoformat() if pd.notna(row['Acquisition']) else None
                ))
            
            cursor.executemany(insert_sql, data_tuples)
            conn.commit()
            count = cursor.rowcount
            print(f"Inserted {count} records in run_info table")
            return count
        except Exception as e:
            print(f"Error inserting run info: {e}")
            conn.rollback()
            return 0
        finally:
            conn.close()
            
    def insert_run_pairs(self, sample_pairs):
        """
        Insert sample pair information into run_pairs table
        """
        if not sample_pairs:
            return 0
            
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            insert_sql = '''
                INSERT OR REPLACE INTO run_pairs 
                (pair_id, hyea_file, hyeb_file, hyea_matrix_run, hyeb_matrix_run,
                 concentration, acquisition_order)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            '''
            
            data_tuples = []
            for pair in sample_pairs:
                data_tuples.append((
                    pair['pair_id'],
                    pair['hyea_file'],
                    pair['hyeb_file'],
                    pair.get('hyea_matrix_run', pair['hyea_file']),
                    pair.get('hyeb_matrix_run', pair['hyeb_file']),
                    pair['concentration'],
                    pair['acquisition_order']
                ))
            
            cursor.executemany(insert_sql, data_tuples)
            conn.commit()
            count = cursor.rowcount
            print(f"Inserted {count} records in run_pairs table")
            return count
        except Exception as e:
            print(f"Error inserting run pairs: {e}")
            conn.rollback()
            return 0
        finally:
            conn.close()
            
    def insert_pair_statistics(self, pair_statistics):
        """
        Insert pair statistics into pair_statistics table
        """
        if not pair_statistics:
            return 0
            
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            insert_sql = '''
                INSERT OR REPLACE INTO pair_statistics 
                (pair_id, species, n_proteins, min_ratio, q1_ratio, median_ratio, 
                 q3_ratio, max_ratio, iqr, mean_ratio, std_ratio, cv_percentage)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            '''
            
            data_tuples = []
            for stat in pair_statistics:
                data_tuples.append((
                    stat['pair_id'],
                    stat['species'],
                    stat['n_proteins'],
                    stat['min_ratio'],
                    stat['q1_ratio'],
                    stat['median_ratio'],
                    stat['q3_ratio'],
                    stat['max_ratio'],
                    stat['iqr'],
                    stat['mean_ratio'],
                    stat['std_ratio'],
                    stat['cv_percentage']
                ))
            
            cursor.executemany(insert_sql, data_tuples)
            conn.commit()
            count = cursor.rowcount
            print(f"Inserted {count} records in pair_statistics table")
            return count
        except Exception as e:
            print(f"Error inserting pair statistics: {e}")
            conn.rollback()
            return 0
        finally:
            conn.close()
            
    def insert_protein_ratios(self, protein_ratios):
        """
        Insert individual protein ratios into protein_ratios table
        """
        if not protein_ratios:
            return 0
            
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            insert_sql = '''
                INSERT INTO protein_ratios 
                (pair_id, species, protein_group, protein_accessions, genes, ratio, log2_ratio)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            '''
            
            data_tuples = []
            for ratio in protein_ratios:
                try:
                    ratio_value = float(ratio['ratio'])
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(ratio_value):
                    continue
                # Calculate log2 ratio - handle zero or negative ratios
                try:
                    if ratio_value > 0:
                        log2_ratio = np.log2(ratio_value)
                    else:
                        log2_ratio = None
                except (ValueError, TypeError):
                    log2_ratio = None
                
                data_tuples.append((
                    ratio['pair_id'],
                    ratio['species'],
                    ratio.get('protein_group'),
                    ratio.get('protein_accessions'),
                    ratio.get('genes'),
                    ratio_value,
                    log2_ratio
                ))
            
            cursor.executemany(insert_sql, data_tuples)
            conn.commit()
            count = cursor.rowcount
            print(f"Inserted {count} records in protein_ratios table")
            return count
        except Exception as e:
            print(f"Error inserting protein ratios: {e}")
            conn.rollback()
            return 0
        finally:
            conn.close()

    def insert_quality_metrics(self, quality_metrics):
        if not quality_metrics:
            return 0
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            insert_sql = '''
                INSERT INTO quality_metrics
                (species, mean_ratio, median_ratio, std_ratio, cv_percentage,
                n_proteins, deviation_from_ideal, consistency_score, pair_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            '''
            data_tuples = [
                (species, m['mean_ratio'], m['median_ratio'], m['std_ratio'],
                m['cv_percentage'], m['n_proteins'], m['deviation_from_ideal'],
                m['consistency_score'], m['pair_count'])
                for species, m in quality_metrics.items()
            ]
            cursor.executemany(insert_sql, data_tuples)
            conn.commit()
            return cursor.rowcount
        except Exception as e:
            print(f"Error inserting quality metrics: {e}")
            conn.rollback()
            return 0
        finally:
            conn.close()

    @staticmethod
    def _sample_core(name):
        match = re.search(r"(HYE[_ ]?[AB]_[^_]+_(?:blo|rep)\d+)", str(name), re.IGNORECASE)
        if not match:
            match = re.search(r"(HYE[_ ]?[AB]_[^_]+)", str(name), re.IGNORECASE)
        if not match:
            raise ValueError(f"Cannot identify HYE sample name in metadata: {name}")
        return match.group(1).replace(" ", "_").casefold()

    @staticmethod
    def _json_scalar(value):
        if pd.isna(value):
            return None
        if hasattr(value, "item"):
            value = value.item()
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)

    def replace_matrix_abundance(self, combined_tsv_path, metadata_path):
        """Store combined peptide/protein measurements in matrix_abundance.

        The combined TSV has sample-core columns; metadata maps those columns
        back to the original run names used by run_pairs.
        """
        combined_columns = pd.read_csv(combined_tsv_path, sep="\t", nrows=0).columns.tolist()
        metadata = pd.read_csv(metadata_path, sep="\t", encoding="utf-8-sig", low_memory=False)
        if not {"MatrixType", "EntityId"}.issubset(combined_columns):
            raise ValueError("Combined TSV must contain MatrixType and EntityId columns")
        if "Name" not in metadata.columns:
            raise ValueError("HYE metadata must contain a Name column")

        sample_by_core = {}
        for name in metadata["Name"].dropna().astype(str):
            core = self._sample_core(name)
            if core in sample_by_core and sample_by_core[core] != name:
                raise ValueError(f"Multiple metadata runs map to the same combined TSV sample column: {core}")
            sample_by_core[core] = name
        sample_columns = {
            column: sample_by_core[str(column).casefold()]
            for column in combined_columns
            if str(column).casefold() in sample_by_core
        }
        if not sample_columns:
            raise ValueError("No combined TSV sample columns match HYE_Metadata.txt")

        if "Stripped.Sequence" in combined_columns:
            peptide_count_col = "Stripped.Sequence"
        elif "StrippedSequence" in combined_columns:
            peptide_count_col = "StrippedSequence"
        else:
            peptide_count_col = "EntityId"
        protein_count_col = "Protein.Group" if "Protein.Group" in combined_columns else "EntityId"
        measurement_columns = set(sample_columns)
        excluded = {"MatrixType", "EntityId", "SourceMatrix"} | measurement_columns
        attribute_columns = [column for column in combined_columns if column not in excluded]

        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM matrix_abundance")
            insert_sql = """
                INSERT OR REPLACE INTO matrix_abundance
                (matrix_type, entity_id, count_id, sample_name, abundance, source_matrix, attributes_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """
            stored_count = 0
            for chunk in pd.read_csv(combined_tsv_path, sep="\t", chunksize=5000, low_memory=False):
                rows = []
                for _, record in chunk.iterrows():
                    matrix_type = str(record["MatrixType"]).strip().lower()
                    entity_id = record["EntityId"]
                    if matrix_type not in {"peptide", "protein"} or pd.isna(entity_id) or not str(entity_id).strip():
                        continue
                    count_value = record.get(peptide_count_col if matrix_type == "peptide" else protein_count_col, entity_id)
                    count_id = str(count_value).strip() if pd.notna(count_value) else str(entity_id).strip()
                    attributes = {
                        column: self._json_scalar(record[column])
                        for column in attribute_columns
                    }
                    attributes_json = json.dumps(attributes, ensure_ascii=False, separators=(",", ":"))
                    source_matrix = record.get("SourceMatrix")
                    source_matrix = None if pd.isna(source_matrix) else str(source_matrix)

                    for column, sample_name in sample_columns.items():
                        value = record[column]
                        try:
                            abundance = None if pd.isna(value) else float(value)
                        except (TypeError, ValueError):
                            abundance = None
                        rows.append((matrix_type, str(entity_id).strip(), count_id, sample_name,
                                     abundance, source_matrix, attributes_json))
                cursor.executemany(insert_sql, rows)
                stored_count += len(rows)
            conn.commit()
            print(f"Stored {stored_count} peptide/protein abundance records in matrix_abundance")
            return stored_count
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
            
    def clear_analysis_data(self):
        """
        Clear existing analysis data (keeps run_info and run_pairs)
        """
        tables = ['protein_ratios', 'pair_statistics','quality_metrics']
        
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            
            for table in tables:
                cursor.execute(f"DELETE FROM {table}")
                print(f"Cleared data from {table} table")
                
            conn.commit()
            return True
        except Exception as e:
            print(f"Error clearing data: {e}")
            conn.rollback()
            return False
        finally:
            conn.close()
