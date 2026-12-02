"""Read plot data from the SQLite output of the shared HYE pipeline."""

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

from .main import main
from .query_class import QueryClass


ORGANISMS = {
    "Human": "Homo sapiens",
    "Yeast": "Saccharomyces cerevisiae",
    "Ecoli": "Escherichia coli",
}


def read_matrix_results(db_path):
    query = QueryClass(db_path)
    try:
        pair = query.get_run_pairs().iloc[0]
        runs = [pair["hyea_file"], pair["hyeb_file"]]
        counts = {}
        for kind in ("protein", "peptide"):
            entities = query.get_entity_sets_by_run(kind, runs)
            a, b = (entities.get(run, set()) for run in runs)
            counts.update({
                f"{kind}_hyea_count": len(a),
                f"{kind}_shared_count": len(a & b),
                f"{kind}_hyeb_count": len(b),
            })

        ratios = defaultdict(list)
        for row in query.get_protein_ratios().itertuples(index=False):
            if row.species in ORGANISMS and math.isfinite(row.ratio) and row.ratio > 0:
                ratios[ORGANISMS[row.species]].append(-math.log2(row.ratio))

        statistics = {
            ORGANISMS[row.species]: float(row.median_ratio)
            for row in query.get_pair_statistics().itertuples(index=False)
            if row.species in ORGANISMS and math.isfinite(row.median_ratio)
        }
        return {"counts": counts, "log2_ratios": dict(ratios), "median_b_over_a": statistics}
    finally:
        query.close()


if __name__ == "__main__":
    # The worker gives this process its own HYE_DB_PATH and input directory.
    input_dir, output_dir, result_file = sys.argv[1:]
    result = main("ingest", input_dir=input_dir, output_dir=output_dir, target_concentrations=["worklist"])
    Path(result_file).write_text(json.dumps(read_matrix_results(result["db_path"])), encoding="utf-8")
