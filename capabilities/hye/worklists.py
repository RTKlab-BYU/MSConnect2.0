"""Worklist membership used by HYE calculation and QC."""

from core.models import QcProgram, RunFileRole


def is_active_hye_entry(entry):
    if not entry.is_active:
        return False
    if entry.file_role == RunFileRole.HYE or entry.qc_program == QcProgram.HYE:
        return True
    if getattr(getattr(entry, "qc_standard", None), "analysis_type", "") == "hye_ratio":
        return True
    # Older worklists used the generic QC role for explicitly paired HYE controls.
    return (
        entry.file_role == RunFileRole.QC
        and entry.qc_program == QcProgram.NONE
        and bool(entry.hye_pair_label.strip())
        and entry.run.sample.name.strip().upper() in {"HYE-A", "HYE-B"}
    )


def group_worklist_pairs(entries):
    pairs = {}
    for entry in entries:
        label = entry.hye_pair_label.strip()
        if not label or not is_active_hye_entry(entry):
            continue
        mix = entry.run.sample.name.strip().upper()
        members = pairs.setdefault((entry.worklist_id, label), {})
        members.setdefault(mix, []).append(entry)
    return pairs


def is_complete_pair(members):
    return members.keys() == {"HYE-A", "HYE-B"} and all(len(entries) == 1 for entries in members.values())
