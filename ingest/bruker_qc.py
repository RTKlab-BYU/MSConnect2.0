"""Read chromatogram summaries from Bruker timsTOF raw acquisitions."""

from __future__ import annotations

import sqlite3
import struct
from pathlib import Path


TRACE_LABELS = {"BPC,±All": "BPC", "TIC,+MS": "TIC", "TIC,+AllMS/MS": "MS/MS TIC"}
MAX_TRACE_POINTS = 800


def read_bruker_qc(path: Path) -> dict:
    """Return compact trace data suitable for the QC API from a Bruker .d folder."""
    path = Path(path)
    database = path / "chromatography-data.sqlite" if path.is_dir() else path
    if not database.is_file():
        raise FileNotFoundError(f"Bruker chromatography database not found: {database}")

    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        trace_rows = connection.execute(
            "SELECT Id, Description FROM TraceSources ORDER BY Id"
        ).fetchall()
        stats_rows = {
            row["Trace"]: row
            for row in connection.execute(
                "SELECT Trace, Count, MinValue, MaxValue, ArithmeticMean FROM TraceStatistics"
            )
        }
        traces = []
        for trace in trace_rows:
            label = TRACE_LABELS.get(trace["Description"])
            if not label:
                continue
            times: list[float] = []
            intensities: list[float] = []
            chunks = connection.execute(
                "SELECT Times, Intensities FROM TraceChunks WHERE Trace = ? ORDER BY rowid",
                (trace["Id"],),
            )
            for chunk in chunks:
                time_blob = chunk["Times"] or b""
                intensity_blob = chunk["Intensities"] or b""
                time_count = len(time_blob) // 8
                intensity_count = len(intensity_blob) // 4
                count = min(time_count, intensity_count)
                if not count:
                    continue
                times.extend(value[0] for value in struct.iter_unpack("<d", time_blob[: count * 8]))
                intensities.extend(value[0] for value in struct.iter_unpack("<f", intensity_blob[: count * 4]))

            if not times:
                continue
            stride = max(1, (len(times) + MAX_TRACE_POINTS - 1) // MAX_TRACE_POINTS)
            points = [
                {"time_min": round(times[index], 4), "intensity": round(intensities[index], 3)}
                for index in range(0, len(times), stride)
            ]
            stats = stats_rows.get(trace["Id"])
            traces.append(
                {
                    "name": label,
                    "point_count": len(times),
                    "min_intensity": stats["MinValue"] if stats else min(intensities),
                    "max_intensity": stats["MaxValue"] if stats else max(intensities),
                    "mean_intensity": round(stats["ArithmeticMean"], 3) if stats else round(sum(intensities) / len(intensities), 3),
                    "points": points,
                }
            )
        if not traces:
            raise ValueError("No supported BPC or TIC traces were found in the Bruker acquisition.")

        global_row = connection.execute(
            "SELECT AcquisitionSoftwareVendor, AcquisitionSoftware, AcquisitionSoftwareVersion FROM Globals LIMIT 1"
        ).fetchone()
        result = {
            "source": "bruker_chromatography_data",
            "traces": traces,
            "acquisition_software": {
                "vendor": global_row["AcquisitionSoftwareVendor"] if global_row else "",
                "name": global_row["AcquisitionSoftware"] if global_row else "",
                "version": global_row["AcquisitionSoftwareVersion"] if global_row else "",
            },
        }
        analysis_database = path / "analysis.tdf" if path.is_dir() else database.with_name("analysis.tdf")
        if analysis_database.is_file():
            analysis_connection = sqlite3.connect(f"file:{analysis_database}?mode=ro", uri=True)
            try:
                instrument_values = dict(
                    analysis_connection.execute(
                        "SELECT Key, Value FROM GlobalMetadata WHERE Key IN ('InstrumentVendor', 'InstrumentName', 'InstrumentSerialNumber')"
                    ).fetchall()
                )
            finally:
                analysis_connection.close()
            label = " ".join(
                value for value in (instrument_values.get("InstrumentVendor"), instrument_values.get("InstrumentName")) if value
            )
            serial = instrument_values.get("InstrumentSerialNumber", "")
            if label and serial:
                label = f"{label} ({serial})"
            result["instrument"] = {
                "label": label,
                "key": f"bruker:{serial}" if serial else label.lower().replace(" ", "_"),
                "serial_number": serial,
            }
        return result
    finally:
        connection.close()
