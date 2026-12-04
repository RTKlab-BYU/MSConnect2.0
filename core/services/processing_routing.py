from core.models import DerivativeStatus, ProcessingJob, RawFile, RawFileDerivativeType


def should_queue_spectra_conversion_for_raw_file(raw_file: RawFile, *, processing_job: ProcessingJob | None = None) -> bool:
    raw_path = str(getattr(raw_file, "storage_path", "") or "").strip()
    if not raw_path:
        return False
    # Bruker timsTOF acquisitions are directory bundles and DIA-NN consumes
    # them directly.  ProteoWizard conversion is currently the Thermo RAW
    # handoff only; sending a .d bundle through msconvert creates a misleading
    # queued conversion job and can block the real analysis indefinitely.
    if raw_path.lower().endswith((".mzml", ".mzmlb", ".d")):
        return False
    if processing_job:
        required_engine = _required_engine_for_job(processing_job)
        if required_engine in {"diann", "dia-nn"}:
            # DIA-NN 2.7 consumes Thermo RAW and Bruker .d inputs directly.
            # Do not put an msconvert job between acquisition and analysis.
            return False
        if required_engine and required_engine != "processor":
            return False
    return not raw_file.derivatives.filter(
        derivative_type__in=(RawFileDerivativeType.MZML, RawFileDerivativeType.MZMLB),
        status=DerivativeStatus.READY,
    ).exists()


def is_spectra_conversion_job(job: ProcessingJob) -> bool:
    """Return whether *job* produces an intermediate mzML/mzMLb derivative."""
    metadata = getattr(job, "metadata", None) or {}
    if str(metadata.get("purpose") or "").strip().lower() == "spectra_conversion":
        return True
    return _required_engine_for_job(job) in {"msconvert", "pwiz"}


def job_dependencies_satisfied(job: ProcessingJob) -> bool:
    """Honor explicit job dependencies and keep native DIA-NN jobs runnable."""
    dependency_ids = (getattr(job, "metadata", None) or {}).get("depends_on_job_ids") or []
    if dependency_ids:
        dependencies = list(ProcessingJob.objects.filter(id__in=dependency_ids).select_related("pipeline"))
        if _required_engine_for_job(job) in {"diann", "dia-nn"}:
            conversion_dependency_ids = {
                dependency.pk for dependency in dependencies if is_spectra_conversion_job(dependency)
            }
            dependency_ids = [dependency_id for dependency_id in dependency_ids if dependency_id not in conversion_dependency_ids]
            dependencies = [dependency for dependency in dependencies if dependency.pk not in conversion_dependency_ids]
        dependency_statuses = {dependency.id: dependency.status for dependency in dependencies}
        if len(dependency_statuses) != len(set(dependency_ids)):
            return False
        if any(status != "complete" for status in dependency_statuses.values()):
            return False
    if is_spectra_conversion_job(job):
        raw_file = getattr(job, "raw_file", None)
        if raw_file and any(
            _required_engine_for_job(candidate) in {"diann", "dia-nn"}
            for candidate in raw_file.processing_jobs.all()
            if candidate.pk != job.pk
        ):
            # A conversion left queued from the former DIA-NN workflow is
            # obsolete once a direct-input DIA-NN job exists for this file.
            return False
        return True
    raw_file = getattr(job, "raw_file", None)
    if not raw_file:
        return False
    if _required_engine_for_job(job) in {"diann", "dia-nn"}:
        # Older acquisition-agent records can have a stale queued conversion job. Native
        # DIA-NN input must not wait for that unrelated intermediate job.
        return True
    raw_path = str(getattr(raw_file, "storage_path", "") or "").lower()
    if raw_path.endswith((".mzml", ".mzmlb", ".d")):
        return True
    if raw_file.derivatives.filter(
        derivative_type__in=(RawFileDerivativeType.MZML, RawFileDerivativeType.MZMLB),
        status=DerivativeStatus.READY,
    ).exists():
        return True

    # Existing manually-created jobs may intentionally run DIA-NN directly
    # from vendor RAW.  Only enforce the dependency when this raw file has an
    # explicit conversion job queued by the acquisition-agent/rerun path.
    return not any(
        is_spectra_conversion_job(candidate)
        for candidate in raw_file.processing_jobs.all()
        if candidate.pk != job.pk
    )


def _required_engine_for_job(job: ProcessingJob) -> str:
    metadata = getattr(job, "metadata", None) or {}
    value = metadata.get("required_engine") or metadata.get("engine")
    if value:
        return str(value).strip().lower()
    pipeline = getattr(job, "pipeline", None)
    parameters = getattr(pipeline, "parameters", None) or {}
    return str(parameters.get("required_engine") or parameters.get("adapter") or "").strip().lower()
