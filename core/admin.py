from django.contrib import admin

from .models import (
    AcquisitionAgent,
    AcquisitionRoute,
    AcquisitionWorklist,
    AnalysisPreset,
    DeploymentRelease,
    DeploymentSetting,
    DirectUploadSession,
    Experiment,
    Facility,
    FileMatchException,
    HyeMatrixResult,
    HyeMatrixAbundance,
    HyePairStatistic,
    HyeProteinRatio,
    HyeRunInfo,
    HyeTargetProfile,
    IngestionFailure,
    Instrument,
    InstrumentConfiguration,
    Lab,
    LabMembership,
    Peptide,
    PeptideIdentification,
    PeptideQuant,
    PipelineEvent,
    ProcessingJob,
    ProcessingJobArtifact,
    ProcessingNode,
    ProcessingPipeline,
    Project,
    ProjectIntakeRequest,
    Protein,
    ProteinIdentification,
    ProteinQuant,
    RawFile,
    RawFileArchive,
    RawFileArchiveCopy,
    RawFileDerivative,
    Run,
    Sample,
    SampleManifest,
    SampleManifestRow,
    University,
    UserProfile,
    WorklistEntry,
)


@admin.register(AcquisitionAgent)
class AcquisitionAgentAdmin(admin.ModelAdmin):
    list_display = ("name", "token_label", "source_root", "source_root_status", "last_seen_at", "active")
    search_fields = ("name", "token_label", "source_root", "proposed_source_root")
    list_filter = ("source_root_status", "active")


@admin.register(AcquisitionRoute)
class AcquisitionRouteAdmin(admin.ModelAdmin):
    list_display = ("name", "agent", "project", "mode", "source_prefix", "spool_folder", "status")
    search_fields = ("name", "agent__name", "project__code", "source_prefix")
    list_filter = ("mode", "status", "agent")


@admin.register(HyeTargetProfile)
class HyeTargetProfileAdmin(admin.ModelAdmin):
    list_display = ("name", "version", "active", "updated_at")
    search_fields = ("name", "version")
    list_filter = ("active",)


@admin.register(HyeMatrixResult)
class HyeMatrixResultAdmin(admin.ModelAdmin):
    list_display = ("id", "pair_label", "concentration", "a_job", "b_job", "calculation_version", "updated_at")
    search_fields = ("pair_label", "a_job__run__run_name", "b_job__run__run_name")
    list_filter = ("calculation_version", "concentration")


@admin.register(HyeRunInfo)
class HyeRunInfoAdmin(admin.ModelAdmin):
    list_display = ("sample_name", "hye_tag", "concentration", "run", "acquisition_timestamp", "worklist")
    search_fields = ("sample_name", "file_path", "batch_label")
    list_filter = ("hye_tag", "concentration")


@admin.register(HyeMatrixAbundance)
class HyeMatrixAbundanceAdmin(admin.ModelAdmin):
    list_display = ("run_info", "job", "matrix_type", "entity_id", "count_id", "abundance")
    search_fields = ("entity_id", "count_id", "job__run__run_name", "run_info__sample_name")
    list_filter = ("matrix_type",)


@admin.register(HyeProteinRatio)
class HyeProteinRatioAdmin(admin.ModelAdmin):
    list_display = ("result", "species", "protein_accessions", "ratio", "log2_ratio")
    search_fields = ("protein_group", "protein_accessions", "genes")
    list_filter = ("species",)


@admin.register(HyePairStatistic)
class HyePairStatisticAdmin(admin.ModelAdmin):
    list_display = ("result", "species", "n_proteins", "median_ratio", "cv_percentage")
    search_fields = ("species", "result__pair_label")
    list_filter = ("species",)


@admin.register(University)
class UniversityAdmin(admin.ModelAdmin):
    list_display = ("name", "abbreviation", "active", "updated_at")
    search_fields = ("name", "abbreviation")
    list_filter = ("active",)


@admin.register(Facility)
class FacilityAdmin(admin.ModelAdmin):
    list_display = ("name", "university", "slug", "active")
    search_fields = ("name", "slug", "university__name")
    list_filter = ("active", "university")


@admin.register(Lab)
class LabAdmin(admin.ModelAdmin):
    list_display = ("name", "facility", "pi", "active")
    search_fields = ("name", "slug", "pi__username", "facility__name")
    list_filter = ("active", "facility")


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "global_role", "phone")
    search_fields = ("user__username", "user__email", "phone")
    list_filter = ("global_role",)


@admin.register(LabMembership)
class LabMembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "lab", "role", "active")
    search_fields = ("user__username", "lab__name")
    list_filter = ("role", "active", "lab")


@admin.register(Instrument)
class InstrumentAdmin(admin.ModelAdmin):
    list_display = ("nickname", "instrument_type", "manufacturer", "model", "facility", "active")
    search_fields = ("nickname", "manufacturer", "model", "serial_number")
    list_filter = ("instrument_type", "facility", "active")


@admin.register(InstrumentConfiguration)
class InstrumentConfigurationAdmin(admin.ModelAdmin):
    list_display = ("name", "facility", "lc_instrument", "ms_instrument", "active")
    search_fields = ("name", "method_name", "column_description")
    list_filter = ("facility", "active")


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "lab", "pi", "status")
    search_fields = ("code", "title", "lab__name", "pi__username")
    list_filter = ("status", "lab")


@admin.register(AnalysisPreset)
class AnalysisPresetAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "analysis_type", "active", "updated_at")
    search_fields = ("code", "name", "description")
    list_filter = ("analysis_type", "active")


@admin.register(ProjectIntakeRequest)
class ProjectIntakeRequestAdmin(admin.ModelAdmin):
    list_display = ("id", "requested_title", "lab", "status", "submitted_by", "reviewed_by", "promoted_project")
    search_fields = ("requested_title", "requested_code", "submitted_by__username", "lab__name")
    list_filter = ("status", "lab")


@admin.register(Experiment)
class ExperimentAdmin(admin.ModelAdmin):
    list_display = ("name", "project", "started_on", "ended_on")
    search_fields = ("name", "project__code", "project__title")
    list_filter = ("project__lab",)


@admin.register(SampleManifest)
class SampleManifestAdmin(admin.ModelAdmin):
    list_display = ("name", "experiment", "analysis_preset", "status", "uploaded_by", "created_at")
    search_fields = ("name", "source_filename", "experiment__name", "experiment__project__code")
    list_filter = ("status", "analysis_preset", "experiment__project__lab")


@admin.register(SampleManifestRow)
class SampleManifestRowAdmin(admin.ModelAdmin):
    list_display = ("manifest", "row_number", "sample_name", "expected_filename", "matched_run")
    search_fields = ("sample_name", "external_id", "expected_filename", "manifest__name")
    list_filter = ("manifest__experiment__project__lab",)


@admin.register(Sample)
class SampleAdmin(admin.ModelAdmin):
    list_display = ("name", "external_id", "experiment", "species", "submitted_by")
    search_fields = ("name", "external_id", "species", "experiment__name")
    list_filter = ("species", "experiment__project__lab")


@admin.register(Run)
class RunAdmin(admin.ModelAdmin):
    list_display = ("worklist_position", "run_name", "sample", "file_role", "qc_program", "configuration", "status")
    search_fields = ("run_name", "expected_filename", "sample__name", "configuration__name")
    list_filter = ("status", "file_role", "qc_program", "configuration", "sample__experiment__project__lab")


@admin.register(RawFile)
class RawFileAdmin(admin.ModelAdmin):
    list_display = ("filename", "run", "file_role", "status", "match_confidence", "size_bytes", "imported_at")
    search_fields = ("filename", "checksum_sha256", "source_path", "storage_path")
    list_filter = ("status", "file_role", "run__sample__experiment__project__lab")
    readonly_fields = ("checksum_sha256", "size_bytes", "imported_at")


@admin.register(FileMatchException)
class FileMatchExceptionAdmin(admin.ModelAdmin):
    list_display = ("filename", "status", "project", "resolved_run", "resolved_by", "updated_at")
    search_fields = ("raw_file__filename", "raw_file__source_path", "reason", "project__code")
    list_filter = ("status", "project__lab")

    @admin.display(description="Filename")
    def filename(self, obj):
        return obj.raw_file.filename


@admin.register(RawFileDerivative)
class RawFileDerivativeAdmin(admin.ModelAdmin):
    list_display = ("raw_file", "derivative_type", "status", "format", "size_bytes", "created_by_job", "updated_at")
    search_fields = ("raw_file__filename", "path", "checksum_sha256", "format")
    list_filter = ("derivative_type", "status", "raw_file__run__sample__experiment__project__lab")
    readonly_fields = ("created_at", "updated_at")


@admin.register(RawFileArchive)
class RawFileArchiveAdmin(admin.ModelAdmin):
    list_display = ("raw_file", "status", "compression", "size_bytes", "archived_at", "restored_at")
    search_fields = ("raw_file__filename", "archive_path", "original_storage_path", "checksum_sha256")
    list_filter = ("status", "compression", "raw_file__run__sample__experiment__project__lab")
    readonly_fields = ("created_at", "updated_at")


@admin.register(RawFileArchiveCopy)
class RawFileArchiveCopyAdmin(admin.ModelAdmin):
    list_display = ("archive", "copy_role", "status", "size_bytes", "verified_at", "storage_root")
    search_fields = ("archive__raw_file__filename", "path", "storage_root", "checksum_sha256")
    list_filter = ("copy_role", "status")
    readonly_fields = ("created_at", "updated_at")


@admin.register(IngestionFailure)
class IngestionFailureAdmin(admin.ModelAdmin):
    list_display = ("filename", "failure_reason", "seen_count", "last_seen_at")
    search_fields = ("filename", "source_path", "failure_reason")
    readonly_fields = ("source_path", "filename", "seen_count", "last_seen_at", "created_at", "updated_at")


@admin.register(DirectUploadSession)
class DirectUploadSessionAdmin(admin.ModelAdmin):
    list_display = ("filename", "project", "status", "file_role", "size_bytes", "completed_raw_file", "updated_at")
    search_fields = ("filename", "storage_key", "checksum_sha256", "project__code", "run__run_name")
    list_filter = ("status", "file_role", "project__lab")
    readonly_fields = ("upload_id", "storage_key", "chunk_count", "completed_raw_file", "created_at", "updated_at")


@admin.register(ProcessingPipeline)
class ProcessingPipelineAdmin(admin.ModelAdmin):
    list_display = ("name", "version", "container_image")
    search_fields = ("name", "version", "container_image")


@admin.register(DeploymentSetting)
class DeploymentSettingAdmin(admin.ModelAdmin):
    list_display = ("scope", "prtc_skyline_pipeline", "targeted_skyline_pipeline", "updated_at")
    search_fields = (
        "scope",
        "prtc_skyline_pipeline__name",
        "prtc_skyline_pipeline__version",
        "targeted_skyline_pipeline__name",
        "targeted_skyline_pipeline__version",
    )


@admin.register(DeploymentRelease)
class DeploymentReleaseAdmin(admin.ModelAdmin):
    list_display = ("version", "channel", "image", "active", "created_at")
    search_fields = ("version", "channel", "image", "digest")
    list_filter = ("channel", "active")


@admin.register(ProcessingNode)
class ProcessingNodeAdmin(admin.ModelAdmin):
    list_display = ("name", "node_type", "status", "container_image", "last_heartbeat_at")
    search_fields = ("name", "node_type", "container_image", "endpoint_url")
    list_filter = ("node_type", "status")


@admin.register(ProcessingJob)
class ProcessingJobAdmin(admin.ModelAdmin):
    list_display = ("run", "pipeline", "raw_file", "node", "status", "started_at", "finished_at")
    search_fields = ("run__run_name", "pipeline__name", "raw_file__filename", "node__name")
    list_filter = ("status", "pipeline", "node")


@admin.register(ProcessingJobArtifact)
class ProcessingJobArtifactAdmin(admin.ModelAdmin):
    list_display = ("job", "artifact_type", "format", "size_bytes", "retained", "updated_at")
    search_fields = ("job__run__run_name", "job__raw_file__filename", "path", "checksum_sha256", "format")
    list_filter = ("artifact_type", "retained", "job__run__sample__experiment__project__lab")
    readonly_fields = ("created_at", "updated_at")


@admin.register(AcquisitionWorklist)
class AcquisitionWorklistAdmin(admin.ModelAdmin):
    list_display = ("name", "experiment", "configuration", "status", "generated_by", "updated_at")
    search_fields = ("name", "experiment__name", "experiment__project__code")
    list_filter = ("status", "configuration", "experiment__project__lab")


@admin.register(WorklistEntry)
class WorklistEntryAdmin(admin.ModelAdmin):
    list_display = ("worklist", "position", "expected_filename", "file_role", "qc_program", "run", "hye_pair_label")
    search_fields = ("expected_filename", "run__run_name", "run__sample__name")
    list_filter = ("file_role", "qc_program", "worklist__experiment__project__lab")


@admin.register(Protein)
class ProteinAdmin(admin.ModelAdmin):
    list_display = ("accession", "gene_symbol", "organism")
    search_fields = ("accession", "gene_symbol", "description", "organism")


@admin.register(Peptide)
class PeptideAdmin(admin.ModelAdmin):
    list_display = ("sequence", "modified_sequence", "charge")
    search_fields = ("sequence", "modified_sequence")


admin.site.register(ProteinIdentification)
admin.site.register(PeptideIdentification)
admin.site.register(ProteinQuant)
admin.site.register(PeptideQuant)
admin.site.register(PipelineEvent)
