# ============================================
# REFACTORED analysis_class.py
# ============================================
import pandas as pd
import numpy as np
import re
import os
import glob
try:
    import chardet
except ImportError:  # UTF-8 TSVs do not need the optional detector.
    chardet = None
from collections import deque  # optional, for efficient FIFO queues

class AnalysisClass:
    """Modular analysis class with single-responsibility functions"""
    
    def __init__(self, input_dir, species_mapping, ideal_ratios):
        self.input_dir = input_dir
        self.species_mapping = species_mapping
        self.ideal_ratios = ideal_ratios
    
    # ==================== UTILITY FUNCTIONS ====================
    
    def extract_sample_core(self, sample_name):
        """Extract core sample identifier from sample name"""
        if not isinstance(sample_name, str):
            return None
        
        patterns = [
            r'(HYE[_]?[AB]_[^_]+_(?:blo|rep)\d+)',
            r'(HYE[_]?[AB]_[^_]+)',
            r'(HYE[AB]_[^_]+_(?:blo|rep)\d+)',
            r'(HYE[AB]_[^_]+_blo\d+)',  # HYEA_5ng_blo1
            r'(HYE[AB]_[^_]+)',          # HYEA_5ng
            r'(HYE[AB].*)'               # HYEA_anything
        ]
        
        for pattern in patterns:
            match = re.search(pattern, sample_name)
            if match:
                return match.group(1)
        return None
    
    def extract_species(self, protein_names):
        """Extract species from protein names column"""
        if not isinstance(protein_names, str):
            return 'Unknown'
        protein_names_upper = protein_names.upper()
        for key, species in self.species_mapping.items():
            if key in protein_names_upper:
                return species
        return 'Unknown'
    
    # ==================== SAMPLE PAIRING FUNCTIONS ====================
    
    def create_sample_pairs(self, meta_df, max_wait_hours=24, experiment_window_hours=24):
        """
        Create HYEA/HYEB pairs using FIFO queues and experiment windows.

        Rules:
        1. Pair within the same concentration only.
        2. First acquired HYEA pairs with first acquired HYEB.
        3. If a run waits longer than max_wait_hours without a mate, remove it.
        4. All runs inside the same experiment window belong to the same experiment.
        5. When a run falls outside the current experiment window, clear leftover
           unmatched runs and start a new experiment window.

        Parameters:
        -----------
        meta_df : pd.DataFrame
            Must contain columns: 'Concentration', 'Type', 'Name', 'Acquisition'
            (Acquisition should be datetime or convertible).
        max_wait_hours : int or float, default 24
            Maximum hours a run can wait for its partner before being discarded.
        experiment_window_hours : int or float, default 24
            Hours defining one experimental block. Runs beyond this window from
            the block start start a new block.

        Returns:
        --------
        pd.DataFrame
            Columns: pair_id, hyea_file, hyeb_file, concentration, acquisition_order,
            hyea_core, hyeb_core, hyea_acquisition, hyeb_acquisition, pair_time_diff_hours
        """
        # Ensure Acquisition is datetime
        if 'Acquisition' not in meta_df.columns:
            meta_df = meta_df.copy()
            meta_df['Acquisition'] = pd.NaT
        if not pd.api.types.is_datetime64_any_dtype(meta_df['Acquisition']):
            meta_df = meta_df.copy()
            meta_df['Acquisition'] = pd.to_datetime(meta_df['Acquisition'], errors='coerce')

        if meta_df['Acquisition'].notna().sum() == 0:
            return self._create_sample_pairs_without_acquisition(meta_df)

        # If some timestamps exist, incomplete rows cannot participate in
        # chronological windows; retain the previous behavior for those rows.
        meta_df = meta_df.dropna(subset=['Acquisition']).copy()
        if meta_df.empty:
            return pd.DataFrame()

        pair_data = []
        max_wait = pd.Timedelta(hours=max_wait_hours)
        experiment_window = pd.Timedelta(hours=experiment_window_hours)

        for conc, group in meta_df.groupby('Concentration'):
            group = group.sort_values('Acquisition').copy()

            waiting_hyea = deque()   # stores rows as dicts (or Series)
            waiting_hyeb = deque()
            pair_number = 1
            experiment_start = None

            for _, row in group.iterrows():
                current_time = row['Acquisition']

                # Start the first experiment window
                if experiment_start is None:
                    experiment_start = current_time

                # If current run is outside the experiment window,
                # clear leftovers and start a new window
                if current_time - experiment_start > experiment_window:
                    waiting_hyea.clear()
                    waiting_hyeb.clear()
                    experiment_start = current_time

                # Remove runs that have waited too long
                while waiting_hyea and current_time - waiting_hyea[0]['Acquisition'] > max_wait:
                    waiting_hyea.popleft()
                while waiting_hyeb and current_time - waiting_hyeb[0]['Acquisition'] > max_wait:
                    waiting_hyeb.popleft()

                # Add current run to the proper queue
                if row['Type'] == 'HYEA':
                    waiting_hyea.append(row)
                elif row['Type'] == 'HYEB':
                    waiting_hyeb.append(row)
                else:
                    continue  # skip unknown types

                # FIFO pairing: first A with first B
                while waiting_hyea and waiting_hyeb:
                    hyea_row = waiting_hyea.popleft()
                    hyeb_row = waiting_hyeb.popleft()

                    pair_id = f"{conc}_pair_{pair_number}"
                    pair_data.append({
                        'pair_id': pair_id,
                        'hyea_file': hyea_row['Name'],
                        'hyeb_file': hyeb_row['Name'],
                        'hyea_matrix_run': hyea_row.get('MatrixRun', hyea_row['Name']),
                        'hyeb_matrix_run': hyeb_row.get('MatrixRun', hyeb_row['Name']),
                        'concentration': conc,
                        'acquisition_order': pair_number,
                        'hyea_core': self.extract_sample_core(hyea_row['Name']),
                        'hyeb_core': self.extract_sample_core(hyeb_row['Name']),
                        'hyea_acquisition': hyea_row['Acquisition'],
                        'hyeb_acquisition': hyeb_row['Acquisition'],
                        'pair_time_diff_hours': abs(
                            (hyeb_row['Acquisition'] - hyea_row['Acquisition']).total_seconds()
                        ) / 3600.0
                    })
                    pair_number += 1

        return pd.DataFrame(pair_data)

    def _create_sample_pairs_without_acquisition(self, meta_df):
        """Pair FIFO runs by concentration when metadata has no timestamps."""
        pair_data = []
        for concentration, group in meta_df.groupby('Concentration', sort=False):
            waiting_hyea, waiting_hyeb = deque(), deque()
            pair_number = 1
            for _, row in group.iterrows():
                if row.get('Type') == 'HYEA':
                    waiting_hyea.append(row)
                elif row.get('Type') == 'HYEB':
                    waiting_hyeb.append(row)

                while waiting_hyea and waiting_hyeb:
                    hyea_row = waiting_hyea.popleft()
                    hyeb_row = waiting_hyeb.popleft()
                    pair_data.append({
                        'pair_id': f"{concentration}_pair_{pair_number}",
                        'hyea_file': hyea_row['Name'],
                        'hyeb_file': hyeb_row['Name'],
                        'hyea_matrix_run': hyea_row.get('MatrixRun', hyea_row['Name']),
                        'hyeb_matrix_run': hyeb_row.get('MatrixRun', hyeb_row['Name']),
                        'concentration': concentration,
                        'acquisition_order': pair_number,
                        'hyea_core': self.extract_sample_core(hyea_row['Name']),
                        'hyeb_core': self.extract_sample_core(hyeb_row['Name']),
                        'hyea_acquisition': pd.NaT,
                        'hyeb_acquisition': pd.NaT,
                        'pair_time_diff_hours': None,
                    })
                    pair_number += 1
        return pd.DataFrame(pair_data)
    
    def find_matching_columns(self, df, pair_df):
        """Identify and match dataframe columns to known sample pairs"""
        all_columns = df.columns.tolist()
        
        # Create mapping of core names to full column names
        core_to_column = {}
        for col in all_columns:
            core = self.extract_sample_core(col)
            if core:
                core_to_column[core] = col
        
        # Match pairs to columns
        valid_pairs = []
        for _, pair in pair_df.iterrows():
            hyea_core = pair['hyea_core']
            hyeb_core = pair['hyeb_core']
            
            if hyea_core in core_to_column and hyeb_core in core_to_column:
                valid_pairs.append({
                    'hyea_column': core_to_column[hyea_core],
                    'hyeb_column': core_to_column[hyeb_core],
                    'hyea_original': pair['hyea_file'],
                    'hyeb_original': pair['hyeb_file'],
                    'pair_id': pair['pair_id'],
                    'concentration': pair['concentration'],
                    'acquisition_order': pair['acquisition_order']
                })
        
        return valid_pairs
    
    # ==================== STATISTICAL FUNCTIONS ====================
    
    def calculate_iqr(self, series):
        """Calculate interquartile range for a series"""
        q1 = series.quantile(0.25)
        q3 = series.quantile(0.75)
        return q3 - q1
    
    def remove_outliers_iqr(self, series):
        """Remove outliers using IQR method"""
        q1 = series.quantile(0.25)
        q3 = series.quantile(0.75)
        iqr = q3 - q1
        lower_bound = q1 - 1.5 * iqr
        upper_bound = q3 + 1.5 * iqr
        
        return series[(series >= lower_bound) & (series <= upper_bound)]
    
    def clean_ratios(self, ratios_series):
        """Clean ratio data - remove zeros and outliers"""
        clean_ratios = ratios_series.replace([np.inf, -np.inf], np.nan).dropna()
        clean_ratios = clean_ratios[clean_ratios > 0]
        
        if len(clean_ratios) == 0:
            return clean_ratios
        
        return self.remove_outliers_iqr(clean_ratios)
    
    def calculate_pair_statistics(self, ratios_series):
        """Calculate comprehensive statistics for a ratio series"""
        if len(ratios_series) == 0:
            return None
        
        iqr = self.calculate_iqr(ratios_series)
        mean_ratio = ratios_series.mean()
        std_ratio = ratios_series.std()
        
        stats = {
            'n_proteins': len(ratios_series),
            'min_ratio': float(ratios_series.min()),
            'q1_ratio': float(ratios_series.quantile(0.25)),
            'median_ratio': float(ratios_series.median()),
            'q3_ratio': float(ratios_series.quantile(0.75)),
            'max_ratio': float(ratios_series.max()),
            'iqr': float(iqr),
            'mean_ratio': float(mean_ratio),
            'std_ratio': float(std_ratio),
        }
        
        # Calculate CV percentage
        if mean_ratio != 0:
            stats['cv_percentage'] = float((std_ratio / mean_ratio) * 100)
        else:
            stats['cv_percentage'] = float('nan')
        
        return stats
    
    def calculate_percent_error(self, actual_ratio, species):
        """Calculate percent error from ideal ratio"""
        if species not in self.ideal_ratios:
            return None
        
        ideal = self.ideal_ratios[species]
        return abs(actual_ratio - ideal) / ideal * 100
    
    # ==================== DATA PROCESSING FUNCTIONS ====================
    
    def process_single_pair(self, df, pair_info, protein_cols):
        """Process a single sample pair"""
        hyea_col = pair_info['hyea_column']
        hyeb_col = pair_info['hyeb_column']
        pair_id = pair_info['pair_id']
        
        # Get the data for this pair
        pair_df = df[protein_cols + [hyea_col, hyeb_col]].copy()
        pair_df = pair_df.dropna(subset=[hyea_col, hyeb_col])
        
        if len(pair_df) == 0:
            return None, None
        
        # Calculate ratios
        pair_df['ratio'] = pair_df[hyeb_col] / pair_df[hyea_col]
        
        # Extract species
        protein_names_col = protein_cols[1] if len(protein_cols) > 1 else protein_cols[0]
        pair_df['species'] = pair_df[protein_names_col].apply(self.extract_species)
        pair_df = pair_df[pair_df['species'] != 'Unknown']
        
        protein_ratios = []
        pair_statistics = []
        
        # Process each species
        for species in ['Human', 'Yeast', 'Ecoli']:
            species_df = pair_df[pair_df['species'] == species]
            if len(species_df) == 0:
                continue
            
            # Clean ratios
            clean_ratios = self.clean_ratios(species_df['ratio'])
            
            if len(clean_ratios) == 0:
                continue
            
            # Calculate statistics
            stats = self.calculate_pair_statistics(clean_ratios)
            if stats:
                stats['pair_id'] = pair_id
                stats['species'] = species
                stats['concentration'] = pair_info['concentration']
                stats['acquisition_order'] = pair_info['acquisition_order']
                pair_statistics.append(stats)
            
            # Store individual protein ratios with percent error
            for _, row in species_df.iterrows():
                ratio_value = float(row['ratio'])
                if not np.isfinite(ratio_value) or ratio_value <= 0:
                    continue
                ratio_data = {
                    'pair_id': pair_id,
                    'species': species,
                    'ratio': ratio_value,
                    'concentration': pair_info['concentration'],
                    'acquisition_order': pair_info['acquisition_order'],
                    'percent_error': self.calculate_percent_error(ratio_value, species)
                }
                
                # Add available protein information
                for col in ['Protein.Group', 'PG.ProteinAccessions', 'Genes']:
                    if col in row and pd.notna(row[col]):
                        key = col.lower().replace('.', '_')
                        ratio_data[key] = str(row[col])
                
                protein_ratios.append(ratio_data)
        
        return protein_ratios, pair_statistics
    
    def process_protein_files(self, pair_df):
        """Process wide tables and individual per-run protein matrices."""
        tsv_files = sorted(glob.glob(os.path.join(self.input_dir, "*.tsv")))

        all_protein_ratios, all_pair_stats = self._process_individual_pg_matrices(tsv_files, pair_df)
        
        for file_path in tsv_files:
            file_name = os.path.basename(file_path)
            # Precursor matrices also contain Protein.Group annotations.
            # They must never enter either protein-analysis path.
            if ".pr_matrix" in file_name.lower():
                continue
            
            try:
                # Detect encoding and read file
                with open(file_path, 'rb') as f:
                    encoding = (chardet.detect(f.read())['encoding'] if chardet else None) or 'utf-8'
                
                df = pd.read_csv(file_path, sep='\t', encoding=encoding, engine='python')

                # The orchestrator's combined TSV contains both matrix types.
                # Protein ratio analysis must only see protein-group rows.
                if 'MatrixType' in df.columns:
                    df = df[df['MatrixType'].astype(str).str.lower() == 'protein'].copy()
                    if df.empty:
                        continue

                # Individual PG matrices are handled together by raw-file ID below.
                if 'Protein.Group' in df.columns and self._raw_matrix_columns(df.columns):
                    continue
                
                # Find protein information columns
                protein_cols = []
                for col in ['Protein.Group', 'Protein.Names', 'Genes', 'PG.ProteinAccessions']:
                    if col in df.columns:
                        protein_cols.append(col)
                
                if not protein_cols:
                    continue
                
                # Find valid sample pairs in this file
                valid_pairs = self.find_matching_columns(df, pair_df)
                
                if not valid_pairs:
                    continue
                
                # Process each pair
                for pair_info in valid_pairs:
                    protein_ratios, pair_statistics = self.process_single_pair(
                        df, pair_info, protein_cols
                    )
                    
                    if protein_ratios:
                        all_protein_ratios.extend(protein_ratios)
                    if pair_statistics:
                        all_pair_stats.extend(pair_statistics)
                        
            except Exception as e:
                print(f"Error processing {file_path}: {str(e)}")
                continue
        
        return {
            'protein_ratios': all_protein_ratios,
            'pair_statistics': all_pair_stats,
            'sample_pairs': pair_df.to_dict('records')
        }

    @staticmethod
    def _normalize_matrix_run(value):
        """Normalize a raw-file reference from metadata or a matrix header."""
        value = str(value).strip().strip('"').replace('\\', '/')
        return os.path.basename(value).lower()

    @staticmethod
    def _raw_matrix_columns(columns):
        return [col for col in columns if str(col).strip().lower().endswith('.raw')]

    def _process_individual_pg_matrices(self, tsv_files, pair_df):
        """Join single-run PG matrices by Protein.Group and calculate pair ratios."""
        run_tables = {}
        run_sources = {}
        for file_path in sorted(tsv_files):
            # Identify the matrix type by its export name, not Protein.Group:
            # DIA-NN precursor matrices carry that annotation too.
            if ".pg_matrix" not in os.path.basename(file_path).lower():
                continue
            try:
                with open(file_path, 'rb') as handle:
                    encoding = (chardet.detect(handle.read())['encoding'] if chardet else None) or 'utf-8'
                frame = pd.read_csv(file_path, sep='\t', encoding=encoding, engine='python')
            except Exception as exc:
                print(f"Error reading protein matrix {file_path}: {exc}")
                continue

            raw_columns = self._raw_matrix_columns(frame.columns)
            if 'Protein.Group' not in frame.columns or len(raw_columns) != 1:
                continue
            run_key = self._normalize_matrix_run(raw_columns[0])
            if run_key in run_tables:
                raise ValueError(
                    f"Multiple protein matrices found for {run_key}: "
                    f"{run_sources[run_key]} and {file_path}"
                )
            run_tables[run_key] = (frame, raw_columns[0])
            run_sources[run_key] = file_path

        all_protein_ratios, all_pair_stats = [], []
        if not run_tables:
            return all_protein_ratios, all_pair_stats
        for _, pair in pair_df.iterrows():
            hyea_ref = pair.get('hyea_matrix_run')
            hyeb_ref = pair.get('hyeb_matrix_run')
            if pd.isna(hyea_ref) or not str(hyea_ref).strip():
                hyea_ref = pair['hyea_file']
            if pd.isna(hyeb_ref) or not str(hyeb_ref).strip():
                hyeb_ref = pair['hyeb_file']
            hyea_entry = run_tables.get(self._normalize_matrix_run(hyea_ref))
            hyeb_entry = run_tables.get(self._normalize_matrix_run(hyeb_ref))
            if hyea_entry is None or hyeb_entry is None:
                print(
                    f"Skipping {pair['pair_id']}: PG matrix not found for "
                    f"{hyea_ref if hyea_entry is None else hyeb_ref}; "
                    "set MatrixRun in HYE_Metadata.txt to the .raw column name."
                )
                continue

            hyea_frame, hyea_value_col = hyea_entry
            hyeb_frame, hyeb_value_col = hyeb_entry
            protein_info_cols = [
                col for col in ['Protein.Group', 'Protein.Names', 'Genes',
                                'PG.ProteinAccessions', 'Protein.Ids']
                if col in hyea_frame.columns
            ]
            if not protein_info_cols:
                continue

            hyea = hyea_frame[protein_info_cols + [hyea_value_col]].copy()
            hyeb = hyeb_frame[['Protein.Group', hyeb_value_col]].copy()
            hyea = hyea.rename(columns={hyea_value_col: '__hyea_value'})
            hyeb = hyeb.rename(columns={hyeb_value_col: '__hyeb_value'})
            combined = hyea.merge(hyeb, on='Protein.Group', how='inner')

            protein_cols = [col for col in protein_info_cols if col in combined.columns]
            pair_info = {
                'hyea_column': '__hyea_value',
                'hyeb_column': '__hyeb_value',
                'pair_id': pair['pair_id'],
                'concentration': pair['concentration'],
                'acquisition_order': pair['acquisition_order'],
            }
            ratios, statistics = self.process_single_pair(combined, pair_info, protein_cols)
            if ratios:
                all_protein_ratios.extend(ratios)
            if statistics:
                all_pair_stats.extend(statistics)

        return all_protein_ratios, all_pair_stats
    
    # ==================== QUALITY METRICS FUNCTIONS ====================
    
    def calculate_quality_metrics(self, pair_statistics):
        """Calculate overall quality metrics from pair statistics"""
        if not pair_statistics:
            return {}
        
        stats_df = pd.DataFrame(pair_statistics)
        quality_metrics = {}
        
        for species in ['Human', 'Yeast', 'Ecoli']:
            species_data = stats_df[stats_df['species'] == species]
            if species_data.empty:
                continue
            
            ideal_ratio = self.ideal_ratios.get(species, 1.0)
            
            metrics = {
                'mean_ratio': float(species_data['mean_ratio'].mean()),
                'median_ratio': float(species_data['median_ratio'].median()),
                'std_ratio': float(species_data['std_ratio'].mean()),
                'cv_percentage': float(species_data['cv_percentage'].mean()),
                'n_proteins': float(species_data['n_proteins'].mean()),
                'deviation_from_ideal': float(abs(species_data['mean_ratio'].mean() - ideal_ratio)),
                'consistency_score': float(100 - species_data['cv_percentage'].mean()),
                'pair_count': len(species_data)
            }
            
            quality_metrics[species] = metrics
        
        return quality_metrics
