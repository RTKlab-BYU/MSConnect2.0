import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class UserRole(models.TextChoices):
    ADMIN = "admin", "Admin"
    PI = "pi", "PI"
    RESEARCHER = "researcher", "Researcher"
    COLLABORATOR = "collaborator", "Collaborator"


class LabMembershipRole(models.TextChoices):
    ADMIN = "admin", "Admin"
    PI = "pi", "PI"
    FACILITY_MANAGER = "facility_manager", "Facility manager"
    RESEARCHER = "researcher", "Researcher"
    COLLABORATOR = "collaborator", "Collaborator"


class ProjectStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    PAUSED = "paused", "Paused"
    COMPLETE = "complete", "Complete"
    ARCHIVED = "archived", "Archived"


class AnalysisPresetType(models.TextChoices):
    DIA_LIBRARY = "dia_library", "DIA discovery with library"
    DIA_LIBRARY_FREE = "dia_library_free", "DIA library-free discovery"
    DIA_LIBRARY_BUILD = "dia_library_build", "DIA spectral-library build"
    DIA_METHOD_DEVELOPMENT = "dia_method_development", "DIA method development"
    DIA_QC = "dia_qc", "DIA system suitability"


class IntakeRecordStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    READY = "ready", "Ready"
    PROCESSING = "processing", "Processing"
    COMPLETE = "complete", "Complete"
    FAILED = "failed", "Failed"


class MatchExceptionStatus(models.TextChoices):
    OPEN = "open", "Open"
    RESOLVED = "resolved", "Resolved"
    IGNORED = "ignored", "Ignored"


class IntakeRequestStatus(models.TextChoices):
    SUBMITTED = "submitted", "Submitted"
    IN_REVIEW = "in_review", "In Review"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class InstrumentType(models.TextChoices):
    LC = "lc", "LC"
    MS = "ms", "MS"
    LCMS = "lcms", "LC-MS"
    OTHER = "other", "Other"


class RunStatus(models.TextChoices):
    PLANNED = "planned", "Planned"
    ACQUIRED = "acquired", "Acquired"
    IMPORTED = "imported", "Imported"
    PROCESSED = "processed", "Processed"
    FAILED = "failed", "Failed"


class ExperimentStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    COMPLETE = "complete", "Complete"
    ARCHIVED = "archived", "Archived"


class RawFileStatus(models.TextChoices):
    DISCOVERED = "discovered", "Discovered"
    VALIDATED = "validated", "Validated"
    IMPORTED = "imported", "Imported"
    PROCESSED = "processed", "Processed"
    FAILED = "failed", "Failed"


class RawFileDerivativeType(models.TextChoices):
    MZML = "mzml", "mzML"
    MZMLB = "mzmlb", "mzMLb"
    MGF = "mgf", "MGF"
    SPECTRUM_INDEX = "spectrum_index", "Spectrum index"
    PREVIEW_JSON = "preview_json", "Preview JSON"
    VENDOR_METADATA = "vendor_metadata", "Vendor metadata"


class RawFileArchiveStatus(models.TextChoices):
    PLANNED = "planned", "Planned"
    ARCHIVING = "archiving", "Archiving"
    ARCHIVED = "archived", "Archived"
    VERIFYING = "verifying", "Verifying"
    VERIFIED = "verified", "Verified"
    RESTORING = "restoring", "Restoring"
    RESTORED = "restored", "Restored"
    FAILED = "failed", "Failed"


class RawFileArchiveCopyStatus(models.TextChoices):
    PLANNED = "planned", "Planned"
    COPYING = "copying", "Copying"
    VERIFIED = "verified", "Verified"
    FAILED = "failed", "Failed"


class DerivativeStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    READY = "ready", "Ready"
    FAILED = "failed", "Failed"


class ProcessingArtifactType(models.TextChoices):
    LOG = "log", "Log"
    PROTEIN_TABLE = "protein_table", "Protein table"
    PEPTIDE_TABLE = "peptide_table", "Peptide table"
    DIANN_REPORT = "diann_report", "DIA-NN report"
    FRAGPIPE_OUTPUT = "fragpipe_output", "FragPipe output"
    ENTERPRISE_EXPORT = "enterprise_export", "Enterprise export"
    MATRIX = "matrix", "Matrix"
    RAW_OUTPUT = "raw_output", "Raw output"
    OTHER = "other", "Other"


class ProcessingStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    ASSIGNED = "assigned", "Assigned"
    RUNNING = "running", "Running"
    COMPLETE = "complete", "Complete"
    FAILED = "failed", "Failed"
    RETRYING = "retrying", "Retrying"


class AnalysisBatchStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    COMPLETE = "complete", "Complete"
    FAILED = "failed", "Failed"


class AnalysisExecutor(models.TextChoices):
    LOCAL = "local", "Local processors"
    SLURM = "slurm", "BYU Slurm"


class ReferenceAssetType(models.TextChoices):
    FASTA = "fasta", "FASTA"
    SPECTRAL_LIBRARY = "spectral_library", "Spectral library"


class PipelineEventType(models.TextChoices):
    FILE_DISCOVERED = "file_discovered", "File discovered"
    FILE_UPLOADED = "file_uploaded", "File uploaded"
    FILE_STORED = "file_stored", "File stored"
    MATCH_EXCEPTION_CREATED = "match_exception_created", "Match exception created"
    FILE_MATCHED = "file_matched", "File matched"
    RAW_FILE_IMPORTED = "raw_file_imported", "Raw file imported"
    PROCESSING_QUEUED = "processing_queued", "Processing queued"
    PROCESSING_STARTED = "processing_started", "Processing started"
    PROCESSING_COMPLETED = "processing_completed", "Processing completed"
    RESULT_FILES_UPLOADED = "result_files_uploaded", "Result files uploaded"
    RESULTS_PARSED = "results_parsed", "Results parsed"
    EXPERIMENT_COMPLETED = "experiment_completed", "Experiment completed"
    PROJECT_COMPLETED = "project_completed", "Project completed"
    SETTINGS_UPDATED = "settings_updated", "Settings updated"
    MIGRATION_IMPORTED = "migration_imported", "Migration imported"


class DirectUploadStatus(models.TextChoices):
    CREATED = "created", "Created"
    UPLOADING = "uploading", "Uploading"
    COMPLETE = "complete", "Complete"
    FAILED = "failed", "Failed"


class RunFileRole(models.TextChoices):
    SAMPLE = "sample", "Sample"
    QC = "qc", "QC"
    HYE = "hye", "HYE"
    PRTC = "prtc", "PRTC"
    PQ500 = "pq500", "PQ500"
    LIBRARY = "library", "Library"
    BLANK = "blank", "Blank"
    TRUE_BLANK = "true_blank", "True blank"
    WASH = "wash", "Wash"
    CALIBRATION = "calibration", "Calibration"


class QcProgram(models.TextChoices):
    NONE = "", "None"
    HYE = "hye", "HYE"
    PRTC = "prtc", "PRTC"
    PQ500 = "pq500", "PQ500"


class QcStandardMaterial(models.TextChoices):
    SYNTHETIC_PEPTIDE_MIX = "synthetic_peptide_mix", "Synthetic peptide mix"
    PROTEIN_MIX = "protein_mix", "Protein mix"
    MATRIX_MATCHED = "matrix_matched", "Matrix matched"
    OTHER = "other", "Other"


class QcStandardApplication(models.TextChoices):
    SYSTEM_SUITABILITY = "system_suitability", "System suitability"
    RELATIVE_QUANTIFICATION = "relative_quantification", "Relative quantification"
    ABSOLUTE_QUANTIFICATION = "absolute_quantification", "Absolute quantification"
    PROCESS_CONTROL = "process_control", "Process control"
    OTHER = "other", "Other"


class QcStandardSampleMode(models.TextChoices):
    IN_SAMPLE = "in_sample", "Spiked into sample"
    SEPARATE_INJECTION = "separate_injection", "Separate injection"
    EITHER = "either", "Either"


class QcStandardProcessingStage(models.TextChoices):
    AFTER_DIANN = "after_diann", "After DIA-NN identification"
    AFTER_QUANTIFICATION = "after_quantification", "After DIA-NN quantification"
    COMBINED = "combined", "DIA-NN plus downstream analysis"


class WorklistStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    READY = "ready", "Ready"
    ACQUIRING = "acquiring", "Acquiring"
    COMPLETE = "complete", "Complete"


class ProcessingNodeStatus(models.TextChoices):
    OFFLINE = "offline", "Offline"
    IDLE = "idle", "Idle"
    BUSY = "busy", "Busy"
    ERROR = "error", "Error"


class AcquisitionSourceRootStatus(models.TextChoices):
    APPROVED = "approved", "Approved"
    PENDING = "pending", "Pending approval"
    REJECTED = "rejected", "Rejected"


class AcquisitionRouteMode(models.TextChoices):
    WORKLIST = "worklist", "Worklist"
    ADHOC = "adhoc", "Ad hoc experiment"


class AcquisitionRouteStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    PAUSED = "paused", "Paused"


class ReleaseChannel(models.TextChoices):
    STAGING = "staging", "Staging"
    PRODUCTION = "production", "Production"


class University(TimestampedModel):
    name = models.CharField(max_length=255, unique=True)
    abbreviation = models.CharField(max_length=64, blank=True)
    website = models.URLField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)

    def __str__(self) -> str:
        return self.name


class Facility(TimestampedModel):
    university = models.ForeignKey(University, on_delete=models.PROTECT, related_name="facilities")
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=80)
    contact_email = models.EmailField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ("university__name", "name")
        constraints = (
            models.UniqueConstraint(fields=("university", "slug"), name="uniq_facility_slug_per_university"),
        )

    def __str__(self) -> str:
        return f"{self.name} ({self.university})"


class Lab(TimestampedModel):
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="labs")
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=80)
    pi = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="pi_labs",
        blank=True,
        null=True,
    )
    billing_code = models.CharField(max_length=128, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ("facility__name", "name")
        constraints = (
            models.UniqueConstraint(fields=("facility", "slug"), name="uniq_lab_slug_per_facility"),
        )

    def __str__(self) -> str:
        return self.name


class UserProfile(TimestampedModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    global_role = models.CharField(max_length=32, choices=UserRole.choices, default=UserRole.RESEARCHER)
    phone = models.CharField(max_length=64, blank=True)
    email_verified_at = models.DateTimeField(blank=True, null=True)

    def __str__(self) -> str:
        return f"{self.user} ({self.get_global_role_display()})"


class LabMembership(TimestampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="lab_memberships")
    lab = models.ForeignKey(Lab, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=32, choices=LabMembershipRole.choices, default=LabMembershipRole.RESEARCHER)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ("lab__name", "user__username")
        constraints = (
            models.UniqueConstraint(fields=("user", "lab"), name="uniq_user_lab_membership"),
        )

    def __str__(self) -> str:
        return f"{self.user} in {self.lab} as {self.get_role_display()}"


class Instrument(TimestampedModel):
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="instruments")
    nickname = models.CharField(max_length=128)
    instrument_type = models.CharField(max_length=20, choices=InstrumentType.choices)
    manufacturer = models.CharField(max_length=128, blank=True)
    model = models.CharField(max_length=128, blank=True)
    serial_number = models.CharField(max_length=128, blank=True)
    active = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("facility__name", "nickname")
        constraints = (
            models.UniqueConstraint(fields=("facility", "nickname"), name="uniq_instrument_nickname_per_facility"),
        )

    def __str__(self) -> str:
        return self.nickname


class InstrumentConfiguration(TimestampedModel):
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="instrument_configurations")
    name = models.CharField(max_length=255)
    lc_instrument = models.ForeignKey(
        Instrument,
        on_delete=models.PROTECT,
        related_name="lc_configurations",
        blank=True,
        null=True,
    )
    ms_instrument = models.ForeignKey(
        Instrument,
        on_delete=models.PROTECT,
        related_name="ms_configurations",
        blank=True,
        null=True,
    )
    method_name = models.CharField(max_length=255, blank=True)
    column_description = models.CharField(max_length=255, blank=True)
    gradient_description = models.TextField(blank=True)
    ion_source = models.CharField(max_length=128, blank=True)
    active = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("facility__name", "name")
        constraints = (
            models.UniqueConstraint(fields=("facility", "name"), name="uniq_configuration_name_per_facility"),
        )

    def clean(self) -> None:
        for field_name, expected_type in (("lc_instrument", InstrumentType.LC), ("ms_instrument", InstrumentType.MS)):
            instrument = getattr(self, field_name)
            if instrument and instrument.instrument_type not in (expected_type, InstrumentType.LCMS):
                raise ValidationError({field_name: f"Expected {expected_type.label} or LC-MS instrument."})
            if instrument and instrument.facility_id != self.facility_id:
                raise ValidationError({field_name: "Instrument must belong to the selected facility."})

    def __str__(self) -> str:
        return self.name


class Project(TimestampedModel):
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="projects")
    title = models.CharField(max_length=255)
    code = models.CharField(max_length=80)
    pi = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_projects")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="projects_created",
        blank=True,
        null=True,
    )
    status = models.CharField(max_length=32, choices=ProjectStatus.choices, default=ProjectStatus.ACTIVE)
    completed_at = models.DateTimeField(blank=True, null=True)
    description = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("lab__name", "code")
        constraints = (
            models.UniqueConstraint(fields=("lab", "code"), name="uniq_project_code_per_lab"),
        )

    def __str__(self) -> str:
        return f"{self.code}: {self.title}"

    def save(self, *args, **kwargs):
        if self.owner_id is None and self.pi_id is not None:
            self.owner_id = self.pi_id
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"owner"}
        super().save(*args, **kwargs)


class ProjectMembership(TimestampedModel):
    """A read-only project share for a user outside the project's lab membership."""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="project_memberships")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ("user__username",)
        constraints = (models.UniqueConstraint(fields=("project", "user"), name="uniq_project_user_membership"),)

    def __str__(self) -> str:
        return f"{self.user} can view {self.project}"


class AnalysisPreset(TimestampedModel):
    code = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=128)
    analysis_type = models.CharField(max_length=64, choices=AnalysisPresetType.choices)
    description = models.TextField(blank=True)
    defaults = models.JSONField(default=dict, blank=True)
    required_metadata = models.JSONField(default=list, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name", "code")

    def __str__(self) -> str:
        return self.name


class ProjectIntakeRequest(TimestampedModel):
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="intake_requests")
    requested_title = models.CharField(max_length=255)
    requested_code = models.CharField(max_length=80, blank=True)
    requested_pi = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_intakes",
        blank=True,
        null=True,
    )
    objective = models.TextField(blank=True)
    sample_count_estimate = models.PositiveIntegerField(blank=True, null=True)
    acquisition_deadline = models.DateField(blank=True, null=True)
    institution_name = models.CharField(max_length=255, blank=True)
    contact_name = models.CharField(max_length=255, blank=True)
    contact_email = models.EmailField(blank=True)
    invoice_email = models.EmailField(blank=True)
    organism = models.CharField(max_length=255, blank=True)
    matrix = models.CharField(max_length=255, blank=True)
    plate_format = models.CharField(max_length=64, blank=True)
    shipping_notes = models.TextField(blank=True)
    hazards_notes = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=32, choices=IntakeRequestStatus.choices, default=IntakeRequestStatus.SUBMITTED)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_intake_requests",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reviewed_intake_requests",
        blank=True,
        null=True,
    )
    review_note = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(blank=True, null=True)
    promoted_project = models.OneToOneField(
        Project,
        on_delete=models.PROTECT,
        related_name="source_intake_request",
        blank=True,
        null=True,
    )

    class Meta:
        ordering = ("-updated_at", "-created_at")

    def __str__(self) -> str:
        return f"Intake {self.id}: {self.requested_title}"

    @property
    def allowed_review_transitions(self):
        return {
            IntakeRequestStatus.SUBMITTED: {IntakeRequestStatus.IN_REVIEW, IntakeRequestStatus.REJECTED},
            IntakeRequestStatus.IN_REVIEW: {IntakeRequestStatus.APPROVED, IntakeRequestStatus.REJECTED},
            IntakeRequestStatus.APPROVED: set(),
            IntakeRequestStatus.REJECTED: set(),
        }

    def can_transition_to(self, new_status: str) -> bool:
        return new_status in self.allowed_review_transitions.get(self.status, set())

    def transition_to(self, *, new_status: str, reviewer, note: str = "") -> None:
        if not self.can_transition_to(new_status):
            raise ValidationError(f"Invalid transition from {self.status} to {new_status}.")
        self.status = new_status
        self.reviewed_by = reviewer
        self.review_note = note
        self.reviewed_at = timezone.now()
        self.save(update_fields=["status", "reviewed_by", "review_note", "reviewed_at", "updated_at"])

    def promote_to_project(self):
        if self.promoted_project_id:
            return self.promoted_project
        if self.status != IntakeRequestStatus.APPROVED:
            raise ValidationError("Only approved intake requests can be promoted to a project.")

        with transaction.atomic():
            intake = ProjectIntakeRequest.objects.select_for_update().select_related("lab").get(pk=self.pk)
            if intake.promoted_project_id:
                return intake.promoted_project

            preferred_pi = intake.requested_pi or intake.lab.pi or intake.reviewed_by or intake.submitted_by
            candidate_code = intake.requested_code or f"INTAKE-{intake.id}"
            unique_code = candidate_code
            suffix = 1
            while Project.objects.filter(lab_id=intake.lab_id, code=unique_code).exists():
                suffix += 1
                unique_code = f"{candidate_code}-{suffix}"

            project = Project.objects.create(
                lab=intake.lab,
                title=intake.requested_title,
                code=unique_code,
                pi=preferred_pi,
                owner=intake.submitted_by or preferred_pi,
                status=ProjectStatus.ACTIVE,
                description=intake.objective,
            )
            intake.promoted_project = project
            intake.save(update_fields=["promoted_project", "updated_at"])
            self.promoted_project = project
            return project


class Experiment(TimestampedModel):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="experiments")
    name = models.CharField(max_length=255)
    status = models.CharField(max_length=32, choices=ExperimentStatus.choices, default=ExperimentStatus.ACTIVE)
    completed_at = models.DateTimeField(blank=True, null=True)
    hypothesis = models.TextField(blank=True)
    started_on = models.DateField(blank=True, null=True)
    ended_on = models.DateField(blank=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_experiments",
        blank=True,
        null=True,
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("project__code", "name")
        constraints = (
            models.UniqueConstraint(fields=("project", "name"), name="uniq_experiment_name_per_project"),
        )

    def __str__(self) -> str:
        return self.name


class SampleManifest(TimestampedModel):
    experiment = models.ForeignKey(Experiment, on_delete=models.PROTECT, related_name="manifests")
    analysis_preset = models.ForeignKey("AnalysisPreset", on_delete=models.PROTECT, related_name="manifests", blank=True, null=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sample_manifests")
    name = models.CharField(max_length=255)
    source_filename = models.CharField(max_length=255, blank=True)
    checksum_sha256 = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=32, choices=IntakeRecordStatus.choices, default=IntakeRecordStatus.DRAFT)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("-created_at",)


class SampleManifestRow(TimestampedModel):
    manifest = models.ForeignKey(SampleManifest, on_delete=models.CASCADE, related_name="rows")
    row_number = models.PositiveIntegerField()
    sample_name = models.CharField(max_length=255)
    external_id = models.CharField(max_length=128, blank=True)
    expected_filename = models.CharField(max_length=255)
    condition = models.CharField(max_length=128, blank=True)
    replicate = models.CharField(max_length=64, blank=True)
    batch = models.CharField(max_length=128, blank=True)
    method_version = models.CharField(max_length=128, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    matched_run = models.OneToOneField("Run", on_delete=models.PROTECT, related_name="manifest_row", blank=True, null=True)

    class Meta:
        ordering = ("manifest", "row_number")
        constraints = (models.UniqueConstraint(fields=("manifest", "row_number"), name="uniq_manifest_row_number"),)


class FileMatchException(TimestampedModel):
    raw_file = models.OneToOneField("RawFile", on_delete=models.CASCADE, related_name="match_exception")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="file_match_exceptions", blank=True, null=True)
    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE, related_name="file_match_exceptions", blank=True, null=True)
    status = models.CharField(max_length=32, choices=MatchExceptionStatus.choices, default=MatchExceptionStatus.OPEN)
    reason = models.TextField()
    candidate_metadata = models.JSONField(default=dict, blank=True)
    resolved_run = models.ForeignKey("Run", on_delete=models.PROTECT, related_name="resolved_match_exceptions", blank=True, null=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, related_name="resolved_match_exceptions", blank=True, null=True)
    resolution_note = models.TextField(blank=True)

    class Meta:
        ordering = ("status", "-created_at")


class PipelineEvent(TimestampedModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="pipeline_events", blank=True, null=True)
    experiment = models.ForeignKey(
        Experiment,
        on_delete=models.CASCADE,
        related_name="pipeline_events",
        blank=True,
        null=True,
    )
    run = models.ForeignKey("Run", on_delete=models.CASCADE, related_name="pipeline_events", blank=True, null=True)
    raw_file = models.ForeignKey(
        "RawFile",
        on_delete=models.CASCADE,
        related_name="pipeline_events",
        blank=True,
        null=True,
    )
    job = models.ForeignKey(
        "ProcessingJob",
        on_delete=models.CASCADE,
        related_name="pipeline_events",
        blank=True,
        null=True,
    )
    event_type = models.CharField(max_length=64, choices=PipelineEventType.choices)
    from_status = models.CharField(max_length=32, blank=True)
    to_status = models.CharField(max_length=32, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="pipeline_events",
        blank=True,
        null=True,
    )
    message = models.TextField(blank=True)
    payload = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")

    def __str__(self) -> str:
        return f"{self.event_type} {self.project_id or self.experiment_id or self.run_id or self.raw_file_id or self.job_id}"


class Sample(TimestampedModel):
    experiment = models.ForeignKey(Experiment, on_delete=models.PROTECT, related_name="samples")
    name = models.CharField(max_length=255)
    external_id = models.CharField(max_length=128, blank=True)
    species = models.CharField(max_length=128, blank=True)
    matrix = models.CharField(max_length=128, blank=True)
    digestion_protocol = models.CharField(max_length=255, blank=True)
    enrichment_protocol = models.CharField(max_length=255, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_samples",
        blank=True,
        null=True,
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("experiment__name", "name")
        constraints = (
            models.UniqueConstraint(fields=("experiment", "name"), name="uniq_sample_name_per_experiment"),
        )

    def __str__(self) -> str:
        return self.name


class Run(TimestampedModel):
    sample = models.ForeignKey(Sample, on_delete=models.PROTECT, related_name="runs")
    configuration = models.ForeignKey(
        InstrumentConfiguration,
        on_delete=models.PROTECT,
        related_name="runs",
        blank=True,
        null=True,
    )
    run_name = models.CharField(max_length=255)
    acquired_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="acquired_runs",
        blank=True,
        null=True,
    )
    acquisition_started_at = models.DateTimeField(blank=True, null=True)
    acquisition_ended_at = models.DateTimeField(blank=True, null=True)
    status = models.CharField(max_length=32, choices=RunStatus.choices, default=RunStatus.PLANNED)
    file_role = models.CharField(max_length=32, choices=RunFileRole.choices, default=RunFileRole.SAMPLE)
    qc_program = models.CharField(max_length=32, choices=QcProgram.choices, blank=True, default=QcProgram.NONE)
    qc_standard = models.ForeignKey("QcStandard", on_delete=models.PROTECT, blank=True, null=True, related_name="runs")
    expected_filename = models.CharField(max_length=255, blank=True)
    worklist_position = models.PositiveIntegerField(blank=True, null=True)
    hye_pair_label = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("-acquisition_started_at", "run_name")
        constraints = (
            models.UniqueConstraint(fields=("sample", "run_name"), name="uniq_run_name_per_sample"),
        )

    def __str__(self) -> str:
        return self.run_name


class RawFile(TimestampedModel):
    run = models.ForeignKey(Run, on_delete=models.PROTECT, related_name="raw_files", blank=True, null=True)
    source_path = models.TextField(db_index=True)
    storage_path = models.TextField(unique=True)
    filename = models.CharField(max_length=255)
    checksum_sha256 = models.CharField(max_length=64, unique=True)
    size_bytes = models.PositiveBigIntegerField()
    acquired_at = models.DateTimeField(blank=True, null=True)
    imported_at = models.DateTimeField(blank=True, null=True)
    status = models.CharField(max_length=32, choices=RawFileStatus.choices, default=RawFileStatus.DISCOVERED)
    file_role = models.CharField(max_length=32, choices=RunFileRole.choices, default=RunFileRole.SAMPLE)
    match_confidence = models.FloatField(blank=True, null=True)
    failure_reason = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("-imported_at", "filename")

    def __str__(self) -> str:
        return self.filename


class RawFileDerivative(TimestampedModel):
    raw_file = models.ForeignKey(RawFile, on_delete=models.CASCADE, related_name="derivatives")
    derivative_type = models.CharField(max_length=32, choices=RawFileDerivativeType.choices)
    status = models.CharField(max_length=32, choices=DerivativeStatus.choices, default=DerivativeStatus.QUEUED)
    path = models.TextField()
    format = models.CharField(max_length=64, blank=True)
    size_bytes = models.PositiveBigIntegerField(blank=True, null=True)
    checksum_sha256 = models.CharField(max_length=64, blank=True)
    created_by_job = models.ForeignKey(
        "ProcessingJob",
        on_delete=models.SET_NULL,
        related_name="raw_file_derivatives",
        blank=True,
        null=True,
    )
    error_message = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("raw_file", "derivative_type", "-updated_at")
        constraints = (
            models.UniqueConstraint(
                fields=("raw_file", "derivative_type", "path"),
                name="uniq_raw_file_derivative_path",
            ),
        )

    def __str__(self) -> str:
        return f"{self.raw_file.filename} {self.derivative_type}"


class RawFileArchive(TimestampedModel):
    raw_file = models.ForeignKey(RawFile, on_delete=models.CASCADE, related_name="archives")
    status = models.CharField(
        max_length=32,
        choices=RawFileArchiveStatus.choices,
        default=RawFileArchiveStatus.PLANNED,
    )
    archive_path = models.TextField()
    original_storage_path = models.TextField()
    compression = models.CharField(max_length=32, default="zip")
    size_bytes = models.PositiveBigIntegerField(blank=True, null=True)
    checksum_sha256 = models.CharField(max_length=64, blank=True)
    archived_at = models.DateTimeField(blank=True, null=True)
    restored_at = models.DateTimeField(blank=True, null=True)
    error_message = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("raw_file", "-updated_at")
        constraints = (
            models.UniqueConstraint(fields=("raw_file", "archive_path"), name="uniq_raw_file_archive_path"),
        )

    def __str__(self) -> str:
        return f"{self.raw_file.filename} archive {self.status}"


class RawFileArchiveCopy(TimestampedModel):
    archive = models.ForeignKey(RawFileArchive, on_delete=models.CASCADE, related_name="copies")
    copy_role = models.CharField(max_length=32, default="archive")
    storage_root = models.TextField()
    path = models.TextField()
    status = models.CharField(
        max_length=32,
        choices=RawFileArchiveCopyStatus.choices,
        default=RawFileArchiveCopyStatus.PLANNED,
    )
    size_bytes = models.PositiveBigIntegerField(blank=True, null=True)
    checksum_sha256 = models.CharField(max_length=64, blank=True)
    verified_at = models.DateTimeField(blank=True, null=True)
    error_message = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("archive", "copy_role", "path")
        constraints = (
            models.UniqueConstraint(fields=("archive", "path"), name="uniq_raw_file_archive_copy_path"),
        )

    def __str__(self) -> str:
        return f"{self.archive_id} {self.copy_role} {self.status}"


class IngestionFailure(TimestampedModel):
    source_path = models.TextField(unique=True, db_index=True)
    filename = models.CharField(max_length=255)
    failure_reason = models.TextField()
    seen_count = models.PositiveIntegerField(default=1)
    metadata = models.JSONField(default=dict, blank=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-last_seen_at",)

    def __str__(self) -> str:
        return f"{self.filename}: {self.failure_reason}"


class DirectUploadSession(TimestampedModel):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="direct_upload_sessions")
    run = models.ForeignKey(Run, on_delete=models.PROTECT, related_name="direct_upload_sessions", blank=True, null=True)
    upload_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    filename = models.CharField(max_length=255)
    intended_filename = models.CharField(max_length=255, blank=True)
    storage_key = models.TextField(unique=True)
    content_type = models.CharField(max_length=255, blank=True)
    size_bytes = models.PositiveBigIntegerField()
    chunk_size_bytes = models.PositiveIntegerField(default=8 * 1024 * 1024)
    chunk_count = models.PositiveIntegerField(default=1)
    checksum_sha256 = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=32, choices=DirectUploadStatus.choices, default=DirectUploadStatus.CREATED)
    file_role = models.CharField(max_length=32, choices=RunFileRole.choices, default=RunFileRole.SAMPLE)
    match_metadata = models.JSONField(default=dict, blank=True)
    completed_raw_file = models.OneToOneField(
        RawFile,
        on_delete=models.PROTECT,
        related_name="direct_upload_session",
        blank=True,
        null=True,
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("-updated_at", "filename")

    def __str__(self) -> str:
        return f"{self.filename} ({self.status})"


class AcquisitionWorklist(TimestampedModel):
    experiment = models.ForeignKey(Experiment, on_delete=models.PROTECT, related_name="worklists")
    name = models.CharField(max_length=255)
    configuration = models.ForeignKey(
        InstrumentConfiguration,
        on_delete=models.PROTECT,
        related_name="worklists",
        blank=True,
        null=True,
    )
    status = models.CharField(max_length=32, choices=WorklistStatus.choices, default=WorklistStatus.DRAFT)
    revision = models.PositiveIntegerField(default=1)
    generated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="generated_worklists",
        blank=True,
        null=True,
    )
    frozen_at = models.DateTimeField(blank=True, null=True)
    frozen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="frozen_worklists",
        blank=True,
        null=True,
    )
    notes = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("-updated_at", "name")
        constraints = (
            models.UniqueConstraint(fields=("experiment", "name"), name="uniq_worklist_name_per_experiment"),
        )

    def __str__(self) -> str:
        return self.name


class HyeTargetProfile(TimestampedModel):
    """Versioned expected organism composition used to evaluate HYE A/B pairs."""

    name = models.CharField(max_length=128)
    version = models.CharField(max_length=32)
    targets = models.JSONField(default=dict)
    active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ("name", "-created_at")
        constraints = (models.UniqueConstraint(fields=("name", "version"), name="uniq_hye_target_profile_version"),)

    def __str__(self) -> str:
        return f"{self.name} v{self.version}"


class QcStandard(TimestampedModel):
    """Versioned definition and downstream processing contract for a QC standard."""

    code = models.SlugField(max_length=64)
    name = models.CharField(max_length=128)
    version = models.CharField(max_length=32, default="1.0")
    description = models.TextField(blank=True)
    material_type = models.CharField(max_length=32, choices=QcStandardMaterial.choices, default=QcStandardMaterial.OTHER)
    matrix = models.CharField(max_length=128, blank=True)
    application = models.CharField(max_length=32, choices=QcStandardApplication.choices, default=QcStandardApplication.OTHER)
    sample_mode = models.CharField(max_length=32, choices=QcStandardSampleMode.choices, default=QcStandardSampleMode.EITHER)
    quantification_method = models.CharField(max_length=64, blank=True)
    analysis_type = models.CharField(max_length=64, default="generic")
    processing_stage = models.CharField(max_length=32, choices=QcStandardProcessingStage.choices, default=QcStandardProcessingStage.AFTER_QUANTIFICATION)
    diann_required = models.BooleanField(default=True)
    downstream_tool = models.CharField(max_length=64, blank=True)
    analytes = models.JSONField(default=list, blank=True)
    acceptance_criteria = models.JSONField(default=dict, blank=True)
    processing_config = models.JSONField(default=dict, blank=True)
    worklist_policy = models.JSONField(default=dict, blank=True)
    active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ("name", "version")
        constraints = (models.UniqueConstraint(fields=("code", "version"), name="uniq_qc_standard_code_version"),)

    def __str__(self) -> str:
        return f"{self.name} v{self.version}"

    def snapshot(self):
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "material_type": self.material_type,
            "matrix": self.matrix,
            "application": self.application,
            "sample_mode": self.sample_mode,
            "quantification_method": self.quantification_method,
            "analysis_type": self.analysis_type,
            "processing_stage": self.processing_stage,
            "diann_required": self.diann_required,
            "downstream_tool": self.downstream_tool,
            "analytes": self.analytes,
            "acceptance_criteria": self.acceptance_criteria,
            "processing_config": self.processing_config,
            "worklist_policy": self.worklist_policy,
        }


class ProjectAssistantThread(TimestampedModel):
    """A private, persistent assistant conversation scoped to a project or experiment."""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="assistant_threads")
    experiment = models.ForeignKey(
        Experiment, on_delete=models.CASCADE, related_name="assistant_threads", blank=True, null=True
    )
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="project_assistant_threads")
    title = models.CharField(max_length=255, blank=True)
    provider = models.CharField(max_length=32)
    model = models.CharField(max_length=128)

    class Meta:
        ordering = ("-updated_at", "-id")

    def __str__(self) -> str:
        return f"{self.project.code}: {self.title or 'Research assistant'}"


class ProjectAssistantMessage(TimestampedModel):
    thread = models.ForeignKey(ProjectAssistantThread, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=16, choices=(("user", "User"), ("assistant", "Assistant")))
    content = models.TextField()
    provider = models.CharField(max_length=32, blank=True)
    model = models.CharField(max_length=128, blank=True)

    class Meta:
        ordering = ("created_at", "id")

    def __str__(self) -> str:
        return f"{self.role}: {self.content[:80]}"


class WorklistEntry(TimestampedModel):
    worklist = models.ForeignKey(AcquisitionWorklist, on_delete=models.CASCADE, related_name="entries")
    run = models.OneToOneField(Run, on_delete=models.PROTECT, related_name="worklist_entry")
    position = models.PositiveIntegerField()
    file_role = models.CharField(max_length=32, choices=RunFileRole.choices, default=RunFileRole.SAMPLE)
    qc_program = models.CharField(max_length=32, choices=QcProgram.choices, blank=True, default=QcProgram.NONE)
    qc_standard = models.ForeignKey("QcStandard", on_delete=models.PROTECT, blank=True, null=True, related_name="worklist_entries")
    expected_filename = models.CharField(max_length=255)
    is_active = models.BooleanField(default=True, db_index=True)
    injection_volume_ul = models.FloatField(blank=True, null=True)
    hye_pair_label = models.CharField(max_length=64, blank=True)
    block_label = models.CharField(max_length=64, blank=True)
    notes = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("worklist", "position")
        constraints = (
            models.UniqueConstraint(fields=("worklist", "position"), name="uniq_worklist_position"),
            models.UniqueConstraint(
                fields=("worklist", "expected_filename"),
                condition=models.Q(is_active=True),
                name="uniq_active_worklist_expected_filename",
            ),
        )

    def save(self, *args, **kwargs):
        self.run.file_role = self.file_role
        self.run.qc_program = self.qc_program or _qc_program_from_role(self.file_role)
        self.run.qc_standard = self.qc_standard
        self.run.expected_filename = self.expected_filename
        self.run.worklist_position = self.position
        self.run.hye_pair_label = self.hye_pair_label
        self.run.save(
            update_fields=[
                "file_role",
                "qc_program",
                "qc_standard",
                "expected_filename",
                "worklist_position",
                "hye_pair_label",
                "updated_at",
            ]
        )
        super().save(*args, **kwargs)

    @property
    def matched_raw_file(self):
        return self.run.raw_files.order_by("-imported_at", "filename").first()

    def __str__(self) -> str:
        return f"{self.worklist} #{self.position}: {self.expected_filename}"


def _qc_program_from_role(file_role: str) -> str:
    if file_role == RunFileRole.HYE:
        return QcProgram.HYE
    if file_role == RunFileRole.PRTC:
        return QcProgram.PRTC
    if file_role == RunFileRole.PQ500:
        return QcProgram.PQ500
    return QcProgram.NONE


class ProcessingPipeline(TimestampedModel):
    name = models.CharField(max_length=128)
    version = models.CharField(max_length=128)
    container_image = models.CharField(max_length=255, blank=True)
    parameters = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("name", "version")
        constraints = (
            models.UniqueConstraint(fields=("name", "version"), name="uniq_pipeline_name_version"),
        )

    def __str__(self) -> str:
        return f"{self.name} {self.version}"


class DeploymentRelease(TimestampedModel):
    version = models.CharField(max_length=128)
    channel = models.CharField(max_length=32, choices=ReleaseChannel.choices, default=ReleaseChannel.STAGING)
    image = models.CharField(max_length=255)
    digest = models.CharField(max_length=128, blank=True)
    release_notes = models.TextField(blank=True)
    active = models.BooleanField(default=False)

    class Meta:
        ordering = ("-created_at",)
        constraints = (
            models.UniqueConstraint(fields=("version", "channel"), name="uniq_release_version_channel"),
        )

    def __str__(self) -> str:
        return f"{self.version} ({self.channel})"


class DeploymentSetting(TimestampedModel):
    scope = models.CharField(max_length=32, unique=True, default="site")
    prtc_skyline_pipeline = models.ForeignKey(
        ProcessingPipeline,
        on_delete=models.SET_NULL,
        related_name="+",
        blank=True,
        null=True,
    )
    targeted_skyline_pipeline = models.ForeignKey(
        ProcessingPipeline,
        on_delete=models.SET_NULL,
        related_name="+",
        blank=True,
        null=True,
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("scope",)

    def __str__(self) -> str:
        return f"{self.scope} deployment settings"


class ProcessingNode(TimestampedModel):
    name = models.CharField(max_length=128, unique=True)
    node_type = models.CharField(max_length=64, default="diann")
    provisioning_status = models.CharField(max_length=16, choices=(("pending", "Pending"), ("ready", "Ready")), default="ready")
    agent_token_hash = models.CharField(max_length=64, blank=True, db_index=True)
    status = models.CharField(max_length=32, choices=ProcessingNodeStatus.choices, default=ProcessingNodeStatus.OFFLINE)
    container_image = models.CharField(max_length=255, blank=True)
    endpoint_url = models.URLField(blank=True)
    desired_release = models.ForeignKey(
        DeploymentRelease,
        on_delete=models.SET_NULL,
        related_name="desired_nodes",
        blank=True,
        null=True,
    )
    reported_release = models.CharField(max_length=128, blank=True)
    release_status = models.CharField(max_length=32, default="unknown")
    release_error = models.TextField(blank=True)
    diann_threads = models.PositiveSmallIntegerField(default=8)
    last_heartbeat_at = models.DateTimeField(blank=True, null=True)
    settings = models.JSONField(default=dict, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("name",)

    def __str__(self) -> str:
        return self.name


class AssistantProviderCredential(TimestampedModel):
    """Encrypted provider key managed by administrators."""

    provider = models.CharField(max_length=32, unique=True)
    encrypted_api_key = models.TextField(blank=True)

    class Meta:
        ordering = ("provider",)

    def __str__(self) -> str:
        return f"{self.provider} assistant credential"


class ProcessingNodeEvent(TimestampedModel):
    node = models.ForeignKey(ProcessingNode, on_delete=models.CASCADE, related_name="events")
    event_type = models.CharField(max_length=64)
    command = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=32, default="requested")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    requested_at = models.DateTimeField(default=timezone.now)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    result = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True)

    class Meta:
        ordering = ("-created_at",)


class ProcessingJob(TimestampedModel):
    run = models.ForeignKey(Run, on_delete=models.PROTECT, related_name="processing_jobs")
    pipeline = models.ForeignKey(ProcessingPipeline, on_delete=models.PROTECT, related_name="jobs")
    raw_file = models.ForeignKey(RawFile, on_delete=models.PROTECT, related_name="processing_jobs")
    analysis_batch = models.ForeignKey(
        "AnalysisBatch",
        on_delete=models.SET_NULL,
        related_name="jobs",
        blank=True,
        null=True,
    )
    node = models.ForeignKey(
        ProcessingNode,
        on_delete=models.SET_NULL,
        related_name="processing_jobs",
        blank=True,
        null=True,
    )
    status = models.CharField(max_length=32, choices=ProcessingStatus.choices, default=ProcessingStatus.QUEUED)
    started_at = models.DateTimeField(blank=True, null=True)
    finished_at = models.DateTimeField(blank=True, null=True)
    log_path = models.TextField(blank=True)
    live_log = models.TextField(blank=True)
    live_log_sequence = models.PositiveIntegerField(default=0)
    live_log_updated_at = models.DateTimeField(blank=True, null=True)
    error_message = models.TextField(blank=True)
    stats = models.JSONField(default=dict, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    lease_token = models.CharField(max_length=64, blank=True)
    lease_expires_at = models.DateTimeField(blank=True, null=True)
    attempt_count = models.PositiveIntegerField(default=0)
    max_attempts = models.PositiveIntegerField(default=3)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.pipeline} on {self.run}"


class ProcessingJobArtifact(TimestampedModel):
    job = models.ForeignKey(ProcessingJob, on_delete=models.CASCADE, related_name="artifacts")
    artifact_type = models.CharField(max_length=32, choices=ProcessingArtifactType.choices)
    path = models.TextField()
    format = models.CharField(max_length=64, blank=True)
    size_bytes = models.PositiveBigIntegerField(blank=True, null=True)
    checksum_sha256 = models.CharField(max_length=64, blank=True)
    retained = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("job", "artifact_type", "-updated_at")
        constraints = (
            models.UniqueConstraint(fields=("job", "artifact_type", "path"), name="uniq_processing_artifact_path"),
        )

    def __str__(self) -> str:
        return f"{self.job_id} {self.artifact_type}"


class HyeMatrixResult(TimestampedModel):
    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE, related_name="hye_matrix_results", blank=True, null=True)
    worklist = models.ForeignKey(AcquisitionWorklist, on_delete=models.CASCADE, related_name="hye_matrix_results", blank=True, null=True)
    pair_label = models.CharField(max_length=64, blank=True, default="")
    qc_standard_snapshot = models.JSONField(default=dict, blank=True)
    target_profile_snapshot = models.JSONField(default=dict, blank=True)
    a_job = models.ForeignKey(ProcessingJob, on_delete=models.CASCADE, related_name="+")
    b_job = models.ForeignKey(ProcessingJob, on_delete=models.CASCADE, related_name="+")
    a_finished_at = models.DateTimeField()
    b_finished_at = models.DateTimeField()
    result = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("a_job", "b_job"), name="uniq_hye_matrix_job_pair"),
        ]


class AnalysisBatch(TimestampedModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="analysis_batches")
    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE, related_name="analysis_batches")
    pipeline = models.ForeignKey(ProcessingPipeline, on_delete=models.PROTECT, related_name="analysis_batches")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="analysis_batches")
    executor = models.CharField(max_length=16, choices=AnalysisExecutor.choices, default=AnalysisExecutor.SLURM)
    status = models.CharField(max_length=16, choices=AnalysisBatchStatus.choices, default=AnalysisBatchStatus.QUEUED)
    parameters_snapshot = models.JSONField(default=dict, blank=True)
    reference_snapshot = models.JSONField(default=dict, blank=True)
    raw_file_ids = models.JSONField(default=list, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True)
    finished_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ("-created_at", "-id")

    def __str__(self) -> str:
        return f"Analysis batch {self.id} · {self.project.code} · {self.experiment.name}"


class ReferenceAsset(TimestampedModel):
    asset_type = models.CharField(max_length=32, choices=ReferenceAssetType.choices)
    filename = models.CharField(max_length=255)
    storage_path = models.TextField(unique=True)
    checksum_sha256 = models.CharField(max_length=64, db_index=True)
    size_bytes = models.PositiveBigIntegerField()
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="reference_assets")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="reference_assets", blank=True, null=True)
    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE, related_name="reference_assets", blank=True, null=True)
    scope = models.CharField(max_length=16, choices=(("experiment", "Experiment"), ("project", "Project")), default="experiment")
    active = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("asset_type", "filename", "-created_at")

    def __str__(self) -> str:
        return f"{self.asset_type}: {self.filename} ({self.checksum_sha256[:12]})"


class DiannPreset(TimestampedModel):
    """Reusable DIA-NN settings, either a shared base preset or project custom preset."""

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="diann_presets",
        blank=True,
        null=True,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="created_diann_presets",
        blank=True,
        null=True,
    )
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True)
    organisms = models.JSONField(default=list, blank=True)
    settings = models.JSONField(default=dict, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ("project_id", "name", "id")
        unique_together = (("project", "name"),)

    def __str__(self) -> str:
        return f"{self.name} ({self.project.code if self.project_id else 'shared'})"


class Protein(TimestampedModel):
    accession = models.CharField(max_length=128)
    gene_symbol = models.CharField(max_length=128, blank=True)
    description = models.TextField(blank=True)
    organism = models.CharField(max_length=128, blank=True)

    class Meta:
        ordering = ("accession",)
        constraints = (
            models.UniqueConstraint(fields=("accession", "organism"), name="uniq_protein_accession_organism"),
        )

    def __str__(self) -> str:
        return self.accession


class Peptide(TimestampedModel):
    sequence = models.CharField(max_length=1024)
    modified_sequence = models.CharField(max_length=2048, blank=True)
    charge = models.PositiveSmallIntegerField(blank=True, null=True)

    class Meta:
        ordering = ("sequence", "modified_sequence", "charge")
        constraints = (
            models.UniqueConstraint(fields=("sequence", "modified_sequence", "charge"), name="uniq_peptide_variant"),
        )

    def __str__(self) -> str:
        return self.modified_sequence or self.sequence


class ProteinIdentification(TimestampedModel):
    job = models.ForeignKey(ProcessingJob, on_delete=models.CASCADE, related_name="protein_identifications")
    protein = models.ForeignKey(Protein, on_delete=models.PROTECT, related_name="identifications")
    score = models.FloatField(blank=True, null=True)
    q_value = models.FloatField(blank=True, null=True)
    q_value_level = models.CharField(max_length=64, default="protein_group")
    q_value_context = models.CharField(max_length=64, default="run")
    coverage_percent = models.FloatField(blank=True, null=True)
    peptide_count = models.PositiveIntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=("job", "protein"), name="uniq_protein_identification_per_job"),
        )

    def __str__(self) -> str:
        return f"{self.protein} identified in {self.job}"


class PeptideIdentification(TimestampedModel):
    job = models.ForeignKey(ProcessingJob, on_delete=models.CASCADE, related_name="peptide_identifications")
    peptide = models.ForeignKey(Peptide, on_delete=models.PROTECT, related_name="identifications")
    score = models.FloatField(blank=True, null=True)
    q_value = models.FloatField(blank=True, null=True)
    q_value_level = models.CharField(max_length=64, default="precursor")
    q_value_context = models.CharField(max_length=64, default="run")
    retention_time_seconds = models.FloatField(blank=True, null=True)
    mz = models.FloatField(blank=True, null=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=("job", "peptide"), name="uniq_peptide_identification_per_job"),
        )

    def __str__(self) -> str:
        return f"{self.peptide} identified in {self.job}"


class ProteinQuant(TimestampedModel):
    job = models.ForeignKey(ProcessingJob, on_delete=models.CASCADE, related_name="protein_quants")
    protein = models.ForeignKey(Protein, on_delete=models.PROTECT, related_name="quants")
    label = models.CharField(max_length=128, default="abundance")
    value = models.FloatField()
    unit = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=("job", "protein", "label"), name="uniq_protein_quant_per_job_label"),
        )

    def __str__(self) -> str:
        return f"{self.protein} {self.label}={self.value}"


class PeptideQuant(TimestampedModel):
    job = models.ForeignKey(ProcessingJob, on_delete=models.CASCADE, related_name="peptide_quants")
    peptide = models.ForeignKey(Peptide, on_delete=models.PROTECT, related_name="quants")
    label = models.CharField(max_length=128, default="abundance")
    value = models.FloatField()
    unit = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=("job", "peptide", "label"), name="uniq_peptide_quant_per_job_label"),
        )

    def __str__(self) -> str:
        return f"{self.peptide} {self.label}={self.value}"


class AcquisitionAgent(TimestampedModel):
    """Server-owned identity and approved local source root for one MS PC."""

    name = models.CharField(max_length=128, unique=True)
    token_label = models.CharField(max_length=128, unique=True)
    provisioning_status = models.CharField(max_length=16, choices=(("pending", "Pending"), ("ready", "Ready")), default="ready")
    agent_token_hash = models.CharField(max_length=64, blank=True, db_index=True)
    ms_instrument = models.ForeignKey(
        Instrument,
        on_delete=models.PROTECT,
        related_name="acquisition_agents",
        blank=True,
        null=True,
    )
    source_root = models.TextField(blank=True)
    proposed_source_root = models.TextField(blank=True)
    source_root_status = models.CharField(
        max_length=32, choices=AcquisitionSourceRootStatus.choices, default=AcquisitionSourceRootStatus.PENDING
    )
    config_version = models.PositiveIntegerField(default=1)
    active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(blank=True, null=True)
    last_validation = models.JSONField(default=dict, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("name",)

    def __str__(self) -> str:
        return self.name


class AcquisitionRoute(TimestampedModel):
    """A server-assigned project/batch destination for an acquisition agent."""

    agent = models.ForeignKey(AcquisitionAgent, on_delete=models.CASCADE, related_name="routes")
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="acquisition_routes")
    name = models.CharField(max_length=255)
    source_prefix = models.TextField(blank=True, help_text="Relative folder below the agent's approved source root.")
    spool_folder = models.CharField(max_length=255)
    mode = models.CharField(max_length=16, choices=AcquisitionRouteMode.choices, default=AcquisitionRouteMode.WORKLIST)
    worklist = models.ForeignKey(AcquisitionWorklist, on_delete=models.PROTECT, blank=True, null=True, related_name="routes")
    experiment = models.ForeignKey(Experiment, on_delete=models.PROTECT, blank=True, null=True, related_name="acquisition_routes")
    processing_pipeline = models.ForeignKey(ProcessingPipeline, on_delete=models.PROTECT, blank=True, null=True, related_name="acquisition_routes")
    status = models.CharField(max_length=16, choices=AcquisitionRouteStatus.choices, default=AcquisitionRouteStatus.ACTIVE)
    quiet_period_seconds = models.PositiveIntegerField(default=300)
    delete_spool_after_upload = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("agent__name", "name")
        constraints = (models.UniqueConstraint(fields=("agent", "name"), name="uniq_acquisition_route_name"),)

    def __str__(self) -> str:
        return f"{self.agent.name}: {self.name}"
