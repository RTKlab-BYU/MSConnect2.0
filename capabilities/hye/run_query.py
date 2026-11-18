import os, sys, argparse, config
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from query_class import QueryClass

def main():
    BASE_DIR = config.BASE_DIR
    DB_PATH = config.DB_PATH

    parser = argparse.ArgumentParser(description="Query analysis results from the database.")
    parser.add_argument("--table", choices=["run_info", "run_pairs", "pair_statistics",
                                             "protein_ratios", "quality_metrics"], required=True)
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument("--out", help="Optional CSV path to save results")
    args = parser.parse_args()

    q = QueryClass(DB_PATH)
    getters = {
        "run_info": lambda: q.get_run_info(),
        "run_pairs": lambda: q.get_run_pairs(args.start, args.end),
        "pair_statistics": lambda: q.get_pair_statistics(args.start, args.end),
        "protein_ratios": lambda: q.get_protein_ratios(args.start, args.end),
        "quality_metrics": lambda: q.get_quality_metrics(),
    }
    df = getters[args.table]()
    q.close()

    if args.out:
        df.to_csv(args.out, index=False)
        print(f"Saved {len(df)} rows to {args.out}")
    else:
        print(df)

if __name__ == "__main__":
    main()