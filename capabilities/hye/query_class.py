import sqlite3

import pandas as pd


class QueryClass:
    """Database query class for the MS QC analysis"""

    def __init__(self, db_path):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path)

    def close(self):
        self.conn.close()

    def get_runs_in_time_window(self, start_time=None, end_time=None):
        """
        Return a list of run names (sample_name) that fall within the given time window.
        If both start_time and end_time are None, return None.
        """
        if start_time is None and end_time is None:
            return None

        query = "SELECT sample_name FROM run_info"
        conditions = []
        params = []

        if start_time:
            conditions.append("acquisition_timestamp >= ?")
            params.append(start_time)

        if end_time:
            conditions.append("acquisition_timestamp <= ?")
            params.append(end_time)

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        df = pd.read_sql_query(query, self.conn, params=params)
        return df["sample_name"].tolist() if not df.empty else []

    def get_protein_ratios(self, start_time=None, end_time=None):
        """
        Retrieve protein ratios, optionally filtered by acquisition time window.
        Includes concentration and acquisition_order from run_pairs.
        """
        run_names = self.get_runs_in_time_window(start_time, end_time)

        query = """
        SELECT DISTINCT pr.*, rp.concentration, rp.acquisition_order
        FROM protein_ratios pr
        JOIN run_pairs rp ON pr.pair_id = rp.pair_id
        JOIN run_info ri
            ON (rp.hyea_file = ri.sample_name OR rp.hyeb_file = ri.sample_name)
        """

        params = []
        if run_names is not None:
            if not run_names:
                return pd.DataFrame()

            placeholders = ",".join("?" for _ in run_names)
            query += f" WHERE ri.sample_name IN ({placeholders})"
            params.extend(run_names)

        df = pd.read_sql_query(query, self.conn, params=params)
        return df

    def get_pair_statistics(self, start_time=None, end_time=None):
        """
        Retrieve pair statistics, optionally filtered by acquisition time window.
        Also includes acquisition_order and concentration from run_pairs.
        """
        run_names = self.get_runs_in_time_window(start_time, end_time)

        query = """
        SELECT DISTINCT ps.*, rp.acquisition_order, rp.concentration
        FROM pair_statistics ps
        JOIN run_pairs rp ON ps.pair_id = rp.pair_id
        JOIN run_info ri
            ON (rp.hyea_file = ri.sample_name OR rp.hyeb_file = ri.sample_name)
        """

        params = []
        if run_names is not None:
            if not run_names:
                return pd.DataFrame()

            placeholders = ",".join("?" for _ in run_names)
            query += f" WHERE ri.sample_name IN ({placeholders})"
            params.extend(run_names)

        df = pd.read_sql_query(query, self.conn, params=params)
        return df

    def get_run_pairs(self, start_time=None, end_time=None):
        """
        Retrieve run pairs, optionally filtered by acquisition time window.
        """
        run_names = self.get_runs_in_time_window(start_time, end_time)

        query = """
        SELECT DISTINCT rp.*,
               hyea.acquisition_timestamp AS hyea_acquisition_timestamp,
               hyeb.acquisition_timestamp AS hyeb_acquisition_timestamp
        FROM run_pairs rp
        LEFT JOIN run_info hyea ON rp.hyea_file = hyea.sample_name
        LEFT JOIN run_info hyeb ON rp.hyeb_file = hyeb.sample_name
        """

        params = []
        if run_names is not None:
            if not run_names:
                return pd.DataFrame()

            placeholders = ",".join("?" for _ in run_names)
            query += (
                f" WHERE rp.hyea_file IN ({placeholders})"
                f" OR rp.hyeb_file IN ({placeholders})"
            )
            params.extend(run_names)
            params.extend(run_names)

        df = pd.read_sql_query(query, self.conn, params=params)
        return df

    def get_entity_sets_by_run(self, matrix_type, sample_names):
        """Return quantified entity-count IDs for each run from stored matrices."""
        if matrix_type not in {"peptide", "protein"}:
            raise ValueError("matrix_type must be 'peptide' or 'protein'")
        sample_names = list(dict.fromkeys(sample_names))
        if not sample_names:
            return {}
        placeholders = ",".join("?" for _ in sample_names)
        query = f"""
            SELECT sample_name, count_id
            FROM matrix_abundance
            WHERE matrix_type = ?
              AND abundance > 0
              AND sample_name IN ({placeholders})
            GROUP BY sample_name, count_id
        """
        rows = self.conn.execute(query, [matrix_type, *sample_names]).fetchall()
        result = {}
        for sample_name, count_id in rows:
            if count_id is not None and str(count_id).strip():
                result.setdefault(sample_name, set()).add(str(count_id).strip())
        return result

    def get_run_info(self):
        """Return all run info records"""
        query = "SELECT * FROM run_info"
        return pd.read_sql_query(query, self.conn)

    def get_quality_metrics(self):
        """
        Return quality metrics if the table exists.
        If it does not exist, return an empty DataFrame.
        """
        try:
            query = "SELECT * FROM quality_metrics"
            return pd.read_sql_query(query, self.conn)
        except Exception:
            return pd.DataFrame()
