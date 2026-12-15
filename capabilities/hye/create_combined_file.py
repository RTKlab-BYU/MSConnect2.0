"""Combine individual DIA-NN protein and peptide matrices into one TSV."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pandas as pd


def _read_tsv(path: Path) -> pd.DataFrame:
    # DIA-NN matrix exports are UTF-8 in normal use; utf-8-sig also accepts a BOM.
    return pd.read_csv(path, sep="\t", encoding="utf-8-sig", low_memory=False)


def _matrix_type(path: Path) -> str | None:
    name = path.name.lower()
    if ".pg_matrix" in name:
        return "protein"
    if ".pr_matrix" in name:
        return "peptide"
    return None


def _sample_core(sample_name: str) -> str:
    match = re.search(r"(HYE[_ ]?[AB]_[^_]+_(?:blo|rep)\d+)", sample_name, re.IGNORECASE)
    if not match:
        match = re.search(r"(HYE[_ ]?[AB]_[^_]+)", sample_name, re.IGNORECASE)
    if not match:
        raise ValueError(f"Cannot identify an HYE sample from metadata name: {sample_name}")
    return match.group(1).replace(" ", "_")


def _raw_key(value: str) -> str:
    return os.path.basename(str(value).strip().strip('"').replace("\\", "/")).casefold()


def create_combined_file(
    input_dir: str | os.PathLike,
    output_path: str | os.PathLike | None = None,
    metadata_path: str | os.PathLike | None = None,
) -> str:
    """Combine all recognized ``.pg_matrix`` and ``.pr_matrix`` TSVs.

    ``HYE_Metadata.txt`` must have ``Name`` and ``MatrixRun`` columns. MatrixRun
    identifies the raw-file column in the corresponding individual matrix.
    Output rows are tagged with MatrixType and retain source matrix columns;
    abundance columns are named with the matching HYE sample core.
    """
    input_dir = Path(input_dir).expanduser().resolve()
    metadata_path = Path(metadata_path).expanduser().resolve() if metadata_path else input_dir / "HYE_Metadata.txt"
    output_path = Path(output_path).expanduser().resolve() if output_path else input_dir / "combined.tsv"
    if not metadata_path.is_file():
        raise FileNotFoundError(f"HYE metadata file not found: {metadata_path}")

    metadata = _read_tsv(metadata_path)
    if "Name" not in metadata.columns:
        raise ValueError("HYE_Metadata.txt must contain a Name column")
    matrix_col = next((c for c in metadata.columns if str(c).strip().lower().replace("_", "") in {"matrixrun", "rawfile", "matrixrawfile"}), None)
    if matrix_col is None:
        raise ValueError("HYE_Metadata.txt must contain MatrixRun (the .raw matrix column name)")

    raw_to_sample = {}
    for _, row in metadata.iterrows():
        raw_value = row[matrix_col]
        if pd.isna(raw_value) or not str(raw_value).strip():
            continue
        raw_to_sample[_raw_key(raw_value)] = _sample_core(str(row["Name"]))

    matrix_paths = sorted(p for p in input_dir.glob("*.tsv") if _matrix_type(p) and p.resolve() != output_path)
    if not matrix_paths:
        raise FileNotFoundError(f"No .pg_matrix or .pr_matrix TSV files found in {input_dir}")

    frames = []
    for path in matrix_paths:
        kind = _matrix_type(path)
        frame = _read_tsv(path)
        raw_columns = [c for c in frame.columns if str(c).strip().lower().endswith(".raw")]
        if len(raw_columns) != 1:
            raise ValueError(f"Expected exactly one .raw abundance column in {path.name}; found {raw_columns}")
        raw_column = raw_columns[0]
        sample_column = raw_to_sample.get(_raw_key(raw_column))
        if sample_column is None:
            raise ValueError(f"No metadata row maps raw column {raw_column!r} in {path.name}")

        entity_candidates = ("Protein.Group",) if kind == "protein" else ("Precursor.Id", "Modified.Sequence", "Stripped.Sequence")
        entity_column = next((c for c in entity_candidates if c in frame.columns), None)
        if entity_column is None:
            raise ValueError(f"No recognized entity identifier in {path.name}; expected one of {entity_candidates}")

        frame = frame.rename(columns={raw_column: sample_column})
        frame.insert(0, "MatrixType", kind)
        frame.insert(1, "EntityId", frame[entity_column].astype("string"))
        frame["SourceMatrix"] = path.name
        frames.append(frame)

    combined = pd.concat(frames, ignore_index=True, sort=False)
    abundance_columns = sorted({sample for sample in raw_to_sample.values() if sample in combined.columns})
    # A matrix can contain duplicate entity rows. Keep one record per entity and
    # sum quantified duplicate abundances while retaining the first annotation.
    key_columns = ["MatrixType", "EntityId"]
    other_columns = [c for c in combined.columns if c not in key_columns + abundance_columns]
    aggregations = {c: "first" for c in other_columns}
    aggregations.update({c: "sum" for c in abundance_columns})
    combined = combined.groupby(key_columns, as_index=False, dropna=False, sort=False).agg(aggregations)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    combined.to_csv(output_path, sep="\t", index=False)
    print(f"Combined {len(matrix_paths)} matrices into {output_path} ({len(combined)} entity rows)")
    return str(output_path)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dir", nargs="?", default="test_files")
    parser.add_argument("--output")
    parser.add_argument("--metadata")
    args = parser.parse_args()
    create_combined_file(args.input_dir, args.output, args.metadata)
