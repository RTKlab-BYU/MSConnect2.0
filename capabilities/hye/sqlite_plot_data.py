"""Convert a standalone HYE SQLite database to the shared renderer's input."""
import math
from datetime import datetime

try:
    from .plot_renderer import PairPlotData, SPECIES_ORDER
    from .query_class import QueryClass
except ImportError:
    from plot_renderer import PairPlotData, SPECIES_ORDER
    from query_class import QueryClass

SPECIES_NAMES = dict(zip(("Human", "Yeast", "Ecoli"), SPECIES_ORDER))


def load_plot_data(db_path, start_time=None, end_time=None):
    query = QueryClass(db_path)
    try:
        pairs = query.get_run_pairs(start_time, end_time)
        if pairs.empty:
            return []
        ratio_frame = query.get_protein_ratios(start_time, end_time)
        samples = set(pairs['hyea_file']) | set(pairs['hyeb_file'])
        entities = {kind: query.get_entity_sets_by_run(kind, samples) for kind in ('protein', 'peptide')}
        result = []
        for pair in pairs.to_dict('records'):
            days = set()
            for column in ('hyea_acquisition_timestamp', 'hyeb_acquisition_timestamp'):
                value = pair.get(column)
                if value:
                    days.add(datetime.fromisoformat(str(value).replace('Z', '+00:00')).date().isoformat())
            counts = {}
            for kind, runs in entities.items():
                a = runs.get(pair['hyea_file'], set())
                b = runs.get(pair['hyeb_file'], set())
                counts.update({f'{kind}_hyea_count': len(a), f'{kind}_shared_count': len(a & b), f'{kind}_hyeb_count': len(b)})
            ratios = {}
            if not ratio_frame.empty:
                for row in ratio_frame[ratio_frame['pair_id'] == pair['pair_id']].to_dict('records'):
                    value = row['ratio']
                    if value is not None and value > 0 and math.isfinite(value):
                        species = SPECIES_NAMES.get(row['species'], row['species'])
                        ratios.setdefault(species, []).append(-math.log2(value))
            result.append(PairPlotData(key=pair['pair_id'], acquisition_days=tuple(sorted(days)),
                                      log2_ratios=ratios, counts=counts, acquisition_order=pair['acquisition_order']))
        return result
    finally:
        query.close()
