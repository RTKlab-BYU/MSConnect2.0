import csv
import hashlib
import itertools
import json
import math
import mimetypes
import os
import re
import shlex
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path, PurePath
from statistics import mean, median, pstdev

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Prefetch, Q, Sum
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.utils.text import slugify
from rest_framework import filters, pagination, permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed, PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from capabilities.hye.live import matrix_artifacts
from capabilities.hye.worklists import group_worklist_pairs, is_active_hye_entry, is_complete_pair
from core.processing.diann import (
    build_diann_command_options,
    normalize_diann_settings,
    site_performance_tags,
)
from core.processing.registry import resolve_pipeline_parameters, validate_diann_pipeline_settings
from core.services.analysis_batches import queue_project_analysis_batches
from core.services.batch_rerun import rerun_latest_diann_batch
from core.services.lifecycle import (
    recompute_experiment_and_project_status,
    record_pipeline_event,
    record_processing_completion,
    record_raw_file_import,
    record_result_files_uploaded,
    update_worklist_status_for_run,
)
from core.services.notifications import send_notification
from core.services.organism_references import organism_selection, resolve_project_fasta
from core.services.processing_routing import (
    is_spectra_conversion_job,
    job_dependencies_satisfied,
    should_queue_spectra_conversion_for_raw_file,
)
from core.services.worklist_generation import (
    WorklistGenerationError,
    generate_vendor_worklists,
    generated_worklist_rows,
    name_generated_worklists,
    namespace_generated_worklist,
    validate_generated_hye_pairs,
)
from core.storage_ops import capacity_report, configured_roots
from ingest.result_import import ResultTableImportError, import_diann_report, import_result_tables
from ingest.services import build_storage_path, find_run_for_path, parse_filename_metadata, record_ingestion_failure
from msconnect.health import readiness_snapshot

from .agent_auth import AgentTokenAuthentication
from .agent_tokens import hash_agent_token, issue_agent_token
from .assistant_credentials import encrypt_api_key, provider_key_configured
from .models import (
    AcquisitionAgent,
    AcquisitionRoute,
    AcquisitionRouteMode,
    AcquisitionRouteStatus,
    AcquisitionSourceRootStatus,
    AcquisitionWorklist,
    AnalysisBatch,
    AnalysisBatchStatus,
    AnalysisExecutor,
    AnalysisPreset,
    AssistantProviderCredential,
    DeploymentRelease,
    DeploymentSetting,
    DerivativeStatus,
    DiannPreset,
    DirectUploadSession,
    DirectUploadStatus,
    Experiment,
    ExperimentStatus,
    Facility,
    FileMatchException,
    HyeMatrixResult,
    HyeTargetProfile,
    Instrument,
    InstrumentConfiguration,
    IntakeRecordStatus,
    IntakeRequestStatus,
    Lab,
    LabMembership,
    LabMembershipRole,
    MatchExceptionStatus,
    Peptide,
    PeptideIdentification,
    PeptideQuant,
    PipelineEvent,
    PipelineEventType,
    ProcessingArtifactType,
    ProcessingJob,
    ProcessingJobArtifact,
    ProcessingNode,
    ProcessingNodeEvent,
    ProcessingNodeStatus,
    ProcessingPipeline,
    ProcessingStatus,
    Project,
    ProjectIntakeRequest,
    ProjectMembership,
    Protein,
    ProteinIdentification,
    ProteinQuant,
    QcProgram,
    QcStandard,
    RawFile,
    RawFileArchive,
    RawFileArchiveCopy,
    RawFileDerivative,
    RawFileDerivativeType,
    RawFileStatus,
    ReferenceAsset,
    ReferenceAssetType,
    ReleaseChannel,
    Run,
    RunFileRole,
    RunStatus,
    Sample,
    SampleManifest,
    SampleManifestRow,
    University,
    UserProfile,
    UserRole,
    WorklistEntry,
    WorklistStatus,
)
from .permissions import (
    AgentRolePermission,
    RoleScopedWritePermission,
    accessible_project_ids,
    active_lab_ids,
    is_admin,
    is_portfolio_reviewer,
    user_role,
)

User = get_user_model()


class OptionalPageNumberPagination(pagination.PageNumberPagination):
    page_size_query_param = "page_size"
    max_page_size = 500

    def paginate_queryset(self, queryset, request, view=None):
        if "page" not in request.query_params and self.page_size_query_param not in request.query_params:
            return None
        return super().paginate_queryset(queryset, request, view)


class BaseSerializer(serializers.ModelSerializer):
    class Meta:
        fields = "__all__"


class UniversitySerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = University


class FacilitySerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = Facility


class LabSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = Lab


class UserProfileSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = UserProfile


class LabMembershipSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = LabMembership


class InstrumentSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = Instrument


class InstrumentConfigurationSerializer(BaseSerializer):
    lc_instrument_name = serializers.CharField(source="lc_instrument.nickname", read_only=True, allow_null=True)
    ms_instrument_name = serializers.CharField(source="ms_instrument.nickname", read_only=True, allow_null=True)

    class Meta(BaseSerializer.Meta):
        model = InstrumentConfiguration

    def validate(self, attrs):
        facility = attrs.get("facility", getattr(self.instance, "facility", None))
        active = attrs.get("active", getattr(self.instance, "active", True))
        method_name = attrs.get("method_name", getattr(self.instance, "method_name", ""))
        for field_name, expected_type in (("lc_instrument", "lc"), ("ms_instrument", "ms")):
            instrument = attrs.get(field_name, getattr(self.instance, field_name, None))
            if instrument and instrument.instrument_type not in (expected_type, "lcms"):
                raise serializers.ValidationError({field_name: f"Expected {expected_type.upper()} or LC-MS instrument."})
            if instrument and facility and instrument.facility_id != facility.id:
                raise serializers.ValidationError({field_name: "Instrument must belong to the selected facility."})
            if active and instrument and not instrument.active:
                raise serializers.ValidationError({field_name: "Active LC-MS setups must use active instruments."})
            if active and not instrument:
                raise serializers.ValidationError({field_name: "Active LC-MS setups must identify both instruments."})
        if active and not method_name.strip():
            raise serializers.ValidationError({"method_name": "Active LC-MS setups need a named acquisition method."})
        return attrs


def _instrument_configuration_snapshot(configuration):
    if configuration is None:
        return None
    return {
        "id": configuration.id,
        "name": configuration.name,
        "facility_id": configuration.facility_id,
        "lc_instrument_id": configuration.lc_instrument_id,
        "lc_instrument_name": configuration.lc_instrument.nickname if configuration.lc_instrument_id else None,
        "ms_instrument_id": configuration.ms_instrument_id,
        "ms_instrument_name": configuration.ms_instrument.nickname if configuration.ms_instrument_id else None,
        "method_name": configuration.method_name,
        "column_description": configuration.column_description,
        "gradient_description": configuration.gradient_description,
        "ion_source": configuration.ion_source,
    }


class ProjectSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = Project
        read_only_fields = ("owner",)


class ProjectMembershipSerializer(BaseSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    display_name = serializers.SerializerMethodField()

    class Meta(BaseSerializer.Meta):
        model = ProjectMembership
        fields = ("id", "project", "user", "username", "display_name", "active", "created_at")
        read_only_fields = ("created_at",)

    def get_display_name(self, obj):
        return obj.user.get_full_name() or obj.user.username


class AnalysisPresetSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = AnalysisPreset


class DiannPresetSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = DiannPreset
        read_only_fields = ("created_by",)


class SampleManifestRowSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = SampleManifestRow


class SampleManifestSerializer(BaseSerializer):
    analysis_preset_name = serializers.CharField(source="analysis_preset.name", read_only=True)
    row_count = serializers.IntegerField(source="rows.count", read_only=True)

    class Meta(BaseSerializer.Meta):
        model = SampleManifest


class FileMatchExceptionSerializer(BaseSerializer):
    filename = serializers.CharField(source="raw_file.filename", read_only=True)
    project_code = serializers.CharField(source="project.code", read_only=True)
    resolved_run_name = serializers.CharField(source="resolved_run.run_name", read_only=True)

    class Meta(BaseSerializer.Meta):
        model = FileMatchException


class ProjectPreAcquisitionSetupSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255)
    code = serializers.CharField(max_length=80)
    lab = serializers.PrimaryKeyRelatedField(queryset=Lab.objects.all(), required=False)
    sample_count = serializers.IntegerField(min_value=1, max_value=500, default=12)
    healthy_count = serializers.IntegerField(min_value=0, required=False)
    diseased_count = serializers.IntegerField(min_value=0, required=False)
    sample_rows = serializers.ListField(child=serializers.DictField(), required=False)
    plate_type = serializers.ChoiceField(choices=("96", "384"), default="96")
    hye_interval = serializers.IntegerField(min_value=0, max_value=100, default=10)
    hye_target_profile = serializers.PrimaryKeyRelatedField(queryset=HyeTargetProfile.objects.filter(active=True), required=False, allow_null=True)
    experiment_name = serializers.CharField(max_length=255, default="Discovery DIA")
    worklist_name = serializers.CharField(max_length=255, default="Plate 1 DIA acquisition order")
    instrument_configuration = serializers.PrimaryKeyRelatedField(
        queryset=InstrumentConfiguration.objects.filter(active=True),
        required=False,
        allow_null=True,
    )
    fasta_path = serializers.CharField(max_length=1024, allow_blank=True, required=False)
    speclib_path = serializers.CharField(max_length=1024, allow_blank=True, required=False)
    organisms = serializers.ListField(child=serializers.CharField(max_length=128), required=False)
    processing_preset = serializers.CharField(max_length=128, default="DIA-NN FASTA search")
    fasta_upload_name = serializers.CharField(max_length=255, allow_blank=True, required=False)
    speclib_upload_name = serializers.CharField(max_length=255, allow_blank=True, required=False)
    fasta_reference_asset_id = serializers.IntegerField(min_value=1, required=False)
    speclib_reference_asset_id = serializers.IntegerField(min_value=1, required=False)
    speclib_scope = serializers.ChoiceField(choices=("experiment", "project"), default="experiment")
    speclib_build_runs = serializers.IntegerField(min_value=1, max_value=20, default=3)
    diann_version = serializers.CharField(max_length=128, default="2.7.0")
    diann_settings = serializers.JSONField(required=False)

    def validate(self, attrs):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        sample_rows = _normalize_sample_rows(attrs.get("sample_rows") or [])
        diann_settings = normalize_diann_settings(_ensure_dict(attrs.get("diann_settings"), field_name="diann_settings"))
        diann_errors = validate_diann_pipeline_settings(diann_settings, allow_performance_tags=is_admin(user))
        if diann_errors:
            raise ValidationError({"diann_settings": diann_errors})
        if sample_rows:
            attrs["sample_rows"] = sample_rows
            attrs["sample_count"] = len(sample_rows)
            condition_counts = _condition_counts(sample_rows)
            attrs["healthy_count"] = condition_counts.get("healthy", 0)
            attrs["diseased_count"] = condition_counts.get("diseased", 0)
            attrs["organisms"] = _normalize_organisms(attrs.get("organisms"))
            attrs["diann_settings"] = diann_settings
            return attrs

        sample_count = attrs.get("sample_count") or 0
        healthy_count = attrs.get("healthy_count")
        diseased_count = attrs.get("diseased_count")
        if healthy_count is None and diseased_count is None:
            healthy_count = sample_count // 2
            diseased_count = sample_count - healthy_count
        elif healthy_count is None:
            healthy_count = sample_count - diseased_count
        elif diseased_count is None:
            diseased_count = sample_count - healthy_count

        if healthy_count < 0 or diseased_count < 0 or healthy_count + diseased_count != sample_count:
            raise ValidationError({"sample_count": "healthy_count + diseased_count must equal sample_count."})

        attrs["healthy_count"] = healthy_count
        attrs["diseased_count"] = diseased_count
        attrs["sample_rows"] = []
        attrs["organisms"] = _normalize_organisms(attrs.get("organisms"))
        attrs["diann_settings"] = diann_settings
        return attrs


class ProjectQuickStartSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255)
    code = serializers.CharField(max_length=80, required=False, allow_blank=True)
    lab = serializers.PrimaryKeyRelatedField(queryset=Lab.objects.all(), required=False)


class WorklistImportRowSerializer(serializers.Serializer):
    position = serializers.IntegerField(min_value=1)
    run_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    sample_name = serializers.CharField(max_length=255)
    expected_filename = serializers.CharField(max_length=255)
    file_role = serializers.CharField(max_length=32, default=RunFileRole.SAMPLE)
    qc_program = serializers.CharField(max_length=32, required=False, allow_blank=True)
    qc_standard = serializers.PrimaryKeyRelatedField(queryset=QcStandard.objects.filter(active=True), required=False, allow_null=True)
    status = serializers.ChoiceField(choices=RunStatus.choices, required=False)
    well = serializers.CharField(max_length=32, required=False, allow_blank=True)
    plate = serializers.CharField(max_length=128, required=False, allow_blank=True)
    condition = serializers.CharField(max_length=128, required=False, allow_blank=True)
    hye_pair_label = serializers.CharField(max_length=64, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    metadata = serializers.DictField(required=False)


class WorklistImportSerializer(serializers.Serializer):
    worklist_name = serializers.CharField(max_length=255, default="Imported LC-MS worklist")
    experiment_name = serializers.CharField(max_length=255, default="Default experiment")
    diann_version = serializers.CharField(max_length=128, default="2.7.0")
    organisms = serializers.ListField(child=serializers.CharField(max_length=128), required=False)
    hye_target_profile = serializers.PrimaryKeyRelatedField(queryset=HyeTargetProfile.objects.filter(active=True), required=False, allow_null=True)
    instrument_configuration = serializers.PrimaryKeyRelatedField(
        queryset=InstrumentConfiguration.objects.filter(active=True), required=False, allow_null=True
    )
    generator_metadata = serializers.JSONField(required=False, default=dict)
    ms_filename = serializers.CharField(max_length=255, allow_blank=True, required=False)
    lc_filename = serializers.CharField(max_length=255, allow_blank=True, required=False)
    lc_rows = WorklistImportRowSerializer(many=True, required=False, default=list)
    rows = WorklistImportRowSerializer(many=True)

    def validate_rows(self, rows):
        positions = [row["position"] for row in rows]
        if len(positions) != len(set(positions)):
            raise ValidationError("Worklist positions must be unique.")
        filenames = [row["expected_filename"] for row in rows]
        if len(filenames) != len(set(filenames)):
            raise ValidationError("Expected filenames must be unique within the worklist.")
        for row in rows:
            row["file_role"] = _normalize_run_file_role(row.get("file_role"))
            standard = row.get("qc_standard")
            legacy_code = {
                RunFileRole.HYE: "hye",
                RunFileRole.PRTC: "prtc",
                RunFileRole.PQ500: "pq500",
            }.get(row["file_role"]) or str(row.get("qc_program") or "").strip().lower()
            if standard is None and legacy_code:
                standard = QcStandard.objects.filter(code=legacy_code, active=True).order_by("-version").first()
            row["qc_standard"] = standard
            if standard and row["file_role"] == RunFileRole.SAMPLE:
                row["file_role"] = RunFileRole.QC
            legacy_program = standard.code if standard and standard.code in {"hye", "prtc", "pq500"} else ""
            row["qc_program"] = _normalize_qc_program(row.get("qc_program") or legacy_program, row["file_role"])
        return rows


def _worklist_export_csv(worklist: AcquisitionWorklist, export_type: str) -> str:
    """Render the canonical frozen worklist into an instrument-facing CSV."""
    export_type = export_type.lower()
    if export_type not in {"ms", "lc"}:
        raise ValidationError({"format": "format must be 'ms' or 'lc'."})

    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["Bracket Type=4", "", "", "", "", ""])
    writer.writerow(["Sample Type", "File Name", "Path", "Instrument Method", "Position", "Inj Vol"])
    entries = worklist.entries.filter(is_active=True).select_related("run", "run__sample").order_by("position")
    for entry in entries:
        metadata = entry.metadata or {}
        method_key = "ms_method" if export_type == "ms" else "lc_method"
        path_key = "ms_path" if export_type == "ms" else "lc_path"
        sample_type = metadata.get("sample_type") or entry.file_role
        filename = entry.expected_filename
        path = metadata.get(path_key) or metadata.get("data_path") or ""
        method = metadata.get(method_key) or metadata.get("instrument_method") or ""
        writer.writerow(
            [
                sample_type,
                filename,
                path,
                method,
                entry.position,
                entry.injection_volume_ul if entry.injection_volume_ul is not None else "",
            ]
        )
    return output.getvalue()


class QueueRunsSerializer(serializers.Serializer):
    run_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False)


class ProjectIntakeQueueSerializer(BaseSerializer):
    lab_name = serializers.CharField(source="lab.name", read_only=True)
    submitted_by_username = serializers.CharField(source="submitted_by.username", read_only=True)
    reviewed_by_username = serializers.CharField(source="reviewed_by.username", read_only=True)
    institution_name = serializers.CharField(read_only=True)
    contact_name = serializers.CharField(read_only=True)
    contact_email = serializers.CharField(read_only=True)
    invoice_email = serializers.CharField(read_only=True)
    organism = serializers.CharField(read_only=True)
    matrix = serializers.CharField(read_only=True)
    plate_format = serializers.CharField(read_only=True)

    class Meta(BaseSerializer.Meta):
        model = ProjectIntakeRequest
        fields = (
            "id",
            "requested_title",
            "requested_code",
            "status",
            "lab",
            "lab_name",
            "submitted_by",
            "submitted_by_username",
            "institution_name",
            "contact_name",
            "contact_email",
            "invoice_email",
            "organism",
            "matrix",
            "plate_format",
            "updated_at",
            "reviewed_by",
            "reviewed_by_username",
            "promoted_project",
        )


class ProjectIntakeRequestSerializer(BaseSerializer):
    metadata = serializers.JSONField(required=False)

    class Meta(BaseSerializer.Meta):
        model = ProjectIntakeRequest
        read_only_fields = ("submitted_by", "reviewed_by", "reviewed_at", "promoted_project")
        fields = "__all__"

    def validate_metadata(self, value):
        return validate_intake_metadata(value)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        lab = attrs.get("lab")
        fallback_email = getattr(user, "email", "") or f"{getattr(user, 'username', 'msconnect')}@localhost"
        institution_name = attrs.get("institution_name") or getattr(getattr(lab, "facility", None), "name", "")
        contact_name = (
            attrs.get("contact_name")
            or getattr(user, "get_full_name", lambda: "")()
            or getattr(user, "username", "")
        )
        contact_email = attrs.get("contact_email") or fallback_email
        invoice_email = attrs.get("invoice_email") or fallback_email
        organism = attrs.get("organism") or "unspecified"
        matrix = attrs.get("matrix") or "unspecified"
        plate_format = attrs.get("plate_format") or "96"
        sample_count = attrs.get("sample_count_estimate")
        if sample_count in (None, ""):
            sample_count = 1
        try:
            sample_count = int(sample_count)
        except (TypeError, ValueError) as exc:
            raise ValidationError({"sample_count_estimate": "sample_count_estimate must be an integer."}) from exc
        if sample_count <= 0:
            raise ValidationError({"sample_count_estimate": "sample_count_estimate must be greater than zero."})

        metadata_defaults = {
            "schema_version": INTAKE_METADATA_SCHEMA_VERSION,
            "institution": {
                "name": institution_name,
            },
            "contact": {
                "name": contact_name,
                "email": contact_email,
            },
            "sample_planning": {
                "organism": organism,
                "matrix": matrix,
                "sample_count": sample_count,
                "plate_format": plate_format,
            },
            "shipping": {
                "expectations": attrs.get("shipping_notes") or "",
            },
            "billing": {
                "invoice_email": invoice_email,
                "po_reference": "",
                "billing_address": {},
            },
            "hazards": {
                "handling_notes": attrs.get("hazards_notes") or "",
            },
            "notes": attrs.get("objective") or "",
        }
        attrs["sample_count_estimate"] = sample_count
        metadata = validate_intake_metadata(_merge_metadata(metadata_defaults, attrs.get("metadata") or {}))
        attrs["metadata"] = metadata
        attrs["institution_name"] = metadata["institution"]["name"]
        attrs["contact_name"] = metadata["contact"]["name"]
        attrs["contact_email"] = metadata["contact"]["email"]
        attrs["invoice_email"] = metadata["billing"]["invoice_email"]
        attrs["organism"] = metadata["sample_planning"]["organism"]
        attrs["matrix"] = metadata["sample_planning"]["matrix"]
        attrs["plate_format"] = metadata["sample_planning"]["plate_format"]
        attrs["sample_count_estimate"] = metadata["sample_planning"]["sample_count"]
        attrs["shipping_notes"] = metadata["shipping"].get("expectations", "")
        attrs["hazards_notes"] = metadata["hazards"].get("handling_notes", "")
        return attrs


class ExperimentSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = Experiment


class SampleSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = Sample


class RunSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = Run


class RawFileSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = RawFile


class RawFileDerivativeSerializer(BaseSerializer):
    raw_file_filename = serializers.CharField(source="raw_file.filename", read_only=True)
    project_id = serializers.IntegerField(source="raw_file.run.sample.experiment.project_id", read_only=True)
    project_code = serializers.CharField(source="raw_file.run.sample.experiment.project.code", read_only=True)

    class Meta(BaseSerializer.Meta):
        model = RawFileDerivative
        fields = "__all__"


class RawFileArchiveSerializer(BaseSerializer):
    raw_file_filename = serializers.CharField(source="raw_file.filename", read_only=True)
    project_id = serializers.IntegerField(source="raw_file.run.sample.experiment.project_id", read_only=True)
    project_code = serializers.CharField(source="raw_file.run.sample.experiment.project.code", read_only=True)

    class Meta(BaseSerializer.Meta):
        model = RawFileArchive
        fields = "__all__"


class RawFileArchiveCopySerializer(BaseSerializer):
    raw_file_filename = serializers.CharField(source="archive.raw_file.filename", read_only=True)
    archive_status = serializers.CharField(source="archive.status", read_only=True)

    class Meta(BaseSerializer.Meta):
        model = RawFileArchiveCopy
        fields = "__all__"


class DirectUploadSessionSerializer(BaseSerializer):
    upload_urls = serializers.SerializerMethodField()

    class Meta(BaseSerializer.Meta):
        model = DirectUploadSession
        fields = "__all__"
        read_only_fields = (
            "upload_id",
            "storage_key",
            "chunk_count",
            "status",
            "checksum_sha256",
            "completed_raw_file",
        )

    def get_upload_urls(self, obj):
        urls = []
        for index in range(obj.chunk_count):
            part_number = index + 1
            start = index * obj.chunk_size_bytes
            end = min(start + obj.chunk_size_bytes, obj.size_bytes)
            urls.append(
                {
                    "part_number": part_number,
                    "start": start,
                    "end": end,
                    "method": "PUT",
                    "url": f"/api/direct-uploads/{obj.id}/chunks/{part_number}/",
                    "headers": {"Content-Type": obj.content_type or "application/octet-stream"},
                }
            )
        return urls


class AcquisitionAgentSerializer(BaseSerializer):
    ms_instrument_name = serializers.CharField(source="ms_instrument.nickname", read_only=True, allow_null=True)

    class Meta(BaseSerializer.Meta):
        model = AcquisitionAgent
        read_only_fields = ("config_version", "last_seen_at", "last_validation", "provisioning_status", "agent_token_hash")

    def get_fields(self):
        fields = super().get_fields()
        fields.pop("agent_token_hash", None)
        return fields

    def validate(self, attrs):
        instrument = attrs.get("ms_instrument", getattr(self.instance, "ms_instrument", None))
        active = attrs.get("active", getattr(self.instance, "active", True))
        if active and not instrument:
            raise serializers.ValidationError({"ms_instrument": "Assign the acquisition-agent computer to its fixed MS instrument."})
        if instrument and instrument.instrument_type not in ("ms", "lcms"):
            raise serializers.ValidationError({"ms_instrument": "An acquisition agent must be assigned to an MS or LC-MS instrument."})
        if instrument and not instrument.active:
            raise serializers.ValidationError({"ms_instrument": "An acquisition agent must be assigned to an active MS instrument."})
        if instrument and self.instance:
            facility_ids = set(self.instance.routes.filter(status=AcquisitionRouteStatus.ACTIVE).values_list("project__lab__facility_id", flat=True))
            if facility_ids and facility_ids != {instrument.facility_id}:
                raise serializers.ValidationError({"ms_instrument": "The assigned MS must belong to the facility used by this acquisition agent's active routes."})
        return attrs

    def update(self, instance, validated_data):
        if validated_data.get("ms_instrument", instance.ms_instrument) != instance.ms_instrument:
            validated_data["config_version"] = instance.config_version + 1
        return super().update(instance, validated_data)


class AcquisitionRouteSerializer(BaseSerializer):
    agent_name = serializers.CharField(source="agent.name", read_only=True)
    agent_status = serializers.SerializerMethodField()
    agent_last_seen_at = serializers.DateTimeField(source="agent.last_seen_at", read_only=True)
    project_code = serializers.CharField(source="project.code", read_only=True)
    experiment_name = serializers.SerializerMethodField()

    class Meta(BaseSerializer.Meta):
        model = AcquisitionRoute
        fields = "__all__"

    def get_agent_status(self, obj):
        if not obj.agent.last_seen_at:
            return "never"
        return "online" if (timezone.now() - obj.agent.last_seen_at).total_seconds() <= 120 else "stale"

    def get_experiment_name(self, obj):
        if obj.experiment_id:
            return obj.experiment.name
        if obj.worklist_id:
            return obj.worklist.experiment.name
        return ""

    def validate(self, attrs):
        source_prefix = str(attrs.get("source_prefix", getattr(self.instance, "source_prefix", "")) or "")
        spool_folder = str(attrs.get("spool_folder", getattr(self.instance, "spool_folder", "")) or "")
        for value, field in ((source_prefix, "source_prefix"), (spool_folder, "spool_folder")):
            candidate = PurePath(value.replace("\\", "/"))
            if candidate.is_absolute() or re.match(r"^[A-Za-z]:", value) or ".." in candidate.parts:
                raise serializers.ValidationError({field: "Must be a relative path without '..'."})
        mode = attrs.get("mode", getattr(self.instance, "mode", AcquisitionRouteMode.WORKLIST))
        project = attrs.get("project", getattr(self.instance, "project", None))
        worklist = attrs.get("worklist", getattr(self.instance, "worklist", None))
        experiment = attrs.get("experiment", getattr(self.instance, "experiment", None))
        if mode == AcquisitionRouteMode.WORKLIST and not worklist:
            raise serializers.ValidationError({"worklist": "A worklist route requires a worklist."})
        if mode == AcquisitionRouteMode.WORKLIST and project and worklist and worklist.experiment.project_id != project.id:
            raise serializers.ValidationError({"worklist": "The worklist must belong to the selected project."})
        if mode == AcquisitionRouteMode.ADHOC and not experiment:
            raise serializers.ValidationError({"experiment": "An ad hoc route requires an experiment."})
        if mode == AcquisitionRouteMode.ADHOC and project and experiment and experiment.project_id != project.id:
            raise serializers.ValidationError({"experiment": "The experiment must belong to the selected project."})
        return attrs


def _direct_upload_root() -> Path:
    return Path(settings.DIRECT_UPLOAD_STAGING_ROOT).resolve()


def _direct_upload_session_root(session: DirectUploadSession) -> Path:
    return _direct_upload_root() / str(session.upload_id)


def _direct_upload_delivery_root(session: DirectUploadSession) -> Path:
    delivery_mode = str((session.metadata or {}).get("delivery_mode") or "direct").strip().lower()
    if delivery_mode in {"acquisition_agent", "watcher"}:
        return Path(settings.INCOMING_RAW_ROOT).resolve()
    return Path(settings.RAW_FILE_STORAGE_ROOT).resolve()


def _direct_upload_chunk_path(session: DirectUploadSession, part_number: int) -> Path:
    return _direct_upload_session_root(session) / "chunks" / f"{part_number:05d}.part"


def _direct_upload_cleanup(session: DirectUploadSession) -> None:
    shutil.rmtree(_direct_upload_session_root(session), ignore_errors=True)


class AcquisitionWorklistSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = AcquisitionWorklist


class HyeTargetProfileSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = HyeTargetProfile

    def validate_targets(self, value):
        if not isinstance(value, dict) or not value:
            raise serializers.ValidationError("Provide target fractions for at least one organism.")
        totals = {"a": 0.0, "b": 0.0}
        for organism, mixes in value.items():
            if not isinstance(organism, str) or not organism.strip() or not isinstance(mixes, dict):
                raise serializers.ValidationError("Each organism must define numeric A and B target fractions.")
            for mix in ("a", "b"):
                try:
                    fraction = float(mixes[mix])
                except (KeyError, TypeError, ValueError) as exc:
                    raise serializers.ValidationError(f"{organism} must define numeric {mix.upper()} fraction.") from exc
                if not math.isfinite(fraction) or fraction < 0:
                    raise serializers.ValidationError("HYE target fractions must be finite and non-negative.")
                totals[mix] += fraction
        if any(abs(total - 1.0) > 0.02 for total in totals.values()):
            raise serializers.ValidationError("HYE A and B target fractions must each sum to 1.0 (±0.02).")
        return value


class WorklistEntrySerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = WorklistEntry


class ProcessingPipelineSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = ProcessingPipeline


class AnalysisBatchSerializer(BaseSerializer):
    project_code = serializers.CharField(source="project.code", read_only=True)
    experiment_name = serializers.CharField(source="experiment.name", read_only=True)
    pipeline_name = serializers.CharField(source="pipeline.name", read_only=True)
    pipeline_version = serializers.CharField(source="pipeline.version", read_only=True)
    job_ids = serializers.SerializerMethodField()

    class Meta(BaseSerializer.Meta):
        model = AnalysisBatch
        fields = "__all__"
        read_only_fields = tuple(field.name for field in AnalysisBatch._meta.fields)

    def get_job_ids(self, obj):
        return list(obj.jobs.order_by("id").values_list("id", flat=True))


class ReferenceAssetSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = ReferenceAsset
        fields = "__all__"
        read_only_fields = tuple(field.name for field in ReferenceAsset._meta.fields)


class DeploymentReleaseSerializer(BaseSerializer):
    def validate(self, attrs):
        image = str(attrs.get("image", getattr(self.instance, "image", "")) or "").strip()
        digest = str(attrs.get("digest", getattr(self.instance, "digest", "")) or "").strip()
        channel = attrs.get("channel", getattr(self.instance, "channel", ReleaseChannel.STAGING))
        if not image or any(character.isspace() for character in image):
            raise serializers.ValidationError({"image": "A non-empty image reference without whitespace is required."})
        if image in {"msconnect:site", "msconnect:local"} or image.endswith(":latest"):
            raise serializers.ValidationError({"image": "Mutable local/latest image references are not allowed."})
        if digest and not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
            raise serializers.ValidationError({"digest": "digest must be sha256:<64 hex characters>."})
        if channel == ReleaseChannel.PRODUCTION and not digest:
            raise serializers.ValidationError({"digest": "Production releases must include an immutable image digest."})
        attrs["image"] = image
        attrs["digest"] = digest
        return attrs

    class Meta(BaseSerializer.Meta):
        model = DeploymentRelease


class PipelineEventSerializer(BaseSerializer):
    project_code = serializers.CharField(source="project.code", read_only=True)
    experiment_name = serializers.CharField(source="experiment.name", read_only=True)
    actor_username = serializers.CharField(source="actor.username", read_only=True)

    class Meta(BaseSerializer.Meta):
        model = PipelineEvent
        fields = "__all__"


class DeploymentSettingsSerializer(serializers.ModelSerializer):
    metadata = serializers.JSONField(required=False)
    prtc_skyline_pipeline_name = serializers.SerializerMethodField()
    prtc_skyline_pipeline_version = serializers.SerializerMethodField()
    targeted_skyline_pipeline_name = serializers.SerializerMethodField()
    targeted_skyline_pipeline_version = serializers.SerializerMethodField()

    class Meta:
        model = DeploymentSetting
        fields = (
            "scope",
            "prtc_skyline_pipeline",
            "prtc_skyline_pipeline_name",
            "prtc_skyline_pipeline_version",
            "targeted_skyline_pipeline",
            "targeted_skyline_pipeline_name",
            "targeted_skyline_pipeline_version",
            "metadata",
            "updated_at",
        )
        read_only_fields = (
            "scope",
            "prtc_skyline_pipeline_name",
            "prtc_skyline_pipeline_version",
            "targeted_skyline_pipeline_name",
            "targeted_skyline_pipeline_version",
            "updated_at",
        )

    def get_prtc_skyline_pipeline_name(self, obj):
        pipeline = obj.prtc_skyline_pipeline
        return pipeline.name if pipeline else ""

    def get_prtc_skyline_pipeline_version(self, obj):
        pipeline = obj.prtc_skyline_pipeline
        return pipeline.version if pipeline else ""

    def get_targeted_skyline_pipeline_name(self, obj):
        pipeline = obj.targeted_skyline_pipeline
        return pipeline.name if pipeline else ""

    def get_targeted_skyline_pipeline_version(self, obj):
        pipeline = obj.targeted_skyline_pipeline
        return pipeline.version if pipeline else ""


class ProcessingNodeSerializer(BaseSerializer):
    ip_address = serializers.SerializerMethodField()
    health = serializers.SerializerMethodField()
    active_control = serializers.SerializerMethodField()
    seconds_since_heartbeat = serializers.SerializerMethodField()
    health_guidance = serializers.SerializerMethodField()

    class Meta(BaseSerializer.Meta):
        model = ProcessingNode
        read_only_fields = ("provisioning_status", "agent_token_hash")

    def get_fields(self):
        fields = super().get_fields()
        fields.pop("agent_token_hash", None)
        return fields

    def validate_diann_threads(self, value):
        if value < 1 or value > 128:
            raise serializers.ValidationError("Set DIA-NN threads between 1 and 128.")
        return value

    def get_ip_address(self, obj):
        return (obj.metadata or {}).get("ip_address") or (obj.metadata or {}).get("remote_addr") or ""

    def get_health(self, obj):
        return _processing_node_health(obj)[0]

    def get_health_guidance(self, obj):
        return _processing_node_health(obj)[1]

    def get_active_control(self, obj):
        return (obj.metadata or {}).get("control") or {}

    def get_seconds_since_heartbeat(self, obj):
        if not obj.last_heartbeat_at:
            return None
        return int((timezone.now() - obj.last_heartbeat_at).total_seconds())


def _processing_node_health(node, now=None):
    now = now or timezone.now()
    if node.status in {ProcessingNodeStatus.ERROR, ProcessingNodeStatus.OFFLINE}:
        return "red", "Red: node is marked offline/error. Check its process/logs, API/token connectivity, and storage mounts; restart after correcting the cause."
    if not node.last_heartbeat_at:
        return "red", "Red: no heartbeat has ever been recorded. Start the agent and verify its API URL and token."
    age = max(0, (now - node.last_heartbeat_at).total_seconds())
    if age > 180:
        return "red", "Red: heartbeat is older than 180 seconds. Check the agent process, network/API reachability, and host clock, then restart."
    if age > 75:
        return "yellow", "Yellow: heartbeat is 76–180 seconds old. Check agent/network latency; this clears after a heartbeat arrives within 75 seconds."
    return "green", "Green: heartbeat is current (75 seconds or newer)."


def _readiness_guidance(key, check):
    if key == "database":
        return "Verify the database service, credentials, network, and migrations, then re-run /readyz."
    path = check.get("path", "the configured path")
    return f"Verify {path} is mounted inside the web container and readable; grant write access where required, then re-run /readyz."


class ProcessingNodeEventSerializer(BaseSerializer):
    node_name = serializers.CharField(source="node.name", read_only=True)

    class Meta(BaseSerializer.Meta):
        model = ProcessingNodeEvent


class ProcessingJobSerializer(BaseSerializer):
    node_name = serializers.CharField(source="node.name", read_only=True)
    project_id = serializers.IntegerField(source="run.sample.experiment.project_id", read_only=True)
    sample_id = serializers.IntegerField(source="run.sample_id", read_only=True)
    project_code = serializers.CharField(source="run.sample.experiment.project.code", read_only=True)
    run_name = serializers.CharField(source="run.run_name", read_only=True)
    raw_file_filename = serializers.CharField(source="raw_file.filename", read_only=True)
    pipeline_name = serializers.CharField(source="pipeline.name", read_only=True)
    pipeline_version = serializers.CharField(source="pipeline.version", read_only=True)
    required_engine = serializers.SerializerMethodField()
    required_engine_version = serializers.SerializerMethodField()

    class Meta(BaseSerializer.Meta):
        model = ProcessingJob
        fields = "__all__"

    def get_field_names(self, declared_fields, info):
        excluded = {"live_log", "live_log_sequence", "live_log_updated_at"}
        return [name for name in super().get_field_names(declared_fields, info) if name not in excluded]

    def get_required_engine(self, obj):
        return _required_engine_for_job(obj)

    def get_required_engine_version(self, obj):
        return _required_engine_version_for_job(obj)


class ProcessingJobArtifactSerializer(BaseSerializer):
    job_status = serializers.CharField(source="job.status", read_only=True)
    raw_file_filename = serializers.CharField(source="job.raw_file.filename", read_only=True)
    run_name = serializers.CharField(source="job.run.run_name", read_only=True)
    project_id = serializers.IntegerField(source="job.run.sample.experiment.project_id", read_only=True)
    project_code = serializers.CharField(source="job.run.sample.experiment.project.code", read_only=True)

    class Meta(BaseSerializer.Meta):
        model = ProcessingJobArtifact
        fields = "__all__"


class QcOverviewSerializer(serializers.Serializer):
    program = serializers.CharField(allow_blank=True)
    configured = serializers.BooleanField()
    qc_injection_count = serializers.IntegerField()
    complete_pair_count = serializers.IntegerField()
    out_of_spec_pair_count = serializers.IntegerField()
    missing_raw_file_count = serializers.IntegerField()
    latest_completed_at = serializers.DateTimeField(allow_null=True)
    pair_status_counts = serializers.ListField(child=serializers.DictField(), allow_empty=True)
    empty_message = serializers.CharField(allow_blank=True)


class QcDetailsSerializer(serializers.Serializer):
    program = serializers.CharField(allow_blank=True)
    configured = serializers.BooleanField()
    thresholds = serializers.DictField()
    empty_message = serializers.CharField(allow_blank=True)
    pairs = serializers.ListField(child=serializers.DictField(), allow_empty=True)
    protein_ratio_boxes = serializers.ListField(child=serializers.DictField(), allow_empty=True, required=False)
    entity_count_series = serializers.ListField(child=serializers.DictField(), allow_empty=True, required=False)
    runs = serializers.ListField(child=serializers.DictField(), allow_empty=True, required=False)
    instrument_runs = serializers.ListField(child=serializers.DictField(), allow_empty=True, required=False)
    machine_summaries = serializers.ListField(child=serializers.DictField(), allow_empty=True, required=False)
    machine_series = serializers.ListField(child=serializers.DictField(), allow_empty=True, required=False)
    standard = serializers.DictField(required=False)


class QcStandardSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = QcStandard
        fields = "__all__"

    def validate_analytes(self, value):
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise serializers.ValidationError("Analytes must be a list of objects.")
        return value

    def validate_acceptance_criteria(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Acceptance criteria must be an object.")
        return value

    def validate_processing_config(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Processing configuration must be an object.")
        return value

    def validate_worklist_policy(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Worklist policy must be an object.")
        return value

    def validate(self, attrs):
        code = attrs.get("code", getattr(self.instance, "code", ""))
        active = attrs.get("active", getattr(self.instance, "active", True))
        if active and QcStandard.objects.filter(code=code, active=True).exclude(pk=getattr(self.instance, "pk", None)).exists():
            raise serializers.ValidationError({"active": "Only one version of a standard code can be active at a time."})
        if attrs.get("analysis_type", getattr(self.instance, "analysis_type", "generic")) == "hye_ratio":
            criteria = attrs.get("acceptance_criteria", getattr(self.instance, "acceptance_criteria", {})) or {}
            targets = criteria.get("targets") or criteria.get("organism_targets")
            if not isinstance(targets, dict) or not targets:
                raise serializers.ValidationError({"acceptance_criteria": "HYE ratio analysis needs targets keyed by organism with A and B fractions."})
            totals = {"a": 0.0, "b": 0.0}
            for organism, mixes in targets.items():
                if not isinstance(mixes, dict):
                    raise serializers.ValidationError({"acceptance_criteria": f"{organism} must define A and B target fractions."})
                for mix in ("a", "b"):
                    try:
                        fraction = float(mixes[mix])
                    except (KeyError, TypeError, ValueError):
                        raise serializers.ValidationError({"acceptance_criteria": f"{organism} needs numeric {mix.upper()} target fractions."}) from None
                    if not math.isfinite(fraction) or fraction < 0:
                        raise serializers.ValidationError({"acceptance_criteria": "HYE target fractions must be finite and non-negative."})
                    totals[mix] += fraction
            if any(abs(total - 1.0) > 0.02 for total in totals.values()):
                raise serializers.ValidationError({"acceptance_criteria": "HYE A and B target fractions must each sum to 1.0 (±0.02)."})
        criteria = attrs.get("acceptance_criteria", getattr(self.instance, "acceptance_criteria", {})) or {}
        try:
            pass_tolerance = float(criteria.get("pass_relative_error", 0.20))
            warning_tolerance = float(criteria.get("warning_relative_error", 0.50))
        except (TypeError, ValueError):
            raise serializers.ValidationError({"acceptance_criteria": "Relative error tolerances must be numbers."}) from None
        if not math.isfinite(pass_tolerance) or not math.isfinite(warning_tolerance) or pass_tolerance < 0 or warning_tolerance < pass_tolerance:
            raise serializers.ValidationError({"acceptance_criteria": "Warning tolerance must be finite and at least the non-negative pass tolerance."})
        return attrs


class ProteinSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = Protein


class PeptideSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = Peptide


class ProteinIdentificationSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = ProteinIdentification


class PeptideIdentificationSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = PeptideIdentification


class ProteinQuantSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = ProteinQuant


class PeptideQuantSerializer(BaseSerializer):
    class Meta(BaseSerializer.Meta):
        model = PeptideQuant


def _boolish(value) -> bool:
    return str(value).lower() in {"1", "true", "yes", "on"}


def _int_or_none(value):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _filename_token(value: str) -> str:
    token = re.sub(r"[^A-Za-z0-9]+", "_", value.strip()).strip("_")
    return token.upper() or "MSCONNECT"


def _ensure_dict(value, *, field_name: str) -> dict:
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise ValidationError({field_name: "Expected an object."})
    return value


INTAKE_METADATA_SCHEMA_VERSION = "2026-08-03"


def validate_intake_metadata(value: dict | None) -> dict:
    metadata = _ensure_dict(value, field_name="metadata")
    required_sections = {
        "institution": {"name"},
        "contact": {"name", "email"},
        "sample_planning": {"organism", "matrix", "sample_count", "plate_format"},
        "billing": {"invoice_email"},
    }
    normalized = {
        "schema_version": str(metadata.get("schema_version") or INTAKE_METADATA_SCHEMA_VERSION),
        "institution": _ensure_dict(metadata.get("institution"), field_name="metadata.institution"),
        "contact": _ensure_dict(metadata.get("contact"), field_name="metadata.contact"),
        "sample_planning": _ensure_dict(metadata.get("sample_planning"), field_name="metadata.sample_planning"),
        "shipping": _ensure_dict(metadata.get("shipping"), field_name="metadata.shipping"),
        "billing": _ensure_dict(metadata.get("billing"), field_name="metadata.billing"),
        "hazards": _ensure_dict(metadata.get("hazards"), field_name="metadata.hazards"),
        "notes": str(metadata.get("notes") or "").strip(),
    }
    missing_messages = []
    for section_name, fields in required_sections.items():
        section = normalized[section_name]
        for field_name in fields:
            if not str(section.get(field_name) or "").strip():
                missing_messages.append(f"metadata.{section_name}.{field_name} is required.")
    if missing_messages:
        raise ValidationError({"metadata": missing_messages})

    sample_planning = normalized["sample_planning"]
    try:
        sample_planning["sample_count"] = int(sample_planning.get("sample_count") or 0)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"metadata": "metadata.sample_planning.sample_count must be an integer."}) from exc
    if sample_planning["sample_count"] <= 0:
        raise ValidationError({"metadata": "metadata.sample_planning.sample_count must be greater than zero."})

    sample_planning["plate_format"] = str(sample_planning.get("plate_format") or "").strip()
    if sample_planning["plate_format"] not in {"96", "384"}:
        raise ValidationError({"metadata": "metadata.sample_planning.plate_format must be 96 or 384."})

    normalized["institution"]["name"] = str(normalized["institution"].get("name") or "").strip()
    normalized["contact"]["name"] = str(normalized["contact"].get("name") or "").strip()
    normalized["contact"]["email"] = str(normalized["contact"].get("email") or "").strip().lower()
    normalized["contact"]["email"] = _validate_email(
        normalized["contact"]["email"],
        field_name="metadata.contact.email",
    )
    normalized["shipping"]["expectations"] = str(normalized["shipping"].get("expectations") or "").strip()
    normalized["billing"]["invoice_email"] = str(normalized["billing"].get("invoice_email") or "").strip().lower()
    normalized["billing"]["invoice_email"] = _validate_email(
        normalized["billing"]["invoice_email"], field_name="metadata.billing.invoice_email"
    )
    normalized["billing"]["po_reference"] = str(normalized["billing"].get("po_reference") or "").strip()
    normalized["billing"]["billing_address"] = _ensure_dict(
        normalized["billing"].get("billing_address"),
        field_name="metadata.billing.billing_address",
    )
    normalized["hazards"]["handling_notes"] = str(normalized["hazards"].get("handling_notes") or "").strip()
    return normalized


def _validate_email(value: str, *, field_name: str) -> str:
    try:
        validate_email(value)
    except DjangoValidationError as exc:
        raise ValidationError({field_name: f"{field_name} must be a valid email address."}) from exc
    return value


def _merge_metadata(defaults: dict, overrides: dict) -> dict:
    merged = dict(defaults)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge_metadata(merged[key], value)
        else:
            merged[key] = value
    return merged


class SignupSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    password = serializers.CharField(min_length=12, write_only=True)
    lab_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    institution_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    membership_role = serializers.ChoiceField(
        choices=((UserRole.COLLABORATOR, "Collaborator"), (UserRole.PI, "PI")),
        required=False,
    )


class AdminUserInviteSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    lab = serializers.PrimaryKeyRelatedField(queryset=Lab.objects.filter(active=True))
    global_role = serializers.ChoiceField(choices=UserRole.choices, default=UserRole.RESEARCHER)
    membership_role = serializers.ChoiceField(choices=LabMembershipRole.choices, default=LabMembershipRole.RESEARCHER)


class AdminUserAccessUpdateSerializer(serializers.Serializer):
    lab_id = serializers.IntegerField(min_value=1)
    global_role = serializers.ChoiceField(choices=UserRole.choices)
    membership_role = serializers.ChoiceField(choices=LabMembershipRole.choices)
    membership_active = serializers.BooleanField()


class AdminUniversityCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    abbreviation = serializers.CharField(max_length=64, required=False, allow_blank=True)
    website = serializers.URLField(required=False, allow_blank=True)


class AdminFacilityCreateSerializer(serializers.Serializer):
    university = serializers.PrimaryKeyRelatedField(queryset=University.objects.filter(active=True))
    name = serializers.CharField(max_length=255)
    slug = serializers.SlugField(max_length=80, required=False, allow_blank=True)
    contact_email = serializers.EmailField(required=False, allow_blank=True)


class AdminLabCreateSerializer(serializers.Serializer):
    facility = serializers.PrimaryKeyRelatedField(queryset=Facility.objects.filter(active=True))
    name = serializers.CharField(max_length=255)
    slug = serializers.SlugField(max_length=80, required=False, allow_blank=True)
    billing_code = serializers.CharField(max_length=128, required=False, allow_blank=True)


class AcceptInvitationSerializer(serializers.Serializer):
    uid = serializers.CharField(max_length=128)
    token = serializers.CharField(max_length=256)
    password = serializers.CharField(min_length=12, write_only=True)


class CurrentUserSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()
    email = serializers.CharField(allow_blank=True)
    is_superuser = serializers.BooleanField()
    global_role = serializers.CharField()
    instance_label = serializers.CharField()
    email_verified_at = serializers.DateTimeField(allow_null=True, required=False)
    labs = serializers.ListField(child=serializers.DictField())
    active_lab_ids = serializers.ListField(child=serializers.IntegerField())


def _normalize_qc_program(value: str | None, file_role: str = "") -> str:
    normalized = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if normalized in {"none", "na", "n/a"}:
        normalized = ""
    if file_role == RunFileRole.HYE:
        return QcProgram.HYE
    if file_role == RunFileRole.PRTC:
        return QcProgram.PRTC
    if file_role == RunFileRole.PQ500:
        return QcProgram.PQ500
    if normalized in {choice for choice, _label in QcProgram.choices}:
        return normalized
    return QcProgram.NONE


DEFAULT_HYE_TARGETS = {
    "Homo sapiens": {"a": 0.65, "b": 0.65},
    "Saccharomyces cerevisiae": {"a": 0.30, "b": 0.15},
    "Escherichia coli": {"a": 0.05, "b": 0.20},
}


def hye_target_profile_snapshot(profile=None):
    if profile is None:
        standard = QcStandard.objects.filter(analysis_type="hye_ratio", active=True).order_by("code", "-version").first()
        standard_targets = (standard.acceptance_criteria or {}).get("targets") or (standard.acceptance_criteria or {}).get("organism_targets") if standard else None
        if standard and standard_targets:
            return {"id": standard.id, "name": standard.name, "version": standard.version, "targets": standard_targets}
        profile = HyeTargetProfile.objects.filter(active=True).order_by("name", "-created_at").first()
    if profile:
        return {"id": profile.id, "name": profile.name, "version": profile.version, "targets": profile.targets}
    return {"id": None, "name": "HYE Standard", "version": "1.0", "targets": DEFAULT_HYE_TARGETS}


def validate_hye_worklist_pairs(worklist):
    entries = list(
        worklist.entries.filter(is_active=True)
        .filter(Q(file_role=RunFileRole.HYE) | Q(qc_program=QcProgram.HYE) | Q(qc_standard__analysis_type="hye_ratio"))
        .select_related("run__sample", "qc_standard")
        .order_by("position")
    )
    grouped = {}
    errors = []
    for entry in entries:
        if not is_active_hye_entry(entry):
            continue
        label = entry.hye_pair_label.strip()
        if not label:
            errors.append(f"{entry.expected_filename}: HYE entry needs a pair label.")
            continue
        mix = entry.run.sample.name.strip().upper()
        if mix not in {"HYE-A", "HYE-B"}:
            errors.append(f"{label}: sample must be named HYE-A or HYE-B (found {entry.run.sample.name}).")
            continue
        grouped.setdefault(label, {"HYE-A": [], "HYE-B": []})[mix].append(entry)
    for label, mixes in grouped.items():
        for mix in ("HYE-A", "HYE-B"):
            count = len(mixes[mix])
            if count != 1:
                errors.append(f"{label}: expected exactly one {mix} entry; found {count}.")
    return errors


def _normalize_run_file_role(value: str | None) -> str:
    normalized = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "trueblank": RunFileRole.TRUE_BLANK,
        "true_blank": RunFileRole.TRUE_BLANK,
        "hye_qc": RunFileRole.HYE,
        "prtc_qc": RunFileRole.PRTC,
        "pq500_qc": RunFileRole.PQ500,
    }
    normalized = aliases.get(normalized, normalized)
    if normalized in {choice for choice, _label in RunFileRole.choices}:
        return normalized
    return RunFileRole.SAMPLE


REFERENCE_PRESETS = {
    "human": {
        "label": "Human",
        "taxonomy_id": 9606,
        "fasta_path": "/data/shared/reference-assets/fasta/organisms/human.fasta",
        "speclib_path": "",
    },
    "yeast": {
        "label": "Yeast",
        "taxonomy_id": 559292,
        "fasta_path": "/data/shared/reference-assets/fasta/organisms/yeast.fasta",
        "speclib_path": "",
    },
    "ecoli": {
        "label": "E. coli",
        "taxonomy_id": 83333,
        "fasta_path": "/data/shared/reference-assets/fasta/organisms/ecoli.fasta",
        "speclib_path": "",
    },
    "pig": {"label": "Pig", "taxonomy_id": 9823, "fasta_path": "/data/shared/reference-assets/fasta/organisms/pig.fasta", "speclib_path": ""},
    "rat": {"label": "Rat", "taxonomy_id": 10116, "fasta_path": "/data/shared/reference-assets/fasta/organisms/rat.fasta", "speclib_path": ""},
    "mouse": {"label": "Mouse", "taxonomy_id": 10090, "fasta_path": "/data/shared/reference-assets/fasta/organisms/mouse.fasta", "speclib_path": ""},
}

DIANN_PRESET_SPECLIB_BUILD = "DIA-NN speclib build"
DIANN_PRESET_SPECLIB_REUSE = "DIA-NN speclib reuse"
DIANN_PRESET_HUMAN_SPECLIB = "Human w/ speclib"
DIANN_PRESET_HYE_SPECLIB = "HYE w/ speclib"
DIANN_PRESET_FASTA_SEARCH = "DIA-NN FASTA search"
DIANN_PRESET_SMOKE = "DIA-NN smoke test"
DIANN_PRESET_LEGACY_ALIASES = {
    "Standard DIA-NN plasma": DIANN_PRESET_SPECLIB_BUILD,
    "High confidence IDs": DIANN_PRESET_SPECLIB_BUILD,
    "Fast smoke test": DIANN_PRESET_SMOKE,
}


def _normalize_organisms(value) -> list[str]:
    from core.services.organism_references import normalize_organisms

    try:
        return normalize_organisms(value or ["human", "yeast", "ecoli"])
    except ValueError as exc:
        raise ValidationError({"organisms": str(exc)}) from exc


def _resolve_reference_assets(data: dict, *, user=None, project=None, experiment=None) -> dict:
    organisms = _normalize_organisms(data.get("organisms"))
    preset_version = "uniprot-reviewed"
    fasta_upload = (data.get("fasta_upload_name") or "").strip()
    speclib_upload = (data.get("speclib_upload_name") or "").strip()
    fasta_asset = _find_reference_asset(
        data.get("fasta_reference_asset_id"), ReferenceAssetType.FASTA, user=user, project=project, experiment=experiment
    )
    speclib_asset = _find_reference_asset(
        data.get("speclib_reference_asset_id"),
        ReferenceAssetType.SPECTRAL_LIBRARY,
        user=user,
        project=project,
        experiment=experiment,
    )

    fasta_path = fasta_asset.storage_path if fasta_asset else data.get("fasta_path", "")
    speclib_path = speclib_asset.storage_path if speclib_asset else data.get("speclib_path", "")
    if not fasta_path:
        fasta_path = fasta_asset.storage_path if fasta_asset else (
            f"/data/reference/uploads/{_filename_token(fasta_upload)}.fasta"
            if fasta_upload else f"/data/shared/reference-assets/fasta/organisms/{'_'.join(organisms)}.fasta"
        )
    if not speclib_path:
        speclib_path = speclib_asset.storage_path if speclib_asset else (
            f"/data/reference/uploads/{_filename_token(speclib_upload)}.speclib"
            if speclib_upload else ""
        )

    return {
        "organisms": organisms,
        "preset_version": preset_version,
        "refresh_policy": "quarterly",
        "fasta_path": fasta_path,
        "speclib_path": speclib_path,
        "uploads": {
            "fasta": fasta_asset.filename if fasta_asset else fasta_upload,
            "speclib": speclib_asset.filename if speclib_asset else speclib_upload,
        },
        "fasta_asset": _reference_asset_snapshot(fasta_asset),
        "speclib_asset": _reference_asset_snapshot(speclib_asset),
        "components": [REFERENCE_PRESETS[organism] for organism in organisms],
    }


def _find_reference_asset(asset_id, asset_type, *, user=None, project=None, experiment=None):
    if not asset_id:
        return None
    asset = ReferenceAsset.objects.filter(pk=asset_id, asset_type=asset_type, active=True).first()
    if not asset:
        raise ValidationError({"reference_assets": f"The selected {asset_type} asset does not exist or is inactive."})
    if asset.project_id and (not project or asset.project_id != project.id):
        raise PermissionDenied("This reference asset belongs to a different project.")
    if not asset.project_id and asset.uploaded_by_id != getattr(user, "id", None):
        raise PermissionDenied("Only the uploader can attach an unassigned reference asset.")
    if asset.experiment_id and (not experiment or asset.experiment_id != experiment.id):
        raise PermissionDenied("This reference asset belongs to a different experiment.")
    return asset


def _reference_asset_snapshot(asset):
    if not asset:
        return {}
    return {
        "id": asset.id,
        "filename": asset.filename,
        "path": asset.storage_path,
        "checksum_sha256": asset.checksum_sha256,
        "size_bytes": asset.size_bytes,
        "asset_type": asset.asset_type,
        "scope": asset.scope,
    }


def _diann_settings_for_preset(preset: str) -> dict:
    normalized = _normalize_diann_preset_name(preset).lower()
    if normalized in {DIANN_PRESET_HUMAN_SPECLIB.lower(), DIANN_PRESET_HYE_SPECLIB.lower()}:
        return {
            "threads": 10,
            "report": "diann-report.parquet",
            "q_value": 0.01,
            "matrices": True,
            "individual_reports": False,
            "individual_mass_acc": True,
            "individual_windows": True,
            "generate_speclib": False,
            "fasta_search": True,
            "out_library": "",
            "extra_options": [
                "--verbose", "1", "--min-fr-mz", "200", "--max-fr-mz", "1800", "--met-excision",
                "--min-pep-len", "7", "--max-pep-len", "30", "--min-pr-mz", "300", "--max-pr-mz", "1800",
                "--min-pr-charge", "1", "--max-pr-charge", "4", "--cut", "K*,R*", "--missed-cleavages", "1",
                "--unimod4", "--relaxed-prot-inf", "--rt-profiling",
            ],
        }
    if normalized == DIANN_PRESET_FASTA_SEARCH.lower():
        return {
            "report": "diann-report.parquet",
            "q_value": 0.01,
            "matrices": True,
            "individual_reports": False,
            "individual_mass_acc": True,
            "individual_windows": True,
            "generate_speclib": False,
            "fasta_search": True,
            "out_library": "",
        }
    if normalized == DIANN_PRESET_SMOKE.lower():
        return {
            "report": "diann-first-pass.parquet",
            "q_value": 0.01,
            "matrices": False,
            "individual_reports": False,
            "individual_mass_acc": False,
            "individual_windows": False,
            "generate_speclib": False,
            "fasta_search": False,
            "out_library": "",
        }
    if normalized == DIANN_PRESET_SPECLIB_REUSE.lower():
        return {
            "report": "diann-report.parquet",
            "q_value": 0.005,
            "matrices": True,
            "individual_reports": False,
            "individual_mass_acc": True,
            "individual_windows": True,
            "generate_speclib": False,
            "fasta_search": False,
            "out_library": "",
        }
    return {
        "report": "diann-first-pass.parquet",
        "q_value": 0.005,
        "matrices": True,
        "individual_reports": False,
        "individual_mass_acc": True,
        "individual_windows": True,
        "generate_speclib": True,
        "fasta_search": True,
        "out_library": "diann-first-pass.speclib",
    }


def _normalize_diann_preset_name(preset: str) -> str:
    canonical = str(preset or "").strip()
    return DIANN_PRESET_LEGACY_ALIASES.get(canonical, canonical) or DIANN_PRESET_FASTA_SEARCH


def _diann_speclib_mode(preset: str) -> str:
    canonical = _normalize_diann_preset_name(preset)
    if canonical in {DIANN_PRESET_SPECLIB_REUSE, DIANN_PRESET_HUMAN_SPECLIB, DIANN_PRESET_HYE_SPECLIB}:
        return "reuse"
    if canonical == DIANN_PRESET_FASTA_SEARCH:
        return "fasta_search"
    if canonical == DIANN_PRESET_SMOKE:
        return "smoke"
    return "build"


def _diann_command_options(settings: dict) -> list[str]:
    return build_diann_command_options(settings)


def _normalize_sample_rows(rows: list[dict]) -> list[dict]:
    normalized_rows = []
    for index, row in enumerate(rows, start=1):
        lowered = {str(key).strip().lower(): value for key, value in row.items()}
        sample_id = (
            lowered.get("sample_id")
            or lowered.get("sample id")
            or lowered.get("sample")
            or lowered.get("id")
            or lowered.get("name")
        )
        condition = lowered.get("condition") or lowered.get("group") or lowered.get("status") or "sample"
        if not sample_id:
            raise ValidationError({"sample_rows": f"Row {index} is missing sample_id."})

        canonical = {
            "sample_id": str(sample_id).strip(),
            "condition": str(condition).strip().lower() or "sample",
            "well": str(lowered.get("well") or "").strip().upper(),
            "plate_id": str(lowered.get("plate") or lowered.get("plate_id") or "Plate 1").strip(),
            "metadata": {str(key): value for key, value in row.items()},
        }
        if not canonical["sample_id"]:
            raise ValidationError({"sample_rows": f"Row {index} has an empty sample_id."})
        normalized_rows.append(canonical)
    return normalized_rows


def _condition_counts(rows: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        condition = row["condition"]
        counts[condition] = counts.get(condition, 0) + 1
    return counts


def _well_for_position(position: int, plate_type: str) -> str:
    rows = "ABCDEFGHIJKLMNOP" if plate_type == "384" else "ABCDEFGH"
    columns = 24 if plate_type == "384" else 12
    zero_based = position - 1
    return f"{rows[(zero_based // columns) % len(rows)]}{(zero_based % columns) + 1:02d}"


def _well_coordinates(well: str) -> dict:
    match = re.fullmatch(r"([A-Z]+)(\d+)", well.strip().upper())
    if not match:
        return {"well": well, "row": "", "column": None}
    return {"well": well, "row": match.group(1), "column": int(match.group(2))}


def _resolve_results_path(path_value: str | None) -> Path | None:
    if not path_value:
        return None

    results_root = Path(settings.RESULTS_ROOT).resolve()
    candidate = Path(path_value).resolve()
    if not candidate.is_relative_to(results_root):
        raise ValidationError({"path": "Artifact path must remain under RESULTS_ROOT."})
    if not candidate.exists():
        raise ValidationError({"path": f"Artifact path does not exist: {candidate}"})
    if not candidate.is_file():
        raise ValidationError({"path": f"Artifact path must point to a file: {candidate}"})
    return candidate


def _map_processor_storage_path(path_value: str | None, node) -> str | None:
    """Translate a processor's shared-mount path into the server mount namespace."""
    if not path_value:
        return path_value
    candidate = Path(path_value).expanduser()
    if not candidate.is_absolute():
        return path_value

    node_settings = node.settings if isinstance(node.settings, dict) else {}
    root_pairs = (
        ("results_root", settings.RESULTS_ROOT),
        ("raw_file_storage_root", settings.RAW_FILE_STORAGE_ROOT),
        ("processor_shared_storage_root", settings.PROCESSOR_SHARED_STORAGE_ROOT),
    )
    resolved_candidate = candidate.resolve()
    for setting_name, server_root_value in root_pairs:
        processor_root_value = str(node_settings.get(setting_name) or "").strip()
        if not processor_root_value:
            continue
        processor_root = Path(processor_root_value).expanduser()
        if not processor_root.is_absolute() or processor_root == Path("/"):
            continue
        try:
            relative_path = resolved_candidate.relative_to(processor_root.resolve())
        except ValueError:
            continue
        return str((Path(server_root_value).resolve() / relative_path).resolve())
    return path_value


def _canonical_processor_engine(value: str) -> str:
    engine = str(value or "").strip().lower().split(":", 1)[0].strip()
    return "diann" if engine == "dia-nn" else engine


def _map_processor_path_items(items, node):
    if not isinstance(items, list):
        return items
    mapped = []
    for item in items:
        if not isinstance(item, dict) or not item.get("path"):
            mapped.append(item)
            continue
        mapped.append({**item, "path": _map_processor_storage_path(str(item["path"]), node)})
    return mapped


def _managed_storage_roots() -> tuple[Path, ...]:
    return (
        Path(settings.RESULTS_ROOT).resolve(),
        Path(settings.RAW_FILE_STORAGE_ROOT).resolve(),
        Path(settings.PROCESSOR_SHARED_STORAGE_ROOT).resolve(),
        Path(settings.MEDIA_ROOT).resolve(),
    )


def _resolve_managed_read_path(path_value: str) -> Path:
    candidate = Path(path_value).resolve()
    if not any(candidate.is_relative_to(root) for root in _managed_storage_roots()):
        raise ValidationError({"path": "Derivative path must remain under managed MSConnect storage."})
    if not candidate.exists():
        raise ValidationError({"path": f"Derivative path does not exist: {candidate}"})
    if not candidate.is_file():
        raise ValidationError({"path": f"Derivative path must point to a file: {candidate}"})
    return candidate


def _managed_file_response(path_value: str, *, filename: str | None = None) -> FileResponse:
    path = _resolve_managed_read_path(path_value)
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    download_name = _clean_download_filename(filename or path.name)
    return FileResponse(
        path.open("rb"),
        as_attachment=True,
        filename=download_name,
        content_type=content_type,
    )


def _clean_download_filename(value: str) -> str:
    """Return a short basename without storage checksum/UUID prefixes."""
    filename = re.split(r"[/\\]", str(value or ""))[-1].strip()
    while True:
        cleaned = re.sub(
            r"^(?:[0-9a-f]{64}|[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})[_-]",
            "",
            filename,
            flags=re.IGNORECASE,
        )
        if cleaned == filename:
            break
        filename = cleaned
    return filename or "download"


def _load_spectrum_index(raw_file: RawFile) -> tuple[RawFileDerivative | None, dict]:
    derivative = (
        raw_file.derivatives.filter(
            derivative_type__in=(RawFileDerivativeType.SPECTRUM_INDEX, RawFileDerivativeType.PREVIEW_JSON),
            status="ready",
        )
        .order_by("derivative_type", "-updated_at")
        .first()
    )
    if not derivative:
        return None, {"spectra": [], "chromatograms": {"tic": [], "bpc": []}, "metadata": {}}

    index_path = _resolve_managed_read_path(derivative.path)
    try:
        with index_path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except json.JSONDecodeError as exc:
        raise ValidationError({"spectrum_index": f"Invalid spectrum index JSON: {exc}"}) from exc
    if not isinstance(payload, dict):
        raise ValidationError({"spectrum_index": "Spectrum index must be a JSON object."})
    payload.setdefault("spectra", [])
    payload.setdefault("chromatograms", {"tic": [], "bpc": []})
    payload.setdefault("metadata", {})
    return derivative, payload


def _spectrum_index_counts(index_payload: dict) -> dict[str, int]:
    spectra = index_payload.get("spectra") or []
    if not isinstance(spectra, list):
        spectra = []
    metadata = index_payload.get("metadata") or {}
    return {
        "indexed_spectra_count": _numeric_stat(metadata, "total_spectra", "indexed_spectra_count") or len(spectra),
        "indexed_ms1_spectra_count": _numeric_stat(metadata, "ms1_spectra", "indexed_ms1_spectra_count")
        or sum(1 for item in spectra if item.get("ms_level") == 1),
        "indexed_ms2_spectra_count": _numeric_stat(metadata, "ms2_spectra", "indexed_ms2_spectra_count")
        or sum(1 for item in spectra if item.get("ms_level") == 2),
    }


def _safe_spectrum_counts_for_raw_files(raw_files) -> dict[str, int]:
    totals = {
        "indexed_spectra_count": 0,
        "indexed_ms1_spectra_count": 0,
        "indexed_ms2_spectra_count": 0,
    }
    for raw_file in raw_files:
        try:
            _derivative, index_payload = _load_spectrum_index(raw_file)
        except ValidationError:
            continue
        counts = _spectrum_index_counts(index_payload)
        for key, value in counts.items():
            totals[key] += value
    return totals


def _numeric_stat(stats: dict, *keys: str) -> int:
    for key in keys:
        value = stats.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return int(value)
    return 0


def _float_stat(stats: dict, *keys: str) -> float | None:
    for key in keys:
        value = stats.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return float(value)
    return None


def _aggregate_job_stats(jobs) -> dict[str, int]:
    totals = {
        "reported_protein_count": 0,
        "reported_peptide_count": 0,
        "reported_precursor_count": 0,
        "ms1_feature_count": 0,
        "ms2_spectra_count": 0,
    }
    for job in jobs:
        stats = job.stats or {}
        totals["reported_protein_count"] += _numeric_stat(stats, "protein_groups", "protein_count")
        totals["reported_peptide_count"] += _numeric_stat(stats, "peptides", "peptide_count")
        totals["reported_precursor_count"] += _numeric_stat(stats, "precursors", "precursor_count")
        totals["ms1_feature_count"] += _numeric_stat(stats, "ms1_features", "ms1_feature_count")
        totals["ms2_spectra_count"] += _numeric_stat(stats, "ms2_spectra", "ms2_spectra_count")
    return totals


def _spectrum_summary(item: dict) -> dict:
    return {
        "id": str(item.get("id") or item.get("scan_number") or item.get("index") or ""),
        "index": item.get("index"),
        "scan_number": item.get("scan_number"),
        "ms_level": item.get("ms_level"),
        "retention_time_seconds": item.get("retention_time_seconds"),
        "base_peak_mz": item.get("base_peak_mz"),
        "base_peak_intensity": item.get("base_peak_intensity"),
        "tic": item.get("tic"),
        "precursor_mz": item.get("precursor_mz"),
    }


def _find_spectrum(index_payload: dict, spectrum_id: str) -> dict | None:
    for item in index_payload.get("spectra", []):
        if str(item.get("id")) == spectrum_id:
            return item
        if str(item.get("scan_number")) == spectrum_id:
            return item
        if str(item.get("index")) == spectrum_id:
            return item
    return None


def _record_job_derivatives(job: ProcessingJob, derivatives_payload) -> list[RawFileDerivative]:
    if not derivatives_payload:
        return []
    if not isinstance(derivatives_payload, list):
        raise ValidationError({"derivatives": "derivatives must be a list."})

    valid_types = {value for value, _label in RawFileDerivativeType.choices}
    valid_statuses = {value for value, _label in DerivativeStatus.choices}
    records = []
    for index, item in enumerate(derivatives_payload, start=1):
        if not isinstance(item, dict):
            raise ValidationError({"derivatives": f"Derivative {index} must be an object."})
        derivative_type = str(item.get("derivative_type") or item.get("type") or "").strip()
        if derivative_type not in valid_types:
            raise ValidationError({"derivatives": f"Derivative {index} has an invalid type."})
        path = str(item.get("path") or "").strip()
        if not path:
            raise ValidationError({"derivatives": f"Derivative {index} is missing path."})
        managed_path = _resolve_managed_read_path(path)
        size_bytes = item.get("size_bytes")
        if size_bytes in ("", None):
            size_bytes = managed_path.stat().st_size

        derivative_status = str(item.get("status") or DerivativeStatus.READY)
        if derivative_status not in valid_statuses:
            raise ValidationError({"derivatives": f"Derivative {index} has an invalid status."})

        record, _created = RawFileDerivative.objects.update_or_create(
            raw_file=job.raw_file,
            derivative_type=derivative_type,
            path=str(managed_path),
            defaults={
                "status": derivative_status,
                "format": str(item.get("format") or derivative_type),
                "size_bytes": size_bytes,
                "checksum_sha256": str(item.get("checksum_sha256") or ""),
                "created_by_job": job,
                "error_message": str(item.get("error_message") or ""),
                "metadata": _ensure_dict(item.get("metadata"), field_name="derivative.metadata"),
            },
        )
        records.append(record)
    return records


def _record_job_artifacts(job: ProcessingJob, artifacts_payload) -> list[ProcessingJobArtifact]:
    if not artifacts_payload:
        return []
    if not isinstance(artifacts_payload, list):
        raise ValidationError({"artifacts": "artifacts must be a list."})

    valid_types = {value for value, _label in ProcessingArtifactType.choices}
    records = []
    for index, item in enumerate(artifacts_payload, start=1):
        if not isinstance(item, dict):
            raise ValidationError({"artifacts": f"Artifact {index} must be an object."})
        artifact_type = str(item.get("artifact_type") or item.get("type") or "").strip() or ProcessingArtifactType.OTHER
        if artifact_type not in valid_types:
            raise ValidationError({"artifacts": f"Artifact {index} has an invalid type."})
        path = str(item.get("path") or "").strip()
        if not path:
            raise ValidationError({"artifacts": f"Artifact {index} is missing path."})
        managed_path = _resolve_managed_read_path(path)
        size_bytes = item.get("size_bytes")
        if size_bytes in ("", None):
            size_bytes = managed_path.stat().st_size

        record, _created = ProcessingJobArtifact.objects.update_or_create(
            job=job,
            artifact_type=artifact_type,
            path=str(managed_path),
            defaults={
                "format": str(item.get("format") or managed_path.suffix.lstrip(".") or artifact_type),
                "size_bytes": size_bytes,
                "checksum_sha256": str(item.get("checksum_sha256") or ""),
                "retained": not _boolish(item.get("discarded")),
                "metadata": _ensure_dict(item.get("metadata"), field_name="artifact.metadata"),
            },
        )
        records.append(record)
    return records


def _auto_artifact_payloads(
    *,
    protein_table: Path | None,
    peptide_table: Path | None,
    log_path: Path | None,
) -> list[dict]:
    payloads = []
    if protein_table:
        payloads.append(
            {
                "artifact_type": ProcessingArtifactType.PROTEIN_TABLE,
                "path": str(protein_table),
                "format": "table",
            }
        )
    if peptide_table:
        payloads.append(
            {
                "artifact_type": ProcessingArtifactType.PEPTIDE_TABLE,
                "path": str(peptide_table),
                "format": "table",
            }
        )
    if log_path:
        payloads.append({"artifact_type": ProcessingArtifactType.LOG, "path": str(log_path), "format": "log"})
    return payloads


def _queue_spectra_conversion_job_for_raw_file(
    raw_file: RawFile,
    *,
    processing_job: ProcessingJob | None = None,
) -> ProcessingJob | None:
    if not should_queue_spectra_conversion_for_raw_file(raw_file, processing_job=processing_job):
        return None
    if not settings.MSCONNECT_AUTO_QUEUE_SPECTRA_CONVERSION or not raw_file.run_id:
        return None

    pipeline, _created = ProcessingPipeline.objects.update_or_create(
        name="ProteoWizard msconvert",
        version=settings.MSCONNECT_PWIZ_VERSION,
        defaults={
            "container_image": "proteowizard/pwiz-skyline-i-agree-to-the-vendor-licenses:site-managed",
            "parameters": {
                "adapter": "msconvert",
                "executable": settings.MSCONNECT_MSCONVERT_EXECUTABLE,
                "output_format": settings.MSCONNECT_MSCONVERT_OUTPUT_FORMAT,
                "filters": ["peakPicking true 1-"],
            },
        },
    )
    job, _created = ProcessingJob.objects.get_or_create(
        run_id=raw_file.run_id,
        raw_file=raw_file,
        pipeline=pipeline,
        defaults={
            "status": ProcessingStatus.QUEUED,
            "metadata": {
                "queued_by": "acquisition_agent",
                "purpose": "spectra_conversion",
            },
        },
    )
    return job


def _queue_processing_job_for_raw_file(raw_file: RawFile) -> ProcessingJob | None:
    if not raw_file.run_id:
        return None

    Run.objects.filter(pk=raw_file.run_id).update(status=RunStatus.IMPORTED, updated_at=timezone.now())
    processable_roles = {
        RunFileRole.SAMPLE,
        RunFileRole.QC,
        RunFileRole.HYE,
        RunFileRole.PRTC,
        RunFileRole.PQ500,
        RunFileRole.LIBRARY,
        RunFileRole.BLANK,
        RunFileRole.TRUE_BLANK,
    }
    if raw_file.file_role not in processable_roles:
        return None

    entry = (
        WorklistEntry.objects.select_related("worklist")
        .filter(run_id=raw_file.run_id)
        .order_by("id")
        .first()
    )
    if not entry:
        pipeline_id = (raw_file.metadata or {}).get("processing_pipeline_id")
        pipeline = ProcessingPipeline.objects.filter(pk=pipeline_id).first() if pipeline_id else None
        if pipeline:
            return ProcessingJob.objects.get_or_create(
                run_id=raw_file.run_id,
                raw_file=raw_file,
                pipeline=pipeline,
                defaults={"status": ProcessingStatus.QUEUED, "metadata": {"queued_by": "staged_upload_agent", "routing": "adhoc"}},
            )[0]
        return None

    pipeline_id = (entry.worklist.metadata or {}).get("processing_pipeline_id")
    if not pipeline_id:
        return None
    try:
        pipeline = ProcessingPipeline.objects.get(pk=pipeline_id)
    except ProcessingPipeline.DoesNotExist:
        return None

    diann_validation_errors = []
    if _required_engine_for_pipeline(pipeline) in {"diann", "dia-nn"}:
        diann_validation_errors = validate_diann_pipeline_settings(pipeline.parameters or {}, allow_performance_tags=True)
    if diann_validation_errors:
        job, _created = ProcessingJob.objects.get_or_create(
            run_id=raw_file.run_id,
            raw_file=raw_file,
            pipeline=pipeline,
            defaults={
                "status": ProcessingStatus.FAILED,
                "error_message": "DIANN pipeline settings validation failed.",
                "metadata": {
                    "queued_by": "acquisition_agent",
                    "worklist_entry_id": entry.id,
                    "worklist_position": entry.position,
                    "required_engine": _required_engine_for_pipeline(pipeline),
                    "validation_errors": diann_validation_errors,
                },
            },
        )
        if not _created:
            job.status = ProcessingStatus.FAILED
            job.error_message = "DIANN pipeline settings validation failed."
            job.metadata = {
                **(job.metadata or {}),
                "queued_by": "acquisition_agent",
                "worklist_entry_id": entry.id,
                "worklist_position": entry.position,
                "required_engine": _required_engine_for_pipeline(pipeline),
                "validation_errors": diann_validation_errors,
            }
            job.save(update_fields=["status", "error_message", "metadata", "updated_at"])
        return job

    job, _created = ProcessingJob.objects.get_or_create(
        run_id=raw_file.run_id,
        raw_file=raw_file,
        pipeline=pipeline,
        defaults={
            "status": ProcessingStatus.QUEUED,
            "metadata": {
                "queued_by": "acquisition_agent",
                "worklist_entry_id": entry.id,
                "worklist_position": entry.position,
                "required_engine": _required_engine_for_pipeline(pipeline),
            },
        },
    )
    standard = entry.qc_standard
    standard_adapter = standard.analysis_type if standard else entry.qc_program
    if standard_adapter in {"skyline_prtc", "prtc"}:
        downstream_pipeline = _prtc_skyline_pipeline_for_raw_file(raw_file)
        if downstream_pipeline and downstream_pipeline.id != job.pipeline_id:
            ProcessingJob.objects.get_or_create(
                run_id=raw_file.run_id,
                raw_file=raw_file,
                pipeline=downstream_pipeline,
                defaults={
                    "status": ProcessingStatus.QUEUED,
                    "metadata": {
                        "queued_by": "acquisition_agent",
                        "routing": "qc_standard_downstream",
                        "qc_standard_id": standard.id if standard else None,
                        "qc_standard_code": standard.code if standard else "prtc",
                        "qc_standard_version": standard.version if standard else "",
                        "qc_standard_adapter": "skyline_prtc",
                        "required_engine": _required_engine_for_pipeline(downstream_pipeline),
                        "depends_on_job_ids": [job.id],
                    },
                },
            )
    return job


def _resolve_run_for_expected_filename(*, project_id: int, filename: str) -> Run | None:
    if not filename:
        return None
    candidates = (
        Run.objects.filter(sample__experiment__project_id=project_id, expected_filename__iexact=filename)
        .select_related("sample", "sample__experiment", "sample__experiment__project")
        .order_by("id")
    )
    run = candidates.first()
    if run:
        return run
    return (
        Run.objects.filter(sample__experiment__project_id=project_id, run_name__iexact=PurePath(filename).stem)
        .select_related("sample", "sample__experiment", "sample__experiment__project")
        .order_by("id")
        .first()
    )


def _resolve_experiment_for_project(*, project_id: int, experiment_id: int | None):
    if not experiment_id:
        return None
    return Experiment.objects.filter(project_id=project_id, pk=experiment_id).select_related("project").first()


def _machine_identity_for_run(run: Run | None) -> dict[str, str]:
    if not run:
        return {"machine_key": "unassigned", "machine_label": "Unassigned machine"}

    configuration = getattr(run, "configuration", None)
    if configuration:
        lc_name = getattr(configuration.lc_instrument, "nickname", "") if configuration.lc_instrument_id else ""
        ms_name = getattr(configuration.ms_instrument, "nickname", "") if configuration.ms_instrument_id else ""
        label = configuration.name
        if ms_name and label not in ms_name:
            label = f"{label} · {ms_name}"
        elif lc_name and label not in lc_name:
            label = f"{label} · {lc_name}"
        key = f"configuration:{configuration.id}"
        return {"machine_key": key, "machine_label": label}

    metadata = run.metadata or {}
    label = str(metadata.get("machine_name") or metadata.get("instrument_name") or "Unassigned machine").strip()
    key = str(
        metadata.get("machine_key")
        or metadata.get("instrument_key")
        or metadata.get("machine_name")
        or metadata.get("instrument_name")
        or "unassigned"
    ).strip().lower().replace(" ", "_")
    return {"machine_key": key or "unassigned", "machine_label": label or "Unassigned machine"}


def _hye_pair_score(organism_rows: list[dict]) -> tuple[float | None, float | None]:
    errors = [row["relative_error"] for row in organism_rows if row.get("relative_error") is not None]
    if not errors:
        return None, None
    score = round(mean(errors), 4)
    worst = round(max(errors), 4)
    return score, worst


def _hye_health(score: float | None, pair_complete: bool, trend_deviation: float | None = None) -> tuple[float | None, str]:
    if score is None:
        return None, "incomplete"
    ratio_component = max(0.0, 100.0 * (1.0 - min(score, 1.0)))
    completeness_component = 100.0 if pair_complete else 0.0
    trend_component = max(0.0, 100.0 * (1.0 - min(trend_deviation or 0.0, 1.0)))
    health = round((ratio_component * 0.50) + (completeness_component * 0.25) + (trend_component * 0.25), 1)
    status = "pass" if health >= 85 else "warning" if health >= 70 else "failed"
    return health, status


def _hye_percentile(sorted_values: list[float], fraction: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = (len(sorted_values) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * (position - lower)


def _hye_boxplot_summary(values: list[float]) -> dict | None:
    """Summarize log2 protein ratios for the QC page's grouped boxplot."""
    ordered = sorted(value for value in values if math.isfinite(value))
    if not ordered:
        return None
    q1 = _hye_percentile(ordered, 0.25)
    median_value = _hye_percentile(ordered, 0.5)
    q3 = _hye_percentile(ordered, 0.75)
    iqr = q3 - q1
    inliers = [value for value in ordered if q1 - (1.5 * iqr) <= value <= q3 + (1.5 * iqr)]
    return {
        "n": len(ordered),
        "lower_whisker": inliers[0],
        "q1": q1,
        "median": median_value,
        "q3": q3,
        "upper_whisker": inliers[-1],
    }


def _prtc_skyline_pipeline_for_raw_file(raw_file: RawFile) -> ProcessingPipeline | None:
    run = raw_file.run if raw_file.run_id else None
    standard = getattr(run, "qc_standard", None) if run else None
    qc_program = getattr(run, "qc_program", "") if run else ""
    if standard:
        if standard.analysis_type != "skyline_prtc":
            return None
    elif raw_file.file_role != RunFileRole.PRTC and qc_program != QcProgram.PRTC:
        return None
    deployment_setting = _deployment_setting()
    pipeline = deployment_setting.prtc_skyline_pipeline if deployment_setting else None
    if pipeline:
        return pipeline
    pipeline_id = str(getattr(settings, "MSCONNECT_PRTC_SKYLINE_PIPELINE_ID", "") or "").strip()
    if not pipeline_id:
        return None
    try:
        return ProcessingPipeline.objects.get(pk=int(pipeline_id))
    except (TypeError, ValueError, ProcessingPipeline.DoesNotExist):
        return None


def _diann_pipeline_for_run(run: Run | None) -> ProcessingPipeline | None:
    if not run:
        return None
    entry = getattr(run, "worklist_entry", None)
    if not entry:
        return None
    pipeline_id = str((entry.worklist.metadata or {}).get("processing_pipeline_id") or "").strip()
    if not pipeline_id:
        return None
    try:
        return ProcessingPipeline.objects.get(pk=int(pipeline_id))
    except (TypeError, ValueError, ProcessingPipeline.DoesNotExist):
        return None


def _validate_diann_pipeline_for_run(run: Run | None) -> list[str]:
    pipeline = _diann_pipeline_for_run(run)
    if not pipeline:
        return []
    return validate_diann_pipeline_settings(pipeline.parameters or {}, allow_performance_tags=True)


def _deployment_setting() -> DeploymentSetting:
    deployment_setting, _created = DeploymentSetting.objects.select_related(
        "prtc_skyline_pipeline",
        "targeted_skyline_pipeline",
    ).get_or_create(
        scope="site"
    )
    return deployment_setting


def _instance_display_label() -> str:
    metadata = DeploymentSetting.objects.filter(scope="site").values_list("metadata", flat=True).first() or {}
    identity = metadata.get("instance_identity", {}) if isinstance(metadata, dict) else {}
    label = identity.get("primary_lab_name", "") if isinstance(identity, dict) else ""
    return str(label or "").strip()[:80] or "Research workspace"


def _record_file_match_exception(raw_file: RawFile, *, reason: str, project=None, experiment=None, metadata=None):
    exception, created = FileMatchException.objects.get_or_create(
        raw_file=raw_file,
        defaults={
            "project": project,
            "experiment": experiment,
            "reason": reason,
            "candidate_metadata": metadata or {},
        },
    )
    if not created:
        exception.reason = reason
        exception.candidate_metadata = metadata or exception.candidate_metadata
        exception.save(update_fields=["reason", "candidate_metadata", "updated_at"])
    record_pipeline_event(
        event_type=PipelineEventType.MATCH_EXCEPTION_CREATED,
        project=project,
        experiment=experiment,
        raw_file=raw_file,
        message=reason,
        payload={"exception_id": exception.id, **(metadata or {})},
    )
    return exception


def _required_engine_for_pipeline(pipeline: ProcessingPipeline | None) -> str:
    if not pipeline:
        return ""
    parameters = pipeline.parameters or {}
    value = parameters.get("required_engine")
    if value:
        return _normalize_engine(value)
    adapter = parameters.get("adapter")
    if adapter:
        return _normalize_engine(adapter)
    return ""


def _required_engine_for_job(job: ProcessingJob) -> str:
    metadata = job.metadata or {}
    value = metadata.get("required_engine") or metadata.get("engine")
    if value:
        return _normalize_engine(value)
    return _required_engine_for_pipeline(getattr(job, "pipeline", None))


def _required_engine_version_for_pipeline(pipeline: ProcessingPipeline | None) -> str:
    if not pipeline:
        return ""
    parameters = pipeline.parameters or {}
    return str(parameters.get("required_engine_version") or parameters.get("engine_version") or "").strip()


def _required_engine_version_for_job(job: ProcessingJob) -> str:
    metadata = job.metadata or {}
    value = metadata.get("required_engine_version") or metadata.get("engine_version")
    if value:
        return str(value).strip()
    return _required_engine_version_for_pipeline(getattr(job, "pipeline", None))


def _normalize_engine(value) -> str:
    return str(value or "").strip().lower().replace("_", "-")


def _engine_aliases(engine: str) -> set[str]:
    normalized = _normalize_engine(engine)
    aliases = {normalized}
    if normalized in {"processor", "generic", "command-runner"}:
        aliases.update({"", "processor", "generic", "command-runner"})
    if normalized in {"diann", "dia-nn", "dia_nn"}:
        aliases.update({"diann", "dia-nn"})
    if normalized in {"msconvert", "pwiz", "proteowizard"}:
        aliases.update({"msconvert", "pwiz", "proteowizard"})
    if normalized in {"pd", "proteome-discoverer", "proteomediscoverer"}:
        aliases.update({"pd", "proteome-discoverer", "proteomediscoverer"})
    if normalized in {"spectronaut", "spectronaut-cli"}:
        aliases.update({"spectronaut", "spectronaut-cli"})
    return aliases


def _node_can_run_job(node: ProcessingNode, job: ProcessingJob) -> bool:
    preferred_node_name = str((job.metadata or {}).get("preferred_node_name") or "").strip()
    if preferred_node_name and preferred_node_name.casefold() != node.name.casefold():
        return False
    required_engine = _required_engine_for_job(job)
    if not required_engine:
        return True
    if required_engine not in _engine_aliases(node.node_type):
        return False
    required_backend = str((job.metadata or {}).get("execution_backend") or "local").strip().lower()
    node_backend = str((node.settings or {}).get("execution_backend") or "local").strip().lower()
    if required_backend != node_backend:
        return False
    if required_engine in {"diann", "dia-nn"} and not _diann_input_ready(job):
        return False
    required_version = _required_engine_version_for_job(job)
    if not required_version:
        return True
    available_versions = (node.settings or {}).get("diann_available_versions")
    if available_versions is None:
        available_versions = (node.metadata or {}).get("diann_available_versions")
    if required_engine in {"diann", "dia-nn"} and isinstance(available_versions, list):
        normalized_versions = {str(version).strip() for version in available_versions if str(version).strip()}
        return required_version in normalized_versions
    return required_version == _node_engine_version(node)


def _diann_input_ready(job: ProcessingJob) -> bool:
    raw_file = getattr(job, "raw_file", None)
    if not raw_file:
        return False
    raw_path = str(getattr(raw_file, "storage_path", "") or "").strip()
    return bool(raw_path)


def _node_engine_version(node: ProcessingNode) -> str:
    node_settings = node.settings or {}
    node_metadata = node.metadata or {}
    return str(
        node_settings.get("processor_engine_version")
        or node_settings.get("engine_version")
        or node_metadata.get("processor_engine_version")
        or node_metadata.get("engine_version")
        or ""
    ).strip()


def _build_processing_job_agent_payload(job: ProcessingJob) -> dict:
    experiment = job.run.sample.experiment
    worklist_entry = getattr(job.run, "worklist_entry", None)
    derivatives = [
        {
            "id": derivative.id,
            "derivative_type": derivative.derivative_type,
            "status": derivative.status,
            "path": derivative.path,
            "format": derivative.format,
            "size_bytes": derivative.size_bytes,
            "checksum_sha256": derivative.checksum_sha256,
        }
        for derivative in job.raw_file.derivatives.order_by("derivative_type", "-updated_at")
    ]
    pipeline_parameters = job.pipeline.parameters
    job_metadata = dict(job.metadata or {})
    if (
        worklist_entry
        and _required_engine_for_job(job) in {"diann", "dia-nn"}
        and isinstance((worklist_entry.worklist.metadata or {}).get("processing_plan"), dict)
    ):
        worklist_parameters = worklist_entry.worklist.metadata["processing_plan"]
        pipeline_parameters = worklist_parameters
        # A Nextflow DIA-NN pipeline is an explicit per-job execution choice.
        # Keep the worklist plan as the source for ordinary DIA-NN jobs, while
        # allowing this pipeline's workflow settings to reach the processor.
        if str((job.pipeline.parameters or {}).get("execution_mode") or "").lower() == "nextflow":
            pipeline_parameters = {**worklist_parameters, **job.pipeline.parameters}
    if worklist_entry and not job.analysis_batch_id and _required_engine_for_job(job) in {"diann", "dia-nn"}:
        is_hye_qc = (
            worklist_entry.file_role == RunFileRole.HYE
            or worklist_entry.qc_program == QcProgram.HYE
            or (worklist_entry.qc_standard and (worklist_entry.qc_standard.code == "hye" or worklist_entry.qc_standard.analysis_type == "hye_ratio"))
        )
        if is_hye_qc:
            deployment_setting = _deployment_setting()
            deployment_metadata = deployment_setting.metadata if deployment_setting else {}
            deployment_metadata = deployment_metadata if isinstance(deployment_metadata, dict) else {}
            global_diann = deployment_metadata.get("diann") if isinstance(deployment_metadata.get("diann"), dict) else {}
            global_presets = global_diann.get("sample_type_presets") if isinstance(global_diann.get("sample_type_presets"), dict) else {}
            qc_settings = global_presets.get("qc_hye") or {}
            if isinstance(qc_settings, dict) and qc_settings:
                normalized_qc_settings = normalize_diann_settings(qc_settings)
                qc_tags = normalized_qc_settings.get("tags") or {}
                qc_performance_tags = {
                    **site_performance_tags(),
                    **(qc_tags.get("performance") or {}),
                }
                qc_tags = {**qc_tags, "performance": qc_performance_tags}
                normalized_qc_settings = {**normalized_qc_settings, "tags": qc_tags}
                qc_effective_settings = {
                    **normalized_qc_settings,
                    **(qc_tags.get("experimental") or {}),
                    **qc_performance_tags,
                }
                pipeline_parameters = {
                    **pipeline_parameters,
                    "settings": normalized_qc_settings,
                    "tags": normalized_qc_settings.get("tags") or {},
                    "options": _diann_command_options(normalized_qc_settings),
                    "processing_preset": "Global QC · HYE",
                    "fasta": qc_effective_settings.get("fasta", ""),
                    "fasta_path": qc_effective_settings.get("fasta", ""),
                    "library": qc_effective_settings.get("library", ""),
                    "speclib_path": qc_effective_settings.get("library", ""),
                    "generate_speclib": bool(qc_effective_settings.get("generate_speclib", False)),
                    "fasta_search": bool(qc_effective_settings.get("fasta_search", False)),
                }
                qc_temp = str(qc_effective_settings.get("temp") or "").strip()
                if qc_temp:
                    pipeline_parameters["temp"] = qc_temp
                else:
                    pipeline_parameters.pop("temp", None)
    if job.analysis_batch_id:
        batch_metadata = job.analysis_batch.metadata or {}
        pipeline_parameters = job.analysis_batch.parameters_snapshot or pipeline_parameters
        if (job.metadata or {}).get("job_kind") == "experiment_rollup":
            pipeline_parameters = batch_metadata.get("rollup_parameters") or pipeline_parameters
            resolved_inputs, resolved_checksums = _analysis_batch_diann_inputs(job.analysis_batch)
            pipeline_parameters = {**pipeline_parameters, "input_files": resolved_inputs}
            job_metadata["input_files"] = resolved_inputs
            job_metadata["input_file_checksums"] = resolved_checksums
    execution_backend = str(job_metadata.get("execution_backend") or "local").strip().lower()
    local_diann_threads = int(job.node.diann_threads) if job.node_id else 8
    if (
        execution_backend == "local"
        and _required_engine_for_job(job) in {"diann", "dia-nn"}
        and local_diann_threads > 0
    ):
        pipeline_parameters = _with_diann_thread_override(pipeline_parameters, local_diann_threads)
        existing_runtime_overrides = job_metadata.get("runtime_overrides")
        job_metadata["runtime_overrides"] = {
            **(existing_runtime_overrides if isinstance(existing_runtime_overrides, dict) else {}),
            "diann_threads": local_diann_threads,
            "execution_backend": "local",
        }
    if (
        worklist_entry
        and worklist_entry.hye_pair_label
        and is_active_hye_entry(worklist_entry)
        and job_metadata.get("job_kind") != "experiment_rollup"
        and _required_engine_for_job(job) in {"diann", "dia-nn"}
    ):
        pipeline_parameters = {**pipeline_parameters, "matrices": True}
        job_metadata["hye_matrix_output"] = True
    return {
        "id": job.id,
        "status": job.status,
        "lease_token": job.lease_token,
        "lease_expires_at": job.lease_expires_at,
        "attempt_count": job.attempt_count,
        "max_attempts": job.max_attempts,
        "created_at": job.created_at,
        "metadata": {
            **job_metadata,
            "required_engine": _required_engine_for_job(job),
            "required_engine_version": _required_engine_version_for_job(job),
        },
        "run": {
            "id": job.run_id,
            "name": job.run.run_name,
            "project_id": job.run.sample.experiment.project_id,
            "project_code": job.run.sample.experiment.project.code,
            "experiment_id": experiment.id,
            "experiment_name": experiment.name,
            "experiment_metadata": experiment.metadata,
            "project_metadata": experiment.project.metadata,
            "worklist_position": worklist_entry.position if worklist_entry else None,
            "worklist_id": worklist_entry.worklist_id if worklist_entry else None,
            "worklist_metadata": worklist_entry.worklist.metadata if worklist_entry else {},
        },
        "raw_file": {
            "id": job.raw_file_id,
            "filename": job.raw_file.filename,
            "storage_path": job.raw_file.storage_path,
            "checksum_sha256": job.raw_file.checksum_sha256,
            "size_bytes": job.raw_file.size_bytes,
            "derivatives": derivatives,
        },
        "pipeline": {
            "id": job.pipeline_id,
            "name": job.pipeline.name,
            "version": job.pipeline.version,
            "container_image": job.pipeline.container_image,
            "parameters": pipeline_parameters,
        },
        "node": {
            "id": job.node_id,
            "name": job.node.name if job.node_id else None,
        },
    }


def _with_diann_thread_override(parameters: dict, thread_count: int) -> dict:
    """Apply the claiming processor's DIA-NN thread setting to its job payload."""
    updated = dict(parameters or {})
    updated["threads"] = thread_count

    raw_tags = updated.get("tags")
    tags = dict(raw_tags) if isinstance(raw_tags, dict) else {}
    performance = dict(tags.get("performance") or {})
    performance["threads"] = thread_count
    tags["performance"] = performance
    updated["tags"] = tags
    raw_performance_tags = updated.get("performance_tags")
    performance_tags = dict(raw_performance_tags) if isinstance(raw_performance_tags, dict) else {}
    performance_tags["threads"] = thread_count
    updated["performance_tags"] = performance_tags

    settings_payload = updated.get("settings")
    if isinstance(settings_payload, dict):
        settings_payload = dict(settings_payload)
        raw_settings_tags = settings_payload.get("tags")
        settings_tags = dict(raw_settings_tags) if isinstance(raw_settings_tags, dict) else {}
        settings_performance = dict(settings_tags.get("performance") or {})
        settings_performance["threads"] = thread_count
        settings_tags["performance"] = settings_performance
        settings_payload["tags"] = settings_tags
        settings_payload["threads"] = thread_count
        settings_payload["options"] = _replace_diann_threads_option(settings_payload.get("options"), thread_count)
        updated["settings"] = settings_payload

    updated["options"] = _replace_diann_threads_option(updated.get("options"), thread_count)
    updated["nextflow_args"] = _replace_diann_threads_option(updated.get("nextflow_args"), thread_count)
    return updated


def _replace_diann_threads_option(options, thread_count: int):
    if not isinstance(options, list):
        return options
    result = []
    index = 0
    while index < len(options):
        option = str(options[index]).strip()
        if option == "--threads":
            index += 2 if index + 1 < len(options) else 1
            continue
        if option.startswith("--threads="):
            index += 1
            continue
        result.append(options[index])
        index += 1
    result.extend(["--threads", str(thread_count)])
    return result


def _analysis_batch_diann_inputs(batch: AnalysisBatch) -> tuple[list[str], list[str]]:
    raw_files = {
        raw.id: raw
        for raw in RawFile.objects.filter(id__in=batch.raw_file_ids).prefetch_related("derivatives")
    }
    paths = []
    checksums = []
    for raw_id in batch.raw_file_ids:
        raw_file = raw_files.get(raw_id)
        if not raw_file:
            continue
        derivative = (
            raw_file.derivatives.filter(
                derivative_type__in=(RawFileDerivativeType.MZML, RawFileDerivativeType.MZMLB),
                status=DerivativeStatus.READY,
            )
            .order_by("-updated_at", "-id")
            .first()
        )
        paths.append(derivative.path if derivative else raw_file.storage_path)
        checksums.append(derivative.checksum_sha256 if derivative else raw_file.checksum_sha256)
    return paths, checksums


def _archive_diann_speclib(*, source_path, project, experiment, job, organisms, parameters):
    source = Path(source_path).resolve()
    if not source.is_file() or source.stat().st_size <= 0:
        raise ValidationError({"diann_speclib": "DIA-NN reported a library artifact, but the file is missing or empty."})
    library_root = Path(settings.PROCESSOR_SHARED_STORAGE_ROOT).resolve() / "reference-assets" / "spectral_library" / _filename_token(project.code)
    library_root.mkdir(parents=True, exist_ok=True)
    temporary = library_root / f".{job.id}-{uuid.uuid4().hex}.speclib.tmp"
    digest = hashlib.sha256()
    size = 0
    try:
        with source.open("rb") as source_file, temporary.open("wb") as target:
            for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
                target.write(chunk)
                digest.update(chunk)
                size += len(chunk)
        checksum = digest.hexdigest()
        filename = f"{checksum}_diann-{job.pipeline.version}.speclib"
        destination = library_root / filename
        if destination.exists():
            temporary.unlink()
        else:
            temporary.replace(destination)
    except Exception:
        if temporary.exists():
            temporary.unlink()
        raise

    uploader = None
    if job.analysis_batch_id:
        uploader = job.analysis_batch.created_by
    if uploader is None:
        entry = getattr(job.run, "worklist_entry", None)
        uploader = entry.worklist.generated_by if entry else None
    uploader = uploader or project.owner
    if uploader is None:
        raise ValidationError({"diann_speclib": "A project owner is required to register a generated library."})
    settings_snapshot = parameters.get("settings") if isinstance(parameters.get("settings"), dict) else {}
    reference_assets = parameters.get("reference_assets") if isinstance(parameters.get("reference_assets"), dict) else {}
    fasta_path = str(
        parameters.get("fasta")
        or parameters.get("fasta_path")
        or settings_snapshot.get("fasta")
        or reference_assets.get("fasta_path")
        or ""
    ).strip()
    fasta_asset = ReferenceAsset.objects.filter(
        asset_type=ReferenceAssetType.FASTA,
        storage_path=fasta_path,
        active=True,
    ).first() if fasta_path else None
    library_metadata = {
        "source": "DIA-NN generated",
        "organisms": organisms,
        "software_version": job.pipeline.version,
        "analysis_batch_id": job.analysis_batch_id,
        "builder_job_id": job.id,
        "settings_snapshot_at": parameters.get("settings_snapshot_at", ""),
    }
    if fasta_asset:
        library_metadata.update({
            "paired_fasta_asset_id": fasta_asset.id,
            "paired_fasta_filename": fasta_asset.filename,
            "paired_fasta_path": fasta_asset.storage_path,
            "paired_fasta_checksum_sha256": fasta_asset.checksum_sha256,
            "paired_fasta_organisms": organisms,
        })
    library_asset, _created = ReferenceAsset.objects.get_or_create(
        storage_path=str(destination),
        defaults={
            "asset_type": ReferenceAssetType.SPECTRAL_LIBRARY,
            "filename": filename,
            "checksum_sha256": checksum,
            "size_bytes": size,
            "uploaded_by": uploader,
            "project": project,
            "experiment": None,
            "scope": "project",
            "metadata": library_metadata,
        },
    )
    if fasta_asset:
        current_metadata = dict(library_asset.metadata or {})
        if any(current_metadata.get(key) != library_metadata.get(key) for key in (
            "paired_fasta_asset_id",
            "paired_fasta_filename",
            "paired_fasta_path",
            "paired_fasta_checksum_sha256",
            "paired_fasta_organisms",
        )):
            current_metadata.update({key: library_metadata[key] for key in (
                "paired_fasta_asset_id",
                "paired_fasta_filename",
                "paired_fasta_path",
                "paired_fasta_checksum_sha256",
                "paired_fasta_organisms",
            )})
            library_asset.metadata = current_metadata
            library_asset.save(update_fields=["metadata", "updated_at"])
    return str(destination)


class AgentApiView(APIView):
    authentication_classes = (AgentTokenAuthentication,)
    permission_classes = (AgentRolePermission,)
    agent_roles = ()


class AgentHeartbeatView(AgentApiView):
    agent_roles = ("acquisition_agent", "processor")

    def post(self, request):
        name = (request.data.get("name") or settings.MSCONNECT_AGENT_NAME or "").strip()
        if not name:
            raise ValidationError({"name": "Agent name is required."})

        agent_role = getattr(request.user, "agent_role", "")
        authenticated_name = getattr(request.user, "agent_name", "")
        if authenticated_name and name != authenticated_name:
            raise PermissionDenied("The agent name must match the provisioned credential.")
        node_type = (request.data.get("node_type") or agent_role).strip()
        if agent_role == "acquisition_agent" and node_type == "watcher":
            node_type = "acquisition_agent"
        if agent_role == "processor":
            if not re.fullmatch(r"[A-Za-z0-9_. -]{1,64}", node_type):
                raise ValidationError({"node_type": "Processor node_type must be a short engine identifier."})
            if authenticated_name:
                provisioned = ProcessingNode.objects.filter(name=authenticated_name).only("node_type").first()
                if provisioned:
                    if _canonical_processor_engine(node_type) != _canonical_processor_engine(provisioned.node_type):
                        raise PermissionDenied(
                            f"Processor engine '{node_type}' must match provisioned engine type '{provisioned.node_type}'."
                        )
                    node_type = provisioned.node_type
        elif node_type != agent_role:
            raise ValidationError({"node_type": "node_type must match the authenticated agent role."})

        status_value = (request.data.get("status") or ProcessingNodeStatus.IDLE).strip()
        valid_statuses = {value for value, _label in ProcessingNodeStatus.choices}
        if status_value not in valid_statuses:
            raise ValidationError({"status": "Invalid processing node status."})

        existing = ProcessingNode.objects.filter(name=name).first()
        incoming_metadata = _ensure_dict(request.data.get("metadata"), field_name="metadata")
        previous_control = ((existing.metadata or {}).get("control") if existing else None) or {}
        acknowledged_control_id = incoming_metadata.get("ack_control_id")
        if previous_control and acknowledged_control_id == previous_control.get("id"):
            previous_control = {
                **previous_control,
                "acknowledged_at": timezone.now().isoformat(),
                "status": "acknowledged",
            }
        remote_addr = (
            request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
            or request.META.get("REMOTE_ADDR", "")
        )
        metadata = {
            **incoming_metadata,
            "remote_addr": remote_addr,
            "ip_address": incoming_metadata.get("ip_address") or remote_addr,
        }
        if previous_control:
            metadata["control"] = previous_control

        node, _created = ProcessingNode.objects.update_or_create(
            name=name,
            defaults={
                "node_type": node_type,
                "status": status_value,
                "container_image": (request.data.get("container_image") or settings.MSCONNECT_IMAGE).strip(),
                "endpoint_url": (request.data.get("endpoint_url") or "").strip(),
                "last_heartbeat_at": timezone.now(),
                "settings": _ensure_dict(request.data.get("settings"), field_name="settings"),
                "metadata": metadata,
            },
        )
        reported_release = (request.data.get("release_version") or incoming_metadata.get("release_version") or "").strip()
        desired = node.desired_release
        node.reported_release = reported_release
        if desired and reported_release == desired.version:
            node.release_status, node.release_error = "current", ""
        elif desired and reported_release:
            node.release_status = "outdated"
        elif not desired:
            node.release_status = "unmanaged"
        node.save(update_fields=["reported_release", "release_status", "release_error", "updated_at"])
        if acknowledged_control_id and existing:
            event = node.events.filter(status="requested", command=previous_control.get("command", "")).first()
            if event:
                diagnostics_result = incoming_metadata.get("diagnostics_result")
                event.status = "completed" if not (isinstance(diagnostics_result, dict) and not diagnostics_result.get("ok", True)) else "failed"
                event.acknowledged_at = timezone.now()
                event.completed_at = timezone.now()
                event.result = {**(event.result or {}), **({"diagnostics": diagnostics_result} if diagnostics_result else {})}
                event.error_message = "Diagnostics reported one or more failed checks." if event.status == "failed" else ""
                event.save(update_fields=["status", "acknowledged_at", "completed_at", "result", "error_message", "updated_at"])
        payload = ProcessingNodeSerializer(node).data
        payload["desired_release"] = (
            {"id": desired.id, "version": desired.version, "channel": desired.channel, "image": desired.image}
            if desired else None
        )
        return Response(payload, status=status.HTTP_200_OK)


class AgentDiannInventoryView(AgentApiView):
    agent_roles = ("processor",)

    def post(self, request):
        name = str(request.data.get("name") or "").strip()
        authenticated_name = getattr(request.user, "agent_name", "")
        if not name:
            raise ValidationError({"name": "Agent name is required."})
        if authenticated_name and name != authenticated_name:
            raise PermissionDenied("The agent name must match the provisioned credential.")
        installations = request.data.get("installations")
        if not isinstance(installations, list) or any(not isinstance(item, dict) for item in installations):
            raise ValidationError({"installations": "Expected a list of DIA-NN installation records."})

        versions = sorted({str(item.get("version") or "").strip() for item in installations} - {""})
        now = timezone.now()
        node, _created = ProcessingNode.objects.get_or_create(
            name=name,
            defaults={
                "node_type": "diann",
                "status": ProcessingNodeStatus.IDLE,
                "container_image": "native-wsl-nextflow",
                "last_heartbeat_at": now,
            },
        )
        if node.node_type.lower() not in {"diann", "dia-nn"}:
            raise PermissionDenied("DIA-NN inventory can only be reported by a DIA-NN processor node.")

        metadata = _ensure_dict(request.data.get("metadata"), field_name="metadata")
        settings_payload = _ensure_dict(request.data.get("settings"), field_name="settings")
        node.metadata = {
            **(node.metadata or {}),
            **metadata,
            "diann_installations": installations,
            "diann_available_versions": versions,
        }
        node.settings = {
            **(node.settings or {}),
            **settings_payload,
            "diann_installations": installations,
            "diann_available_versions": versions,
        }
        node.last_heartbeat_at = now
        if node.status != ProcessingNodeStatus.BUSY:
            node.status = ProcessingNodeStatus.IDLE
        node.save(update_fields=["metadata", "settings", "last_heartbeat_at", "status", "updated_at"])
        return Response({"ok": True, "node": ProcessingNodeSerializer(node).data})


class AgentProvisioningView(APIView):
    """Admin-only creation and activation for machine-specific acquisition-agent/processor keys."""

    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        _require_agent_admin(request.user)
        acquisition_agents = AcquisitionAgent.objects.order_by("name").values(
            "id", "name", "token_label", "provisioning_status", "active", "last_seen_at"
        )
        processors = ProcessingNode.objects.exclude(node_type__in=("acquisition_agent", "watcher")).order_by("name").values(
            "id", "name", "node_type", "provisioning_status", "status", "last_heartbeat_at"
        )
        acquisition_agents = list(acquisition_agents)
        return Response({"acquisition_agents": acquisition_agents, "watchers": acquisition_agents, "processors": list(processors)})

    def post(self, request):
        _require_agent_admin(request.user)
        role = str(request.data.get("role") or "").strip().lower()
        if role == "watcher":
            role = "acquisition_agent"
        name = str(request.data.get("name") or "").strip()
        if role not in {"acquisition_agent", "processor"}:
            raise ValidationError({"role": "Choose acquisition agent or processor."})
        if not re.fullmatch(r"[A-Za-z0-9_. -]{1,128}", name):
            raise ValidationError({"name": "Use 1–128 letters, numbers, spaces, dots, underscores, or hyphens."})
        if ProcessingNode.objects.filter(name=name).exists() or AcquisitionAgent.objects.filter(name=name).exists():
            raise ValidationError({"name": "An agent with this name already exists."})

        token = issue_agent_token()
        token_hash = hash_agent_token(token)
        api_url = str(request.data.get("api_url") or "").strip()
        if api_url:
            from urllib.parse import urlparse
            parsed_api_url = urlparse(api_url)
            if parsed_api_url.scheme not in {"http", "https"} or not parsed_api_url.netloc or parsed_api_url.username or parsed_api_url.password or parsed_api_url.query or parsed_api_url.fragment:
                raise ValidationError({"api_url": "Enter a reachable HTTP(S) server address without credentials, query, or fragment."})
            api_url = api_url.rstrip("/")
            if not api_url.endswith("/api"):
                api_url += "/api"
        if role == "acquisition_agent":
            instrument_id = request.data.get("ms_instrument")
            if not instrument_id:
                raise ValidationError({"ms_instrument": "Select the MS instrument assigned to this acquisition agent."})
            instrument = get_object_or_404(Instrument, pk=instrument_id, active=True)
            if instrument.instrument_type not in ("ms", "lcms"):
                raise ValidationError({"ms_instrument": "The selected instrument must be an MS or LC-MS instrument."})
            source_root = str(request.data.get("source_root") or "D:/data").strip() or "D:/data"
            label = f"agent:{slugify(name)}"
            if label == "agent:":
                raise ValidationError({"name": "Name must contain at least one letter or number."})
            if AcquisitionAgent.objects.filter(token_label=label).exists():
                raise ValidationError({"name": "This name produces a duplicate acquisition-agent token label."})
            agent = AcquisitionAgent.objects.create(
                name=name,
                token_label=label,
                ms_instrument=instrument,
                source_root=source_root,
                source_root_status=AcquisitionSourceRootStatus.APPROVED,
                active=True,
                provisioning_status="ready",
                agent_token_hash=token_hash,
            )
            payload = {
                "role": role,
                "id": agent.id,
                "name": agent.name,
                "token": token,
                "provisioning_status": agent.provisioning_status,
                "instructions": _agent_setup_instructions(
                    request, role=role, name=name, token=token,
                    source_root=agent.source_root,
                    spool_root=str(request.data.get("spool_root") or "C:\\MSConnect2\\spool"),
                    api_url=api_url,
                ),
            }
        else:
            engine = str(request.data.get("engine") or "diann").strip().lower()
            if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", engine):
                raise ValidationError({"engine": "Use a valid processor engine identifier."})
            runtime = str(request.data.get("runtime") or "docker").strip().lower()
            if runtime not in {"docker", "host"}:
                raise ValidationError({"runtime": "Choose Docker or native WSL2 runtime."})
            storage_roots = {
                "raw": str(request.data.get("raw_root") or "/mnt/msconnect/raw").strip(),
                "results": str(request.data.get("results_root") or "/mnt/msconnect/results").strip(),
                "shared": str(request.data.get("shared_root") or "/mnt/msconnect/shared").strip(),
            }
            if any(
                not value.startswith("/") or ":" in value or "\n" in value or "\r" in value
                for value in storage_roots.values()
            ):
                raise ValidationError({"storage": "Processor storage roots must be absolute Linux/WSL paths without colons or line breaks."})
            if runtime == "host" and any(re.search(r"[\s|]", value) for value in storage_roots.values()):
                raise ValidationError({"storage": "Native WSL mount paths cannot contain whitespace or the | character."})
            samba_mounts = {}
            if runtime == "host":
                samba_server = str(request.data.get("samba_server") or "").strip()
                samba_mounts = {
                    "raw": str(request.data.get("raw_share") or "").strip(),
                    "results": str(request.data.get("results_share") or "").strip(),
                    "shared": str(request.data.get("shared_share") or "").strip(),
                }
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,252}", samba_server):
                    raise ValidationError({"samba_server": "Enter the SMB server DNS name or IPv4 address."})
                if any(not re.fullmatch(r"[A-Za-z0-9_.$-]{1,80}", value) for value in samba_mounts.values()):
                    raise ValidationError({"samba_shares": "Share names can use letters, numbers, dots, underscores, dollar signs, and hyphens."})
            node = ProcessingNode.objects.create(
                name=name,
                node_type=engine,
                status=ProcessingNodeStatus.OFFLINE,
                provisioning_status="ready",
                agent_token_hash=token_hash,
                settings={"storage_roots": storage_roots, "runtime": runtime, "samba_mounts": samba_mounts},
                metadata={"provisioned_by": request.user.get_username()},
            )
            payload = {
                "role": role,
                "id": node.id,
                "name": node.name,
                "engine": engine,
                "token": token,
                "provisioning_status": node.provisioning_status,
                "instructions": _agent_setup_instructions(
                    request, role=role, name=name, token=token, engine=engine,
                    storage_roots=storage_roots,
                    runtime=runtime,
                    samba_server=samba_server if runtime == "host" else "",
                    samba_mounts=samba_mounts,
                    api_url=api_url,
                ),
                "runtime": runtime,
            }
        return Response(payload, status=status.HTTP_201_CREATED)

class AgentProvisioningReadyView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request, role, agent_id):
        _require_agent_admin(request.user)
        if role == "watcher":
            role = "acquisition_agent"
        if role == "acquisition_agent":
            agent = get_object_or_404(AcquisitionAgent, pk=agent_id)
            if not agent.ms_instrument_id or agent.source_root_status != AcquisitionSourceRootStatus.APPROVED:
                raise ValidationError({"acquisition_agent": "Assign its MS instrument and approve its source folder before activating."})
            agent.provisioning_status = "ready"
            agent.active = True
            agent.save(update_fields=["provisioning_status", "active", "updated_at"])
            return Response({"role": role, "id": agent.id, "name": agent.name, "provisioning_status": "ready", "active": True})
        if role == "processor":
            node = get_object_or_404(ProcessingNode, pk=agent_id)
            node.provisioning_status = "ready"
            node.save(update_fields=["provisioning_status", "updated_at"])
            return Response({"role": role, "id": node.id, "name": node.name, "provisioning_status": "ready"})
        raise ValidationError({"role": "Choose acquisition agent or processor."})


class AgentProvisioningDeleteView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def delete(self, request, role, agent_id):
        _require_agent_admin(request.user)
        if role == "watcher":
            role = "acquisition_agent"
        if role == "acquisition_agent":
            instance = get_object_or_404(AcquisitionAgent, pk=agent_id)
        elif role == "processor":
            instance = get_object_or_404(ProcessingNode, pk=agent_id)
        else:
            raise ValidationError({"role": "Choose acquisition agent or processor."})
        instance.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


def _require_agent_admin(user):
    if not is_admin(user):
        raise PermissionDenied("Only a system administrator can provision machine agents.")


def _native_wsl_processor_instructions(*, api_url, name, token, engine, roots, samba_server, samba_mounts, repo):
    mounts = "\n".join(
        f"  {shlex.quote('//' + samba_server + '/' + samba_mounts[key] + '|' + roots[key] + '|' + ('rw' if key == 'results' else 'ro'))}"
        for key in ("raw", "results", "shared")
    )
    setup = '''#!/usr/bin/env bash
set -euo pipefail
command -v sudo >/dev/null && command -v apt-get >/dev/null || { echo "Run this in Ubuntu/WSL with sudo and apt-get available." >&2; exit 1; }
sudo apt-get update
sudo apt-get install -y cifs-utils python3 python3-venv python3-pip openjdk-17-jre-headless git curl util-linux

# Keep SMB credentials in a root-only file. Reuse the file on reruns unless
# the operator explicitly chooses to replace it.
credentials_file=/etc/samba/msconnect-credentials
sudo install -d -o root -g root -m 700 /etc/samba
reuse_credentials=n
if sudo test -f "$credentials_file"; then
  read -r -p "Reuse saved SMB credentials? [Y/n]: " reuse_answer
  [[ "${reuse_answer,,}" == "n" || "${reuse_answer,,}" == "no" ]] && reuse_credentials=n || reuse_credentials=y
fi
if [[ "$reuse_credentials" == n ]]; then
  read -r -p "SMB username: " smb_user
  read -r -s -p "SMB password: " smb_password; printf '\\n'
  read -r -p "SMB domain/workgroup (leave blank if unused): " smb_domain
  [[ -n "$smb_user" ]] || { echo "SMB username cannot be empty." >&2; exit 1; }
  credentials_tmp="$(mktemp)"; chmod 600 "$credentials_tmp"
  { printf 'username=%s\\n' "$smb_user"; printf 'password=%s\\n' "$smb_password"; [[ -z "$smb_domain" ]] || printf 'domain=%s\\n' "$smb_domain"; } > "$credentials_tmp"
  sudo install -o root -g root -m 600 "$credentials_tmp" "$credentials_file"
  rm -f "$credentials_tmp"; unset smb_password
else
  echo "Reusing the existing root-only SMB credential file."
fi
sudo chown root:root "$credentials_file"
sudo chmod 600 "$credentials_file"

api_url=@@API_URL_SHELL@@
api_origin="${api_url%/}"
api_origin="${api_origin%/api}"
curl -fsS --max-time 8 "$api_origin/healthz/" >/dev/null || { echo "MSConnect API is unreachable at $api_origin/healthz/." >&2; exit 1; }
echo "MSConnect API reachable: $api_origin"

mount_specs=(
@@MOUNTS@@
)
for item in "${mount_specs[@]}"; do
  IFS='|' read -r unc mountpoint access <<< "$item"
  source_host="${unc#//}"
  source_host="${source_host%%/*}"
  if ! python3 - "$source_host" <<'PY'
import socket, sys
with socket.create_connection((sys.argv[1], 445), timeout=5):
    pass
PY
  then
    echo "SMB TCP 445 is unreachable at $source_host. Check the server firewall and share access rules." >&2
    exit 1
  fi
  mounted_source="$(findmnt -n -o SOURCE -T "$mountpoint" 2>/dev/null || true)"
  mounted_type="$(findmnt -n -o FSTYPE -T "$mountpoint" 2>/dev/null || true)"
  if [[ "$mounted_type" == cifs && "$mounted_source" != "$unc" ]]; then
    echo "Replacing stale SMB mount $mounted_source at $mountpoint with $unc."
    sudo umount -- "$mountpoint"
  fi
  if [[ "$mounted_type" != cifs ]]; then
    if [[ -e "$mountpoint" && ! -d "$mountpoint" ]]; then
      echo "Mount path exists but is not a directory: $mountpoint" >&2
      exit 1
    fi
    sudo mkdir -p -- "$mountpoint"
  fi
  if [[ "$access" == rw ]]; then perms="dir_mode=0770,file_mode=0660,rw"; else perms="dir_mode=0750,file_mode=0640,ro"; fi
  options="credentials=$credentials_file,uid=$(id -u),gid=$(id -g),vers=3.1.1,iocharset=utf8,$perms,_netdev,nofail"
  fstab_tmp="$(mktemp)"
  awk -v target="$mountpoint" '/^[[:space:]]*#/ || NF < 2 || $2 != target { print }' /etc/fstab > "$fstab_tmp"
  printf '%s\\n' "$unc $mountpoint cifs $options 0 0" >> "$fstab_tmp"
  sudo install -o root -g root -m 644 "$fstab_tmp" /etc/fstab
  rm -f "$fstab_tmp"
  mounted_source="$(findmnt -n -o SOURCE -T "$mountpoint" 2>/dev/null || true)"
  mounted_type="$(findmnt -n -o FSTYPE -T "$mountpoint" 2>/dev/null || true)"
  if [[ "$mounted_type" != cifs || "$mounted_source" != "$unc" ]]; then
    sudo mount "$mountpoint"
  fi
  fs_type="$(findmnt -n -o FSTYPE -T "$mountpoint" 2>/dev/null || true)"
  mounted_source="$(findmnt -n -o SOURCE -T "$mountpoint" 2>/dev/null || true)"
  [[ "$fs_type" == cifs && "$mounted_source" == "$unc" ]] || { echo "SMB mount failed at $mountpoint from $unc. Check the share name, credentials, TCP 445 access, and /etc/fstab." >&2; exit 1; }
done
if [[ -S /run/systemd/private ]]; then sudo systemctl daemon-reload; fi
[[ -r @@RAW_ROOT@@ ]] || { echo "Raw share is not readable." >&2; exit 1; }
[[ -w @@RESULTS_ROOT@@ ]] || { echo "Results share is not writable for this SMB account." >&2; exit 1; }
[[ -r @@SHARED_ROOT@@ ]] || { echo "Shared references share is not readable." >&2; exit 1; }

# Use the site-tested Nextflow release. Reuse it when already installed; only
# download the pinned release if the current command is missing or mismatched.
nextflow_version=26.10.6
mkdir -p "$HOME/.local/bin"
export PATH="$HOME/.local/bin:$PATH"
if ! nextflow -version 2>&1 | grep -Fq "version $nextflow_version"; then
  nextflow_tmp="$(mktemp -d)"
  curl -fsSL https://get.nextflow.io -o "$nextflow_tmp/install-nextflow"
  (cd "$nextflow_tmp" && NXF_VER="$nextflow_version" bash install-nextflow)
  [[ -x "$nextflow_tmp/nextflow" ]] || { echo "Pinned Nextflow installer did not produce its executable." >&2; exit 1; }
  install -m 755 "$nextflow_tmp/nextflow" "$HOME/.local/bin/nextflow"
  rm -rf "$nextflow_tmp"
fi
nextflow -version 2>&1 | grep -F "version $nextflow_version" >/dev/null || { echo "Nextflow $nextflow_version is required." >&2; exit 1; }
export NXF_VER="$nextflow_version"
repo_dir=/mnt/c/MSConnect2
if [[ ! -d "$repo_dir/.git" ]]; then
  if [[ -e "$repo_dir" ]]; then echo "$repo_dir exists but is not a Git checkout." >&2; exit 1; fi
  git clone --branch main --single-branch @@REPO@@ "$repo_dir"
else
  git -C "$repo_dir" fetch origin main; git -C "$repo_dir" checkout main; git -C "$repo_dir" pull --ff-only origin main
fi
python3 -m venv "$HOME/.venvs/msconnect"
"$HOME/.venvs/msconnect/bin/python" -m pip install --upgrade pip
"$HOME/.venvs/msconnect/bin/python" -m pip install -r "$repo_dir/requirements.txt"
cd "$repo_dir"

env_file="$HOME/.config/msconnect/diann-worker.env"
install -d -m 700 "$(dirname "$env_file")"
mkdir -p "$repo_dir/.nextflow-work"
umask 077
read -r -s -p "Paste the one-time processor key shown in MSConnect: " processor_token; printf '\\n'
cat > "$env_file" <<'MSCONNECT_ENV'
MSCONNECT_API_BASE_URL=@@API_URL@@
MSCONNECT_AGENT_NAME=@@NAME@@
MSCONNECT_PROCESSOR_ENGINE=@@ENGINE@@
MSCONNECT_PROCESSOR_ENGINE_VERSION=
MSCONNECT_PROCESSOR_ENGINE_PROFILE=diann:host
MSCONNECT_PROCESSOR_EXECUTION_BACKEND=local
MSCONNECT_DIANN_RUNTIME=host
MSCONNECT_DIANN_VERSION=
RAW_FILE_STORAGE_ROOT=@@RAW_ROOT@@
RESULTS_ROOT=@@RESULTS_ROOT@@
PROCESSOR_SHARED_STORAGE_ROOT=@@SHARED_ROOT@@
MSCONNECT_DIANN_NEXTFLOW_WORKFLOW=/mnt/c/MSConnect2/nextflow/diann/main.nf
MSCONNECT_DIANN_VERSION_CATALOG=@@SHARED_ROOT@@/nextflow/diann/versions.json
MSCONNECT_DIANN_SEARCH_ROOTS=C:\\DIA-NN
MSCONNECT_ENV
printf 'MSCONNECT_AGENT_TOKEN=%s\\n' "$processor_token" >> "$env_file"; unset processor_token
printf 'MSCONNECT_PYTHON=%s\\n' "$HOME/.venvs/msconnect/bin/python" >> "$env_file"
printf 'NXF_WORK_DIR=%s\\n' "$repo_dir/.nextflow-work" >> "$env_file"
printf 'NXF_VER=%s\\n' "$nextflow_version" >> "$env_file"
chmod 600 "$env_file"
export PATH="$HOME/.local/bin:$PATH"
inventory_json="$("$HOME/.venvs/msconnect/bin/python" -c '
import json
from core.agents.diann_inventory import discover_windows_diann_installations
print(json.dumps(discover_windows_diann_installations(force=True)))
')"
has_diann_270() {
  "$HOME/.venvs/msconnect/bin/python" -c '
import json, sys
rows = json.loads(sys.argv[1])
sys.exit(0 if any(row.get("version") == "2.7.0" for row in rows) else 1)
' "$1"
}
if ! has_diann_270 "$inventory_json"; then
  echo "Windows DiaNN 2.7.0 was not found. Downloading and installing the verified 2.7.0 Academia MSI."
  windows_installer="$(wslpath -w "$repo_dir/ops/install-windows-diann.ps1")"
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$windows_installer" -Version 2.7.0
  inventory_json="$("$HOME/.venvs/msconnect/bin/python" -c '
import json
from core.agents.diann_inventory import discover_windows_diann_installations
print(json.dumps(discover_windows_diann_installations(force=True)))
')"
fi
has_diann_270 "$inventory_json" || {
  echo "DiaNN 2.7.0 is still not discoverable after installation." >&2
  exit 1
}
"$HOME/.venvs/msconnect/bin/python" "$repo_dir/ops/msconnect_diann_processor.py" discover --env-file "$env_file" --project-dir "$repo_dir"
"$HOME/.venvs/msconnect/bin/python" "$repo_dir/ops/msconnect_diann_processor.py" check --env-file "$env_file" --project-dir "$repo_dir"
echo "Inventory reported. Add approved Windows executable paths to the shared versions.json before enabling jobs."
echo "SMB setup: @@SERVER@@ shares [@@RAW_SHARE@@], [@@RESULTS_SHARE@@], [@@SHARED_SHARE@@]; raw/shared are read-only and results is writable."
echo "The credential file is /etc/samba/msconnect-credentials (root:root, mode 600); mount lines are in /etc/fstab."
windows_env_file="$(wslpath -w "$env_file")"
echo "After the catalog is ready, run in Windows PowerShell:"
echo "  .\\processor\\install.ps1 -ProjectDir C:\\MSConnect2 -EnvFile $windows_env_file -WslProjectDir /mnt/c/MSConnect2 -Distro $WSL_DISTRO_NAME"
echo "Then check with:"
echo "  .\\processor\\run.ps1 -ProjectDir C:\\MSConnect2 -EnvFile $windows_env_file -WslProjectDir /mnt/c/MSConnect2 -Distro $WSL_DISTRO_NAME -Action check"
'''
    replacements = {
        "@@MOUNTS@@": mounts,
        "@@RAW_ROOT@@": shlex.quote(roots["raw"]),
        "@@RESULTS_ROOT@@": shlex.quote(roots["results"]),
        "@@SHARED_ROOT@@": shlex.quote(roots["shared"]),
        "@@REPO@@": shlex.quote(repo),
        "@@API_URL_SHELL@@": shlex.quote(api_url),
        "@@API_URL@@": api_url,
        "@@NAME@@": name,
        "@@ENGINE@@": engine,
        "@@SERVER@@": samba_server,
        "@@RAW_SHARE@@": samba_mounts["raw"],
        "@@RESULTS_SHARE@@": samba_mounts["results"],
        "@@SHARED_SHARE@@": samba_mounts["shared"],
    }
    for placeholder, value in replacements.items():
        setup = setup.replace(placeholder, value)
    return {
        "api_url": api_url,
        "install_and_check": setup,
        "after_ready": "",
        "runtime": "host",
        "samba": {"server": samba_server, "shares": samba_mounts, "roots": roots},
    }


def _agent_setup_instructions(request, *, role, name, token, engine="", source_root="", spool_root="", storage_roots=None, runtime="docker", samba_server="", samba_mounts=None, api_url=""):
    base = request.build_absolute_uri("/").rstrip("/")
    api_url = api_url or f"{base}/api"
    repo = "https://github.com/RTKlab-BYU/MSConnect2.0.git"
    if role == "acquisition_agent":
        setup = f'''# Run from PowerShell on the MS acquisition computer.
$ErrorActionPreference = "Stop"
if (-not (Get-Command py -ErrorAction SilentlyContinue)) {{ winget install --id Python.Python.3.12 -e }}
if (-not (Test-Path C:\\MSConnect2)) {{ git clone {repo} C:\\MSConnect2 }}
Set-Location C:\\MSConnect2
py -3.12 -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt
$env:MSCONNECT_API_BASE_URL = "{api_url}"
$env:MSCONNECT_AGENT_NAME = "{name}"
$env:MSCONNECT_SPOOL_ROOT = "{spool_root}"
$env:MSCONNECT_AGENT_STATE_DB = "C:\\MSConnect2\\data\\agent-state.sqlite3"
New-Item -ItemType Directory -Force C:\\MSConnect2\\data | Out-Null
New-Item -ItemType Directory -Force $env:MSCONNECT_SPOOL_ROOT | Out-Null
Set-Content -Path C:\\MSConnect2\\acquisition-agent-read-probe.txt -Value "MSConnect acquisition-agent read probe passed" -Encoding utf8
$probe = Get-Content C:\\MSConnect2\\acquisition-agent-read-probe.txt -Raw
if ($probe -notmatch "MSConnect acquisition-agent read probe passed") {{ throw "The acquisition agent cannot read its MSConnect2 folder." }}
Write-Host "Local read probe passed: $($probe.Trim())"
Write-Host "Setup is ready. Copy the one-time key from MSConnect and paste it at the hidden prompt."
$secureKey = Read-Host "Paste the one-time acquisition-agent key" -AsSecureString
$keyPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
try {{ $env:MSCONNECT_AGENT_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($keyPointer) }}
finally {{ [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($keyPointer) }}
.\\.venv\\Scripts\\python.exe manage.py check_agent_runtime --role acquisition_agent --json
if ($LASTEXITCODE -ne 0) {{ throw "Acquisition-agent connection check failed. Review the message above, fix the issue, and rerun this block." }}
Write-Host "Connection check passed. Starting the acquisition agent; leave this PowerShell window open."
.\\.venv\\Scripts\\python.exe manage.py run_staged_upload_agent
'''
        connect_check = ""
    else:
        roots = storage_roots or {"raw": "/mnt/msconnect/raw", "results": "/mnt/msconnect/results", "shared": "/mnt/msconnect/shared"}
        if runtime == "host":
            return _native_wsl_processor_instructions(
                api_url=api_url,
                name=name,
                token=token,
                engine=engine or "diann",
                roots=roots,
                samba_server=samba_server,
                samba_mounts=samba_mounts or {},
                repo=repo,
            )
        quoted_roots = {key: shlex.quote(value) for key, value in roots.items()}
        setup = f'''#!/usr/bin/env bash
set -euo pipefail
command -v docker >/dev/null || {{ echo "Install Docker Desktop, enable WSL integration for Ubuntu, and rerun this block inside WSL." >&2; exit 1; }}
if ! command -v git >/dev/null; then
  command -v sudo >/dev/null && command -v apt-get >/dev/null || {{ echo "Install Git inside Ubuntu on WSL, then rerun this block." >&2; exit 1; }}
  sudo apt-get update
  sudo apt-get install -y git util-linux
fi
command -v findmnt >/dev/null || {{ echo "The WSL util-linux package is required; install it with sudo apt-get install -y util-linux." >&2; exit 1; }}
docker_ready=false
for attempt in {{0..12}}; do
  if docker info >/dev/null 2>&1; then
    docker_ready=true
    break
  fi
  if (( attempt < 12 )); then
    echo "Docker Desktop is starting or not ready; checking again in 5 seconds (${{attempt}}/12)."
    sleep 5
  fi
done
if [[ "$docker_ready" != true ]]; then
  echo "Docker Desktop did not become ready within 60 seconds. Open Docker Desktop, enable WSL integration for this Ubuntu distribution, then rerun this block." >&2
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "Docker Compose is unavailable in this WSL distribution. Update Docker Desktop and enable WSL integration, then rerun this block." >&2
  exit 1
fi

# Create the expected directories, then ensure each is backed by a mounted
# server share. Local empty folders are not a substitute for shared storage.
for path in {quoted_roots['raw']} {quoted_roots['results']} {quoted_roots['shared']}; do
  if [[ -e "$path" && ! -d "$path" ]]; then
    echo "Configured storage path exists but is not a directory: $path" >&2
    exit 1
  fi
  if [[ ! -d "$path" ]]; then
    command -v sudo >/dev/null || {{ echo "Cannot create missing mount point $path: sudo is unavailable. Create it with an administrator account, then rerun." >&2; exit 1; }}
    echo "Creating missing mount point with sudo: $path"
    sudo mkdir -p -- "$path" || {{ echo "Could not create mount point $path. Check sudo access, then rerun." >&2; exit 1; }}
  fi
  fs_type="$(findmnt -n -o FSTYPE -T "$path" 2>/dev/null || true)"
  case "$fs_type" in
    cifs|nfs|nfs4|drvfs|9p) ;;
    *) echo "Required server share is not mounted at $path (detected filesystem: ${{fs_type:-unknown}}). Mount the raw/results/shared shares in WSL, then rerun." >&2; exit 1 ;;
  esac
done

repo_dir="$HOME/MSConnect2"
if [[ ! -d "$repo_dir/.git" ]]; then
  if [[ -e "$repo_dir" ]]; then echo "$repo_dir exists but is not a Git checkout; move it aside and rerun." >&2; exit 1; fi
  git clone --branch main --single-branch {shlex.quote(repo)} "$repo_dir"
else
  git -C "$repo_dir" remote get-url origin >/dev/null || {{ echo "$repo_dir has no Git origin; repair the checkout and rerun." >&2; exit 1; }}
  git -C "$repo_dir" fetch origin main
  git -C "$repo_dir" checkout main
  git -C "$repo_dir" pull --ff-only origin main
fi
cd "$repo_dir"

env_file="$HOME/.config/msconnect/diann-worker.env"
install -d -m 700 "$(dirname "$env_file")"
umask 077
read -r -s -p "Paste the one-time processor key shown in MSConnect: " processor_token
printf '\\n'
cat > "$env_file" <<'MSCONNECT_ENV'
MSCONNECT_API_BASE_URL={json.dumps(api_url)}
DIANN_AGENT_NAME={json.dumps(name)}
DIANN_ENGINE_VERSION=2.7.0
DIANN_ENGINE_PROFILE=diann:2.7.0
MSCONNECT_DIANN_IMAGE=msconnect-processor-diann:2.7.0-nextflow
RAW_STORAGE_HOST_PATH={json.dumps(roots['raw'])}
RESULTS_HOST_PATH={json.dumps(roots['results'])}
PROCESSOR_SHARED_HOST_PATH={json.dumps(roots['shared'])}
MSCONNECT_ENV
printf 'MSCONNECT_PROCESSOR_TOKEN=%s\\n' "$processor_token" >> "$env_file"
unset processor_token
chmod 600 "$env_file"

compose=(docker compose --env-file "$env_file" -f docker-compose.diann-worker.yml)
"${{compose[@]}}" build processor-diann
"${{compose[@]}}" run --rm processor-diann python manage.py check_agent_runtime --role processor --engine {shlex.quote(engine or 'diann')} --write-test
"${{compose[@]}}" up -d processor-diann
"${{compose[@]}}" ps processor-diann
echo "Processor setup is complete. It will restart with Docker Desktop after sign-in."
'''
        connect_check = ""
    return {"api_url": api_url, "install_and_check": setup, "after_ready": connect_check, "runtime": runtime}


class AgentPingView(AgentApiView):
    agent_roles = ("acquisition_agent", "processor")

    def get(self, request):
        canonical_role = getattr(request.user, "agent_role", "")
        # Keep the old wire value for already-installed acquisition agents;
        # newer clients use canonical_agent_role when present.
        legacy_role = "watcher" if canonical_role == "acquisition_agent" else canonical_role
        return Response(
            {
                "status": "ok",
                "agent_role": legacy_role,
                "canonical_agent_role": canonical_role,
                "token_label": getattr(request.user, "token_label", ""),
                "server_time": timezone.now().isoformat(),
            },
            status=status.HTTP_200_OK,
        )


def _worklist_metadata_source_path(worklist):
    """Use a shared instrument output folder captured in worklist rows as a watcher hint."""
    if worklist is None:
        return ""
    paths = []
    for entry in worklist.entries.filter(is_active=True).only("metadata"):
        metadata = entry.metadata if isinstance(entry.metadata, dict) else {}
        value = str(metadata.get("ms_path") or "").strip().strip('"')
        if value and re.match(r"^(?:[A-Za-z]:[\\/]|/)", value):
            paths.append(value)
    normalized = {re.sub(r"[\\/]+", "/", value).rstrip("/").casefold() for value in paths}
    return paths[0] if paths and len(normalized) == 1 else ""


class AgentConfigView(AgentApiView):
    """Configuration consumed by acquisition PCs; never exposes another agent's routes."""

    agent_roles = ("acquisition_agent",)

    def get(self, request):
        label = getattr(request.user, "token_label", "")
        agent = AcquisitionAgent.objects.filter(token_label=label, active=True).first()
        if not agent:
            raise ValidationError({"agent": "No active acquisition-agent record matches this token label."})
        agent.last_seen_at = timezone.now()
        agent.save(update_fields=["last_seen_at", "updated_at"])
        routes = AcquisitionRoute.objects.filter(agent=agent, status=AcquisitionRouteStatus.ACTIVE).select_related(
            "project", "worklist", "experiment", "processing_pipeline"
        )
        route_payloads = []
        for route in routes:
            expected_files = []
            if route.mode == AcquisitionRouteMode.WORKLIST and route.worklist_id:
                expected_files = [
                    {
                        "run_id": entry.run_id,
                        "expected_filename": entry.expected_filename,
                        "file_role": entry.file_role,
                        "worklist_entry_id": entry.id,
                    }
                    for entry in route.worklist.entries.filter(is_active=True).order_by("position").only(
                        "id", "run_id", "expected_filename", "file_role"
                    )
                ]
            route_payloads.append({
                "id": route.id,
                "name": route.name,
                "project_id": route.project_id,
                "project_code": route.project.code,
                "source_prefix": route.source_prefix,
                "source_path": (
                    (((route.worklist.metadata or {}).get("generator_metadata") or {}).get("acquisition_output_path", "") if route.worklist_id else "")
                    or (route.metadata or {}).get("acquisition_output_path", "")
                    or (_worklist_metadata_source_path(route.worklist) if route.worklist_id else "")
                ),
                "spool_folder": route.spool_folder,
                "mode": route.mode,
                "status": route.status,
                "worklist_id": route.worklist_id,
                "experiment_id": route.experiment_id or (route.worklist.experiment_id if route.worklist_id else None),
                "experiment_name": route.experiment.name if route.experiment_id else (route.worklist.experiment.name if route.worklist_id else ""),
                "processing_pipeline_id": route.processing_pipeline_id or (
                    (route.worklist.metadata or {}).get("processing_pipeline_id") if route.worklist_id else None
                ),
                "quiet_period_seconds": route.quiet_period_seconds,
                "delete_spool_after_upload": route.delete_spool_after_upload,
                "expected_files": expected_files,
                "metadata": route.metadata,
            })
        return Response({
            "agent_name": agent.name,
            "config_version": agent.config_version,
            "source_root": agent.source_root,
            "proposed_source_root": agent.proposed_source_root,
            "source_root_status": agent.source_root_status,
            "routes": route_payloads,
            "allowed_acquisition_extensions": _allowed_acquisition_extensions(),
        })

    def post(self, request):
        """Record local validation of the approved root without allowing the PC to approve it."""
        label = getattr(request.user, "token_label", "")
        agent = get_object_or_404(AcquisitionAgent, token_label=label, active=True)
        validation = _ensure_dict(request.data.get("validation"), field_name="validation")
        agent.last_validation = validation
        agent.last_seen_at = timezone.now()
        agent.save(update_fields=["last_validation", "last_seen_at", "updated_at"])
        return Response({"status": "recorded", "config_version": agent.config_version})


class AgentRawFileImportView(AgentApiView):
    agent_roles = ("acquisition_agent",)

    def post(self, request):
        filename = PurePath(str(request.data.get("filename") or "")).name
        if not filename:
            raise ValidationError({"filename": "Filename is required."})

        source_path = str(request.data.get("source_path") or "").strip()
        storage_path = str(request.data.get("storage_path") or "").strip()
        checksum = str(request.data.get("checksum_sha256") or "").strip()
        if len(checksum) != 64:
            raise ValidationError({"checksum_sha256": "A 64-character SHA-256 checksum is required."})
        if not source_path:
            raise ValidationError({"source_path": "Source path is required."})
        if not storage_path:
            raise ValidationError({"storage_path": "Storage path is required."})

        try:
            size_bytes = int(request.data.get("size_bytes"))
        except (TypeError, ValueError) as exc:
            raise ValidationError({"size_bytes": "A positive size_bytes value is required."}) from exc
        if size_bytes <= 0:
            raise ValidationError({"size_bytes": "A positive size_bytes value is required."})

        storage_candidate = Path(storage_path).resolve()
        storage_root = Path(settings.RAW_FILE_STORAGE_ROOT).resolve()
        if not storage_candidate.is_relative_to(storage_root):
            raise ValidationError({"storage_path": "Storage path must remain under RAW_FILE_STORAGE_ROOT."})
        if not storage_candidate.exists():
            raise ValidationError({"storage_path": f"Storage path does not exist: {storage_candidate}"})

        file_role = request.data.get("file_role") or RunFileRole.SAMPLE
        if file_role not in {value for value, _label in RunFileRole.choices}:
            raise ValidationError({"file_role": "Invalid file role."})

        existing = RawFile.objects.filter(checksum_sha256=checksum).first()
        if existing:
            return Response(
                {"created": False, "raw_file": RawFileSerializer(existing).data},
                status=status.HTTP_200_OK,
            )

        run = None
        run_id = request.data.get("run_id") or request.data.get("run")
        if run_id:
            try:
                run = Run.objects.get(pk=run_id)
            except Run.DoesNotExist as exc:
                raise ValidationError({"run_id": "Run does not exist."}) from exc
        elif _boolish(request.data.get("match_run_by_name")):
            run = find_run_for_path(Path(filename))
        if run:
            file_role = run.file_role

        metadata = _ensure_dict(request.data.get("metadata"), field_name="metadata")
        metadata.setdefault("importer", "acquisition_agent")
        metadata.setdefault("filename_metadata", parse_filename_metadata(Path(filename)))

        with transaction.atomic():
            raw_file = RawFile.objects.create(
                run=run,
                source_path=source_path,
                storage_path=str(storage_candidate),
                filename=filename,
                checksum_sha256=checksum,
                size_bytes=size_bytes,
                imported_at=timezone.now(),
                status=RawFileStatus.IMPORTED,
                file_role=file_role,
                match_confidence=1.0 if run else 0.0,
                metadata=metadata,
            )
            record_raw_file_import(
                raw_file,
                message="Raw file accepted from acquisition-agent upload.",
                payload={
                    "source_path": source_path,
                    "storage_path": str(storage_candidate),
                    "checksum_sha256": checksum,
                    "size_bytes": size_bytes,
                    "match_run_by_name": _boolish(request.data.get("match_run_by_name")),
                },
            )
            if run:
                processing_job = _queue_processing_job_for_raw_file(raw_file)
                _queue_spectra_conversion_job_for_raw_file(raw_file, processing_job=processing_job)
                update_worklist_status_for_run(run)
            else:
                _record_file_match_exception(
                    raw_file,
                    reason="Raw file was stored but could not be matched to a planned run.",
                    metadata=metadata,
                )
                processing_job = None
        return Response(
            {
                "created": True,
                "raw_file": RawFileSerializer(raw_file).data,
                "processing_job": ProcessingJobSerializer(processing_job).data if processing_job else None,
            },
            status=status.HTTP_201_CREATED,
        )


class AgentIngestionFailureView(AgentApiView):
    agent_roles = ("acquisition_agent",)

    def post(self, request):
        source_path = str(request.data.get("source_path") or "").strip()
        failure_reason = str(request.data.get("failure_reason") or "").strip()
        if not source_path:
            raise ValidationError({"source_path": "Source path is required."})
        if not failure_reason:
            raise ValidationError({"failure_reason": "failure_reason is required."})

        failure = record_ingestion_failure(
            Path(source_path),
            failure_reason,
            metadata=_ensure_dict(request.data.get("metadata"), field_name="metadata"),
        )
        return Response(
            {
                "id": failure.id,
                "filename": failure.filename,
                "source_path": failure.source_path,
                "seen_count": failure.seen_count,
                "failure_reason": failure.failure_reason,
            },
            status=status.HTTP_200_OK,
        )


class ProcessingJobClaimView(AgentApiView):
    agent_roles = ("processor",)

    def post(self, request):
        node = self._resolve_node(request)
        self._reclaim_expired_jobs()

        for candidate_status in (ProcessingStatus.QUEUED, ProcessingStatus.RETRYING):
            candidate_ids = list(
                ProcessingJob.objects.filter(status=candidate_status)
                .order_by("created_at", "id")
                .values_list("id", flat=True)[:200]
            )
            for candidate_id in candidate_ids:
                with transaction.atomic():
                    job = (
                        ProcessingJob.objects.select_related(
                            "pipeline",
                        )
                        .filter(id=candidate_id, status=candidate_status)
                        .first()
                    )
                    if not job or not _node_can_run_job(node, job) or not job_dependencies_satisfied(job):
                        continue
                    updated = ProcessingJob.objects.filter(id=candidate_id, status=candidate_status).update(
                        status=ProcessingStatus.ASSIGNED,
                        node_id=node.id,
                        lease_token=uuid.uuid4().hex,
                        lease_expires_at=timezone.now() + timedelta(seconds=settings.MSCONNECT_PROCESSING_LEASE_SECONDS),
                        attempt_count=F("attempt_count") + 1,
                        started_at=None,
                        error_message="",
                        finished_at=None,
                    )
                    if not updated:
                        continue
                    job = (
                        ProcessingJob.objects.select_related(
                            "run",
                            "run__sample",
                            "run__sample__experiment",
                            "run__sample__experiment__project",
                            "pipeline",
                            "raw_file",
                            "node",
                        )
                        .get(pk=candidate_id)
                    )
                    node.status = ProcessingNodeStatus.BUSY
                    node.last_heartbeat_at = timezone.now()
                    node.save(update_fields=["status", "last_heartbeat_at", "updated_at"])
                    return Response(_build_processing_job_agent_payload(job), status=status.HTTP_200_OK)

        node.status = ProcessingNodeStatus.IDLE
        node.last_heartbeat_at = timezone.now()
        node.save(update_fields=["status", "last_heartbeat_at", "updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _reclaim_expired_jobs(self):
        cutoff = timezone.now() - timedelta(seconds=settings.MSCONNECT_PROCESSING_RECOVERY_GRACE_SECONDS)
        expired = ProcessingJob.objects.filter(
            status__in=(ProcessingStatus.ASSIGNED, ProcessingStatus.RUNNING),
            lease_expires_at__lt=cutoff,
        )
        for job in expired.only("id", "node_id", "attempt_count", "max_attempts"):
            next_status = ProcessingStatus.RETRYING if job.attempt_count < job.max_attempts else ProcessingStatus.FAILED
            ProcessingJob.objects.filter(pk=job.pk).update(
                status=next_status,
                node=None,
                lease_token="",
                lease_expires_at=None,
                finished_at=timezone.now() if next_status == ProcessingStatus.FAILED else None,
                error_message="Lease expired while the processor was unavailable.",
                updated_at=timezone.now(),
            )
            if job.node_id:
                ProcessingNode.objects.filter(pk=job.node_id).update(
                    status=ProcessingNodeStatus.OFFLINE,
                    updated_at=timezone.now(),
                )

    def _resolve_node(self, request):
        node_name = str(request.data.get("node_name") or settings.MSCONNECT_AGENT_NAME or "").strip()
        if not node_name:
            raise ValidationError({"node_name": "node_name is required."})

        node, _created = ProcessingNode.objects.get_or_create(
            name=node_name,
            defaults={
                "node_type": "processor",
                "status": ProcessingNodeStatus.IDLE,
                "container_image": settings.MSCONNECT_IMAGE,
                "last_heartbeat_at": timezone.now(),
            },
        )
        return node


class ProcessingJobStartView(AgentApiView):
    agent_roles = ("processor",)

    def post(self, request, pk):
        job = self._get_job(pk)
        node = self._resolve_assigned_node(request, job)
        if job.status != ProcessingStatus.ASSIGNED:
            raise ValidationError({"status": "Only assigned jobs can be started."})

        job.status = ProcessingStatus.RUNNING
        job.started_at = timezone.now()
        job.finished_at = None
        job.error_message = ""
        job.live_log = ""
        job.live_log_sequence = 0
        job.live_log_updated_at = None
        job.lease_expires_at = timezone.now() + timedelta(seconds=settings.MSCONNECT_PROCESSING_LEASE_SECONDS)
        job.save(update_fields=["status", "started_at", "finished_at", "error_message", "live_log", "live_log_sequence", "live_log_updated_at", "lease_expires_at", "updated_at"])
        if job.analysis_batch_id and job.analysis_batch.status == AnalysisBatchStatus.QUEUED:
            job.analysis_batch.status = AnalysisBatchStatus.RUNNING
            job.analysis_batch.save(update_fields=["status", "updated_at"])

        node.status = ProcessingNodeStatus.BUSY
        node.last_heartbeat_at = timezone.now()
        node.save(update_fields=["status", "last_heartbeat_at", "updated_at"])
        return Response(ProcessingJobSerializer(job).data, status=status.HTTP_200_OK)

    def _get_job(self, pk):
        return get_object_or_404(ProcessingJob.objects.select_related("node"), pk=pk)

    def _resolve_assigned_node(self, request, job):
        node_name = str(request.data.get("node_name") or settings.MSCONNECT_AGENT_NAME or "").strip()
        if not node_name:
            raise ValidationError({"node_name": "node_name is required."})
        if not job.node_id or job.node.name != node_name:
            raise PermissionDenied("This job is not assigned to the provided processor node.")
        lease_token = str(request.data.get("lease_token") or "").strip()
        if job.lease_token and lease_token != job.lease_token:
            raise PermissionDenied("This processing lease is not valid for the provided job.")
        if job.lease_token and job.lease_expires_at and job.lease_expires_at < timezone.now():
            raise ValidationError({"lease_token": "This processing lease has expired."})
        return job.node


class ProcessingJobRenewView(ProcessingJobStartView):
    def post(self, request, pk):
        job = self._get_job(pk)
        node = self._resolve_assigned_node(request, job)
        if job.status not in {ProcessingStatus.ASSIGNED, ProcessingStatus.RUNNING}:
            raise ValidationError({"status": "Only assigned or running jobs can renew a lease."})
        job.lease_expires_at = timezone.now() + timedelta(seconds=settings.MSCONNECT_PROCESSING_LEASE_SECONDS)
        job.save(update_fields=["lease_expires_at", "updated_at"])
        node.last_heartbeat_at = timezone.now()
        node.save(update_fields=["last_heartbeat_at", "updated_at"])
        return Response(ProcessingJobSerializer(job).data, status=status.HTTP_200_OK)


class ProcessingJobCompleteView(ProcessingJobStartView):
    def post(self, request, pk):
        job = (
            get_object_or_404(
                ProcessingJob.objects.select_related("node", "run", "raw_file", "pipeline"),
                pk=pk,
            )
        )
        node = self._resolve_assigned_node(request, job)
        if job.status not in {ProcessingStatus.ASSIGNED, ProcessingStatus.RUNNING}:
            raise ValidationError({"status": "Only assigned or running jobs can be completed."})

        is_experiment_rollup = (job.metadata or {}).get("job_kind") == "experiment_rollup"

        protein_table = _resolve_results_path(_map_processor_storage_path(request.data.get("protein_table_path"), node))
        peptide_table = _resolve_results_path(_map_processor_storage_path(request.data.get("peptide_table_path"), node))
        log_path = _resolve_results_path(_map_processor_storage_path(request.data.get("log_path"), node))
        delimiter = request.data.get("delimiter") or None

        result_summary = None
        if (protein_table or peptide_table) and not is_experiment_rollup:
            try:
                result_summary = import_result_tables(
                    job=job,
                    protein_table=protein_table,
                    peptide_table=peptide_table,
                    delimiter=delimiter,
                )
            except ResultTableImportError as exc:
                raise ValidationError({"result_files": str(exc)}) from exc

        metadata = dict(job.metadata or {})
        if result_summary:
            metadata["result_import"] = result_summary
        if protein_table or peptide_table:
            metadata["result_files"] = {
                "protein_table_path": str(protein_table) if protein_table else "",
                "peptide_table_path": str(peptide_table) if peptide_table else "",
                "delimiter": delimiter or "",
            }
        stats_payload = _ensure_dict(request.data.get("stats"), field_name="stats")
        stats_payload = {**(job.stats or {}), **stats_payload}
        if result_summary:
            stats_payload.setdefault("protein_quant_count", result_summary.get("protein_quant_rows", 0))
            stats_payload.setdefault("protein_identification_count", result_summary.get("protein_ident_rows", 0))
            stats_payload.setdefault("peptide_quant_count", result_summary.get("peptide_quant_rows", 0))
            stats_payload.setdefault("peptide_identification_count", result_summary.get("peptide_ident_rows", 0))

        derivative_records = _record_job_derivatives(
            job,
            _map_processor_path_items(request.data.get("derivatives"), node),
        )
        if derivative_records:
            metadata["derivatives"] = [
                {
                    "id": derivative.id,
                    "derivative_type": derivative.derivative_type,
                    "path": derivative.path,
                    "status": derivative.status,
                }
                for derivative in derivative_records
            ]
            for derivative in derivative_records:
                if derivative.derivative_type not in {
                    RawFileDerivativeType.SPECTRUM_INDEX,
                    RawFileDerivativeType.PREVIEW_JSON,
                }:
                    continue
                try:
                    with _resolve_managed_read_path(derivative.path).open("r", encoding="utf-8") as handle:
                        index_payload = json.load(handle)
                except (json.JSONDecodeError, OSError, ValidationError):
                    continue
                for key, value in _spectrum_index_counts(index_payload).items():
                    stats_payload.setdefault(key, value)

        explicit_artifacts = _map_processor_path_items(request.data.get("artifacts") or [], node)
        artifact_records = _record_job_artifacts(
            job,
            _auto_artifact_payloads(protein_table=protein_table, peptide_table=peptide_table, log_path=log_path)
            + explicit_artifacts,
        )
        diann_reports = [
            Path(artifact.path)
            for artifact in artifact_records
            if artifact.artifact_type == ProcessingArtifactType.DIANN_REPORT
            and str(artifact.path).lower().endswith(".parquet")
            and Path(artifact.path).exists()
        ]
        if diann_reports and not is_experiment_rollup:
            try:
                diann_summary = import_diann_report(job=job, report_path=diann_reports[0])
            except ResultTableImportError as exc:
                raise ValidationError({"diann_report": str(exc)}) from exc
            result_summary = {**(result_summary or {}), **diann_summary}
            metadata["result_import"] = result_summary
            for key in ("protein_quant_rows", "protein_ident_rows", "peptide_quant_rows", "peptide_ident_rows"):
                stats_payload[key] = result_summary.get(key, 0)
        if artifact_records:
            metadata["artifacts"] = [
                {
                    "id": artifact.id,
                    "artifact_type": artifact.artifact_type,
                    "path": artifact.path,
                    "retained": artifact.retained,
                }
                for artifact in artifact_records
            ]
            generated_speclibs = [
                artifact
                for artifact in artifact_records
                if (artifact.metadata or {}).get("role") == "diann_speclib"
            ]
            if generated_speclibs:
                experiment = job.run.sample.experiment
                job_parameters = (
                    job.analysis_batch.parameters_snapshot
                    if job.analysis_batch_id
                    else job.pipeline.parameters or {}
                )
                organisms = _normalize_organisms(
                    job_parameters.get("analysis_organisms")
                    or job_parameters.get("organisms")
                    or (job_parameters.get("reference_assets") or {}).get("organisms")
                )
                preferred_path = _archive_diann_speclib(
                    source_path=generated_speclibs[0].path,
                    project=experiment.project,
                    experiment=experiment,
                    job=job,
                    organisms=organisms,
                    parameters=job_parameters,
                )
                experiment_metadata = dict(experiment.metadata or {})
                diann_metadata = dict(experiment_metadata.get("diann") or {})
                diann_metadata.setdefault("generated_speclib_paths", [])
                if preferred_path not in diann_metadata["generated_speclib_paths"]:
                    diann_metadata["generated_speclib_paths"].append(preferred_path)
                diann_metadata["last_generated_speclib_path"] = preferred_path
                diann_metadata.setdefault("preferred_speclib_path", preferred_path)
                diann_metadata["preferred_speclib_organisms"] = organisms
                experiment_metadata["diann"] = diann_metadata
                experiment.metadata = experiment_metadata
                experiment.save(update_fields=["metadata", "updated_at"])
                policy = job_parameters.get("speclib_policy") or {}
                if policy.get("scope") == "project" or job.analysis_batch_id:
                    project = experiment.project
                    project_metadata = dict(project.metadata or {})
                    project_diann = dict(project_metadata.get("diann") or {})
                    project_diann["preferred_speclib_path"] = preferred_path
                    project_diann["last_generated_speclib_path"] = preferred_path
                    project_diann["preferred_speclib_organisms"] = organisms
                    project_metadata["diann"] = project_diann
                    project.metadata = project_metadata
                    project.save(update_fields=["metadata", "updated_at"])

        if (result_summary or protein_table or peptide_table) and not is_experiment_rollup:
            record_pipeline_event(
                event_type="results_parsed",
                project=job.run.sample.experiment.project,
                experiment=job.run.sample.experiment,
                run=job.run,
                raw_file=job.raw_file,
                job=job,
                to_status=ProcessingStatus.COMPLETE,
                message="Result tables were parsed into protein and peptide records.",
                payload={
                    "result_summary": result_summary or {},
                    "protein_table_path": str(protein_table) if protein_table else "",
                    "peptide_table_path": str(peptide_table) if peptide_table else "",
                },
            )
            record_result_files_uploaded(
                job,
                payload={
                    "protein_table_path": str(protein_table) if protein_table else "",
                    "peptide_table_path": str(peptide_table) if peptide_table else "",
                    "delimiter": delimiter or "",
                    "result_summary": result_summary or {},
                },
            )

        job.status = ProcessingStatus.COMPLETE
        job.finished_at = timezone.now()
        job.log_path = str(log_path) if log_path else job.log_path
        job.error_message = ""
        job.lease_token = ""
        job.lease_expires_at = None
        job.stats = stats_payload
        job.metadata = metadata
        job.save(
            update_fields=[
                "status",
                "finished_at",
                "log_path",
                "error_message",
                "stats",
                "metadata",
                "lease_token",
                "lease_expires_at",
                "updated_at",
            ]
        )

        if is_experiment_rollup:
            pass
        elif is_spectra_conversion_job(job):
            # Conversion is an intermediate derivative. It must not close the
            # run or make an experiment appear complete before analysis.
            if job.raw_file.status not in {RawFileStatus.FAILED, RawFileStatus.PROCESSED}:
                job.raw_file.status = RawFileStatus.IMPORTED
                job.raw_file.save(update_fields=["status", "updated_at"])
            if job.run.status not in {RunStatus.FAILED, RunStatus.PROCESSED}:
                job.run.status = RunStatus.IMPORTED
                job.run.save(update_fields=["status", "updated_at"])
        else:
            job.raw_file.status = RawFileStatus.PROCESSED
            job.raw_file.save(update_fields=["status", "updated_at"])
            job.run.status = RunStatus.PROCESSED
            job.run.save(update_fields=["status", "updated_at"])

        record_processing_completion(
            job,
            payload={
                "stats": stats_payload,
                "result_summary": result_summary or {},
                "artifacts": len(artifact_records),
            },
        )
        recompute_experiment_and_project_status(
            job.run.sample.experiment,
            payload={
                "job_id": job.id,
                "raw_file_id": job.raw_file_id,
                "pipeline_id": job.pipeline_id,
            },
        )

        if job.analysis_batch_id:
            batch = job.analysis_batch
            if is_experiment_rollup:
                batch.status = AnalysisBatchStatus.COMPLETE
                batch.finished_at = timezone.now()
                batch.error_message = ""
                batch.save(update_fields=["status", "finished_at", "error_message", "updated_at"])
            elif batch.status == AnalysisBatchStatus.QUEUED:
                batch.status = AnalysisBatchStatus.RUNNING
                batch.save(update_fields=["status", "updated_at"])

        node.status = ProcessingNodeStatus.IDLE
        node.last_heartbeat_at = timezone.now()
        node.save(update_fields=["status", "last_heartbeat_at", "updated_at"])
        return Response(ProcessingJobSerializer(job).data, status=status.HTTP_200_OK)


class ProcessingJobFailView(ProcessingJobStartView):
    def post(self, request, pk):
        job = get_object_or_404(ProcessingJob.objects.select_related("node"), pk=pk)
        node = self._resolve_assigned_node(request, job)
        if job.status not in {ProcessingStatus.ASSIGNED, ProcessingStatus.RUNNING, ProcessingStatus.RETRYING}:
            raise ValidationError({"status": "Only active processor jobs can be failed."})

        error_message = str(request.data.get("error_message") or "").strip()
        if not error_message:
            raise ValidationError({"error_message": "error_message is required."})

        log_path = _resolve_results_path(_map_processor_storage_path(request.data.get("log_path"), node))
        stats_payload = _ensure_dict(request.data.get("stats"), field_name="stats")
        job.status = ProcessingStatus.FAILED
        job.finished_at = timezone.now()
        job.lease_token = ""
        job.lease_expires_at = None
        job.error_message = error_message
        if stats_payload:
            job.stats = {**(job.stats or {}), **stats_payload}
        if log_path:
            job.log_path = str(log_path)
        job.save(update_fields=["status", "finished_at", "error_message", "log_path", "stats", "lease_token", "lease_expires_at", "updated_at"])

        if job.analysis_batch_id:
            batch = job.analysis_batch
            batch.status = AnalysisBatchStatus.FAILED
            batch.error_message = error_message
            batch.finished_at = timezone.now()
            batch.save(update_fields=["status", "error_message", "finished_at", "updated_at"])
            batch.jobs.exclude(pk=job.pk).filter(status=ProcessingStatus.QUEUED).update(
                status=ProcessingStatus.FAILED,
                error_message=f"Analysis batch stopped because job {job.id} failed.",
                finished_at=timezone.now(),
                updated_at=timezone.now(),
            )
            recompute_experiment_and_project_status(
                batch.experiment,
                payload={"analysis_batch_id": batch.id, "failed_job_id": job.id},
            )
        elif is_spectra_conversion_job(job):
            batch_ids = set()
            for dependent in ProcessingJob.objects.filter(
                analysis_batch__isnull=False,
                status=ProcessingStatus.QUEUED,
            ).only("analysis_batch_id", "metadata"):
                dependencies = (dependent.metadata or {}).get("depends_on_job_ids") or []
                if job.id in dependencies or str(job.id) in {str(value) for value in dependencies}:
                    batch_ids.add(dependent.analysis_batch_id)
            for batch in AnalysisBatch.objects.filter(id__in=batch_ids):
                batch.status = AnalysisBatchStatus.FAILED
                batch.error_message = f"Required spectra conversion job {job.id} failed: {error_message}"
                batch.finished_at = timezone.now()
                batch.save(update_fields=["status", "error_message", "finished_at", "updated_at"])
                batch.jobs.filter(status=ProcessingStatus.QUEUED).update(
                    status=ProcessingStatus.FAILED,
                    error_message=f"Analysis batch stopped because prerequisite conversion job {job.id} failed.",
                    finished_at=timezone.now(),
                    updated_at=timezone.now(),
                )
                recompute_experiment_and_project_status(
                    batch.experiment,
                    payload={"analysis_batch_id": batch.id, "failed_conversion_job_id": job.id},
                )

        node.status = (
            ProcessingNodeStatus.ERROR if _boolish(request.data.get("node_error")) else ProcessingNodeStatus.IDLE
        )
        node.last_heartbeat_at = timezone.now()
        node.save(update_fields=["status", "last_heartbeat_at", "updated_at"])
        return Response(ProcessingJobSerializer(job).data, status=status.HTTP_200_OK)


class ProcessingJobLiveLogView(ProcessingJobStartView):
    max_chunk_bytes = 48 * 1024
    max_log_characters = 250_000

    def post(self, request, pk):
        job = self._get_job(pk)
        node = self._resolve_assigned_node(request, job)
        if job.status not in {ProcessingStatus.ASSIGNED, ProcessingStatus.RUNNING}:
            raise ValidationError({"status": "Only assigned or running processor jobs can upload live logs."})

        content = str(request.data.get("content") or "").replace("\x00", "")
        try:
            sequence = int(request.data.get("sequence"))
        except (TypeError, ValueError) as exc:
            raise ValidationError({"sequence": "A positive log sequence is required."}) from exc
        if sequence < 1:
            raise ValidationError({"sequence": "A positive log sequence is required."})
        if len(content.encode("utf-8")) > self.max_chunk_bytes:
            raise ValidationError({"content": f"Live log chunks must be no larger than {self.max_chunk_bytes} bytes."})

        if content and sequence > job.live_log_sequence:
            job.live_log = f"{job.live_log}{content}"[-self.max_log_characters :]
            job.live_log_sequence = sequence
            job.live_log_updated_at = timezone.now()
            job.save(update_fields=["live_log", "live_log_sequence", "live_log_updated_at", "updated_at"])
        node.last_heartbeat_at = timezone.now()
        node.save(update_fields=["last_heartbeat_at", "updated_at"])
        return Response({"job_id": job.id, "sequence": job.live_log_sequence}, status=status.HTTP_200_OK)


class AuthenticatedModelViewSet(viewsets.ModelViewSet):
    permission_classes = (RoleScopedWritePermission,)
    filter_backends = (filters.SearchFilter, filters.OrderingFilter)
    pagination_class = OptionalPageNumberPagination
    search_fields = ()
    ordering_fields = ("id", "created_at", "updated_at")
    ordering = ("id",)
    scope_lab_lookup = None
    scope_project_lookup = None
    write_scope_project_path = None
    write_scope_lab_path = None
    write_scope_facility_path = None
    write_requires_admin = False

    def get_queryset(self):
        base_queryset = super().get_queryset()
        user = self.request.user

        if is_admin(user):
            return base_queryset

        if self.scope_project_lookup:
            if is_portfolio_reviewer(user) and self.request.method in permissions.SAFE_METHODS:
                return base_queryset
            project_ids = accessible_project_ids(user)
            if not project_ids:
                return base_queryset.none()
            if self.scope_project_lookup == "__self__":
                return base_queryset.filter(pk__in=project_ids)
            return base_queryset.filter(**{f"{self.scope_project_lookup}__id__in": project_ids}).distinct()

        if self.scope_lab_lookup is None:
            return base_queryset

        lab_ids = active_lab_ids(user)
        if not lab_ids:
            return base_queryset.none()

        return base_queryset.filter(**{f"{self.scope_lab_lookup}__in": lab_ids}).distinct()

    def perform_create(self, serializer):
        self._enforce_write_scope(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._enforce_write_scope(serializer)
        serializer.save()

    def perform_destroy(self, instance):
        if self.scope_project_lookup and not is_admin(self.request.user):
            project = self._project_for_instance(instance)
            if project is None or project.owner_id != self.request.user.pk:
                raise PermissionDenied("Shared project access is read-only.")
        instance.delete()

    def _enforce_write_scope(self, serializer):
        user = self.request.user
        if is_admin(user):
            return

        if self.scope_project_lookup:
            if serializer is None or serializer.instance is not None:
                project = self._project_for_instance(serializer.instance if serializer else None)
            else:
                project_id = self._resolve_scope_pk(serializer, self.write_scope_project_path) if self.write_scope_project_path else None
                project = Project.objects.filter(pk=project_id).first() if project_id else None
            if project is None or project.owner_id != user.pk:
                raise PermissionDenied("Only the project owner can change project data or sharing.")
            return
        if serializer is None:
            return

        lab_ids = set(active_lab_ids(user))
        if not lab_ids:
            raise PermissionDenied("You are not a member of any active lab.")

        if self.write_scope_lab_path:
            target_lab_id = self._resolve_scope_pk(serializer, self.write_scope_lab_path)
            if target_lab_id is None or target_lab_id not in lab_ids:
                raise PermissionDenied("This write targets a lab outside your membership scope.")

        if self.write_scope_facility_path:
            target_facility_id = self._resolve_scope_pk(serializer, self.write_scope_facility_path)
            if target_facility_id is None:
                raise PermissionDenied("Could not resolve target facility for this write.")
            has_facility_access = Lab.objects.filter(
                id__in=lab_ids,
                facility_id=target_facility_id,
                active=True,
            ).exists()
            if not has_facility_access:
                raise PermissionDenied("This write targets a facility outside your membership scope.")

    def _resolve_scope_pk(self, serializer, field_path):
        parts = field_path.split(".")
        current_obj = serializer.instance
        current_data = serializer.validated_data

        value = None
        for part in parts:
            if isinstance(current_data, dict) and part in current_data:
                value = current_data[part]
            elif current_obj is not None:
                value = getattr(current_obj, part, None)
            else:
                value = None

            if value is None:
                return None

            current_obj = value if hasattr(value, "__dict__") else None
            current_data = value if isinstance(value, dict) else None

        if hasattr(value, "pk"):
            return value.pk
        if isinstance(value, int):
            return value
        return None

    def _project_for_instance(self, instance):
        if instance is None:
            return None
        if self.scope_project_lookup == "__self__":
            return instance
        current = instance
        path = self.write_scope_project_path or ""
        if not path:
            return None
        for part in path.split("."):
            current = getattr(current, part, None)
            if current is None:
                return None
        return current if isinstance(current, Project) else None


class AnalysisPresetViewSet(AuthenticatedModelViewSet):
    queryset = AnalysisPreset.objects.all()
    serializer_class = AnalysisPresetSerializer
    write_requires_admin = True
    search_fields = ("code", "name", "analysis_type", "description")
    ordering_fields = ("name", "code", "analysis_type", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        active = self.request.query_params.get("active")
        if active in {"1", "true", "True"}:
            queryset = queryset.filter(active=True)
        return queryset


def _can_manage_project_diann(user, project):
    return bool(
        is_admin(user)
        or project.owner_id == user.pk
        or project.lab_id in set(active_lab_ids(user))
    )


def _sync_project_acquisition_routes(project, agent):
    """Keep one worklist-scoped watcher route per project worklist on its selected MS computer."""
    worklists = AcquisitionWorklist.objects.filter(experiment__project=project).select_related("experiment")
    route_ids = []
    for worklist in worklists:
        if not worklist.entries.filter(is_active=True).exists():
            continue
        route_name = f"{slugify(project.code)[:80] or 'project'}-worklist-{worklist.pk}"
        spool_folder = f"project-{project.pk}/worklist-{worklist.pk}"
        route, _created = AcquisitionRoute.objects.update_or_create(
            agent=agent,
            name=route_name,
            defaults={
                "project": project,
                "source_prefix": "",
                "spool_folder": spool_folder,
                "mode": AcquisitionRouteMode.WORKLIST,
                "worklist": worklist,
                "experiment": worklist.experiment,
                "processing_pipeline_id": (worklist.metadata or {}).get("processing_pipeline_id"),
                "status": AcquisitionRouteStatus.ACTIVE,
                "metadata": {"assigned_from_project": True},
            },
        )
        route_ids.append(route.pk)
    AcquisitionRoute.objects.filter(project=project, status=AcquisitionRouteStatus.ACTIVE).exclude(agent=agent).update(
        status=AcquisitionRouteStatus.PAUSED
    )
    return list(AcquisitionRoute.objects.filter(pk__in=route_ids).select_related("agent", "project", "worklist", "experiment"))


class DiannPresetViewSet(AuthenticatedModelViewSet):
    queryset = DiannPreset.objects.select_related("project", "created_by")
    serializer_class = DiannPresetSerializer
    search_fields = ("name", "description")
    ordering_fields = ("name", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        if not is_admin(self.request.user):
            project_ids = accessible_project_ids(self.request.user)
            queryset = queryset.filter(Q(project__isnull=True) | Q(project_id__in=project_ids))
        project_id = self.request.query_params.get("project")
        if project_id:
            queryset = queryset.filter(Q(project__isnull=True) | Q(project_id=project_id))
        active = self.request.query_params.get("active")
        if active in {"1", "true", "True"}:
            queryset = queryset.filter(active=True)
        return queryset

    def perform_create(self, serializer):
        project = serializer.validated_data.get("project")
        if project is None and not is_admin(self.request.user):
            raise PermissionDenied("Only admins can create shared DIA-NN base presets.")
        if project is not None and not _can_manage_project_diann(self.request.user, project):
            raise PermissionDenied("Only a member of the project lab can create project DIA-NN presets.")
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        project = serializer.instance.project
        if (project is None and not is_admin(self.request.user)) or (
            project is not None and not _can_manage_project_diann(self.request.user, project)
        ):
            raise PermissionDenied("Only admins can edit shared presets; project presets require project lab membership.")
        serializer.save()

    def perform_destroy(self, instance):
        project = instance.project
        if (project is None and not is_admin(self.request.user)) or (
            project is not None and not _can_manage_project_diann(self.request.user, project)
        ):
            raise PermissionDenied("Only admins can remove shared presets; project presets require project lab membership.")
        instance.delete()


class SampleManifestViewSet(AuthenticatedModelViewSet):
    queryset = SampleManifest.objects.select_related("experiment", "experiment__project", "analysis_preset", "uploaded_by")
    serializer_class = SampleManifestSerializer
    scope_lab_lookup = "experiment__project__lab_id"
    scope_project_lookup = "experiment__project"
    write_scope_project_path = "experiment.project"
    write_scope_lab_path = "experiment.project.lab"
    search_fields = ("name", "source_filename", "experiment__name", "experiment__project__code")
    ordering_fields = ("name", "status", "created_at", "updated_at")

    def create(self, request, *args, **kwargs):
        experiment_id = request.data.get("experiment")
        rows = request.data.get("rows") or []
        if not experiment_id:
            raise ValidationError({"experiment": "Experiment is required."})
        if not isinstance(rows, list) or not rows:
            raise ValidationError({"rows": "At least one manifest row is required."})
        experiment = get_object_or_404(Experiment.objects.select_related("project__lab"), pk=experiment_id)
        if not is_admin(request.user) and (
            experiment.project_id not in set(accessible_project_ids(request.user))
            or experiment.project.owner_id != request.user.pk
        ):
            raise PermissionDenied("Only the project owner can create project manifests.")
        preset = None
        preset_id = request.data.get("analysis_preset")
        if preset_id:
            preset = get_object_or_404(AnalysisPreset, pk=preset_id, active=True)
        seen_filenames = set()
        with transaction.atomic():
            manifest = SampleManifest.objects.create(
                experiment=experiment,
                analysis_preset=preset,
                uploaded_by=request.user,
                name=str(request.data.get("name") or "Sample manifest"),
                source_filename=str(request.data.get("source_filename") or ""),
                status=IntakeRecordStatus.READY,
                metadata=_ensure_dict(request.data.get("metadata"), field_name="metadata"),
            )
            worklist = AcquisitionWorklist.objects.create(
                experiment=experiment,
                name=f"Manifest: {manifest.name}",
                status=WorklistStatus.READY,
                generated_by=request.user,
                metadata={"manifest_id": manifest.id, "analysis_preset": preset.code if preset else ""},
            )
            for row_number, row in enumerate(rows, start=1):
                if not isinstance(row, dict):
                    raise ValidationError({"rows": f"Row {row_number} must be an object."})
                sample_name = str(row.get("sample_name") or row.get("sample") or "").strip()
                expected_filename = PurePath(str(row.get("expected_filename") or row.get("filename") or "")).name
                if not sample_name or not expected_filename:
                    raise ValidationError({"rows": f"Row {row_number} requires sample_name and expected_filename."})
                if expected_filename.lower() in seen_filenames:
                    raise ValidationError({"rows": f"Duplicate expected_filename at row {row_number}."})
                seen_filenames.add(expected_filename.lower())
                sample, _created = Sample.objects.get_or_create(
                    experiment=experiment,
                    name=sample_name,
                    defaults={
                        "external_id": str(row.get("external_id") or ""),
                        "submitted_by": request.user,
                        "metadata": {"condition": str(row.get("condition") or ""), "batch": str(row.get("batch") or "")},
                    },
                )
                run_name = str(row.get("run_name") or PurePath(expected_filename).stem)
                run, _created = Run.objects.get_or_create(
                    sample=sample,
                    run_name=run_name,
                    defaults={"expected_filename": expected_filename, "file_role": RunFileRole.SAMPLE},
                )
                run.expected_filename = expected_filename
                run.metadata = {**(run.metadata or {}), "manifest_id": manifest.id, "condition": str(row.get("condition") or ""), "batch": str(row.get("batch") or "")}
                run.save(update_fields=["expected_filename", "metadata", "updated_at"])
                WorklistEntry.objects.create(
                    worklist=worklist,
                    run=run,
                    position=row_number,
                    expected_filename=expected_filename,
                    metadata={"manifest_id": manifest.id, "external_id": str(row.get("external_id") or "")},
                )
                SampleManifestRow.objects.create(
                    manifest=manifest,
                    row_number=row_number,
                    sample_name=sample_name,
                    external_id=str(row.get("external_id") or ""),
                    expected_filename=expected_filename,
                    condition=str(row.get("condition") or ""),
                    replicate=str(row.get("replicate") or ""),
                    batch=str(row.get("batch") or ""),
                    method_version=str(row.get("method_version") or ""),
                    metadata=_ensure_dict(row.get("metadata"), field_name=f"rows[{row_number}].metadata"),
                    matched_run=run,
                )
            manifest.metadata = {**(manifest.metadata or {}), "worklist_id": worklist.id, "row_count": len(rows)}
            manifest.save(update_fields=["metadata", "updated_at"])
            record_pipeline_event(
                event_type=PipelineEventType.SETTINGS_UPDATED,
                project=experiment.project,
                experiment=experiment,
                actor=request.user,
                message="Sample manifest created and runs planned.",
                payload={"manifest_id": manifest.id, "worklist_id": worklist.id, "row_count": len(rows)},
            )
        return Response(self.get_serializer(manifest).data, status=status.HTTP_201_CREATED)


class FileMatchExceptionViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = (permissions.IsAuthenticated,)
    queryset = FileMatchException.objects.select_related(
        "raw_file", "project", "experiment", "resolved_run", "resolved_by"
    )
    serializer_class = FileMatchExceptionSerializer
    pagination_class = OptionalPageNumberPagination
    filter_backends = (filters.SearchFilter, filters.OrderingFilter)
    search_fields = ("raw_file__filename", "raw_file__source_path", "reason", "project__code")
    ordering_fields = ("status", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        if not is_admin(self.request.user):
            project_ids = accessible_project_ids(self.request.user)
            queryset = queryset.filter(
                Q(project_id__in=project_ids)
                | Q(raw_file__run__sample__experiment__project_id__in=project_ids)
            ).distinct()
        project = self.request.query_params.get("project")
        experiment = self.request.query_params.get("experiment")
        status_filter = self.request.query_params.get("status")
        if project:
            queryset = queryset.filter(project_id=project)
        if experiment:
            queryset = queryset.filter(experiment_id=experiment)
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        return queryset

    @action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        exception = self.get_object()
        run = get_object_or_404(Run.objects.select_related("sample__experiment__project"), pk=request.data.get("run"))
        if not is_admin(request.user) and (
            run.sample.experiment.project.owner_id != request.user.pk
            or exception.project_id not in set(accessible_project_ids(request.user))
        ):
            raise PermissionDenied("Only the project owner can resolve file matches.")
        diann_validation_errors = _validate_diann_pipeline_for_run(run)
        if diann_validation_errors:
            raise ValidationError({"diann_settings": diann_validation_errors})
        raw_file = exception.raw_file
        raw_file.run = run
        raw_file.match_confidence = 1.0
        raw_file.metadata = {**(raw_file.metadata or {}), "matched_run_id": run.id, "match_source": "exception_resolution"}
        raw_file.save(update_fields=["run", "match_confidence", "metadata", "updated_at"])
        exception.project = run.sample.experiment.project
        exception.experiment = run.sample.experiment
        exception.resolved_run = run
        exception.resolved_by = request.user
        exception.resolution_note = str(request.data.get("resolution_note") or "")
        exception.status = MatchExceptionStatus.RESOLVED
        exception.save(update_fields=["project", "experiment", "resolved_run", "resolved_by", "resolution_note", "status", "updated_at"])
        record_pipeline_event(
            event_type=PipelineEventType.FILE_MATCHED,
            project=run.sample.experiment.project,
            experiment=run.sample.experiment,
            run=run,
            raw_file=raw_file,
            actor=request.user,
            message="Raw file matched from the exception queue.",
            payload={"exception_id": exception.id},
        )
        processing_job = _queue_processing_job_for_raw_file(raw_file)
        _queue_spectra_conversion_job_for_raw_file(raw_file, processing_job=processing_job)
        update_worklist_status_for_run(run)
        return Response(self.get_serializer(exception).data)


class QcApiMixin:
    pass_relative_error = 0.20
    warning_relative_error = 0.50

    def scoped_worklists(self):
        queryset = AcquisitionWorklist.objects.select_related("experiment", "experiment__project").prefetch_related(
            Prefetch(
                "entries",
                queryset=WorklistEntry.objects.select_related("run", "run__sample").order_by("position"),
            )
        )

        if not is_admin(self.request.user):
            project_ids = accessible_project_ids(self.request.user)
            if not project_ids:
                return queryset.none()
            queryset = queryset.filter(experiment__project_id__in=project_ids)

        project_filter = self.request.query_params.get("project")
        if project_filter:
            queryset = queryset.filter(experiment__project_id=project_filter)

        experiment_filter = self.request.query_params.get("experiment")
        if experiment_filter:
            queryset = queryset.filter(experiment_id=experiment_filter)

        worklist_filter = self.request.query_params.get("worklist")
        if worklist_filter:
            queryset = queryset.filter(id=worklist_filter)

        return queryset.order_by("experiment__project__code", "name")

    def requested_standard(self):
        raw = (self.request.query_params.get("standard") or self.request.query_params.get("program") or "").strip()
        if not raw:
            return None
        queryset = QcStandard.objects.filter(active=True)
        standard = queryset.filter(pk=raw).first() if raw.isdecimal() else queryset.filter(code=raw.lower()).order_by("-version").first()
        if standard is None:
            raise ValidationError({"standard": f"No active QC standard matches '{raw}'."})
        return standard

    def qc_date_bounds(self):
        start = self.request.query_params.get("start") or self.request.query_params.get("date_from")
        end = self.request.query_params.get("end") or self.request.query_params.get("date_to")

        def parse(value, end_of_day=False):
            if not value:
                return None
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = timezone.make_aware(parsed)
                return parsed
            except ValueError:
                raise ValidationError({"date": "Use ISO-8601 dates or datetimes for start and end."}) from None

        start_value = parse(start)
        end_value = parse(end, end_of_day=True)
        if end_value and len(str(end)) == 10:
            end_value = end_value.replace(hour=23, minute=59, second=59, microsecond=999999)
        if start_value and end_value and start_value > end_value:
            raise ValidationError({"date": "The start date must be before the end date."})
        return start_value, end_value

    def qc_matches_filters(self, *, machine_key=None, project_id=None, run_ids=(), completed_at=None):
        machine_filter = self.request.query_params.get("machine") or self.request.query_params.get("instrument")
        project_filter = self.request.query_params.get("project")
        run_filter = self.request.query_params.get("run")
        start, end = self.qc_date_bounds()
        if machine_filter and machine_key != machine_filter:
            return False
        if project_filter and str(project_id) != str(project_filter):
            return False
        if run_filter and str(run_filter) not in {str(value) for value in run_ids}:
            return False
        if start and (not completed_at or completed_at < start):
            return False
        if end and (not completed_at or completed_at > end):
            return False
        return True

    def build_response(self):
        self.standard = self.requested_standard()
        if self.standard is None:
            return self.empty_payload()
        criteria = self.standard.acceptance_criteria or {}
        self.pass_relative_error = float(criteria.get("pass_relative_error", 0.20))
        self.warning_relative_error = float(criteria.get("warning_relative_error", 0.50))
        if self.standard.analysis_type == "hye_ratio":
            return self.hye_payload()
        if self.standard.analysis_type == "skyline_prtc":
            return self.prtc_payload()
        return self.generic_standard_payload()

    def empty_payload(self):
        message = "No QC standards are configured. Ask an administrator to add a standard."
        return {
            "overview": {
                "program": "",
                "configured": False,
                "qc_injection_count": 0,
                "complete_pair_count": 0,
                "out_of_spec_pair_count": 0,
                "missing_raw_file_count": 0,
                "latest_completed_at": None,
                "pair_status_counts": [],
                "empty_message": message,
            },
            "details": {
                "program": "",
                "configured": False,
                "thresholds": {},
                "empty_message": message,
                "pairs": [],
                "runs": [],
            },
        }

    def standard_entries(self):
        entries = []
        for worklist in self.scoped_worklists():
            entries.extend(
                entry
                for entry in worklist.entries.all()
                if entry.qc_standard_id == self.standard.id
                or (self.standard.code == "hye" and (
                    entry.file_role == RunFileRole.HYE
                    or entry.qc_program == QcProgram.HYE
                    or entry.run.sample.name in {"HYE-A", "HYE-B"}
                ))
                or (self.standard.code == "prtc" and (entry.file_role == RunFileRole.PRTC or entry.qc_program == QcProgram.PRTC))
                or (self.standard.code == "pq500" and (entry.file_role == RunFileRole.PQ500 or entry.qc_program == QcProgram.PQ500))
            )
        return entries

    def is_standard_entry(self, entry):
        if entry.qc_standard_id == self.standard.id:
            return True
        legacy = {
            "hye": (RunFileRole.HYE, QcProgram.HYE),
            "prtc": (RunFileRole.PRTC, QcProgram.PRTC),
            "pq500": (RunFileRole.PQ500, QcProgram.PQ500),
        }.get(self.standard.code)
        if self.standard.code == "hye" and entry.run.sample.name in {"HYE-A", "HYE-B"}:
            return True
        return bool(legacy and (entry.file_role == legacy[0] or entry.qc_program == legacy[1]))

    def generic_standard_payload(self):
        entries = self.standard_entries()
        raw_files = {}
        raw_queryset = (
            RawFile.objects.filter(run_id__in=[entry.run_id for entry in entries])
            .select_related("run")
            .order_by("run_id", "-imported_at", "filename")
        )
        for raw in raw_queryset:
            raw_files.setdefault(raw.run_id, raw)
        filtered_entries = []
        for entry in entries:
            raw_file = raw_files.get(entry.run_id)
            machine = _machine_identity_for_run(entry.run)
            completed_at = raw_file.imported_at if raw_file else None
            if self.qc_matches_filters(
                machine_key=machine["machine_key"],
                project_id=entry.worklist.experiment.project_id,
                run_ids=(entry.run_id,),
                completed_at=completed_at,
            ):
                filtered_entries.append((entry, raw_file, machine, completed_at))

        imported = [(entry, raw_file, machine, completed_at) for entry, raw_file, machine, completed_at in filtered_entries if raw_file]
        latest = max((completed_at for _, _, _, completed_at in imported if completed_at), default=None)
        configured = bool(entries)
        empty_message = "" if configured else f"Tag {self.standard.name} in a worklist to begin tracking this standard."
        runs = [
            {
                "run_id": entry.run_id,
                "run_name": entry.run.run_name,
                "filename": raw_file.filename if raw_file else entry.expected_filename,
                "status": entry.run.status,
                "imported_at": completed_at.isoformat() if completed_at else None,
                "machine_key": machine["machine_key"],
                "machine_label": machine["machine_label"],
                "project_id": entry.worklist.experiment.project_id,
                "project_code": entry.worklist.experiment.project.code,
            }
            for entry, raw_file, machine, completed_at in filtered_entries
        ]
        imported_count = sum(1 for _, raw_file, _, _ in filtered_entries if raw_file)
        program = self.standard.code
        return {
            "overview": {
                "program": program,
                "configured": configured,
                "qc_injection_count": len(filtered_entries),
                "complete_pair_count": imported_count,
                "out_of_spec_pair_count": 0,
                "missing_raw_file_count": sum(1 for _, raw_file, _, _ in filtered_entries if raw_file is None),
                "latest_completed_at": latest,
                "pair_status_counts": [],
                "empty_message": empty_message,
            },
            "details": {
                "program": program,
                "configured": configured,
                "thresholds": {},
                "empty_message": empty_message if not configured else f"{self.standard.name} injections are tracked. Configure a processing adapter to calculate peptide-level QC metrics.",
                "pairs": [],
                "runs": runs,
                "standard": self.standard.snapshot(),
            },
        }

    def prtc_payload(self):
        entries = self.standard_entries()
        run_ids = [entry.run_id for entry in entries if entry.run_id]
        jobs_queryset = ProcessingJob.objects.filter(
            run_id__in=run_ids,
            status=ProcessingStatus.COMPLETE,
        )
        deployment_setting = _deployment_setting()
        if deployment_setting and deployment_setting.prtc_skyline_pipeline_id:
            jobs_queryset = jobs_queryset.filter(pipeline_id=deployment_setting.prtc_skyline_pipeline_id)
        else:
            jobs_queryset = jobs_queryset.filter(
                Q(metadata__qc_standard_adapter="skyline_prtc")
                | Q(pipeline__parameters__adapter="skyline")
            )
        jobs = list(
            jobs_queryset
            .select_related("run", "raw_file", "pipeline")
            .order_by("-finished_at", "-id")
        )
        configured = bool(entries)
        empty_message = "" if configured else f"Tag {self.standard.name} injections in a worklist to begin QC monitoring."
        runs = []
        status_counts = {}
        for job in jobs:
            machine = _machine_identity_for_run(job.run)
            if not self.qc_matches_filters(
                machine_key=machine["machine_key"],
                project_id=job.run.sample.experiment.project_id,
                run_ids=(job.run_id,),
                completed_at=job.finished_at,
            ):
                continue
            stats = job.stats or {}
            status_value = str(stats.get("status") or stats.get("skyline_prtc", {}).get("status") or "unknown")
            status_counts[status_value] = status_counts.get(status_value, 0) + 1
            runs.append(
                {
                    "job_id": job.id,
                    "run_id": job.run_id,
                    "run_name": job.run.run_name,
                    "filename": job.raw_file.filename,
                    "status": status_value,
                    "expected_peptide_count": _numeric_stat(stats, "expected_peptide_count"),
                    "detected_peptide_count": _numeric_stat(stats, "detected_peptide_count"),
                    "missing_peptide_count": _numeric_stat(stats, "missing_peptide_count"),
                    "out_of_tolerance_peptide_count": _numeric_stat(stats, "out_of_tolerance_peptide_count"),
                    "total_area": _float_stat(stats, "total_area"),
                    "mean_rt_shift_seconds": _float_stat(stats, "mean_rt_shift_seconds"),
                    "max_abs_rt_shift_seconds": _float_stat(stats, "max_abs_rt_shift_seconds"),
                    "missing_peptides": stats.get("missing_peptides") or [],
                    "out_of_tolerance_peptides": stats.get("out_of_tolerance_peptides") or [],
                    "finished_at": job.finished_at.isoformat() if job.finished_at else None,
                    "machine_key": machine["machine_key"],
                    "machine_label": machine["machine_label"],
                    "project_id": job.run.sample.experiment.project_id,
                    "project_code": job.run.sample.experiment.project.code,
                }
            )
        missing_raw_count = max(0, len(entries) - len({job.run_id for job in jobs}))
        return {
            "overview": {
                "program": self.standard.code,
                "configured": configured,
                "qc_injection_count": len(entries),
                "complete_pair_count": len(jobs),
                "out_of_spec_pair_count": sum(count for key, count in status_counts.items() if key not in {"pass"}),
                "missing_raw_file_count": missing_raw_count,
                "latest_completed_at": jobs[0].finished_at.isoformat() if jobs and jobs[0].finished_at else None,
                "pair_status_counts": [
                    {"status": key, "count": count} for key, count in sorted(status_counts.items())
                ],
                "empty_message": empty_message,
            },
            "details": {
                "program": self.standard.code,
                "configured": configured,
                "thresholds": {
                    "pass_relative_error": self.pass_relative_error,
                    "warning_relative_error": self.warning_relative_error,
                },
                "empty_message": empty_message,
                "pairs": [],
                "runs": runs,
                "standard": self.standard.snapshot(),
            },
        }

    def hye_payload(self):
        worklists = list(self.scoped_worklists())
        qc_entries = self.standard_entries()

        run_ids = [entry.run_id for entry in qc_entries]
        raw_files = RawFile.objects.filter(run_id__in=run_ids).select_related("run")
        raw_files_by_run = {}
        for raw_file in raw_files.order_by("run_id", "-imported_at", "filename"):
            raw_files_by_run.setdefault(raw_file.run_id, raw_file)

        complete_jobs_queryset = ProcessingJob.objects.filter(
            run_id__in=run_ids,
            status=ProcessingStatus.COMPLETE,
        ).select_related(
            "run",
            "raw_file",
            "pipeline",
            "run__sample",
            "run__sample__experiment",
            "run__sample__experiment__project",
            "run__configuration",
            "run__configuration__lc_instrument",
            "run__configuration__ms_instrument",
        ).order_by(F("finished_at").desc(nulls_last=True), "-pk")
        matrix_job_ids = set(matrix_artifacts().filter(job__run_id__in=run_ids).values_list("job_id", flat=True))
        complete_jobs = {}
        matrix_jobs = {}
        for job in complete_jobs_queryset:
            if is_spectra_conversion_job(job) or (job.metadata or {}).get("job_kind") == "experiment_rollup":
                continue
            # Prefer the dedicated HYE matrix result when DIA-NN matrix artifacts
            # are available. Completed DIA-NN jobs without those artifacts can
            # still use their imported ProteinQuant rows, which keeps older and
            # demo results visible while matrix processing is unavailable.
            if job.pk in matrix_job_ids:
                matrix_jobs.setdefault(job.run_id, job)
            else:
                complete_jobs.setdefault(job.run_id, job)
        matrix_job_ids = [job.pk for job in matrix_jobs.values()]
        matrix_results = {
            (row.a_job_id, row.b_job_id, row.a_finished_at, row.b_finished_at): row
            for row in HyeMatrixResult.objects.filter(a_job_id__in=matrix_job_ids, b_job_id__in=matrix_job_ids)
        }
        quant_job_ids = [job.id for run_id, job in complete_jobs.items() if run_id not in matrix_jobs]
        quants = ProteinQuant.objects.filter(job_id__in=quant_job_ids).select_related("protein")
        quant_map = {}
        protein_entities_by_job = {}
        for quant in quants:
            organisms = quant_map.setdefault(quant.job_id, {})
            accessions = organisms.setdefault(quant.protein.organism, {})
            accessions[quant.protein.accession] = quant.value
            if quant.value > 0:
                protein_entities_by_job.setdefault(quant.job_id, set()).add(quant.protein_id)

        peptide_entities_by_job = {}
        for quant in PeptideQuant.objects.filter(job_id__in=quant_job_ids, value__gt=0).select_related("peptide"):
            # Desktop/HYE counts stripped peptide sequences, so collapse modified/charge variants.
            peptide_entities_by_job.setdefault(quant.job_id, set()).add(quant.peptide.sequence)

        pairs = []
        protein_ratio_boxes = []
        entity_count_series = []
        target_profiles = {}
        status_counts = {}
        complete_pair_count = 0
        out_of_spec_pair_count = 0
        machine_map: dict[str, dict] = {}

        for worklist in worklists:
            target_profile = (worklist.metadata or {}).get("hye_target_profile") or hye_target_profile_snapshot()
            configured_targets = self.standard.acceptance_criteria.get("targets") or self.standard.acceptance_criteria.get("organism_targets")
            if configured_targets:
                target_profile = {"id": self.standard.id, "name": self.standard.name, "version": self.standard.version, "targets": configured_targets}
            profile_key = f"{target_profile.get('name', 'HYE Standard')}:{target_profile.get('version', '1.0')}"
            target_profiles[profile_key] = target_profile
            targets = target_profile.get("targets") or DEFAULT_HYE_TARGETS
            worklist_entries = [entry for entry in worklist.entries.all() if self.is_standard_entry(entry)]
            for (_, label), members in group_worklist_pairs(worklist_entries).items():
                a_entries = members.get("HYE-A", [])
                b_entries = members.get("HYE-B", [])
                a_entry = a_entries[0] if len(a_entries) == 1 else None
                b_entry = b_entries[0] if len(b_entries) == 1 else None
                valid_pair = is_complete_pair(members)
                a_run_id = a_entry.run_id if a_entry else None
                b_run_id = b_entry.run_id if b_entry else None
                use_matrices = a_run_id in matrix_jobs or b_run_id in matrix_jobs
                jobs = matrix_jobs if use_matrices else complete_jobs
                a_job = jobs.get(a_run_id) if valid_pair else None
                b_job = jobs.get(b_run_id) if valid_pair else None
                matrix_result = {}
                saved_matrix_result = None
                if use_matrices and a_job and b_job:
                    saved_matrix_result = matrix_results.get((a_job.id, b_job.id, a_job.finished_at, b_job.finished_at))
                    matrix_result = saved_matrix_result.result if saved_matrix_result else {}
                    if saved_matrix_result and saved_matrix_result.target_profile_snapshot:
                        target_profile = saved_matrix_result.target_profile_snapshot
                        targets = target_profile.get("targets") or targets
                saved_criteria = (saved_matrix_result.qc_standard_snapshot or {}).get("acceptance_criteria", {}) if saved_matrix_result else {}
                pair_pass_tolerance = float(saved_criteria.get("pass_relative_error", self.pass_relative_error))
                pair_warning_tolerance = float(saved_criteria.get("warning_relative_error", self.warning_relative_error))
                matrix_ratios = matrix_result.get("log2_ratios", {})
                a_machine = _machine_identity_for_run(a_entry.run if a_entry else None)
                b_machine = _machine_identity_for_run(b_entry.run if b_entry else None)
                if a_machine["machine_key"] == b_machine["machine_key"]:
                    machine_key = a_machine["machine_key"]
                    machine_label = a_machine["machine_label"]
                else:
                    machine_key = f"mixed:{a_machine['machine_key']}|{b_machine['machine_key']}"
                    machine_label = f"{a_machine['machine_label']} / {b_machine['machine_label']}"
                completed_at = max(
                    [dt for dt in [getattr(a_job, "finished_at", None), getattr(b_job, "finished_at", None)] if dt],
                    default=None,
                )

                organism_rows = []
                pair_state = "incomplete" if not valid_pair or (use_matrices and not matrix_result) else "pass"
                pair_complete = bool(matrix_result) if use_matrices else bool(a_job and b_job)
                shared_total_n = 0

                for organism, target in targets.items():
                    if use_matrices:
                        median_a = median_b = None
                        observed_ratio = matrix_result.get("median_b_over_a", {}).get(organism)
                        shared_n = len(matrix_ratios.get(organism, []))
                    else:
                        a_values = quant_map.get(getattr(a_job, "id", None), {}).get(organism, {})
                        b_values = quant_map.get(getattr(b_job, "id", None), {}).get(organism, {})
                        shared_accessions = sorted(set(a_values).intersection(b_values))
                        a_log2 = [
                            math.log2(a_values[accession]) for accession in shared_accessions if a_values[accession] > 0
                        ]
                        b_log2 = [
                            math.log2(b_values[accession]) for accession in shared_accessions if b_values[accession] > 0
                        ]
                        median_a = round(median(a_log2), 2) if a_log2 else None
                        median_b = round(median(b_log2), 2) if b_log2 else None
                        observed_ratio = (
                            round(2 ** (median_b - median_a), 2)
                            if median_a is not None and median_b is not None
                            else None
                        )
                        shared_n = len(shared_accessions)
                    ideal_ratio = round(target["b"] / target["a"], 2)
                    deviation = (
                        round(abs(observed_ratio - ideal_ratio) / ideal_ratio, 2)
                        if observed_ratio is not None and ideal_ratio
                        else None
                    )
                    row_status = "incomplete"
                    if deviation is not None:
                        if deviation <= pair_pass_tolerance:
                            row_status = "pass"
                        elif deviation <= pair_warning_tolerance:
                            row_status = "warning"
                        else:
                            row_status = "failed"
                    elif pair_complete:
                        row_status = "warning"

                    if row_status == "failed":
                        pair_state = "failed"
                    elif row_status in {"warning", "incomplete"} and pair_state != "failed":
                        pair_state = "warning"
                    if observed_ratio is None:
                        pair_complete = False

                    shared_total_n += shared_n
                    organism_rows.append(
                        {
                            "organism": organism,
                            "shared_n": shared_n,
                            "median_log2_a": median_a,
                            "median_log2_b": median_b,
                            "observed_ratio": observed_ratio,
                            "ideal_a": target["a"],
                            "ideal_b": target["b"],
                            "ideal_ratio": ideal_ratio,
                            "relative_error": deviation,
                            "status": row_status,
                        }
                    )

                project = worklist.experiment.project
                score, worst_relative_error = _hye_pair_score(organism_rows)
                health_score, health_status = _hye_health(score, pair_complete)
                if not self.qc_matches_filters(
                    machine_key=machine_key,
                    project_id=project.id,
                    run_ids=(a_entry.run_id if a_entry else None, b_entry.run_id if b_entry else None),
                    completed_at=completed_at,
                ):
                    continue
                if pair_complete:
                    complete_pair_count += 1
                if pair_state != "pass":
                    out_of_spec_pair_count += 1
                status_counts[pair_state] = status_counts.get(pair_state, 0) + 1

                pair_key = f"{worklist.id}:{label}"
                pair_graph_label = f"{worklist.name} · {label}"
                for organism in matrix_ratios if use_matrices else targets:
                    if use_matrices:
                        ratio_values = matrix_ratios[organism]
                    else:
                        a_values = quant_map.get(getattr(a_job, "id", None), {}).get(organism, {})
                        b_values = quant_map.get(getattr(b_job, "id", None), {}).get(organism, {})
                        ratio_values = [
                            math.log2(a_values[accession]) - math.log2(b_values[accession])
                            for accession in set(a_values).intersection(b_values)
                            if a_values[accession] > 0 and b_values[accession] > 0
                        ]
                    box = _hye_boxplot_summary(ratio_values)
                    if box:
                        protein_ratio_boxes.append(
                            {
                                "pair_key": pair_key,
                                "pair_label": pair_graph_label,
                                "organism": organism,
                                **box,
                            }
                        )

                if matrix_result:
                    counts = matrix_result["counts"]
                elif not use_matrices and a_job and b_job:
                    a_proteins = protein_entities_by_job.get(getattr(a_job, "id", None), set())
                    b_proteins = protein_entities_by_job.get(getattr(b_job, "id", None), set())
                    a_peptides = peptide_entities_by_job.get(getattr(a_job, "id", None), set())
                    b_peptides = peptide_entities_by_job.get(getattr(b_job, "id", None), set())
                    counts = {
                        "protein_hyea_count": len(a_proteins),
                        "protein_shared_count": len(a_proteins.intersection(b_proteins)),
                        "protein_hyeb_count": len(b_proteins),
                        "peptide_hyea_count": len(a_peptides),
                        "peptide_shared_count": len(a_peptides.intersection(b_peptides)),
                        "peptide_hyeb_count": len(b_peptides),
                    }
                else:
                    counts = None
                if counts is not None:
                    entity_count_series.append({"pair_key": pair_key, "pair_label": pair_graph_label, **counts})

                a_raw_file = raw_files_by_run.get(a_entry.run_id) if a_entry else None
                b_raw_file = raw_files_by_run.get(b_entry.run_id) if b_entry else None
                pairs.append(
                    {
                        "project_id": project.id,
                        "project_code": project.code,
                        "experiment_id": worklist.experiment_id,
                        "experiment_name": worklist.experiment.name,
                        "worklist_id": worklist.id,
                        "worklist_name": worklist.name,
                        "pair_label": label,
                        "hye_target_profile": target_profile,
                        "qc_standard_snapshot": saved_matrix_result.qc_standard_snapshot if saved_matrix_result else self.standard.snapshot(),
                        "pass_relative_error": pair_pass_tolerance,
                        "warning_relative_error": pair_warning_tolerance,
                        "machine_key": machine_key,
                        "machine_label": machine_label,
                        "a_machine_key": a_machine["machine_key"],
                        "a_machine_label": a_machine["machine_label"],
                        "b_machine_key": b_machine["machine_key"],
                        "b_machine_label": b_machine["machine_label"],
                        "status": pair_state,
                        "shared_total_n": shared_total_n,
                        "completed_at": completed_at,
                        "a_run_id": a_entry.run_id if a_entry else None,
                        "b_run_id": b_entry.run_id if b_entry else None,
                        "a_run_name": a_entry.run.run_name if a_entry else "",
                        "b_run_name": b_entry.run.run_name if b_entry else "",
                        "a_filename": a_job.raw_file.filename if a_job else (a_raw_file.filename if a_raw_file else ""),
                        "b_filename": b_job.raw_file.filename if b_job else (b_raw_file.filename if b_raw_file else ""),
                        "run_reports": [
                            {
                                "mix": mix,
                                "run_id": entry.run_id,
                                "run_name": entry.run.run_name,
                                "run_status": entry.run.status,
                                "job_id": getattr(job, "id", None),
                                "job_status": getattr(job, "status", "not processed"),
                                "filename": job.raw_file.filename if job else (raw_file.filename if raw_file else ""),
                                "machine_label": machine_info["machine_label"],
                                "completed_at": job.finished_at.isoformat() if job and job.finished_at else None,
                                "protein_count": (counts or {}).get(protein_count_key),
                                "peptide_count": (counts or {}).get(peptide_count_key),
                            }
                            for mix, entry, job, raw_file, machine_info, protein_count_key, peptide_count_key in (
                                ("A", a_entry, a_job, a_raw_file, a_machine, "protein_hyea_count", "peptide_hyea_count"),
                                ("B", b_entry, b_job, b_raw_file, b_machine, "protein_hyeb_count", "peptide_hyeb_count"),
                            )
                            if entry
                        ],
                        "score": score,
                        "worst_relative_error": worst_relative_error,
                        "health_score": health_score,
                        "health_status": health_status,
                        "organisms": organism_rows,
                    }
                )

                machine_entry = machine_map.setdefault(
                    machine_key,
                    {
                        "machine_key": machine_key,
                        "machine_label": machine_label,
                        "pair_count": 0,
                        "complete_pair_count": 0,
                        "scores": [],
                        "latest_completed_at": None,
                        "series": [],
                    },
                )
                machine_entry["pair_count"] += 1
                if score is not None:
                    machine_entry["complete_pair_count"] += 1
                    machine_entry["scores"].append(score)
                if completed_at and (
                    not machine_entry["latest_completed_at"] or completed_at > machine_entry["latest_completed_at"]
                ):
                    machine_entry["latest_completed_at"] = completed_at
                machine_entry["series"].append(
                    {
                        "machine_key": machine_key,
                        "machine_label": machine_label,
                        "project_id": project.id,
                        "project_code": project.code,
                        "experiment_id": worklist.experiment_id,
                        "experiment_name": worklist.experiment.name,
                        "qc_standard_snapshot": saved_matrix_result.qc_standard_snapshot if saved_matrix_result else self.standard.snapshot(),
                        "worklist_id": worklist.id,
                        "worklist_name": worklist.name,
                        "pair_label": label,
                        "completed_at": completed_at.isoformat() if completed_at else None,
                        "score": score,
                        "health_score": health_score,
                        "health_status": health_status,
                        "ratio_homo_sapiens": next((row["observed_ratio"] for row in organism_rows if row["organism"] == "Homo sapiens"), None),
                        "ratio_saccharomyces_cerevisiae": next((row["observed_ratio"] for row in organism_rows if row["organism"] == "Saccharomyces cerevisiae"), None),
                        "ratio_escherichia_coli": next((row["observed_ratio"] for row in organism_rows if row["organism"] == "Escherichia coli"), None),
                        "status": pair_state,
                        "pair_count": machine_entry["pair_count"],
                    }
                )

        latest_completed_at = max((pair["completed_at"] for pair in pairs if pair["completed_at"]), default=None)
        missing_raw_file_count = sum(1 for entry in qc_entries if entry.run_id not in raw_files_by_run)

        machine_summaries = []
        machine_series = []
        for machine in sorted(machine_map.values(), key=lambda item: item["machine_label"]):
            scores = machine["scores"]
            mean_score = round(mean(scores), 4) if scores else None
            stddev_score = round(pstdev(scores), 4) if len(scores) > 1 else 0.0 if scores else None
            lower_band = (
                round(mean_score - (2 * stddev_score), 4)
                if mean_score is not None and stddev_score is not None
                else None
            )
            upper_band = (
                round(mean_score + (2 * stddev_score), 4)
                if mean_score is not None and stddev_score is not None
                else None
            )
            machine_summaries.append(
                {
                    "machine_key": machine["machine_key"],
                    "machine_label": machine["machine_label"],
                    "pair_count": machine["pair_count"],
                    "complete_pair_count": machine["complete_pair_count"],
                    "mean_score": mean_score,
                    "stddev_score": stddev_score,
                    "lower_band": lower_band,
                    "upper_band": upper_band,
                    "latest_completed_at": (
                        machine["latest_completed_at"].isoformat() if machine["latest_completed_at"] else None
                    ),
                }
            )
            for point in machine["series"]:
                machine_series.append(
                    {
                        **point,
                        "mean_score": mean_score,
                        "lower_band": lower_band,
                        "upper_band": upper_band,
                        "pair_count": machine["pair_count"],
                    }
                )

        pairs.sort(key=lambda pair: (pair["project_code"], pair["worklist_name"], pair["pair_label"]))
        machine_series.sort(
            key=lambda point: (point["machine_label"], point["completed_at"] or "", point["pair_label"])
        )
        return {
            "overview": {
                "program": self.standard.code,
                "configured": bool(qc_entries),
                "qc_injection_count": len(qc_entries),
                "complete_pair_count": complete_pair_count,
                "out_of_spec_pair_count": out_of_spec_pair_count,
                "missing_raw_file_count": missing_raw_file_count,
                "latest_completed_at": latest_completed_at,
                "pair_status_counts": [
                    {"status": status, "count": count} for status, count in sorted(status_counts.items())
                ],
                "empty_message": "" if pairs else f"Tag {self.standard.name} A/B QC runs in a worklist to begin ratio monitoring.",
            },
            "details": {
                "program": self.standard.code,
                "configured": bool(qc_entries),
                "thresholds": {
                    "pass_relative_error": self.pass_relative_error,
                    "warning_relative_error": self.warning_relative_error,
                },
                "empty_message": "" if pairs else f"Tag {self.standard.name} A/B QC runs in a worklist to begin ratio monitoring.",
                "pairs": pairs,
                "protein_ratio_boxes": protein_ratio_boxes,
                "entity_count_series": entity_count_series,
                "target_profiles": list(target_profiles.values()),
                "machine_summaries": machine_summaries,
                "machine_series": machine_series,
                "standard": self.standard.snapshot(),
            },
        }


class QcOverviewView(QcApiMixin, APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        serializer = QcOverviewSerializer(data=self.build_response()["overview"])
        serializer.is_valid(raise_exception=True)
        return Response(serializer.validated_data)


class QcDetailsView(QcApiMixin, APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        serializer = QcDetailsSerializer(data=self.build_response()["details"])
        serializer.is_valid(raise_exception=True)
        return Response(serializer.validated_data)


class HyeRunHistoryView(APIView):
    """Expose the Desktop/HYE analysis database to the instrument-health view."""

    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        if not is_admin(request.user) and user_role(request.user) != UserRole.PI:
            raise PermissionDenied("Only administrators and PIs can view HYE instrument health.")

        start = request.query_params.get("start", "")
        end = request.query_params.get("end", "")
        time_from = request.query_params.get("time_from", "")
        time_to = request.query_params.get("time_to", "")
        for key, value, pattern in (
            ("start", start, "%Y-%m-%d"), ("end", end, "%Y-%m-%d"),
            ("time_from", time_from, "%H:%M"), ("time_to", time_to, "%H:%M"),
        ):
            if value:
                try:
                    datetime.strptime(value, pattern)
                except ValueError:
                    raise ValidationError({key: f"Use {pattern.replace('%', '')} format."}) from None
        if start and end and start > end:
            raise ValidationError({"date": "The start date must be before the end date."})
        tag = request.query_params.get("tag", "").upper()
        if tag and tag not in {"HYEA", "HYEB"}:
            raise ValidationError({"tag": "Choose HYEA or HYEB."})

        from capabilities.hye.services import get_run_history

        payload = get_run_history(
            start=start, end=end, time_from=time_from, time_to=time_to, tag=tag,
            concentration=request.query_params.get("concentration", ""),
            search=request.query_params.get("search", ""),
        )
        return Response(payload)


class SystemHealthView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    stale_seconds = 75

    def get(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can view system health.")

        now = timezone.now()
        readiness_checks = {
            "healthz": {"ok": True, "status": "green", "label": "Django", "detail": "This authenticated health request reached Django."},
            **readiness_snapshot(),
        }
        ready_ok = all(check["ok"] for key, check in readiness_checks.items() if key != "healthz")
        for key, check in readiness_checks.items():
            if key == "healthz":
                continue
            check["label"] = key.replace("_", " ").title()
            check["status"] = "green" if check["ok"] else "red"
            check["detail"] = check.get("error") or (check.get("path") or "Check passed")
            check["guidance"] = "No action required." if check["ok"] else _readiness_guidance(key, check)
        readiness_checks["readyz"] = {
            "ok": ready_ok,
            "status": "green" if ready_ok else "red",
            "label": "Readiness",
            "detail": "All storage and database checks passed" if ready_ok else "One or more readiness checks failed",
            "guidance": "No action required." if ready_ok else "Use the failing check’s guidance below, then refresh the health page.",
        }

        nodes = list(ProcessingNode.objects.all().order_by("node_type", "name"))
        jobs = ProcessingJob.objects.all()
        raw_files = RawFile.objects.all()
        node_groups = self._node_groups(nodes, now)
        acquisition_agent_group = self._aggregate_groups(node_groups, include_types={"acquisition_agent"})
        processor_group = self._aggregate_groups(node_groups, exclude_types={"acquisition_agent"})
        serialized_node_groups = [self._serialize_group(group) for group in node_groups]
        connected_total = sum(group["connected"] for group in node_groups)
        stale_total = sum(group["stale"] for group in node_groups)
        offline_total = sum(group["offline"] for group in node_groups)
        failed_jobs = jobs.filter(status=ProcessingStatus.FAILED).count()
        active_jobs = jobs.filter(
            status__in=(
                ProcessingStatus.QUEUED,
                ProcessingStatus.ASSIGNED,
                ProcessingStatus.RUNNING,
                ProcessingStatus.RETRYING,
            )
        ).count()
        unmatched_raw_files = raw_files.filter(run__isnull=True).count()
        alerts = []
        if not ready_ok:
            alerts.append(
                {
                    "severity": "critical",
                    "code": "readiness",
                    "title": "Readiness check failed",
                    "detail": "One or more database or storage roots are not healthy.",
                    "route": "/admin/settings",
                    "guidance": "Open Global settings and correct the failed database or storage configuration, then refresh readiness.",
                }
            )
        if offline_total:
            acquisition_agent_offline = any(
                n.node_type.lower() == "acquisition_agent" and _processing_node_health(n, now)[0] == "red"
                for n in nodes
            )
            alerts.append(
                {
                    "severity": "critical",
                    "code": "offline-nodes",
                    "title": "Downed nodes detected",
                    "detail": f"{offline_total} node(s) are marked offline.",
                    "route": "/processing/admin?type=acquisition_agent" if acquisition_agent_offline else "/processing/admin?type=processor",
                    "guidance": (
                        "Check the node process and its last error/logs, API reachability, token, and storage mounts. "
                        "Restart it, then wait for a fresh heartbeat. If it is intentionally retired, deactivate/remove the node record."
                    ),
                }
            )
        if stale_total:
            acquisition_agent_stale = any(
                n.node_type.lower() == "acquisition_agent" and _processing_node_health(n, now)[0] == "yellow"
                for n in nodes
            )
            processor_stale = any(
                n.node_type.lower() != "acquisition_agent" and _processing_node_health(n, now)[0] == "yellow"
                for n in nodes
            )
            alerts.append(
                {
                    "severity": "warning",
                    "code": "stale-nodes",
                    "title": "Stale node heartbeats",
                    "detail": f"{stale_total} node(s) have a delayed heartbeat (older than {self.stale_seconds}s, but not yet red).",
                    "route": "/processing/admin?type=acquisition_agent" if acquisition_agent_stale and not processor_stale else "/processing/admin?type=processor",
                    "guidance": "Yellow clears automatically when the agent posts a heartbeat within 75 seconds. Check its API/network connection, agent process, and system clock; then refresh.",
                }
            )
        if acquisition_agent_group["total"] and acquisition_agent_group["connected"] == 0:
            alerts.append(
                {
                    "severity": "critical" if acquisition_agent_group["offline"] else "warning",
                    "code": "acquisition-agent-disconnected",
                    "title": "Acquisition agent disconnected",
                    "detail": "No acquisition agents are reporting a current heartbeat.",
                    "route": "/processing/admin?type=acquisition_agent",
                    "guidance": "Open acquisition-agent administration and confirm the agent is running, authenticated, and reaching the API. A fresh heartbeat clears this warning.",
                }
            )
        if nodes and not acquisition_agent_group["total"]:
            alerts.append(
                {
                    "severity": "warning",
                    "code": "acquisition-agent-missing",
                    "title": "No acquisition agents registered",
                    "detail": "No acquisition-agent containers or agents have reported yet.",
                    "route": "/processing/admin?type=acquisition_agent",
                    "guidance": (
                        "Register/start an acquisition agent if this instance should monitor acquisitions. "
                        "If acquisition-agent deployment is not part of this instance, this informational warning can be ignored."
                    ),
                }
            )
        if processor_group["total"] and processor_group["connected"] == 0:
            alerts.append(
                {
                    "severity": "critical" if processor_group["offline"] else "warning",
                    "code": "processor-disconnected",
                    "title": "Processor disconnected",
                    "detail": "No processor nodes are reporting a current heartbeat.",
                    "route": "/processing/admin?type=processor",
                    "guidance": "Check the processor service, token, API endpoint, engine installation, and shared RAW/results storage. Restart after fixing the cause; a fresh heartbeat clears red.",
                }
            )
        if nodes and not processor_group["total"]:
            alerts.append(
                {
                    "severity": "warning",
                    "code": "processor-missing",
                    "title": "No processor nodes registered",
                    "detail": "No processor containers or agents have reported yet.",
                    "route": "/processing/admin?type=processor",
                    "guidance": "Register/start an expected processor, or remove/deactivate a retired node record.",
                }
            )
        if failed_jobs:
            alerts.append(
                {
                    "severity": "warning",
                    "code": "failed-jobs",
                    "title": "Failed processing jobs",
                    "detail": f"{failed_jobs} job(s) need operator review.",
                    "route": "/processing",
                    "guidance": "Open failed jobs, inspect the error and input files/settings, correct the cause, then retry or mark the job resolved.",
                }
            )
        if unmatched_raw_files:
            alerts.append(
                {
                    "severity": "warning",
                    "code": "unmatched-raw-files",
                    "title": "Unmatched raw files",
                    "detail": f"{unmatched_raw_files} raw file(s) have not been matched to a run.",
                    "route": "/acquisition-agent",
                    "guidance": "Match the RAW file to its expected project/run or explicitly resolve/ignore the unmatched-file exception.",
                }
            )
        if not nodes:
            alerts.append(
                {
                    "severity": "warning",
                    "code": "no-nodes",
                    "title": "No connected nodes",
                    "detail": "No acquisition agent or processor nodes have reported yet.",
                    "route": "/processing/admin?type=processor",
                    "guidance": "Register the processor nodes expected on this instance, or treat this as informational if processing is intentionally external.",
                }
            )

        overall_status = "green"
        if any(alert["severity"] == "critical" for alert in alerts):
            overall_status = "red"
        elif alerts:
            overall_status = "yellow"

        return Response(
            {
                "status": overall_status,
                "server_time": now.isoformat(),
                "readiness": readiness_checks,
                "nodes": {
                    "total": len(nodes),
                    "connected": connected_total,
                    "stale": stale_total,
                    "offline": offline_total,
                    "acquisition_agent": self._serialize_group(acquisition_agent_group),
                    "processor": self._serialize_group(processor_group),
                    "by_type": serialized_node_groups,
                },
                "jobs": {
                    "active": active_jobs,
                    "failed": failed_jobs,
                },
                "raw_files": {
                    "total": raw_files.count(),
                    "unmatched": unmatched_raw_files,
                },
                "alerts": alerts,
            }
        )

    def _node_groups(self, nodes: list[ProcessingNode], now):
        groups: dict[str, dict] = {}
        for node in nodes:
            group = groups.setdefault(
                node.node_type,
                {
                    "node_type": node.node_type,
                    "total": 0,
                    "connected": 0,
                    "stale": 0,
                    "offline": 0,
                    "latest_heartbeat_at": None,
                },
            )
            group["total"] += 1
            node_health, _guidance = _processing_node_health(node, now=now)
            if node_health == "red":
                group["offline"] += 1
            elif node_health == "green":
                group["connected"] += 1
            else:
                group["stale"] += 1
            if node.last_heartbeat_at and (
                not group["latest_heartbeat_at"] or node.last_heartbeat_at > group["latest_heartbeat_at"]
            ):
                group["latest_heartbeat_at"] = node.last_heartbeat_at
        return sorted(groups.values(), key=lambda item: item["node_type"])

    def _aggregate_groups(
        self,
        groups: list[dict],
        *,
        include_types: set[str] | None = None,
        exclude_types: set[str] | None = None,
    ):
        selected = []
        for group in groups:
            if include_types is not None and group["node_type"] not in include_types:
                continue
            if exclude_types is not None and group["node_type"] in exclude_types:
                continue
            selected.append(group)
        if not selected:
            return {
                "node_type": "processor" if exclude_types else "acquisition_agent",
                "total": 0,
                "connected": 0,
                "stale": 0,
                "offline": 0,
                "latest_heartbeat_at": None,
            }
        return {
            "node_type": "acquisition_agent" if include_types else "processor",
            "total": sum(group["total"] for group in selected),
            "connected": sum(group["connected"] for group in selected),
            "stale": sum(group["stale"] for group in selected),
            "offline": sum(group["offline"] for group in selected),
            "latest_heartbeat_at": max(
                (group["latest_heartbeat_at"] for group in selected if group["latest_heartbeat_at"]),
                default=None,
            ),
        }

    def _serialize_group(self, group: dict):
        return {
            **group,
            "latest_heartbeat_at": (
                group["latest_heartbeat_at"].isoformat() if group.get("latest_heartbeat_at") else None
            ),
        }


class DeploymentSettingsView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can view deployment settings.")
        return Response(DeploymentSettingsSerializer(_deployment_setting()).data)

    def patch(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can edit deployment settings.")
        deployment_setting = _deployment_setting()
        payload = request.data.copy()
        metadata = payload.get("metadata")
        if isinstance(metadata, dict) and "allowed_acquisition_extensions" in metadata:
            extensions = metadata["allowed_acquisition_extensions"]
            if not isinstance(extensions, list):
                raise ValidationError({"allowed_acquisition_extensions": "Provide a list of extensions."})
            normalized = []
            for value in extensions:
                item = str(value).strip().lower()
                if item and not item.startswith("."):
                    item = f".{item}"
                if not item or len(item) > 20 or not item[1:].isalnum():
                    raise ValidationError({"allowed_acquisition_extensions": f"Invalid extension: {value}"})
                if item not in normalized:
                    normalized.append(item)
            metadata["allowed_acquisition_extensions"] = normalized
        serializer = DeploymentSettingsSerializer(deployment_setting, data=payload, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


DEFAULT_ACQUISITION_EXTENSIONS = [".raw", ".mzml", ".mzxml", ".wiff", ".scan", ".d"]


def _allowed_acquisition_extensions():
    metadata = _deployment_setting().metadata or {}
    configured = metadata.get("allowed_acquisition_extensions")
    return configured if isinstance(configured, list) and configured else DEFAULT_ACQUISITION_EXTENSIONS


class DeploymentReleaseAuditView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can view release audit history.")
        events = PipelineEvent.objects.filter(event_type=PipelineEventType.SETTINGS_UPDATED).order_by("-created_at", "-id")[:100]
        return Response(PipelineEventSerializer(events, many=True).data)


class NotificationTestView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can send notification tests.")
        sent = send_notification(
            subject="MSConnect email test",
            message=f"This is a test notification from MSConnect requested by {request.user.username}.",
        )
        if not sent:
            return Response({"sent": 0, "detail": "No notification recipients are configured."}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"sent": sent, "detail": "Test notification sent."})


class CurrentUserView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        user = request.user
        profile = getattr(user, "profile", None)
        memberships = (
            LabMembership.objects.filter(user=user, active=True)
            .select_related("lab", "lab__facility", "lab__facility__university")
            .order_by("lab__name")
        )
        payload = {
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "is_superuser": bool(user.is_superuser),
            "global_role": profile.global_role if profile else UserRole.RESEARCHER,
            "instance_label": _instance_display_label(),
            "email_verified_at": getattr(profile, "email_verified_at", None),
            "labs": [
                {
                    "id": membership.lab_id,
                    "name": membership.lab.name,
                    "slug": membership.lab.slug,
                    "role": membership.role,
                    "facility_name": membership.lab.facility.name,
                    "university_name": membership.lab.facility.university.name,
                }
                for membership in memberships
            ],
            "active_lab_ids": [membership.lab_id for membership in memberships],
        }
        serializer = CurrentUserSerializer(data=payload)
        serializer.is_valid(raise_exception=True)
        return Response(serializer.validated_data)


class SignupView(APIView):
    permission_classes = (permissions.AllowAny,)

    def post(self, request):
        if not settings.MSCONNECT_PUBLIC_SIGNUP_ENABLED:
            return Response(
                {"detail": "Public signup is disabled. Ask an administrator for an invitation."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = SignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        email = data["email"].strip().lower()
        username = data["username"].strip()
        password = data["password"]
        lab_name = (data.get("lab_name") or "").strip()
        institution_name = (data.get("institution_name") or "").strip()
        membership_role = data.get("membership_role") or UserRole.COLLABORATOR

        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError({"username": "That username is already in use."})
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError({"email": "That email address is already in use."})

        with transaction.atomic():
            user = User.objects.create_user(username=username, email=email, password=password)
            UserProfile.objects.create(user=user, global_role=UserRole.COLLABORATOR)

            lab = self._ensure_default_lab(
                institution_name=institution_name or lab_name or "Collaborator Intake",
                lab_name=lab_name or f"{username}-collaboration",
                owner=user,
            )
            LabMembership.objects.create(user=user, lab=lab, role=membership_role, active=True)
            user = self._activate_and_sign_in(request, user)

        verification_payload = self._verification_payload(user, request)
        email_sent = False
        try:
            email_sent = bool(send_mail(
                subject="Verify your MSConnect account",
                message=f"Verify your account by visiting: {verification_payload['verify_url']}\n\n",
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "msconnect@localhost"),
                recipient_list=[email],
                fail_silently=settings.MSCONNECT_EMAIL_FAIL_SILENT,
            ))
        except Exception:
            email_sent = False

        return Response(
            {
                "user": self._current_user_payload(user),
                "verification": {"email_sent": email_sent},
                "lab_id": lab.id,
                "lab_code": lab.slug,
            },
            status=status.HTTP_201_CREATED,
        )

    def _ensure_default_lab(self, *, institution_name: str, lab_name: str, owner):
        default_facility = self._default_facility()
        if default_facility is None:
            university, _created = University.objects.get_or_create(name=institution_name or "Collaborator Institute")
            facility, _created = Facility.objects.get_or_create(
                university=university,
                slug=_filename_token(institution_name or "collaborator-core").lower()[:80],
                defaults={"name": institution_name or "Collaborator Core"},
            )
        else:
            facility = default_facility

        lab_slug = _filename_token(lab_name).lower()[:80]
        lab, _created = Lab.objects.get_or_create(
            facility=facility,
            slug=lab_slug,
            defaults={
                "name": lab_name or "Collaborator Lab",
                "pi": owner,
                "billing_code": "",
            },
        )
        if not lab.pi_id:
            lab.pi = owner
            lab.save(update_fields=["pi", "updated_at"])
        return lab

    def _default_facility(self):
        slug = str(getattr(settings, "MSCONNECT_DEFAULT_FACILITY_SLUG", "") or "").strip()
        if not slug:
            return None
        return Facility.objects.select_related("university").filter(slug=slug, active=True).first()

    def _activate_and_sign_in(self, request, user):
        user.backend = "django.contrib.auth.backends.ModelBackend"
        login(request, user)
        return user

    def _verification_payload(self, user, request):
        signer = TimestampSigner(salt="signup-verification")
        token = signer.sign(f"{user.pk}:{user.email}")
        return {"verify_url": request.build_absolute_uri(f"/app/verify-email/{token}")}

    def _current_user_payload(self, user):
        profile = getattr(user, "profile", None)
        memberships = LabMembership.objects.filter(user=user, active=True)
        return {
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "is_superuser": bool(user.is_superuser),
            "global_role": profile.global_role if profile else UserRole.RESEARCHER,
            "email_verified_at": getattr(profile, "email_verified_at", None),
            "labs": [
                {
                    "id": membership.lab_id,
                    "name": membership.lab.name,
                    "slug": membership.lab.slug,
                    "role": membership.role,
                    "facility_name": membership.lab.facility.name,
                    "university_name": membership.lab.facility.university.name,
                }
                for membership in memberships.select_related("lab", "lab__facility", "lab__facility__university")
            ],
            "active_lab_ids": list(memberships.values_list("lab_id", flat=True)),
        }


class VerifySignupEmailView(APIView):
    permission_classes = (permissions.AllowAny,)

    def get(self, request, token):
        signer = TimestampSigner(salt="signup-verification")
        try:
            raw = signer.unsign(token, max_age=60 * 60 * 24 * 7)
            user_id, email = raw.split(":", 1)
        except SignatureExpired as exc:
            raise ValidationError({"token": "Verification link expired."}) from exc
        except (BadSignature, ValueError, UnicodeDecodeError) as exc:
            raise ValidationError({"token": "Verification token is invalid."}) from exc

        user = get_object_or_404(User, pk=user_id)
        if user.email.lower() != email.lower():
            raise ValidationError({"token": "Verification token does not match this account."})
        if not user.is_active:
            raise ValidationError({"token": "This account still needs to accept its invitation and set a password."})
        profile, _created = UserProfile.objects.get_or_create(user=user)
        if not profile.email_verified_at:
            profile.email_verified_at = timezone.now()
            profile.save(update_fields=["email_verified_at", "updated_at"])

        login(request, user)
        return Response({"verified": True, "user_id": user.id})


def _admin_user_access_payload(user):
    profile = getattr(user, "profile", None)
    memberships = user.lab_memberships.select_related("lab", "lab__facility").order_by("lab__name")
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "is_active": user.is_active,
        "is_superuser": user.is_superuser,
        "global_role": profile.global_role if profile else UserRole.RESEARCHER,
        "email_verified_at": profile.email_verified_at if profile else None,
        "memberships": [
            {
                "id": membership.id,
                "lab_id": membership.lab_id,
                "lab_name": membership.lab.name,
                "facility_name": membership.lab.facility.name,
                "role": membership.role,
                "active": membership.active,
            }
            for membership in memberships
        ],
    }


def _verification_url(request, user):
    token = TimestampSigner(salt="signup-verification").sign(f"{user.pk}:{user.email}")
    return request.build_absolute_uri(f"/app/verify-email/{token}")


def _invitation_url(request, user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return request.build_absolute_uri(f"/app/accept-invite/{uid}/{token}")


def _send_account_email(user, *, subject, url):
    try:
        return bool(send_mail(
            subject=subject,
            message=f"Continue to MSConnect: {url}\n\nIf you were not expecting this message, you can ignore it.",
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "msconnect@localhost"),
            recipient_list=[user.email],
            fail_silently=settings.MSCONNECT_EMAIL_FAIL_SILENT,
        ))
    except Exception:
        return False


class AdminUserAccessView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can manage user access.")
        users = User.objects.select_related("profile").prefetch_related("lab_memberships__lab__facility").order_by("username")
        labs = Lab.objects.filter(active=True).select_related("facility").order_by("facility__name", "name")
        return Response({
            "users": [_admin_user_access_payload(user) for user in users],
            "labs": [{"id": lab.id, "name": lab.name, "facility_name": lab.facility.name} for lab in labs],
        })


    def post(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can create user invitations.")
        serializer = AdminUserInviteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        username = data["username"].strip()
        email = data["email"].strip().lower()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError({"username": "That username is already in use."})
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError({"email": "That email address is already in use."})

        with transaction.atomic():
            user = User(username=username, email=email, is_active=False)
            user.set_unusable_password()
            user.save()
            UserProfile.objects.create(user=user, global_role=data["global_role"])
            LabMembership.objects.create(
                user=user,
                lab=data["lab"],
                role=data["membership_role"],
                active=True,
            )

        invite_url = _invitation_url(request, user)
        response_data = {"user": _admin_user_access_payload(user), "email_sent": False, "invite_url": invite_url}
        return Response(response_data, status=status.HTTP_201_CREATED)

    def patch(self, request, user_id):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can update user access.")
        user = get_object_or_404(User.objects.select_related("profile"), pk=user_id)
        if user.is_superuser:
            raise PermissionDenied("Django superuser access must be managed outside this screen.")
        serializer = AdminUserAccessUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        lab = get_object_or_404(Lab, pk=data["lab_id"], active=True)
        new_global_role = data["global_role"]
        if user.pk == request.user.pk and (new_global_role != UserRole.ADMIN or not data["membership_active"]):
            raise ValidationError("You cannot remove your own admin access or deactivate your own lab membership.")
        profile = getattr(user, "profile", None)
        if profile and profile.global_role == UserRole.ADMIN and new_global_role != UserRole.ADMIN:
            other_admin = UserProfile.objects.filter(global_role=UserRole.ADMIN).exclude(user_id=user.id).exists()
            other_superuser = User.objects.filter(is_superuser=True).exclude(pk=user.id).exists()
            if not other_admin and not other_superuser:
                raise ValidationError("The last admin cannot be demoted.")

        with transaction.atomic():
            profile, _created = UserProfile.objects.get_or_create(user=user)
            profile.global_role = new_global_role
            profile.save(update_fields=["global_role", "updated_at"])
            LabMembership.objects.update_or_create(
                user=user,
                lab=lab,
                defaults={"role": data["membership_role"], "active": data["membership_active"]},
            )
        user.refresh_from_db()
        return Response({"user": _admin_user_access_payload(user)})


class AdminStorageView(APIView):
    """Storage inventory for administrators; paths are the server's mounted view."""

    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can manage server storage.")

        roots = [
            ("incoming", "intake", [Path(settings.INCOMING_RAW_ROOT)]),
            ("raw", "active", [Path(settings.RAW_FILE_STORAGE_ROOT)]),
            ("results", "results", [Path(settings.RESULTS_ROOT)]),
            ("media", "application", [Path(settings.MEDIA_ROOT)]),
            ("archive", "archive", configured_roots(settings.MSCONNECT_ARCHIVE_ROOTS)),
            ("backup", "backup", configured_roots(settings.MSCONNECT_BACKUP_ROOTS)),
        ]
        storage = []
        for role, tier, paths in roots:
            for index, path in enumerate(paths, start=1):
                report = capacity_report(path)
                status_label = "missing" if not report.exists else (
                    "blocked" if report.used_percent >= settings.MSCONNECT_STORAGE_BLOCK_PERCENT else
                    "warning" if report.used_percent >= settings.MSCONNECT_STORAGE_WARN_PERCENT else "ready"
                )
                storage.append({
                    "id": f"{role}-{index}",
                    "role": role,
                    "label": f"{role} {index}" if len(paths) > 1 or role in {"archive", "backup"} else role,
                    "tier": tier,
                    "path": str(report.root),
                    "exists": report.exists,
                    "total_bytes": report.total_bytes,
                    "used_bytes": report.used_bytes,
                    "free_bytes": report.free_bytes,
                    "used_percent": report.used_percent,
                    "status": status_label,
                })

        raw_summary = RawFile.objects.aggregate(count=Count("id"), size_bytes=Sum("size_bytes"))
        archives = RawFileArchive.objects.select_related(
            "raw_file", "raw_file__run__sample__experiment__project"
        ).prefetch_related("copies").order_by("-updated_at")
        project_id = request.query_params.get("project")
        if project_id:
            archives = archives.filter(raw_file__run__sample__experiment__project_id=project_id)
        archive_counts = dict(archives.values_list("status").annotate(count=Count("id")))
        verified_copies = RawFileArchiveCopy.objects.filter(archive__in=archives, status="verified").count()
        archive_rows = []
        for archive in archives[:100]:
            run = archive.raw_file.run if archive.raw_file.run_id else None
            project = run.sample.experiment.project if run and run.sample.experiment_id else None
            archive_rows.append({
                "id": archive.id,
                "raw_file_id": archive.raw_file_id,
                "filename": archive.raw_file.filename,
                "raw_size_bytes": archive.raw_file.size_bytes,
                "project_id": project.id if project else None,
                "project_code": project.code if project else "Unassigned",
                "status": archive.status,
                "archive_path": archive.archive_path,
                "archive_size_bytes": archive.size_bytes,
                "checksum_sha256": archive.checksum_sha256,
                "archived_at": archive.archived_at,
                "restored_at": archive.restored_at,
                "error_message": archive.error_message,
                "copies": [
                    {
                        "id": copy.id,
                        "role": copy.copy_role,
                        "path": copy.path,
                        "status": copy.status,
                        "size_bytes": copy.size_bytes,
                        "verified_at": copy.verified_at,
                        "error_message": copy.error_message,
                    }
                    for copy in archive.copies.all()
                ],
            })

        now = timezone.now()
        remote_nodes = []
        for node in ProcessingNode.objects.order_by("name"):
            age = (now - node.last_heartbeat_at).total_seconds() if node.last_heartbeat_at else None
            remote_nodes.append({
                "name": node.name,
                "kind": node.node_type,
                "status": node.status,
                "connected": node.status not in {ProcessingNodeStatus.ERROR, ProcessingNodeStatus.OFFLINE}
                and age is not None and age <= 180,
                "last_seen_at": node.last_heartbeat_at,
            })
        for agent in AcquisitionAgent.objects.order_by("name"):
            age = (now - agent.last_seen_at).total_seconds() if agent.last_seen_at else None
            remote_nodes.append({
                "name": agent.name,
                "kind": "acquisition_agent",
                "status": "idle" if agent.active else "offline",
                "connected": agent.active and age is not None and age <= 180,
                "last_seen_at": agent.last_seen_at,
            })

        return Response({
            "storage": storage,
            "files": {
                "count": raw_summary["count"] or 0,
                "raw_size_bytes": raw_summary["size_bytes"] or 0,
                "unmatched": RawFile.objects.filter(run__isnull=True).count(),
            },
            "archives": {
                "counts_by_status": archive_counts,
                "verified_copy_count": verified_copies,
                "results": archive_rows,
                "truncated": archives.count() > len(archive_rows),
            },
            "remote_nodes": remote_nodes,
            "limits": {
                "warning_percent": settings.MSCONNECT_STORAGE_WARN_PERCENT,
                "block_percent": settings.MSCONNECT_STORAGE_BLOCK_PERCENT,
            },
        })

class AdminUserVerificationView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request, user_id):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can resend account emails.")
        user = get_object_or_404(User.objects.select_related("profile"), pk=user_id)
        profile = getattr(user, "profile", None)
        if user.is_active and profile and profile.email_verified_at:
            raise ValidationError({"email": "This user's email is already verified."})
        if user.is_active:
            raise ValidationError({"email": "Email verification links are not enabled yet."})
        return Response({"email_sent": False, "account_url": _invitation_url(request, user)})


class AdminAssistantCredentialsView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can manage AI provider credentials.")
        return Response({"providers": {
            provider: {"configured": provider_key_configured(provider)}
            for provider in ("openai", "anthropic")
        }})

    def post(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can manage AI provider credentials.")
        provider = str(request.data.get("provider") or "").strip().lower()
        if provider not in {"openai", "anthropic"}:
            raise ValidationError({"provider": "Choose OpenAI or Anthropic."})
        api_key = str(request.data.get("api_key") or "").strip()
        clear = request.data.get("clear") is True
        credential, _ = AssistantProviderCredential.objects.get_or_create(provider=provider)
        if clear:
            credential.encrypted_api_key = ""
            credential.save(update_fields=["encrypted_api_key", "updated_at"])
        elif api_key:
            credential.encrypted_api_key = encrypt_api_key(api_key)
            credential.save(update_fields=["encrypted_api_key", "updated_at"])
        return Response({"provider": provider, "configured": provider_key_configured(provider)})


def _admin_lab_directory_payload():
    universities = University.objects.order_by("name")
    facilities = Facility.objects.select_related("university").order_by("university__name", "name")
    labs = Lab.objects.select_related("facility", "facility__university").annotate(
        active_member_count=Count("memberships", filter=Q(memberships__active=True))
    ).order_by("facility__university__name", "facility__name", "name")
    return {
        "universities": [
            {"id": item.id, "name": item.name, "abbreviation": item.abbreviation, "website": item.website, "active": item.active}
            for item in universities
        ],
        "facilities": [
            {
                "id": item.id,
                "name": item.name,
                "slug": item.slug,
                "university_id": item.university_id,
                "university_name": item.university.name,
                "contact_email": item.contact_email,
                "active": item.active,
            }
            for item in facilities
        ],
        "labs": [
            {
                "id": item.id,
                "name": item.name,
                "slug": item.slug,
                "facility_id": item.facility_id,
                "facility_name": item.facility.name,
                "university_name": item.facility.university.name,
                "billing_code": item.billing_code,
                "active": item.active,
                "active_member_count": item.active_member_count,
            }
            for item in labs
        ],
    }


class AdminLabDirectoryView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def _require_admin(self, user):
        if not is_admin(user):
            raise PermissionDenied("Only admins can manage universities, facilities, and labs.")

    def get(self, request):
        self._require_admin(request.user)
        return Response(_admin_lab_directory_payload())

    def post(self, request):
        self._require_admin(request.user)
        kind = str(request.data.get("kind") or "").strip().lower()
        if kind == "university":
            serializer = AdminUniversityCreateSerializer(data=request.data)
        elif kind == "facility":
            serializer = AdminFacilityCreateSerializer(data=request.data)
        elif kind == "lab":
            serializer = AdminLabCreateSerializer(data=request.data)
        else:
            raise ValidationError({"kind": "Choose university, facility, or lab."})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            with transaction.atomic():
                if kind == "university":
                    created = University.objects.create(**data)
                    payload = {"id": created.id, "name": created.name, "abbreviation": created.abbreviation, "website": created.website, "active": created.active}
                else:
                    name = data["name"].strip()
                    slug = (data.get("slug") or slugify(name))[:80]
                    if not slug:
                        raise ValidationError({"slug": "Provide a name or a valid slug."})
                    if kind == "facility":
                        created = Facility.objects.create(**{**data, "name": name, "slug": slug})
                        payload = {
                            "id": created.id,
                            "name": created.name,
                            "slug": created.slug,
                            "university_id": created.university_id,
                            "university_name": created.university.name,
                            "contact_email": created.contact_email,
                            "active": created.active,
                        }
                    else:
                        created = Lab.objects.create(**{**data, "name": name, "slug": slug})
                        payload = {
                            "id": created.id,
                            "name": created.name,
                            "slug": created.slug,
                            "facility_id": created.facility_id,
                            "facility_name": created.facility.name,
                            "university_name": created.facility.university.name,
                            "billing_code": created.billing_code,
                            "active": created.active,
                            "active_member_count": 0,
                        }
        except IntegrityError as exc:
            raise ValidationError({"name": "A record with this name or slug already exists in that organization."}) from exc
        return Response({"kind": kind, "record": payload}, status=status.HTTP_201_CREATED)


class AdminRuntimeSettingsView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can view global runtime settings.")
        email_host = str(getattr(settings, "EMAIL_HOST", "") or "")
        backend = str(getattr(settings, "EMAIL_BACKEND", "") or "")
        return Response({
            "instance_profile": str(getattr(settings, "MSCONNECT_INSTANCE_PROFILE", "kelly") or "kelly"),
            "default_facility_slug": str(getattr(settings, "MSCONNECT_DEFAULT_FACILITY_SLUG", "") or ""),
            "public_signup_enabled": bool(getattr(settings, "MSCONNECT_PUBLIC_SIGNUP_ENABLED", False)),
            "email": {
                "backend": backend,
                "host": email_host,
                "port": int(getattr(settings, "EMAIL_PORT", 25)),
                "from_email": str(getattr(settings, "DEFAULT_FROM_EMAIL", "") or ""),
                "use_tls": bool(getattr(settings, "EMAIL_USE_TLS", False)),
                "credentials_configured": bool(getattr(settings, "EMAIL_HOST_USER", "") and getattr(settings, "EMAIL_HOST_PASSWORD", "")),
                "host_configured": bool(email_host),
                "fail_silently": bool(getattr(settings, "MSCONNECT_EMAIL_FAIL_SILENT", False)),
            },
            "compute": {
                "slurm": {
                    "configured": bool(
                        getattr(settings, "MSCONNECT_SLURM_HOST", "")
                        and getattr(settings, "MSCONNECT_SLURM_REMOTE_ROOT", "")
                        and getattr(settings, "MSCONNECT_SLURM_CONTAINER_IMAGE", "")
                    ),
                    "host": str(getattr(settings, "MSCONNECT_SLURM_HOST", "") or ""),
                    "port": int(getattr(settings, "MSCONNECT_SLURM_PORT", 22)),
                    "user_configured": bool(getattr(settings, "MSCONNECT_SLURM_USER", "")),
                    "partition_configured": bool(getattr(settings, "MSCONNECT_SLURM_PARTITION", "")),
                    "account_configured": bool(getattr(settings, "MSCONNECT_SLURM_ACCOUNT", "")),
                },
                "cloud": {"available": False, "configured": False, "provider": "No cloud adapter configured"},
            },
            "assistant": _admin_assistant_status(),
        })


def _admin_assistant_status():
    from .project_assistant import configured_models

    models = configured_models()
    providers = {
        provider: {"configured": any(model["provider"] == provider for model in models)}
        for provider in ("openai", "anthropic")
    }
    return {"providers": providers, "models": models}


class AcceptInvitationView(APIView):
    permission_classes = (permissions.AllowAny,)

    def post(self, request):
        serializer = AcceptInvitationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            user_id = force_str(urlsafe_base64_decode(data["uid"]))
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValidationError({"invitation": "Invitation link is invalid."}) from exc
        user = get_object_or_404(User, pk=user_id)
        if user.is_active or not default_token_generator.check_token(user, data["token"]):
            raise ValidationError({"invitation": "Invitation link is invalid or has expired. Ask an admin to resend it."})
        try:
            validate_password(data["password"], user=user)
        except DjangoValidationError as exc:
            raise ValidationError({"password": list(exc.messages)}) from exc
        user.set_password(data["password"])
        user.is_active = True
        user.save(update_fields=["password", "is_active"])
        UserProfile.objects.get_or_create(user=user)
        login(request, user)
        return Response({"verified": False, "user_id": user.id})


class ResendMyVerificationView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        profile = getattr(request.user, "profile", None)
        if profile and profile.email_verified_at:
            return Response({"email_sent": False, "already_verified": True})
        if not request.user.email:
            raise ValidationError({"email": "Add an email address before requesting verification."})
        url = _verification_url(request, request.user)
        if not _send_account_email(request.user, subject="Verify your MSConnect account", url=url):
            return Response({"detail": "Email could not be sent. Ask an admin to check the SMTP settings."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"email_sent": True})


class UniversityViewSet(AuthenticatedModelViewSet):
    queryset = University.objects.all()
    serializer_class = UniversitySerializer
    scope_lab_lookup = "facilities__labs__id"
    search_fields = ("name", "abbreviation", "website")
    ordering_fields = ("name", "abbreviation", "created_at", "updated_at")


class FacilityViewSet(AuthenticatedModelViewSet):
    queryset = Facility.objects.select_related("university")
    serializer_class = FacilitySerializer
    scope_lab_lookup = "labs__id"
    search_fields = ("name", "slug", "contact_email", "university__name")
    ordering_fields = ("name", "slug", "created_at", "updated_at")


class LabViewSet(AuthenticatedModelViewSet):
    queryset = Lab.objects.select_related("facility", "pi")
    serializer_class = LabSerializer
    scope_lab_lookup = "id"
    write_scope_facility_path = "facility"
    search_fields = ("name", "slug", "billing_code", "facility__name", "pi__username")
    ordering_fields = ("name", "slug", "created_at", "updated_at")


class UserProfileViewSet(AuthenticatedModelViewSet):
    queryset = UserProfile.objects.select_related("user")
    serializer_class = UserProfileSerializer
    write_requires_admin = True

    def get_queryset(self):
        base_queryset = super().get_queryset()
        if is_admin(self.request.user):
            return base_queryset
        return base_queryset.filter(user=self.request.user)


class LabMembershipViewSet(AuthenticatedModelViewSet):
    queryset = LabMembership.objects.select_related("user", "lab")
    serializer_class = LabMembershipSerializer
    scope_lab_lookup = "lab_id"
    write_scope_lab_path = "lab"


class InstrumentViewSet(AuthenticatedModelViewSet):
    queryset = Instrument.objects.select_related("facility")
    serializer_class = InstrumentSerializer
    write_requires_admin = True
    scope_lab_lookup = "facility__labs__id"
    write_scope_facility_path = "facility"
    search_fields = ("nickname", "manufacturer", "model", "serial_number", "facility__name")
    ordering_fields = ("nickname", "instrument_type", "manufacturer", "model", "created_at", "updated_at")


class InstrumentConfigurationViewSet(AuthenticatedModelViewSet):
    queryset = InstrumentConfiguration.objects.select_related("facility", "lc_instrument", "ms_instrument")
    serializer_class = InstrumentConfigurationSerializer
    write_requires_admin = True
    scope_lab_lookup = "facility__labs__id"
    write_scope_facility_path = "facility"
    search_fields = ("name", "method_name", "column_description", "ion_source", "facility__name")
    ordering_fields = ("name", "method_name", "created_at", "updated_at")


class ProjectViewSet(AuthenticatedModelViewSet):
    queryset = Project.objects.select_related("lab", "pi", "owner")
    serializer_class = ProjectSerializer
    scope_lab_lookup = "lab_id"
    scope_project_lookup = "__self__"
    write_scope_lab_path = "lab"
    search_fields = ("code", "title", "description", "lab__name", "pi__username")
    ordering_fields = ("code", "title", "status", "created_at", "updated_at")
    ordering = ("-updated_at",)

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action == "list" and is_portfolio_reviewer(self.request.user) and not is_admin(self.request.user):
            project_ids = accessible_project_ids(self.request.user)
            queryset = queryset.filter(pk__in=project_ids)
        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        lab_filter = self.request.query_params.get("lab")
        if lab_filter:
            queryset = queryset.filter(lab_id=lab_filter)
        return queryset

    @action(detail=True, methods=["post"], url_path="acquisition-agent")
    def set_acquisition_agent(self, request, pk=None):
        project = self.get_object()
        if not _can_manage_project_diann(request.user, project):
            raise PermissionDenied("Only members of the project lab can assign its acquisition computer.")
        agent_id = request.data.get("agent")
        agent = get_object_or_404(AcquisitionAgent.objects.select_related("ms_instrument"), pk=agent_id, active=True)
        if not agent.ms_instrument_id or agent.ms_instrument.facility_id != project.lab.facility_id:
            raise ValidationError({"agent": "Choose an active acquisition computer assigned to this project's facility."})

        project.metadata = {**(project.metadata or {}), "acquisition_agent_id": agent.id}
        project.save(update_fields=["metadata", "updated_at"])
        routes = _sync_project_acquisition_routes(project, agent)
        return Response({"agent": AcquisitionAgentSerializer(agent).data, "routes": AcquisitionRouteSerializer(routes, many=True).data})

    @action(detail=True, methods=["post"], url_path="start-folder-acquisition")
    def start_folder_acquisition(self, request, pk=None):
        project = self.get_object()
        if not _can_manage_project_diann(request.user, project):
            raise PermissionDenied("Only members of the project lab can start an acquisition.")
        experiment_name = str(request.data.get("experiment_name") or "").strip()
        acquisition_path = str(request.data.get("acquisition_output_path") or "").strip()
        if not experiment_name:
            raise ValidationError({"experiment_name": "Enter an experiment name for this acquisition."})
        if not acquisition_path or "\n" in acquisition_path or "\r" in acquisition_path or not re.match(r"^(?:[A-Za-z]:[\\/]|/)", acquisition_path):
            raise ValidationError({"acquisition_output_path": "Enter an absolute Windows or Linux acquisition folder."})
        agent = get_object_or_404(
            AcquisitionAgent.objects.select_related("ms_instrument"),
            pk=request.data.get("agent"),
            active=True,
        )
        if not agent.ms_instrument_id or agent.ms_instrument.facility_id != project.lab.facility_id:
            raise ValidationError({"agent": "Choose an active acquisition computer assigned to this project's facility."})
        with transaction.atomic():
            experiment = Experiment.objects.create(
                project=project,
                name=experiment_name,
                created_by=request.user,
                metadata={"setup_source": "folder_watch", "acquisition_agent_id": agent.id},
            )
            route = AcquisitionRoute.objects.create(
                agent=agent,
                project=project,
                name=f"{slugify(project.code)[:64] or 'project'}-folder-{experiment.pk}",
                source_prefix="",
                spool_folder=f"project-{project.pk}/folder-{experiment.pk}",
                mode=AcquisitionRouteMode.ADHOC,
                experiment=experiment,
                status=AcquisitionRouteStatus.ACTIVE,
                metadata={"watch_all_files": True, "acquisition_output_path": acquisition_path},
            )
            project.metadata = {**(project.metadata or {}), "acquisition_agent_id": agent.id}
            project.save(update_fields=["metadata", "updated_at"])
            AcquisitionRoute.objects.filter(project=project, status=AcquisitionRouteStatus.ACTIVE).exclude(agent=agent).update(
                status=AcquisitionRouteStatus.PAUSED
            )
        return Response({
            "experiment": ExperimentSerializer(experiment).data,
            "route": AcquisitionRouteSerializer(route).data,
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="finish-folder-acquisition")
    def finish_folder_acquisition(self, request, pk=None):
        project = self.get_object()
        if not _can_manage_project_diann(request.user, project):
            raise PermissionDenied("Only members of the project lab can finish an acquisition.")
        route = get_object_or_404(
            AcquisitionRoute,
            pk=request.data.get("route"),
            project=project,
            mode=AcquisitionRouteMode.ADHOC,
            metadata__watch_all_files=True,
        )
        route.status = AcquisitionRouteStatus.PAUSED
        route.metadata = {
            **(route.metadata or {}),
            "finished_at": timezone.now().isoformat(),
            "finished_by": request.user.get_username(),
        }
        route.save(update_fields=["status", "metadata", "updated_at"])
        experiment = route.experiment
        experiment.status = ExperimentStatus.COMPLETE
        experiment.completed_at = timezone.now()
        experiment.save(update_fields=["status", "completed_at", "updated_at"])
        return Response(AcquisitionRouteSerializer(route).data)

    @action(detail=False, methods=["get"], url_path="portfolio")
    def portfolio(self, request):
        if not is_admin(request.user) and not is_portfolio_reviewer(request.user):
            raise PermissionDenied("The project portfolio is available to admins and PI reviewers.")

        active_job_statuses = (
            ProcessingStatus.QUEUED,
            ProcessingStatus.ASSIGNED,
            ProcessingStatus.RUNNING,
            ProcessingStatus.RETRYING,
        )
        projects = list(
            Project.objects.select_related("lab", "pi")
            .annotate(
                run_count=Count("experiments__samples__runs", distinct=True),
                uploaded_file_count=Count("experiments__samples__runs__raw_files", distinct=True),
                processed_run_count=Count(
                    "experiments__samples__runs",
                    filter=Q(experiments__samples__runs__processing_jobs__status=ProcessingStatus.COMPLETE),
                    distinct=True,
                ),
                active_job_count=Count(
                    "experiments__samples__runs__processing_jobs",
                    filter=Q(experiments__samples__runs__processing_jobs__status__in=active_job_statuses),
                    distinct=True,
                ),
                failed_job_count=Count(
                    "experiments__samples__runs__processing_jobs",
                    filter=Q(experiments__samples__runs__processing_jobs__status=ProcessingStatus.FAILED),
                    distinct=True,
                ),
            )
            .order_by("lab__name", "code", "id")
        )
        results = [
            {
                "id": project.id,
                "code": project.code,
                "title": project.title,
                "status": project.status,
                "lab_name": project.lab.name,
                "pi_name": project.pi.get_full_name() or project.pi.username,
                "run_count": project.run_count,
                "uploaded_file_count": project.uploaded_file_count,
                "processed_run_count": project.processed_run_count,
                "active_job_count": project.active_job_count,
                "failed_job_count": project.failed_job_count,
                "updated_at": project.updated_at,
            }
            for project in projects
        ]
        return Response(
            {
                "project_count": len(results),
                "run_count": sum(item["run_count"] for item in results),
                "uploaded_file_count": sum(item["uploaded_file_count"] for item in results),
                "active_job_count": sum(item["active_job_count"] for item in results),
                "failed_job_count": sum(item["failed_job_count"] for item in results),
                "results": results,
            }
        )

    def check_object_permissions(self, request, obj):
        super().check_object_permissions(request, obj)
        if request.method not in permissions.SAFE_METHODS and not is_admin(request.user) and obj.owner_id != request.user.pk:
            raise PermissionDenied("Shared project access is read-only.")

    def perform_update(self, serializer):
        target_lab = serializer.validated_data.get("lab")
        if target_lab and not is_admin(self.request.user) and target_lab.id not in set(active_lab_ids(self.request.user)):
            raise PermissionDenied("This project cannot be moved to a lab outside your membership scope.")
        super().perform_update(serializer)

    @action(detail=True, methods=["post"], url_path="generate-worklist")
    def generate_worklist(self, request, pk=None):
        """Generate instrument CSVs and import their MS rows as run ground truth."""
        project = self.get_object()
        workbook = request.FILES.get("workbook")
        if workbook is None:
            raise ValidationError({"workbook": "Upload an Excel workbook in the 'workbook' field."})
        if not str(workbook.name).lower().endswith((".xlsx", ".xlsm")):
            raise ValidationError({"workbook": "The generator accepts .xlsx or .xlsm workbooks."})
        generator_metadata = request.data.get("generator_metadata") or {}
        if isinstance(generator_metadata, str):
            try:
                generator_metadata = json.loads(generator_metadata)
            except json.JSONDecodeError as exc:
                raise ValidationError({"generator_metadata": "Provide valid JSON metadata."}) from exc
        if not isinstance(generator_metadata, dict):
            raise ValidationError({"generator_metadata": "Generator metadata must be a JSON object."})
        acquisition_output_path = str(generator_metadata.get("acquisition_output_path") or "").strip()
        if acquisition_output_path and ("\n" in acquisition_output_path or "\r" in acquisition_output_path or not re.match(r"^(?:[A-Za-z]:[\\/]|/)", acquisition_output_path)):
            raise ValidationError({"generator_metadata": {"acquisition_output_path": "Enter an absolute Windows or Linux acquisition folder."}})
        generator_request = bool(generator_metadata or request.data.get("instrument_configuration"))
        safe_name = Path(workbook.name).name
        requested_worklist_name = str(request.data.get("worklist_name") or "generated-worklist")
        relative_output_directory = Path("generated-worklists") / str(project.id)
        if generator_request:
            output_subdirectory = f"{slugify(requested_worklist_name)[:64] or 'worklist'}-{uuid.uuid4().hex[:12]}"
            relative_output_directory /= output_subdirectory
        output_directory = Path(settings.MEDIA_ROOT).resolve() / relative_output_directory
        output_directory.mkdir(parents=True, exist_ok=True)
        input_path = output_directory / safe_name
        with input_path.open("wb") as destination:
            for chunk in workbook.chunks():
                destination.write(chunk)
        try:
            generated = generate_vendor_worklists(input_path, output_directory)
            generated = name_generated_worklists(generated, project.code)
            rows = generated_worklist_rows(generated)
            experiment_name = str(request.data.get("experiment_name") or "Generated acquisition").strip()
            worklist_name = str(request.data.get("worklist_name") or generated.ms_path.stem).strip()
            filename_namespace = ""
            if generator_request:
                namespace_hash = hashlib.sha256(
                    f"{project.id}:{experiment_name}:{worklist_name}".encode()
                ).hexdigest()[:8]
                filename_namespace = "_".join(
                    part for part in (
                        f"P{project.id}",
                        slugify(experiment_name)[:16],
                        slugify(worklist_name)[:16],
                        namespace_hash,
                    ) if part
                )
                namespace_generated_worklist(generated, rows, filename_namespace)
            validate_generated_hye_pairs(rows)
            if generated.lc_path.is_file():
                with generated.lc_path.open(newline="", encoding="utf-8-sig") as handle:
                    lc_worklist_rows = list(csv.reader(handle))
            else:
                lc_worklist_rows = []
        except WorklistGenerationError as exc:
            raise ValidationError({"workbook": str(exc)}) from exc

        payload = {
            "worklist_name": worklist_name,
            "experiment_name": experiment_name,
            "diann_version": request.data.get("diann_version") or "2.7.0",
            "instrument_configuration": request.data.get("instrument_configuration"),
            "generator_metadata": {
                **generator_metadata,
                "filename_namespace": filename_namespace,
            },
            "rows": rows,
        }
        # Reuse the established transactional import path so generated rows
        # receive the same project/experiment/run/worklist linkage as CSV imports.
        request._full_data = payload
        response = self.import_worklist(request, pk=project.pk)
        worklist = AcquisitionWorklist.objects.get(pk=response.data["worklist"]["id"])
        worklist.metadata = {
            **(worklist.metadata or {}),
            "lc_worklist": {
                "filename": generated.lc_path.name,
                "row_count": max(0, len(lc_worklist_rows) - 2),
                "rows": lc_worklist_rows,
            },
            "generator_artifacts": {
                "directory": relative_output_directory.as_posix(),
                "ms_filename": generated.ms_path.name,
                "lc_filename": generated.lc_path.name,
                "source_workbook": safe_name,
            },
        }
        worklist.save(update_fields=["metadata", "updated_at"])
        generator_metadata = worklist.metadata.get("generator_metadata") or {}
        configuration_snapshot = _instrument_configuration_snapshot(worklist.configuration)
        if configuration_snapshot:
            worklist.metadata = {**(worklist.metadata or {}), "instrument_configuration_snapshot": configuration_snapshot}
            worklist.save(update_fields=["metadata", "updated_at"])
        generator_record = {
            **generator_metadata,
            "worklist_id": worklist.id,
            "worklist_name": worklist.name,
            "experiment_id": worklist.experiment_id,
            "experiment_name": worklist.experiment.name,
            "instrument_configuration_id": worklist.configuration_id,
            "instrument_configuration": configuration_snapshot,
            "artifacts": worklist.metadata["generator_artifacts"],
            "lc_worklist_row_count": worklist.metadata["lc_worklist"]["row_count"],
            "run_count": len(rows),
            "generated_at": timezone.now().isoformat(),
        }
        project_metadata = dict(project.metadata or {})
        project_worklists = dict(project_metadata.get("worklist_generator") or {})
        project_worklists[str(worklist.id)] = generator_record
        project_metadata["worklist_generator"] = project_worklists
        project.metadata = project_metadata
        project.save(update_fields=["metadata", "updated_at"])
        experiment = worklist.experiment
        experiment_metadata = dict(experiment.metadata or {})
        experiment_worklists = dict(experiment_metadata.get("worklist_generator") or {})
        experiment_worklists[str(worklist.id)] = generator_record
        experiment_metadata["worklist_generator"] = experiment_worklists
        experiment.metadata = experiment_metadata
        experiment.save(update_fields=["metadata", "updated_at"])
        response.data = {
            **response.data,
            "generator": {
                "source_workbook": safe_name,
                "ms_csv": generated.ms_path.name,
                "lc_csv": generated.lc_path.name,
                "run_count": len(rows),
            },
        }
        return response

    @action(detail=False, methods=["post"], url_path="quick-start")
    def quick_start(self, request):
        serializer = ProjectQuickStartSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        lab = data.get("lab") or self._default_lab_for_user(request.user)
        if lab is None:
            raise ValidationError({"lab": "No lab was provided and no active lab membership was found."})
        if not is_admin(request.user) and lab.id not in set(active_lab_ids(request.user)):
            raise PermissionDenied("This project targets a lab outside your membership scope.")

        with transaction.atomic():
            code = data.get("code") or self._next_quick_start_code(data["title"])
            project = Project.objects.create(
                lab=lab,
                title=data["title"],
                code=code,
                pi=getattr(lab, "pi", None) or request.user,
                owner=request.user,
                description="Quick-start project. Import or generate a worklist to establish run ground truth.",
            )
            experiment = Experiment.objects.create(
                project=project,
                name="Default experiment",
                created_by=request.user,
                metadata={"setup_source": "quick_start"},
            )

        return Response(
            {
                "project": ProjectSerializer(project).data,
                "experiment": ExperimentSerializer(experiment).data,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get", "post"], url_path="members")
    def members(self, request, pk=None):
        project = self.get_object()
        if request.method == "GET":
            memberships = ProjectMembership.objects.filter(project=project, active=True).select_related("user")
            available_users = User.objects.filter(
                is_active=True,
                lab_memberships__lab_id=project.lab_id,
                lab_memberships__active=True,
            ).exclude(pk=project.owner_id).exclude(
                project_memberships__project=project,
                project_memberships__active=True,
            ).order_by("username").distinct()
            return Response({
                "members": ProjectMembershipSerializer(memberships, many=True).data,
                "available_users": [
                    {"id": user.id, "username": user.username, "display_name": user.get_full_name() or user.username}
                    for user in available_users
                ],
            })
        if not is_admin(request.user) and project.owner_id != request.user.pk:
            raise PermissionDenied("Only the project owner can share this project.")
        user_id = _int_or_none(request.data.get("user"))
        if not user_id:
            raise ValidationError({"user": "Select a user to share this project with."})
        target = get_object_or_404(User.objects.filter(is_active=True), pk=user_id)
        if not LabMembership.objects.filter(
            user=target, lab_id=project.lab_id, active=True
        ).exists():
            raise PermissionDenied("Project viewers must be active members of the same lab.")
        if target.pk == project.owner_id:
            raise ValidationError({"user": "The project owner already has access."})
        membership, _created = ProjectMembership.objects.update_or_create(
            project=project, user=target, defaults={"active": True}
        )
        return Response(ProjectMembershipSerializer(membership).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["delete"], url_path=r"members/(?P<user_id>[^/.]+)")
    def remove_member(self, request, pk=None, user_id=None):
        project = self.get_object()
        if not is_admin(request.user) and project.owner_id != request.user.pk:
            raise PermissionDenied("Only the project owner can change project sharing.")
        membership = get_object_or_404(ProjectMembership, project=project, user_id=user_id)
        membership.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["get"])
    def summary(self, request, pk=None):
        project = self.get_object()
        experiment = _resolve_experiment_for_project(
            project_id=project.id,
            experiment_id=_int_or_none(request.query_params.get("experiment")),
        )
        if request.query_params.get("experiment") and experiment is None:
            raise ValidationError({"experiment": "Experiment does not belong to this project."})
        experiments = Experiment.objects.filter(project=project)
        samples = Sample.objects.filter(experiment__project=project)
        runs = Run.objects.filter(sample__experiment__project=project)
        raw_files = RawFile.objects.filter(run__sample__experiment__project=project).prefetch_related("derivatives")
        jobs = ProcessingJob.objects.filter(run__sample__experiment__project=project)
        worklists = AcquisitionWorklist.objects.filter(experiment__project=project)
        if experiment:
            samples = samples.filter(experiment=experiment)
            runs = runs.filter(sample__experiment=experiment)
            raw_files = raw_files.filter(run__sample__experiment=experiment)
            jobs = jobs.filter(run__sample__experiment=experiment)
            worklists = worklists.filter(experiment=experiment)
        raw_file_count = raw_files.count()
        jobs_for_stats = list(jobs)
        raw_files_for_stats = list(raw_files)
        job_stats = _aggregate_job_stats(jobs_for_stats)
        spectrum_counts = _safe_spectrum_counts_for_raw_files(raw_files_for_stats)

        expected_raw_file_count = WorklistEntry.objects.filter(worklist__experiment__project=project).count()
        if experiment:
            expected_raw_file_count = WorklistEntry.objects.filter(worklist__experiment=experiment).count()

        return Response(
            {
                "project_id": project.id,
                "project_code": project.code,
                "experiment_count": 1 if experiment else experiments.count(),
                "sample_count": samples.count(),
                "run_count": runs.count(),
                "acquisition_worklist_count": worklists.count(),
                "raw_file_count": raw_file_count,
                "processing_job_count": jobs.count(),
                "missing_raw_file_count": max(expected_raw_file_count - raw_file_count, 0),
                "protein_quant_count": ProteinQuant.objects.filter(job__in=jobs_for_stats).count(),
                "protein_identification_count": ProteinIdentification.objects.filter(job__in=jobs_for_stats).count(),
                "peptide_quant_count": PeptideQuant.objects.filter(job__in=jobs_for_stats).count(),
                "peptide_identification_count": PeptideIdentification.objects.filter(job__in=jobs_for_stats).count(),
                "artifact_count": ProcessingJobArtifact.objects.filter(job__in=jobs_for_stats).count(),
                "derivative_count": RawFileDerivative.objects.filter(raw_file__in=raw_files_for_stats).count(),
                **job_stats,
                **spectrum_counts,
                "raw_files_by_status": list(raw_files.values("status").annotate(count=Count("id")).order_by("status")),
                "raw_files_by_role": list(
                    raw_files.values("file_role").annotate(count=Count("id")).order_by("file_role")
                ),
                "jobs_by_status": list(jobs.values("status").annotate(count=Count("id")).order_by("status")),
                "worklists_by_status": list(worklists.values("status").annotate(count=Count("id")).order_by("status")),
                **({"experiment_id": experiment.id, "experiment_name": experiment.name} if experiment else {}),
            }
        )

    @action(detail=True, methods=["get"], url_path="researcher-status")
    def researcher_status(self, request, pk=None):
        project = self.get_object()
        experiment = _resolve_experiment_for_project(
            project_id=project.id,
            experiment_id=_int_or_none(request.query_params.get("experiment")),
        )
        if request.query_params.get("experiment") and experiment is None:
            raise ValidationError({"experiment": "Experiment does not belong to this project."})
        summary_response = self.summary(request, pk=pk)
        summary = summary_response.data
        if experiment:
            summary = {**summary, "experiment_id": experiment.id, "experiment_name": experiment.name}
        runs = (
            Run.objects.filter(sample__experiment__project=project)
            .select_related("sample", "sample__experiment", "worklist_entry__worklist", "worklist_entry__qc_standard")
            .prefetch_related("raw_files", "processing_jobs", "processing_jobs__artifacts")
            .order_by("worklist_position", "run_name", "id")
        )
        if experiment:
            runs = runs.filter(sample__experiment=experiment)
        rows = []
        planned_groups = {}
        experiment_preset_names = {}
        deployment_setting = _deployment_setting()
        deployment_metadata = deployment_setting.metadata if deployment_setting else {}
        deployment_metadata = deployment_metadata if isinstance(deployment_metadata, dict) else {}
        global_diann = deployment_metadata.get("diann") if isinstance(deployment_metadata.get("diann"), dict) else {}
        global_presets = global_diann.get("sample_type_presets") if isinstance(global_diann.get("sample_type_presets"), dict) else {}
        failed_count = 0
        active_count = 0
        for run in runs:
            raw_files = list(run.raw_files.order_by("-imported_at", "filename"))
            latest_raw = raw_files[0] if raw_files else None
            jobs = list(run.processing_jobs.order_by("-created_at"))
            latest_job = jobs[0] if jobs else None
            job_stats = _aggregate_job_stats(jobs)
            failed_count += 1 if latest_job and latest_job.status == ProcessingStatus.FAILED else 0
            active_count += 1 if latest_job and latest_job.status in {
                ProcessingStatus.QUEUED,
                ProcessingStatus.ASSIGNED,
                ProcessingStatus.RUNNING,
                ProcessingStatus.RETRYING,
            } else 0
            entry = getattr(run, "worklist_entry", None)
            include_in_plan = bool(entry and entry.is_active and entry.file_role in {
                RunFileRole.SAMPLE,
                RunFileRole.QC,
                RunFileRole.HYE,
                RunFileRole.PRTC,
                RunFileRole.PQ500,
                RunFileRole.LIBRARY,
                RunFileRole.BLANK,
                RunFileRole.TRUE_BLANK,
            })
            entry_metadata = entry.metadata if entry else {}
            entry_metadata = entry_metadata if isinstance(entry_metadata, dict) else {}
            sample_type = next(
                (
                    str(entry_metadata.get(key)).strip()
                    for key in ("sample_type", "well_type", "type", "vendor_sample_type")
                    if entry_metadata.get(key) not in (None, "")
                ),
                "",
            )
            planned_tags = {
                key: entry_metadata.get(key)
                for key in (
                    "sample_type", "well_type", "vendor_sample_type", "condition", "blank_type",
                    "qc_stage", "qc_material", "replicate", "plate_id", "well", "well_row", "well_column",
                )
            }
            planned_tags.update({
                "hye_pair": entry.hye_pair_label if entry else "",
                "block": entry.block_label if entry else "",
            })
            tags = {
                key: str(value).strip()
                for key, value in planned_tags.items()
                if value not in (None, "") and str(value).strip()
            }
            qc_program = str((entry.qc_program if entry and entry.qc_program else run.qc_program) or "").strip().lower()
            role = str((entry.file_role if entry else run.file_role) or RunFileRole.SAMPLE).strip().lower()
            qc_standard = entry.qc_standard if entry else None
            is_qc_run = role in {RunFileRole.QC, RunFileRole.HYE, RunFileRole.PRTC, RunFileRole.PQ500} or bool(qc_program) or bool(qc_standard)
            if is_qc_run:
                qc_label = qc_standard.name if qc_standard else (qc_program.upper() if qc_program else role.replace("_", " ").title())
                is_hye_qc = (
                    role == RunFileRole.HYE
                    or qc_program == QcProgram.HYE
                    or (qc_standard and (qc_standard.code == "hye" or qc_standard.analysis_type == "hye_ratio"))
                )
                if is_hye_qc:
                    qc_settings = global_presets.get("qc_hye")
                    preset_name = (
                        f"Global QC · {qc_label}"
                        if isinstance(qc_settings, dict) and qc_settings
                        else f"Global QC · {qc_label} (not configured)"
                    )
                else:
                    preset_name = f"QC workflow · {qc_label}"
            elif role in {RunFileRole.SAMPLE, RunFileRole.BLANK, RunFileRole.TRUE_BLANK, RunFileRole.LIBRARY}:
                worklist_metadata = entry.worklist.metadata if entry else {}
                worklist_metadata = worklist_metadata if isinstance(worklist_metadata, dict) else {}
                processing_plan = worklist_metadata.get("processing_plan") or {}
                processing_plan = processing_plan if isinstance(processing_plan, dict) else {}
                preset_refs = processing_plan.get("diann_sample_type_preset_refs") or {}
                preset_refs = preset_refs if isinstance(preset_refs, dict) else {}
                preset_id = _int_or_none(preset_refs.get("real_sample"))
                if preset_id:
                    if preset_id not in experiment_preset_names:
                        experiment_preset_names[preset_id] = DiannPreset.objects.filter(pk=preset_id).values_list("name", flat=True).first()
                    preset_name = experiment_preset_names[preset_id] or str(processing_plan.get("experiment_preset_name") or processing_plan.get("processing_preset") or "Experiment DIA-NN preset")
                else:
                    preset_name = str(processing_plan.get("experiment_preset_name") or processing_plan.get("processing_preset") or "Experiment DIA-NN preset")
            else:
                preset_name = "No DIA-NN preset"
            if include_in_plan:
                group_key = json.dumps(
                    [role, sample_type, qc_program, qc_standard.id if qc_standard else None, preset_name],
                    sort_keys=True,
                    default=str,
                )
                group = planned_groups.setdefault(
                    group_key,
                    {
                        "file_role": role,
                        "sample_type": sample_type,
                        "qc_program": qc_program,
                        "qc_standard": qc_standard.name if qc_standard else "",
                        "tags": {},
                        "_tag_values": {},
                        "preset_name": preset_name,
                        "planned_count": 0,
                        "uploaded_count": 0,
                    },
                )
                group["planned_count"] += 1
                group["uploaded_count"] += 1 if latest_raw else 0
                for tag, value in tags.items():
                    group["_tag_values"].setdefault(tag, set()).add(value)
            rows.append(
                {
                    "run": RunSerializer(run).data,
                    "sample": SampleSerializer(run.sample).data,
                    "worklist_entry_id": entry.id if entry else None,
                    "worklist_name": entry.worklist.name if entry else "",
                    "worklist_entry_metadata": entry.metadata if entry else {},
                    "raw_file": RawFileSerializer(latest_raw).data if latest_raw else None,
                    "raw_file_count": len(raw_files),
                    "processing_job": ProcessingJobSerializer(latest_job).data if latest_job else None,
                    "processing_job_count": len(jobs),
                    "stats": {
                        "protein_quant_count": ProteinQuant.objects.filter(job__in=jobs).count(),
                        "peptide_quant_count": PeptideQuant.objects.filter(job__in=jobs).count(),
                        **job_stats,
                        **_safe_spectrum_counts_for_raw_files(raw_files),
                    },
                }
            )

        health = "green"
        if failed_count:
            health = "red"
        elif summary["missing_raw_file_count"] or active_count:
            health = "yellow"

        planned_processing_groups = []
        for group in planned_groups.values():
            tag_values = group.pop("_tag_values", {})
            group["tags"] = {
                tag: ", ".join(sorted(values)[:5]) + (f", … +{len(values) - 5} more" if len(values) > 5 else "")
                for tag, values in sorted(tag_values.items())
            }
            planned_processing_groups.append(group)

        return Response(
            {
                "project": ProjectSerializer(project).data,
                "summary": summary,
                **({"experiment": ExperimentSerializer(experiment).data} if experiment else {}),
                "system_health": {
                    "status": health,
                    "failed_jobs": failed_count,
                    "active_jobs": active_count,
                    "missing_raw_files": summary["missing_raw_file_count"],
                },
                "runs": rows,
                "planned_processing_groups": planned_processing_groups,
            }
        )

    @action(detail=True, methods=["get"], url_path="diann-preflight")
    def diann_preflight(self, request, pk=None):
        project = self.get_object()
        experiment = _resolve_experiment_for_project(
            project_id=project.id,
            experiment_id=_int_or_none(request.query_params.get("experiment")),
        )
        if request.query_params.get("experiment") and experiment is None:
            raise ValidationError({"experiment": "Experiment does not belong to this project."})
        return Response(self._build_diann_preflight(project, experiment=experiment))

    @action(detail=True, methods=["post"], url_path="retrieve-uniprot-fasta")
    def retrieve_uniprot_fasta(self, request, pk=None):
        project = self.get_object()
        if not _can_manage_project_diann(request.user, project):
            raise PermissionDenied("Only members of the project lab can add project FASTA references.")
        organisms = _normalize_organisms(request.data.get("organisms"))
        experiment_id = _int_or_none(request.data.get("experiment"))
        experiment = _resolve_experiment_for_project(project_id=project.id, experiment_id=experiment_id)
        if experiment_id and experiment is None:
            raise ValidationError({"experiment": "Experiment does not belong to this project."})
        try:
            asset = resolve_project_fasta(organisms=organisms, project=project, experiment=experiment, user=request.user)
        except (OSError, ValueError) as exc:
            raise ValidationError({"fasta": str(exc)}) from exc
        return Response(ReferenceAssetSerializer(asset).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["patch"], url_path="diann-settings")
    def diann_settings(self, request, pk=None):
        project = self.get_object()
        if not _can_manage_project_diann(request.user, project):
            raise PermissionDenied("Only members of the project lab can save DIA-NN settings.")
        experiment = _resolve_experiment_for_project(
            project_id=project.id,
            experiment_id=_int_or_none(request.query_params.get("experiment") or request.data.get("experiment")),
        )
        if experiment is None:
            raise ValidationError({"experiment": "An experiment with a processing worklist is required."})
        worklist = (
            AcquisitionWorklist.objects.filter(experiment=experiment)
            .order_by("-updated_at", "-created_at")
            .first()
        )
        pipeline_id = (worklist.metadata or {}).get("processing_pipeline_id") if worklist else None
        pipeline = ProcessingPipeline.objects.filter(pk=pipeline_id).first() if pipeline_id else None
        if not pipeline:
            raise ValidationError({"settings": "This experiment does not have a project processing pipeline yet."})

        preset_id = _int_or_none(request.data.get("preset_id"))
        selected_preset = None
        if preset_id:
            selected_preset = DiannPreset.objects.filter(pk=preset_id, active=True).filter(
                Q(project__isnull=True) | Q(project=project)
            ).first()
            if not selected_preset:
                raise ValidationError({"preset_id": "Choose an active shared or project DIA-NN preset."})
            if "hye" in selected_preset.name.lower():
                raise ValidationError({"preset_id": "HYE presets are managed globally for QC and cannot be applied as experiment presets."})
        organisms = request.data.get("organisms")
        normalized_organisms = _normalize_organisms(organisms) if organisms is not None else None

        incoming = request.data.get("settings", request.data.get("experimental_tags", {}))
        sample_type = str(request.data.get("sample_type") or "real_sample").strip().lower()
        if sample_type == "qc_hye":
            raise ValidationError({"sample_type": "QC / HYE DIA-NN settings are global system settings, not experiment presets."})
        if sample_type not in {"real_sample", "blank", "library"}:
            raise ValidationError({"sample_type": "Choose the experiment preset for real_sample, blank, or library."})
        # Keep older clients compatible while storing one experiment profile for all non-QC roles.
        sample_type = "real_sample"
        if not isinstance(incoming, dict):
            raise ValidationError({"settings": "Settings must be a JSON object."})
        project_parameters = (worklist.metadata or {}).get("processing_plan") or pipeline.parameters or {}
        sample_presets = dict(project_parameters.get("diann_sample_type_presets") or {})
        sample_preset_refs = dict(project_parameters.get("diann_sample_type_preset_refs") or {})
        current_parameters = {key: value for key, value in project_parameters.items() if key != "diann_sample_type_presets"}
        current = normalize_diann_settings(current_parameters)
        proposed = normalize_diann_settings(incoming)
        merged = {
            **{key: value for key, value in current.items() if key != "tags"},
            **{key: value for key, value in proposed.items() if key != "tags"},
            "tags": {
                "experimental": {
                    **(current.get("tags", {}).get("experimental") or {}),
                    **(proposed.get("tags", {}).get("experimental") or {}),
                },
                "performance": site_performance_tags(),
            },
        }
        merged["tags"]["performance"].setdefault("threads", 8)
        validation_errors = validate_diann_pipeline_settings(merged, allow_performance_tags=True)
        if validation_errors:
            raise ValidationError({"settings": validation_errors})
        sample_presets[sample_type] = merged
        requested_preset_name = str(request.data.get("preset_name") or "").strip()
        experiment_preset_name = selected_preset.name if selected_preset else requested_preset_name
        if not experiment_preset_name:
            experiment_preset_name = str(project_parameters.get("experiment_preset_name") or "Custom DIA-NN settings")
        if selected_preset:
            sample_preset_refs[sample_type] = selected_preset.id
        else:
            sample_preset_refs.pop(sample_type, None)
        pipeline.parameters = {
            **project_parameters,
            "diann_sample_type_presets": sample_presets,
            "diann_sample_type_preset_refs": sample_preset_refs,
            "experiment_preset_name": experiment_preset_name,
            **{key: value for key, value in merged.items() if key not in {"tags", "settings", "options"}},
            "settings": merged,
            "tags": merged["tags"],
            "options": _diann_command_options(merged),
        }
        pipeline.save(update_fields=["parameters", "updated_at"])
        worklist_metadata = dict(worklist.metadata or {})
        worklist_metadata["processing_plan"] = pipeline.parameters
        worklist.save(update_fields=["metadata", "updated_at"])
        if normalized_organisms is not None:
            experiment_metadata = dict(experiment.metadata or {})
            diann_metadata = dict(experiment_metadata.get("diann") or {})
            diann_metadata["organisms"] = normalized_organisms
            experiment_metadata["diann"] = diann_metadata
            experiment.metadata = experiment_metadata
            experiment.save(update_fields=["metadata", "updated_at"])
        record_pipeline_event(
            event_type=PipelineEventType.SETTINGS_UPDATED,
            project=project,
            experiment=experiment,
            actor=request.user,
            message="Project DIA-NN settings updated.",
            payload={
                "pipeline_id": pipeline.id,
                "preset_id": selected_preset.id if selected_preset else None,
                "organisms": normalized_organisms,
                "experimental_tags": merged["tags"]["experimental"],
            },
        )
        return Response(self._build_diann_preflight(project, experiment=experiment))

    @action(detail=True, methods=["post"], url_path="reanalyze-run")
    def reanalyze_run(self, request, pk=None):
        project = self.get_object()
        run_id = _int_or_none(request.data.get("run_id"))
        run = Run.objects.filter(pk=run_id, sample__experiment__project=project).select_related("sample").first()
        if not run:
            raise ValidationError({"run_id": "Choose a run in this project."})
        raw_file = run.raw_files.order_by("-imported_at", "-id").first()
        if not raw_file:
            raise ValidationError({"run_id": "This run has no imported raw file to reanalyze."})
        entry = WorklistEntry.objects.filter(run=run).select_related("worklist").order_by("-worklist__updated_at", "-id").first()
        pipeline_id = (entry.worklist.metadata or {}).get("processing_pipeline_id") if entry else None
        pipeline = ProcessingPipeline.objects.filter(pk=pipeline_id).first() if pipeline_id else None
        if not pipeline:
            raise ValidationError({"run_id": "This run's worklist has no DIA-NN processing pipeline."})
        validation_errors = validate_diann_pipeline_settings(pipeline.parameters or {}, allow_performance_tags=True)
        if validation_errors:
            raise ValidationError({"diann_settings": validation_errors})
        job = ProcessingJob.objects.create(
            run=run,
            raw_file=raw_file,
            pipeline=pipeline,
            status=ProcessingStatus.QUEUED,
            metadata={
                "queued_by": "project_reanalysis",
                "reanalyze_run": True,
                "worklist_entry_id": entry.id if entry else None,
                "required_engine": _required_engine_for_pipeline(pipeline),
            },
        )
        return Response(ProcessingJobSerializer(job).data, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"], url_path="reanalyze")
    def reanalyze(self, request, pk=None):
        project = self.get_object()
        experiment = _resolve_experiment_for_project(
            project_id=project.id,
            experiment_id=_int_or_none(request.data.get("experiment")),
        )
        if request.data.get("experiment") and experiment is None:
            raise ValidationError({"experiment": "Experiment does not belong to this project."})
        executor = str(request.data.get("executor") or AnalysisExecutor.LOCAL).strip().lower()
        pipeline_id = _int_or_none(request.data.get("pipeline_id"))
        organisms = request.data.get("organisms")
        diann_settings = request.data.get("diann_settings") or {}
        run_ids = request.data.get("run_ids")
        if run_ids is not None and not isinstance(run_ids, list):
            raise ValidationError({"run_ids": "Provide selected real-sample run IDs as a list."})
        sample_type = str(request.data.get("sample_type") or "real_sample").strip().lower()
        if sample_type != "real_sample":
            raise ValidationError({"sample_type": "Experiment reanalysis uses the saved non-QC experiment preset."})
        speclib_mode = str(request.data.get("speclib_mode") or "reuse").strip().lower()
        speclib_path = str(request.data.get("speclib_path") or "").strip()
        if speclib_mode not in {"reuse", "rebuild", "custom"}:
            raise ValidationError({"speclib_mode": "Choose reuse, rebuild, or custom."})
        if speclib_mode == "custom" and not speclib_path:
            raise ValidationError({"speclib_path": "A shared spectral library path is required for custom mode."})
        if not isinstance(diann_settings, dict):
            raise ValidationError({"diann_settings": "DIA-NN overrides must be a JSON object."})
        if organisms:
            organisms = _normalize_organisms(organisms)
        if experiment and not diann_settings:
            worklist = AcquisitionWorklist.objects.filter(experiment=experiment).order_by("-updated_at", "-created_at").first()
            pipeline_id_for_experiment = (worklist.metadata or {}).get("processing_pipeline_id") if worklist else None
            pipeline_for_experiment = ProcessingPipeline.objects.filter(pk=pipeline_id_for_experiment).first() if pipeline_id_for_experiment else None
            project_presets = ((pipeline_for_experiment.parameters or {}).get("diann_sample_type_presets") or {}) if pipeline_for_experiment else {}
            deployment_setting = _deployment_setting()
            deployment_metadata = deployment_setting.metadata if deployment_setting else {}
            deployment_metadata = deployment_metadata if isinstance(deployment_metadata, dict) else {}
            global_diann = deployment_metadata.get("diann") if isinstance(deployment_metadata.get("diann"), dict) else {}
            global_presets = global_diann.get("sample_type_presets") if isinstance(global_diann.get("sample_type_presets"), dict) else {}
            diann_settings = project_presets.get(sample_type) or global_presets.get(sample_type) or {}
        try:
            batches = queue_project_analysis_batches(
                project=project,
                user=request.user,
                experiment=experiment,
                pipeline_id=pipeline_id,
                executor=executor,
                organisms=organisms,
                diann_settings=diann_settings,
                sample_type=sample_type,
                speclib_mode=speclib_mode,
                speclib_path=speclib_path,
                run_ids=run_ids,
            )
        except ValueError as exc:
            raise ValidationError({"analysis": str(exc)}) from exc
        return Response(AnalysisBatchSerializer(batches, many=True).data, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"], url_path="import-worklist")
    def import_worklist(self, request, pk=None):
        project = self.get_object()
        serializer = WorklistImportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        organisms = _normalize_organisms(
            data.get("organisms") or (project.metadata or {}).get("organisms") or ["human", "yeast", "ecoli"]
        )
        configuration = data.get("instrument_configuration")
        if configuration and configuration.facility_id != project.lab.facility_id:
            raise ValidationError({"instrument_configuration": "The selected LC-MS setup must belong to the project's facility."})

        with transaction.atomic():
            experiment, _created = Experiment.objects.get_or_create(
                project=project,
                name=data["experiment_name"],
                defaults={
                    "created_by": request.user,
                    "metadata": {"setup_source": "worklist_import"},
                },
            )
            experiment_metadata = dict(experiment.metadata or {})
            experiment_metadata["organisms"] = organisms
            experiment_diann = dict(experiment_metadata.get("diann") or {})
            experiment_diann["organisms"] = organisms
            experiment_metadata["diann"] = experiment_diann
            experiment.metadata = experiment_metadata
            experiment.save(update_fields=["metadata", "updated_at"])
            project_metadata = dict(project.metadata or {})
            project_metadata.setdefault("organisms", organisms)
            project_diann = dict(project_metadata.get("diann") or {})
            project_diann.setdefault("organisms", project_metadata["organisms"])
            project_metadata["diann"] = project_diann
            project.metadata = project_metadata
            project.save(update_fields=["metadata", "updated_at"])
            pipeline = self._create_or_update_diann_pipeline(
                {
                    "organisms": organisms,
                    "diann_settings": {},
                    "diann_version": data["diann_version"],
                    "processing_preset": DIANN_PRESET_FASTA_SEARCH,
                }
            )
            worklist, _created = AcquisitionWorklist.objects.get_or_create(
                experiment=experiment,
                name=data["worklist_name"],
                defaults={
                    "status": WorklistStatus.READY,
                    "generated_by": request.user,
                    "configuration": configuration,
                    "notes": "Imported from LC-MS worklist file.",
                    "metadata": {
                        "setup_source": "worklist_import",
                        "processing_pipeline_id": pipeline.id,
                        "processing_plan": pipeline.parameters,
                        "acquisition_agent_matching": "expected_filename",
                        "hye_target_profile": hye_target_profile_snapshot(data.get("hye_target_profile")),
                        "instrument_configuration_snapshot": _instrument_configuration_snapshot(configuration),
                    },
                },
            )
            if not _created and (worklist.status in {WorklistStatus.ACQUIRING, WorklistStatus.COMPLETE} or worklist.frozen_at):
                raise ValidationError({"worklist": "This worklist is frozen or already acquiring; create a new revision."})
            if not _created:
                worklist.revision += 1
            worklist.status = WorklistStatus.READY
            worklist.generated_by = worklist.generated_by or request.user
            if configuration:
                worklist.configuration = configuration
            worklist.metadata = {
                **(worklist.metadata or {}),
                "setup_source": "worklist_import",
                "processing_pipeline_id": pipeline.id,
                "processing_plan": pipeline.parameters,
                "acquisition_agent_matching": "expected_filename",
                "hye_target_profile": (worklist.metadata or {}).get("hye_target_profile") or hye_target_profile_snapshot(data.get("hye_target_profile")),
                "instrument_configuration_snapshot": _instrument_configuration_snapshot(configuration or worklist.configuration),
                "source_files": {
                    "ms": data.get("ms_filename", ""),
                    "lc": data.get("lc_filename", ""),
                },
                **({"generator_metadata": {
                    **((worklist.metadata or {}).get("generator_metadata") or {}),
                    **data["generator_metadata"],
                }} if data.get("generator_metadata") else {}),
                "lc_worklist": {
                    "filename": data.get("lc_filename", ""),
                    "row_count": len(data.get("lc_rows", [])),
                    "rows": data.get("lc_rows", []),
                } if data.get("lc_rows") else None,
            }
            worklist.save(update_fields=["status", "revision", "generated_by", "configuration", "metadata", "updated_at"])

            existing_by_position = {
                entry.position: entry for entry in worklist.entries.select_related("run", "run__sample")
            }
            incoming_positions = {row["position"] for row in data["rows"]}
            samples = []
            runs = []
            entries = []
            for row in sorted(data["rows"], key=lambda item: item["position"]):
                metadata = {
                    **(row.get("metadata") or {}),
                    "setup_source": "worklist_import",
                    "instrument_configuration_snapshot": _instrument_configuration_snapshot(configuration),
                    "condition": row.get("condition", ""),
                    "qc_program": row.get("qc_program", ""),
                    "file_role": row["file_role"],
                    "hye_pair_label": row.get("hye_pair_label", ""),
                    "synthetic_peptides_present": row.get("qc_program") == QcProgram.PRTC,
                    "qc_standard_snapshot": row["qc_standard"].snapshot() if row.get("qc_standard") else {},
                    "plate_id": row.get("plate", ""),
                    **_well_coordinates(row.get("well", "")),
                }
                sample, _created = Sample.objects.get_or_create(
                    experiment=experiment,
                    name=row["sample_name"],
                    defaults={
                        "external_id": f"{project.code}-{row['sample_name']}",
                        "submitted_by": request.user,
                        "metadata": metadata,
                    },
                )
                sample.metadata = {**(sample.metadata or {}), **metadata}
                sample.save(update_fields=["metadata", "updated_at"])

                run_name = row.get("run_name") or f"{project.code}-{row['position']:03d}-{sample.name}"
                entry = existing_by_position.get(row["position"])
                if entry:
                    run = entry.run
                    if configuration:
                        run.configuration = configuration
                    run.sample = sample
                    run.run_name = run_name
                    run.status = row.get("status", run.status)
                    run.file_role = row["file_role"]
                    run.qc_program = row.get("qc_program", "")
                    run.qc_standard = row.get("qc_standard")
                    run.expected_filename = row["expected_filename"]
                    run.worklist_position = row["position"]
                    run.hye_pair_label = row.get("hye_pair_label", "")
                    run.metadata = {**(run.metadata or {}), **metadata, "expected_filename": row["expected_filename"]}
                    run.save(
                        update_fields=[
                            "configuration",
                            "sample",
                            "run_name",
                            "status",
                            "file_role",
                            "qc_program",
                            "qc_standard",
                            "expected_filename",
                            "worklist_position",
                            "hye_pair_label",
                            "metadata",
                            "updated_at",
                        ]
                    )
                    entry.file_role = row["file_role"]
                    entry.qc_program = row.get("qc_program", "")
                    entry.qc_standard = row.get("qc_standard")
                    entry.expected_filename = row["expected_filename"]
                    entry.hye_pair_label = row.get("hye_pair_label", "")
                    entry.notes = row.get("notes", "")
                    entry.is_active = True
                    entry.metadata = {
                        **(entry.metadata or {}),
                        **metadata,
                        "sample_name": sample.name,
                        "sample_external_id": sample.external_id,
                        "acquisition_agent_match_key": row["expected_filename"],
                    }
                    entry.save()
                else:
                    run = Run.objects.create(
                        sample=sample,
                        configuration=configuration,
                        run_name=run_name,
                        status=row.get("status", RunStatus.PLANNED),
                        file_role=row["file_role"],
                        qc_program=row.get("qc_program", ""),
                        qc_standard=row.get("qc_standard"),
                        expected_filename=row["expected_filename"],
                        worklist_position=row["position"],
                        hye_pair_label=row.get("hye_pair_label", ""),
                        metadata={**metadata, "expected_filename": row["expected_filename"]},
                    )
                    entry = WorklistEntry.objects.create(
                        worklist=worklist,
                        run=run,
                        position=row["position"],
                        file_role=row["file_role"],
                        qc_program=row.get("qc_program", ""),
                        qc_standard=row.get("qc_standard"),
                        expected_filename=row["expected_filename"],
                        hye_pair_label=row.get("hye_pair_label", ""),
                        is_active=True,
                        block_label=f"Block {math.ceil(row['position'] / 24)}",
                        notes=row.get("notes", ""),
                        metadata={
                            **metadata,
                            "sample_name": sample.name,
                            "sample_external_id": sample.external_id,
                            "acquisition_agent_match_key": row["expected_filename"],
                        },
                    )
                samples.append(sample)
                runs.append(run)
                entries.append(entry)

            # A revised import is authoritative for this worklist. Retire
            # omitted rows instead of leaving stale expected filenames active
            # in the acquisition agent and completion calculation.
            for position, entry in existing_by_position.items():
                if position not in incoming_positions and entry.is_active:
                    entry.is_active = False
                    entry.save(update_fields=["is_active", "updated_at"])

        assigned_agent_id = (project.metadata or {}).get("acquisition_agent_id")
        if assigned_agent_id:
            agent = AcquisitionAgent.objects.filter(pk=assigned_agent_id, active=True).first()
            if agent:
                _sync_project_acquisition_routes(project, agent)

        return Response(
            {
                "worklist": AcquisitionWorklistSerializer(worklist).data,
                "samples_imported": len({sample.id for sample in samples}),
                "runs_imported": len({run.id for run in runs}),
                "worklist_entries_imported": len({entry.id for entry in entries}),
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="queue-ready-runs")
    def queue_ready_runs(self, request, pk=None):
        project = self.get_object()
        experiment = _resolve_experiment_for_project(
            project_id=project.id,
            experiment_id=_int_or_none(request.data.get("experiment") or request.query_params.get("experiment")),
        )
        if (request.data.get("experiment") or request.query_params.get("experiment")) and experiment is None:
            raise ValidationError({"experiment": "Experiment does not belong to this project."})
        raw_files = RawFile.objects.filter(
            run__sample__experiment__project=project,
            run__isnull=False,
            run__processing_jobs__isnull=True,
        ).select_related("run")
        if experiment:
            raw_files = raw_files.filter(run__sample__experiment=experiment)
        queued_jobs = []
        for raw_file in raw_files:
            job = _queue_processing_job_for_raw_file(raw_file)
            if job:
                queued_jobs.append(job)

        return Response(
            {
                "queued": len(queued_jobs),
                "jobs": ProcessingJobSerializer(queued_jobs, many=True).data,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="queue-runs")
    def queue_runs(self, request, pk=None):
        project = self.get_object()
        serializer = QueueRunsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run_ids = serializer.validated_data["run_ids"]
        experiment = _resolve_experiment_for_project(
            project_id=project.id,
            experiment_id=_int_or_none(request.data.get("experiment") or request.query_params.get("experiment")),
        )
        if (request.data.get("experiment") or request.query_params.get("experiment")) and experiment is None:
            raise ValidationError({"experiment": "Experiment does not belong to this project."})
        raw_files = RawFile.objects.filter(
            run__sample__experiment__project=project,
            run_id__in=run_ids,
            run__isnull=False,
            run__processing_jobs__isnull=True,
        ).select_related("run")
        if experiment:
            raw_files = raw_files.filter(run__sample__experiment=experiment)
        queued_jobs = []
        for raw_file in raw_files:
            job = _queue_processing_job_for_raw_file(raw_file)
            if job:
                queued_jobs.append(job)

        return Response(
            {
                "requested": len(set(run_ids)),
                "queued": len(queued_jobs),
                "jobs": ProcessingJobSerializer(queued_jobs, many=True).data,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="rerun-latest-diann-batch")
    def rerun_latest_diann_batch(self, request, pk=None):
        project = self.get_object()
        try:
            result = rerun_latest_diann_batch(project_code=project.code)
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="pre-acquisition-setup")
    def pre_acquisition_setup(self, request):
        serializer = ProjectPreAcquisitionSetupSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        lab = data.get("lab") or self._default_lab_for_user(request.user)
        if lab is None:
            raise ValidationError({"lab": "No lab was provided and no active lab membership was found."})
        if not is_admin(request.user) and lab.id not in set(active_lab_ids(request.user)):
            raise PermissionDenied("This project targets a lab outside your membership scope.")

        configuration = data.get("instrument_configuration")
        if configuration and configuration.facility_id != lab.facility_id:
            raise ValidationError(
                {"instrument_configuration": "Configuration must belong to the selected lab facility."}
            )

        with transaction.atomic():
            project = Project.objects.create(
                lab=lab,
                title=data["title"],
                code=data["code"],
                pi=getattr(lab, "pi", None) or request.user,
                owner=request.user,
                metadata={"organisms": data["organisms"], "diann": {"organisms": data["organisms"]}},
                description=(
                    "Pre-acquisition project generated from MSConnect setup. "
                    "Expected filenames are available before LC-MS acquisition."
                ),
            )
            experiment = Experiment.objects.create(
                project=project,
                name=data["experiment_name"],
                created_by=request.user,
                metadata={
                    "setup_source": "pre_acquisition_setup",
                    "healthy_count": data["healthy_count"],
                    "diseased_count": data["diseased_count"],
                    "sample_metadata_mode": "sample_rows" if data["sample_rows"] else "counts",
                    "plate_type": data["plate_type"],
                    "organisms": data["organisms"],
                    "diann": {"organisms": data["organisms"]},
                },
            )
            pipeline = self._create_or_update_diann_pipeline(
                data, user=request.user, project=project, experiment=experiment
            )
            worklist = AcquisitionWorklist.objects.create(
                experiment=experiment,
                name=data["worklist_name"],
                configuration=configuration,
                status=WorklistStatus.READY,
                generated_by=request.user,
                notes="Generated before acquisition so acquisition agents can match expected raw filenames.",
                metadata={
                    "setup_source": "pre_acquisition_setup",
                    "processing_pipeline_id": pipeline.id,
                    "processing_plan": pipeline.parameters,
                    "hye_interval": data["hye_interval"],
                    "hye_target_profile": hye_target_profile_snapshot(data.get("hye_target_profile")),
                    "instrument_configuration_snapshot": _instrument_configuration_snapshot(configuration),
                    "plate_type": data["plate_type"],
                    "acquisition_agent_matching": "expected_filename",
                    "export_targets": ["thermo_ms_sequence", "lc_injection_sequence"],
                    "reference_assets": pipeline.parameters.get("reference_assets", {}),
                },
            )
            samples, runs, entries = self._build_pre_acquisition_entries(
                request=request,
                project=project,
                experiment=experiment,
                worklist=worklist,
                configuration=configuration,
                data=data,
            )

        return Response(
            {
                "project": ProjectSerializer(project).data,
                "experiment": ExperimentSerializer(experiment).data,
                "worklist": AcquisitionWorklistSerializer(worklist).data,
                "pipeline": ProcessingPipelineSerializer(pipeline).data,
                "samples_created": len(samples),
                "runs_created": len(runs),
                "worklist_entries_created": len(entries),
                "expected_filenames": [entry.expected_filename for entry in entries],
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=["post"], url_path="pre-acquisition-preflight")
    def pre_acquisition_preflight(self, request):
        serializer = ProjectPreAcquisitionSetupSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        lab = data.get("lab") or self._default_lab_for_user(request.user)
        if lab is None:
            raise ValidationError({"lab": "No lab was provided and no active lab membership was found."})
        if not is_admin(request.user) and lab.id not in set(active_lab_ids(request.user)):
            raise PermissionDenied("This project targets a lab outside your membership scope.")

        configuration = data.get("instrument_configuration")
        if configuration and configuration.facility_id != lab.facility_id:
            raise ValidationError(
                {"instrument_configuration": "Configuration must belong to the selected lab facility."}
            )

        parameters = self._build_diann_pipeline_parameters(data, user=request.user)
        validation_errors = validate_diann_pipeline_settings(parameters, allow_performance_tags=True)
        normalized = normalize_diann_settings(parameters)
        tags = normalized.get("tags") or {}
        sample_count = int(data["sample_count"] or 0)
        planned_runs = sample_count + (sample_count // data["hye_interval"]) * 2 if data["hye_interval"] else sample_count
        source = "site_defaults"
        source_label = "Draft setup preview"
        source_detail = "This preview reflects the draft setup, including site-controlled performance tags, before project creation."

        return Response(
            {
                "title": data["title"],
                "code": data["code"],
                "source": source,
                "source_label": source_label,
                "source_detail": source_detail,
                "lab": LabSerializer(lab).data,
                "instrument_configuration": InstrumentConfigurationSerializer(configuration).data if configuration else None,
                "sample_count": sample_count,
                "healthy_count": data["healthy_count"],
                "diseased_count": data["diseased_count"],
                "hye_interval": data["hye_interval"],
                "hye_target_profile": hye_target_profile_snapshot(data.get("hye_target_profile")),
                "planned_runs": planned_runs,
                "processing_preset": data["processing_preset"],
                "diann_version": data["diann_version"],
                "speclib_mode": _diann_speclib_mode(data["processing_preset"]),
                "reference_assets": parameters.get("reference_assets", {}),
                "settings": normalized,
                "performance_tags": tags.get("performance") or {},
                "experimental_tags": tags.get("experimental") or {},
                "options": _diann_command_options(parameters),
                "validation_errors": validation_errors,
                "is_valid": not validation_errors,
            },
            status=status.HTTP_200_OK,
        )

    def _default_lab_for_user(self, user):
        membership = LabMembership.objects.select_related("lab").filter(user=user, active=True).order_by("id").first()
        if membership:
            return membership.lab
        if is_admin(user):
            return Lab.objects.order_by("id").first()
        return None

    def _next_quick_start_code(self, title):
        prefix = _filename_token(title)[:12] or "PROJECT"
        today = timezone.localdate().strftime("%y%m%d")
        base = f"{prefix}-{today}"
        candidate = base
        index = 1
        while Project.objects.filter(code=candidate).exists():
            index += 1
            candidate = f"{base}-{index}"
        return candidate

    def _build_diann_pipeline_parameters(self, data, *, user=None, project=None, experiment=None):
        reference_assets = _resolve_reference_assets(data, user=user, project=project, experiment=experiment)
        if project:
            requested_scope = str(data.get("speclib_scope") or "experiment")
            for asset in (
                _find_reference_asset(data.get("fasta_reference_asset_id"), ReferenceAssetType.FASTA, user=user, project=project, experiment=experiment),
                _find_reference_asset(data.get("speclib_reference_asset_id"), ReferenceAssetType.SPECTRAL_LIBRARY, user=user, project=project, experiment=experiment),
            ):
                if asset and not asset.project_id:
                    asset.project = project
                    asset.scope = requested_scope
                    asset.experiment = experiment if requested_scope == "experiment" else None
                    asset.save(update_fields=["project", "experiment", "scope", "updated_at"])
            fasta_asset = _find_reference_asset(
                data.get("fasta_reference_asset_id"),
                ReferenceAssetType.FASTA,
                user=user,
                project=project,
                experiment=experiment,
            )
            library_asset = _find_reference_asset(
                data.get("speclib_reference_asset_id"),
                ReferenceAssetType.SPECTRAL_LIBRARY,
                user=user,
                project=project,
                experiment=experiment,
            )
            if fasta_asset and library_asset:
                fasta_metadata = fasta_asset.metadata or {}
                organisms = fasta_metadata.get("organisms") or []
                if isinstance(organisms, str):
                    organisms = [organisms]
                if not organisms:
                    aliases = {
                        "homo sapiens": "human",
                        "mus musculus": "mouse",
                        "rattus norvegicus": "rat",
                        "sus scrofa": "pig",
                        "saccharomyces cerevisiae": "yeast",
                        "escherichia coli": "ecoli",
                    }
                    species = str(fasta_metadata.get("organism") or "").strip().lower()
                    organisms = [aliases[species]] if species in aliases else []
                library_metadata = dict(library_asset.metadata or {})
                library_metadata.update({
                    "paired_fasta_asset_id": fasta_asset.id,
                    "paired_fasta_filename": fasta_asset.filename,
                    "paired_fasta_path": fasta_asset.storage_path,
                    "paired_fasta_checksum_sha256": fasta_asset.checksum_sha256,
                    "paired_fasta_organisms": organisms,
                })
                library_asset.metadata = library_metadata
                library_asset.save(update_fields=["metadata", "updated_at"])
        preset_name = _normalize_diann_preset_name(data.get("processing_preset", ""))
        preset_settings = normalize_diann_settings(_diann_settings_for_preset(preset_name))
        user_settings = normalize_diann_settings(_ensure_dict(data.get("diann_settings"), field_name="diann_settings"))
        merged_settings = {
            **{key: value for key, value in preset_settings.items() if key != "tags"},
            **{key: value for key, value in user_settings.items() if key != "tags"},
        }
        performance_tags = {
            **(preset_settings.get("tags", {}).get("performance") or {}),
            **(user_settings.get("tags", {}).get("performance") or {}),
            **site_performance_tags(),
        }
        performance_tags.setdefault("threads", 8)
        experimental_tags = {
            **(preset_settings.get("tags", {}).get("experimental") or {}),
            **(user_settings.get("tags", {}).get("experimental") or {}),
        }
        effective_settings = {
            **merged_settings,
            **experimental_tags,
            **performance_tags,
            "tags": {
                "performance": performance_tags,
                "experimental": experimental_tags,
            },
        }
        speclib_mode = _diann_speclib_mode(preset_name)
        temp_value = str((effective_settings.get("tags", {}).get("performance") or {}).get("temp") or "").strip()
        fasta_path = str(effective_settings.get("fasta") or reference_assets["fasta_path"])
        library_path = str(effective_settings.get("library") or "")
        library_source = ""
        out_library = str(effective_settings.get("out_library") or "")
        generate_speclib = _boolish(effective_settings.get("generate_speclib"))
        fasta_search = _boolish(effective_settings.get("fasta_search"))
        if speclib_mode == "reuse":
            is_presaved_pair = preset_name in {DIANN_PRESET_HUMAN_SPECLIB, DIANN_PRESET_HYE_SPECLIB}
            library_source = "presaved_reference_path" if is_presaved_pair else "preferred_speclib_path"
            library_path = str(
                (reference_assets.get("speclib_asset") or {}).get("path")
                or reference_assets.get("speclib_path")
                or ""
            )
            if is_presaved_pair:
                expected_organisms = {"human"} if preset_name == DIANN_PRESET_HUMAN_SPECLIB else {"human", "yeast", "ecoli"}
                if set(reference_assets.get("organisms") or []) != expected_organisms:
                    raise ValidationError({"organisms": f"{preset_name} requires {', '.join(sorted(expected_organisms))}."})
                fasta_path = str(reference_assets.get("fasta_path") or "").strip()
                if not fasta_path or not Path(fasta_path).is_file():
                    raise ValidationError({"fasta_path": f"The saved FASTA is unavailable: {fasta_path or '(not set)'}"})
                if not library_path or not Path(library_path).is_file():
                    raise ValidationError({"speclib_path": f"The saved spectral library is unavailable: {library_path or '(not set)'}"})
                fasta_search = True
            else:
                fasta_path = ""
                fasta_search = False
            out_library = ""
            generate_speclib = False
        elif speclib_mode == "fasta_search":
            fasta_path = str(reference_assets.get("fasta_path") or fasta_path).strip()
            library_path = ""
            library_source = ""
            out_library = ""
            generate_speclib = False
            fasta_search = True
        elif speclib_mode == "smoke":
            fasta_path = ""
            library_path = ""
            out_library = ""
            generate_speclib = False
            fasta_search = False
        effective_settings = {
            **effective_settings,
            "fasta": fasta_path,
            "library": library_path,
            "library_source": library_source,
            "out_library": out_library,
            "generate_speclib": generate_speclib,
            "fasta_search": fasta_search,
        }
        parameters = {
            "engine": "diann",
            "adapter": "diann",
            "execution_mode": "nextflow",
            "nextflow_workflow": "/opt/msconnect/nextflow/diann/main.nf",
            "nextflow_config": "/opt/msconnect/nextflow/diann/nextflow.config",
            "nextflow_profile": "local",
            "nextflow_version_catalog": "/opt/msconnect/nextflow/diann/versions.json",
            "cli_script": "/opt/msconnect/diann_search.py",
            "diann_version": str(data.get("diann_version") or "2.7.0"),
            "required_engine": "diann",
            "required_engine_version": str(data.get("diann_version") or "2.7.0"),
            "requires_mzml_input": False,
            "executable": "diann",
            "version_command": ["diann"],
            "report": str(effective_settings.get("report") or "diann-first-pass.parquet"),
            "fasta": fasta_path,
            "library": library_path,
            "library_source": library_source,
            "out_library": out_library,
            "generate_speclib": generate_speclib,
            "fasta_search": fasta_search,
            "fasta_path": reference_assets["fasta_path"],
            "speclib_path": reference_assets["speclib_path"],
            "reference_assets": reference_assets,
            "processing_preset": preset_name,
            "settings": effective_settings,
            "tags": effective_settings["tags"],
            "options": _diann_command_options(effective_settings),
            "project_level_rollup": {
                "enabled": True,
                "mode": "combine_runs_after_run_level_processing",
                "future_executor": "supercomputer",
            },
            "speclib_policy": {
                "scope": str(data.get("speclib_scope") or "experiment"),
                "build_runs": int(data.get("speclib_build_runs") or 1),
                "reuse_after_build": True,
            },
        }
        if temp_value:
            parameters["temp"] = temp_value
        return resolve_pipeline_parameters(parameters, engine="diann")

    def _create_or_update_diann_pipeline(self, data, *, user=None, project=None, experiment=None):
        parameters = self._build_diann_pipeline_parameters(data, user=user, project=project, experiment=experiment)
        pipeline, _created = ProcessingPipeline.objects.update_or_create(
            name="DIA-NN",
            version=data["diann_version"],
            defaults={
                "container_image": f"msconnect-processor-diann:{data.get('diann_version') or '2.7.0'}-nextflow",
                "parameters": parameters,
            },
        )
        return pipeline

    def _build_diann_preflight(self, project, experiment=None):
        worklist = (
            AcquisitionWorklist.objects.filter(experiment__project=project)
            .order_by("-updated_at", "-created_at")
            .first()
        )
        if experiment:
            worklist = (
                AcquisitionWorklist.objects.filter(experiment=experiment)
                .order_by("-updated_at", "-created_at")
                .first()
            )
        pipeline = None
        if worklist:
            pipeline_id = (worklist.metadata or {}).get("processing_pipeline_id")
            if pipeline_id:
                pipeline = ProcessingPipeline.objects.filter(pk=pipeline_id).first()

        if pipeline:
            parameters = (worklist.metadata or {}).get("processing_plan") or pipeline.parameters or {}
            organism_hint = (
                organism_selection(
                    (experiment.metadata or {}).get("diann") if experiment else {},
                    experiment.metadata if experiment else {},
                    (project.metadata or {}).get("diann"),
                    project.metadata or {},
                )
                or (experiment.metadata if experiment else {}).get("organisms")
                or (project.metadata or {}).get("organisms")
            )
            selected_organisms = _normalize_organisms(
                organism_hint
            ) if organism_hint else []
            processing_preset = str(parameters.get("experiment_preset_name") or parameters.get("processing_preset") or "")
            diann_version = pipeline.version
            speclib_mode = _diann_speclib_mode(processing_preset)
            source = "project_pipeline"
            source_label = "Project pipeline"
            source_detail = f"Using processing pipeline {pipeline.name} {pipeline.version}."
        else:
            organism_hint = (
                organism_selection(
                    (experiment.metadata or {}).get("diann") if experiment else {},
                    experiment.metadata if experiment else {},
                    (project.metadata or {}).get("diann"),
                    project.metadata or {},
                )
                or (experiment.metadata if experiment else {}).get("organisms")
                or (project.metadata or {}).get("organisms")
            )
            selected_organisms = _normalize_organisms(
                organism_hint
            ) if organism_hint else []
            parameters = self._build_diann_pipeline_parameters(
                {
                    "organisms": selected_organisms,
                    "diann_settings": {},
                    "diann_version": "2.7.0",
                    "processing_preset": DIANN_PRESET_FASTA_SEARCH,
                }
            )
            processing_preset = DIANN_PRESET_FASTA_SEARCH
            diann_version = "2.7.0"
            speclib_mode = _diann_speclib_mode(processing_preset)
            source = "site_defaults"
            source_label = "Site defaults"
            source_detail = "No project pipeline is configured yet, so this preview reflects the active site defaults."

        validation_errors = validate_diann_pipeline_settings(parameters, allow_performance_tags=True)
        normalized = normalize_diann_settings(parameters)
        tags = normalized.get("tags") or {}
        deployment_setting = _deployment_setting()
        global_sample_presets = (
            (((deployment_setting.metadata or {}).get("diann") or {}).get("sample_type_presets") or {})
            if deployment_setting
            else {}
        )
        experiment_sample_presets = parameters.get("diann_sample_type_presets") or {}
        if not isinstance(global_sample_presets, dict):
            global_sample_presets = {}
        if not isinstance(experiment_sample_presets, dict):
            experiment_sample_presets = {}
        visible_sample_presets = {**global_sample_presets, **experiment_sample_presets}
        # QC settings have one source of truth: global deployment settings.
        if "qc_hye" in global_sample_presets:
            visible_sample_presets["qc_hye"] = global_sample_presets["qc_hye"]
        elif "qc_hye" in visible_sample_presets:
            visible_sample_presets.pop("qc_hye", None)
        if "real_sample" in experiment_sample_presets:
            visible_sample_presets["blank"] = experiment_sample_presets["real_sample"]
            visible_sample_presets["library"] = experiment_sample_presets["real_sample"]
        preset_refs = parameters.get("diann_sample_type_preset_refs") or {}
        preset_refs = preset_refs if isinstance(preset_refs, dict) else {}
        preset_names = {
            str(sample_type): DiannPreset.objects.filter(pk=preset_id, active=True).values_list("name", flat=True).first()
            for sample_type, preset_id in preset_refs.items()
            if _int_or_none(preset_id)
        }
        preset_names = {key: value for key, value in preset_names.items() if value}
        preset_names.setdefault("real_sample", str(parameters.get("experiment_preset_name") or parameters.get("processing_preset") or "Experiment DIA-NN preset"))
        if isinstance(global_sample_presets.get("qc_hye"), dict) and global_sample_presets["qc_hye"]:
            preset_names["qc_hye"] = "Global QC · HYE"
        else:
            preset_names["qc_hye"] = "Global QC · HYE (not configured)"
        return {
            "project": ProjectSerializer(project).data,
            "source": source,
            "source_label": source_label,
            "source_detail": source_detail,
            "worklist": AcquisitionWorklistSerializer(worklist).data if worklist else None,
            "pipeline": ProcessingPipelineSerializer(pipeline).data if pipeline else None,
            "processing_preset": processing_preset,
            "diann_version": diann_version,
            "organisms": selected_organisms,
            "speclib_mode": speclib_mode,
            "reference_assets": parameters.get("reference_assets", {}),
            "sample_type_presets": visible_sample_presets,
            "sample_type_preset_refs": preset_refs,
            "sample_type_preset_names": preset_names,
            "settings": normalized,
            "performance_tags": tags.get("performance") or {},
            "experimental_tags": tags.get("experimental") or {},
            "options": _diann_command_options(parameters),
            "validation_errors": validation_errors,
            "is_valid": not validation_errors,
        }

    def _build_pre_acquisition_entries(self, *, request, project, experiment, worklist, configuration, data):
        configuration_snapshot = _instrument_configuration_snapshot(configuration)
        if data["sample_rows"]:
            sample_defs = data["sample_rows"]
        else:
            sample_defs = [
                {
                    "sample_id": f"{condition.upper()}-{index:03d}",
                    "condition": condition,
                    "well": "",
                    "plate_id": "Plate 1",
                    "metadata": {"condition": condition},
                }
                for condition, count in (("healthy", data["healthy_count"]), ("diseased", data["diseased_count"]))
                for index in range(1, count + 1)
            ]
            sample_defs.sort(key=lambda item: (item["sample_id"].split("-")[-1], item["condition"]))

        sample_lookup = {}
        for index, sample_def in enumerate(sample_defs, start=1):
            condition = sample_def["condition"]
            sample_name = sample_def["sample_id"]
            well = sample_def["well"] or _well_for_position(index, data["plate_type"])
            well_metadata = _well_coordinates(well)
            sample_lookup[sample_name] = Sample.objects.create(
                experiment=experiment,
                name=sample_name,
                external_id=f"{project.code}-{sample_name}",
                species="Homo sapiens",
                matrix="plasma",
                digestion_protocol="trypsin",
                enrichment_protocol="none",
                submitted_by=request.user,
                metadata={
                    **sample_def["metadata"],
                    "condition": condition,
                    "setup_source": "pre_acquisition_setup",
                    "plate_type": data["plate_type"],
                    "plate_id": sample_def["plate_id"] or "Plate 1",
                    **well_metadata,
                },
            )

        hye_samples = {
            "HYE-A": Sample.objects.create(
                experiment=experiment,
                name="HYE-A",
                external_id=f"{project.code}-HYE-A",
                species="Homo sapiens / S. cerevisiae / E. coli",
                matrix="qc mixture",
                submitted_by=request.user,
                metadata={"qc_material": "hye", "pseudo_project_key": "hye", "mix": "A"},
            ),
            "HYE-B": Sample.objects.create(
                experiment=experiment,
                name="HYE-B",
                external_id=f"{project.code}-HYE-B",
                species="Homo sapiens / S. cerevisiae / E. coli",
                matrix="qc mixture",
                submitted_by=request.user,
                metadata={"qc_material": "hye", "pseudo_project_key": "hye", "mix": "B"},
            ),
        }

        ordered_names = list(sample_lookup)
        runs = []
        entries = []
        position = 0
        pair_index = 0

        def add_entry(sample, role=RunFileRole.SAMPLE, hye_pair_label="", qc_program=""):
            nonlocal position
            position += 1
            sample_well = sample.metadata.get("well") or _well_for_position(position, data["plate_type"])
            well_metadata = _well_coordinates(str(sample_well))
            expected_filename = f"{_filename_token(project.code)}_{position:03d}_{_filename_token(sample.name)}.raw"
            normalized_qc_program = _normalize_qc_program(qc_program, role)
            run = Run.objects.create(
                sample=sample,
                configuration=configuration,
                run_name=f"{project.code}-{position:03d}-{sample.name}",
                status=RunStatus.PLANNED,
                file_role=role,
                qc_program=normalized_qc_program,
                expected_filename=expected_filename,
                worklist_position=position,
                hye_pair_label=hye_pair_label,
                metadata={
                    "setup_source": "pre_acquisition_setup",
                    "instrument_configuration_snapshot": configuration_snapshot,
                    "expected_filename": expected_filename,
                    "qc_program": normalized_qc_program,
                    "synthetic_peptides_present": normalized_qc_program == QcProgram.PRTC,
                    "plate_type": data["plate_type"],
                    **well_metadata,
                },
            )
            entry = WorklistEntry.objects.create(
                worklist=worklist,
                run=run,
                position=position,
                file_role=role,
                qc_program=normalized_qc_program,
                expected_filename=expected_filename,
                hye_pair_label=hye_pair_label,
                block_label=f"Block {math.ceil(position / 24)}",
                metadata={
                    "setup_source": "pre_acquisition_setup",
                    "instrument_configuration_snapshot": configuration_snapshot,
                    "qc_program": normalized_qc_program,
                    "synthetic_peptides_present": normalized_qc_program == QcProgram.PRTC,
                    "sample_name": sample.name,
                    "sample_external_id": sample.external_id,
                    "condition": sample.metadata.get("condition", ""),
                    "qc_material": sample.metadata.get("qc_material", ""),
                    "acquisition_agent_match_key": expected_filename,
                    "plate_type": data["plate_type"],
                    "plate_id": sample.metadata.get("plate_id", "Plate 1"),
                    **well_metadata,
                },
            )
            runs.append(run)
            entries.append(entry)

        for index, sample_name in enumerate(ordered_names, start=1):
            add_entry(sample_lookup[sample_name])
            if data["hye_interval"] and index % data["hye_interval"] == 0:
                pair_index += 1
                label = f"HYE-{pair_index:02d}"
                add_entry(hye_samples["HYE-A"], role=RunFileRole.HYE, hye_pair_label=label, qc_program=QcProgram.HYE)
                add_entry(hye_samples["HYE-B"], role=RunFileRole.HYE, hye_pair_label=label, qc_program=QcProgram.HYE)

        return list(sample_lookup.values()) + list(hye_samples.values()), runs, entries


class ProjectIntakeRequestViewSet(viewsets.ModelViewSet):
    serializer_class = ProjectIntakeRequestSerializer
    permission_classes = (permissions.IsAuthenticated,)
    filter_backends = (filters.SearchFilter, filters.OrderingFilter)
    pagination_class = OptionalPageNumberPagination
    search_fields = ("requested_title", "requested_code", "objective", "lab__name", "submitted_by__username")

    def get_queryset(self):
        base_queryset = ProjectIntakeRequest.objects.select_related(
            "lab",
            "submitted_by",
            "reviewed_by",
            "promoted_project",
        )

        user = self.request.user
        if is_admin(user):
            queryset = base_queryset
        else:
            lab_ids = active_lab_ids(user)
            if not lab_ids:
                return base_queryset.none()
            queryset = base_queryset.filter(lab_id__in=lab_ids)

        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        lab_filter = self.request.query_params.get("lab")
        if lab_filter:
            queryset = queryset.filter(lab_id=lab_filter)

        submitter_filter = self.request.query_params.get("submitter")
        if submitter_filter:
            queryset = queryset.filter(submitted_by_id=submitter_filter)

        mine_filter = self.request.query_params.get("mine")
        if mine_filter and _boolish(mine_filter):
            queryset = queryset.filter(submitted_by_id=self.request.user.id)

        start_date = self.request.query_params.get("start_date")
        if start_date:
            queryset = queryset.filter(created_at__date__gte=start_date)

        end_date = self.request.query_params.get("end_date")
        if end_date:
            queryset = queryset.filter(created_at__date__lte=end_date)

        ordering = self.request.query_params.get("ordering", "-updated_at")
        allowed_ordering = {
            "updated_at",
            "-updated_at",
            "created_at",
            "-created_at",
            "requested_title",
            "-requested_title",
        }
        if ordering not in allowed_ordering:
            ordering = "-updated_at"

        return queryset.order_by(ordering, "-id")

    def get_serializer_class(self):
        if self.action == "list":
            return ProjectIntakeQueueSerializer
        return ProjectIntakeRequestSerializer

    def create(self, request, *args, **kwargs):
        if not is_admin(request.user):
            lab_id = _int_or_none(request.data.get("lab"))
            if lab_id is not None:
                self._enforce_lab_scope(user=request.user, lab_id=lab_id)
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        user = self.request.user
        lab = serializer.validated_data["lab"]
        self._enforce_lab_scope(user=user, lab_id=lab.id)
        serializer.save(submitted_by=user)

    def perform_update(self, serializer):
        user = self.request.user
        intake = self.get_object()
        target_lab = serializer.validated_data.get("lab", intake.lab)
        self._enforce_lab_scope(user=user, lab_id=target_lab.id)

        if is_admin(user):
            serializer.save()
            return

        if intake.submitted_by_id != user.id:
            raise PermissionDenied("Only the submitter or an admin can edit this intake request.")
        if intake.status != IntakeRequestStatus.SUBMITTED:
            raise PermissionDenied("Submitted requests can only be edited while in submitted state.")
        serializer.save()

    def perform_destroy(self, instance):
        user = self.request.user
        if is_admin(user) or (instance.submitted_by_id == user.id and instance.status == IntakeRequestStatus.SUBMITTED):
            instance.delete()
            return
        raise PermissionDenied("Only the submitter can delete submitted requests.")

    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        intake = self.get_object()
        self._enforce_review_permission(user=request.user, lab_id=intake.lab_id)

        new_status = request.data.get("status")
        note = request.data.get("review_note", "")
        if new_status not in (
            IntakeRequestStatus.IN_REVIEW,
            IntakeRequestStatus.APPROVED,
            IntakeRequestStatus.REJECTED,
        ):
            raise ValidationError({"status": "Status must be one of in_review, approved, rejected."})

        intake.transition_to(new_status=new_status, reviewer=request.user, note=note)
        serializer = self.get_serializer(intake)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"])
    def promote(self, request, pk=None):
        intake = self.get_object()
        self._enforce_review_permission(user=request.user, lab_id=intake.lab_id)
        project = intake.promote_to_project()
        intake.refresh_from_db()
        return Response(
            {
                "intake_request": self.get_serializer(intake).data,
                "project_id": project.id,
                "project_code": project.code,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=["get"], url_path="metrics")
    def metrics(self, request):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can view intake reporting metrics.")

        queryset = self.filter_queryset(self.get_queryset())
        rows = list(
            queryset.values("institution_name", "status")
            .annotate(count=Count("id"), sample_volume=Sum("sample_count_estimate"))
            .order_by("institution_name", "status")
        )
        totals = {
            "requests": queryset.count(),
            "sample_count_estimate": sum(item.sample_count_estimate or 0 for item in queryset),
            "approved": queryset.filter(status=IntakeRequestStatus.APPROVED).count(),
            "rejected": queryset.filter(status=IntakeRequestStatus.REJECTED).count(),
            "in_review": queryset.filter(status=IntakeRequestStatus.IN_REVIEW).count(),
            "submitted": queryset.filter(status=IntakeRequestStatus.SUBMITTED).count(),
        }
        by_institution = {}
        for intake in queryset:
            key = intake.institution_name or intake.lab.name
            entry = by_institution.setdefault(
                key,
                {
                    "institution_name": key,
                    "count": 0,
                    "sample_count_estimate": 0,
                    "approved": 0,
                    "rejected": 0,
                    "in_review": 0,
                    "submitted": 0,
                },
            )
            entry["count"] += 1
            entry["sample_count_estimate"] += intake.sample_count_estimate or 0
            entry[intake.status] += 1

        return Response(
            {
                "totals": totals,
                "by_institution": sorted(by_institution.values(), key=lambda row: row["institution_name"]),
                "status_rows": rows,
            }
        )

    def _enforce_lab_scope(self, *, user, lab_id: int):
        if is_admin(user):
            return
        if lab_id not in set(active_lab_ids(user)):
            raise PermissionDenied("This action targets a lab outside your membership scope.")

    def _enforce_review_permission(self, *, user, lab_id: int):
        if is_admin(user):
            return
        if lab_id not in set(active_lab_ids(user)):
            raise PermissionDenied("You do not have access to this intake request's lab.")
        is_lab_pi = LabMembership.objects.filter(
            user=user,
            lab_id=lab_id,
            active=True,
            role=UserRole.PI,
        ).exists() or Lab.objects.filter(id=lab_id, pi=user).exists()
        if not is_lab_pi and user_role(user) != UserRole.PI:
            raise PermissionDenied("Only PI or admin users can review intake requests.")


class ExperimentViewSet(AuthenticatedModelViewSet):
    queryset = Experiment.objects.select_related("project", "created_by")
    serializer_class = ExperimentSerializer
    scope_lab_lookup = "project__lab_id"
    scope_project_lookup = "project"
    write_scope_project_path = "project"
    write_scope_lab_path = "project.lab"
    search_fields = ("name", "hypothesis", "project__code", "project__title")
    ordering_fields = ("name", "started_on", "ended_on", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        project_filter = self.request.query_params.get("project")
        if project_filter:
            queryset = queryset.filter(project_id=project_filter)
        return queryset


class SampleViewSet(AuthenticatedModelViewSet):
    queryset = Sample.objects.select_related("experiment", "submitted_by")
    serializer_class = SampleSerializer
    scope_lab_lookup = "experiment__project__lab_id"
    scope_project_lookup = "experiment__project"
    write_scope_project_path = "experiment.project"
    write_scope_lab_path = "experiment.project.lab"
    search_fields = ("name", "external_id", "species", "matrix", "digestion_protocol", "experiment__name")
    ordering_fields = ("name", "external_id", "species", "matrix", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        project_filter = self.request.query_params.get("project")
        if project_filter:
            queryset = queryset.filter(experiment__project_id=project_filter)
        experiment_filter = self.request.query_params.get("experiment")
        if experiment_filter:
            queryset = queryset.filter(experiment_id=experiment_filter)
        return queryset


class RunViewSet(AuthenticatedModelViewSet):
    queryset = Run.objects.select_related("sample", "configuration", "acquired_by")
    serializer_class = RunSerializer
    scope_lab_lookup = "sample__experiment__project__lab_id"
    scope_project_lookup = "sample__experiment__project"
    write_scope_project_path = "sample.experiment.project"
    write_scope_lab_path = "sample.experiment.project.lab"
    search_fields = ("run_name", "expected_filename", "hye_pair_label", "sample__name", "sample__external_id")
    ordering_fields = (
        "run_name",
        "status",
        "file_role",
        "worklist_position",
        "acquisition_started_at",
        "acquisition_ended_at",
        "created_at",
        "updated_at",
    )

    def get_queryset(self):
        queryset = super().get_queryset()
        project_filter = self.request.query_params.get("project")
        if project_filter:
            queryset = queryset.filter(sample__experiment__project_id=project_filter)
        sample_filter = self.request.query_params.get("sample")
        if sample_filter:
            queryset = queryset.filter(sample_id=sample_filter)
        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        file_role_filter = self.request.query_params.get("file_role")
        if file_role_filter:
            queryset = queryset.filter(file_role=file_role_filter)
        return queryset

    @action(detail=True, methods=["get"])
    def summary(self, request, pk=None):
        run = self.get_object()
        raw_files = list(run.raw_files.prefetch_related("derivatives").order_by("-imported_at", "filename"))
        jobs = list(
            run.processing_jobs.select_related("pipeline", "raw_file", "node").prefetch_related("artifacts").order_by(
                "-created_at"
            )
        )
        job_ids = [job.id for job in jobs]
        job_stats = _aggregate_job_stats(jobs)
        spectrum_counts = _safe_spectrum_counts_for_raw_files(raw_files)
        artifacts = ProcessingJobArtifact.objects.filter(job_id__in=job_ids).select_related(
            "job",
            "job__run",
            "job__raw_file",
            "job__run__sample",
            "job__run__sample__experiment",
            "job__run__sample__experiment__project",
        )
        derivatives = RawFileDerivative.objects.filter(raw_file__in=raw_files).select_related(
            "raw_file",
            "raw_file__run",
            "raw_file__run__sample",
            "raw_file__run__sample__experiment",
            "raw_file__run__sample__experiment__project",
            "created_by_job",
        )

        return Response(
            {
                "run": RunSerializer(run).data,
                "sample": SampleSerializer(run.sample).data,
                "raw_files": RawFileSerializer(raw_files, many=True).data,
                "processing_jobs": ProcessingJobSerializer(jobs, many=True).data,
                "derivatives": RawFileDerivativeSerializer(derivatives, many=True).data,
                "artifacts": ProcessingJobArtifactSerializer(artifacts, many=True).data,
                "stats": {
                    "raw_file_count": len(raw_files),
                    "processing_job_count": len(jobs),
                    "protein_quant_count": ProteinQuant.objects.filter(job_id__in=job_ids).count(),
                    "protein_identification_count": ProteinIdentification.objects.filter(job_id__in=job_ids).count(),
                    "peptide_quant_count": PeptideQuant.objects.filter(job_id__in=job_ids).count(),
                    "peptide_identification_count": PeptideIdentification.objects.filter(job_id__in=job_ids).count(),
                    "artifact_count": artifacts.count(),
                    "derivative_count": derivatives.count(),
                    **job_stats,
                    **spectrum_counts,
                },
            }
        )


class RawFileViewSet(AuthenticatedModelViewSet):
    queryset = RawFile.objects.select_related("run")
    serializer_class = RawFileSerializer
    scope_lab_lookup = "run__sample__experiment__project__lab_id"
    scope_project_lookup = "run__sample__experiment__project"
    write_scope_project_path = "run.sample.experiment.project"
    write_scope_lab_path = "run.sample.experiment.project.lab"
    search_fields = ("filename", "source_path", "storage_path", "checksum_sha256", "failure_reason", "run__run_name")
    ordering_fields = (
        "filename",
        "status",
        "file_role",
        "size_bytes",
        "acquired_at",
        "imported_at",
        "created_at",
        "updated_at",
    )

    def get_queryset(self):
        queryset = super().get_queryset()
        project_filter = self.request.query_params.get("project")
        if project_filter:
            queryset = queryset.filter(run__sample__experiment__project_id=project_filter)
        experiment_filter = self.request.query_params.get("experiment")
        if experiment_filter:
            queryset = queryset.filter(run__sample__experiment_id=experiment_filter)
        run_filter = self.request.query_params.get("run")
        if run_filter:
            queryset = queryset.filter(run_id=run_filter)
        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        file_role_filter = self.request.query_params.get("file_role")
        if file_role_filter:
            queryset = queryset.filter(file_role=file_role_filter)
        unmatched = self.request.query_params.get("unmatched")
        if unmatched in {"1", "true", "True"}:
            queryset = queryset.filter(run__isnull=True)
        return queryset

    @action(detail=False, methods=["get"])
    def overview(self, request):
        queryset = self.filter_queryset(self.get_queryset())
        return Response(
            {
                "total": queryset.count(),
                "by_status": list(queryset.values("status").annotate(count=Count("id")).order_by("status")),
                "by_role": list(queryset.values("file_role").annotate(count=Count("id")).order_by("file_role")),
                "unmatched": queryset.filter(run__isnull=True).count(),
            }
        )

    @action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        raw_file = self.get_object()
        return _managed_file_response(raw_file.storage_path, filename=raw_file.filename)

    @action(detail=True, methods=["get"])
    def derivatives(self, request, pk=None):
        raw_file = self.get_object()
        queryset = raw_file.derivatives.order_by("derivative_type", "-updated_at")
        return Response(RawFileDerivativeSerializer(queryset, many=True).data)

    @action(detail=True, methods=["get"])
    def spectra(self, request, pk=None):
        raw_file = self.get_object()
        derivative, index_payload = _load_spectrum_index(raw_file)
        spectra = index_payload.get("spectra", [])
        ms_level = request.query_params.get("ms_level")
        if ms_level:
            try:
                ms_level_value = int(ms_level)
            except ValueError as exc:
                raise ValidationError({"ms_level": "ms_level must be an integer."}) from exc
            spectra = [item for item in spectra if item.get("ms_level") == ms_level_value]
        limit = min(int(request.query_params.get("limit") or 200), 1000)
        return Response(
            {
                "raw_file": RawFileSerializer(raw_file).data,
                "index_derivative": RawFileDerivativeSerializer(derivative).data if derivative else None,
                "count": len(spectra),
                "spectra": [_spectrum_summary(item) for item in spectra[:limit]],
            }
        )

    @action(detail=True, methods=["get"], url_path=r"spectra/(?P<spectrum_id>[^/.]+)")
    def spectrum(self, request, pk=None, spectrum_id=None):
        raw_file = self.get_object()
        derivative, index_payload = _load_spectrum_index(raw_file)
        item = _find_spectrum(index_payload, str(spectrum_id or ""))
        if not item:
            raise ValidationError({"spectrum_id": "Spectrum was not found in the available index."})
        return Response(
            {
                "raw_file": RawFileSerializer(raw_file).data,
                "index_derivative": RawFileDerivativeSerializer(derivative).data if derivative else None,
                "spectrum": item,
            }
        )

    @action(detail=True, methods=["get"])
    def chromatograms(self, request, pk=None):
        raw_file = self.get_object()
        derivative, index_payload = _load_spectrum_index(raw_file)
        return Response(
            {
                "raw_file": RawFileSerializer(raw_file).data,
                "index_derivative": RawFileDerivativeSerializer(derivative).data if derivative else None,
                "chromatograms": index_payload.get("chromatograms", {"tic": [], "bpc": []}),
            }
        )


class RawFileArchiveViewSet(AuthenticatedModelViewSet):
    queryset = RawFileArchive.objects.select_related(
        "raw_file",
        "raw_file__run",
        "raw_file__run__sample",
        "raw_file__run__sample__experiment",
        "raw_file__run__sample__experiment__project",
    )
    serializer_class = RawFileArchiveSerializer
    scope_lab_lookup = "raw_file__run__sample__experiment__project__lab_id"
    scope_project_lookup = "raw_file__run__sample__experiment__project"
    write_scope_project_path = "raw_file.run.sample.experiment.project"
    write_scope_lab_path = "raw_file.run.sample.experiment.project.lab"
    search_fields = ("raw_file__filename", "archive_path", "original_storage_path", "checksum_sha256")
    ordering_fields = ("status", "compression", "size_bytes", "archived_at", "restored_at", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        raw_file_filter = self.request.query_params.get("raw_file")
        if raw_file_filter:
            queryset = queryset.filter(raw_file_id=raw_file_filter)
        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        return queryset


class RawFileArchiveCopyViewSet(AuthenticatedModelViewSet):
    queryset = RawFileArchiveCopy.objects.select_related(
        "archive",
        "archive__raw_file",
        "archive__raw_file__run",
        "archive__raw_file__run__sample",
        "archive__raw_file__run__sample__experiment",
        "archive__raw_file__run__sample__experiment__project",
    )
    serializer_class = RawFileArchiveCopySerializer
    scope_lab_lookup = "archive__raw_file__run__sample__experiment__project__lab_id"
    scope_project_lookup = "archive__raw_file__run__sample__experiment__project"
    write_scope_project_path = "archive.raw_file.run.sample.experiment.project"
    write_scope_lab_path = "archive.raw_file.run.sample.experiment.project.lab"
    search_fields = ("archive__raw_file__filename", "path", "storage_root", "checksum_sha256")
    ordering_fields = ("status", "copy_role", "size_bytes", "verified_at", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        archive_filter = self.request.query_params.get("archive")
        if archive_filter:
            queryset = queryset.filter(archive_id=archive_filter)
        raw_file_filter = self.request.query_params.get("raw_file")
        if raw_file_filter:
            queryset = queryset.filter(archive__raw_file_id=raw_file_filter)
        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        return queryset


class DirectUploadSessionViewSet(AuthenticatedModelViewSet):
    queryset = DirectUploadSession.objects.select_related("project", "run", "completed_raw_file")
    serializer_class = DirectUploadSessionSerializer
    scope_lab_lookup = "project__lab_id"
    scope_project_lookup = "project"
    write_scope_project_path = "project"
    write_scope_lab_path = "project.lab"
    allow_acquisition_agent = True
    search_fields = ("filename", "storage_key", "checksum_sha256", "project__code", "run__run_name")

    def get_queryset(self):
        if getattr(self.request.user, "agent_role", None) == "acquisition_agent":
            return self.queryset.filter(metadata__uploader_agent=getattr(self.request.user, "token_label", ""))
        return super().get_queryset()
    ordering_fields = ("filename", "status", "size_bytes", "created_at", "updated_at")

    def create(self, request, *args, **kwargs):
        project_id = request.data.get("project")
        if not project_id:
            raise ValidationError({"project": "Project is required for a direct upload session."})

        if getattr(request.user, "agent_role", None) == "acquisition_agent":
            if str(request.data.get("delivery_mode") or "direct").strip().lower() != "direct":
                raise ValidationError({"delivery_mode": "Acquisition-agent direct-upload agents may only use direct delivery."})

        try:
            project = Project.objects.get(pk=project_id)
        except Project.DoesNotExist as exc:
            raise ValidationError({"project": "Project does not exist."}) from exc

        if not getattr(request.user, "agent_role", None) and not is_admin(request.user) and (
            project.id not in set(accessible_project_ids(request.user)) or project.owner_id != request.user.pk
        ):
            raise PermissionDenied("Only the project owner can upload files to this project.")

        filename = PurePath(str(request.data.get("filename", ""))).name
        if not filename:
            raise ValidationError({"filename": "Filename is required."})
        intended_filename = PurePath(
            str(request.data.get("expected_filename") or request.data.get("intended_filename") or "")
        ).name
        incoming_metadata = _ensure_dict(request.data.get("metadata"), field_name="metadata")
        acquisition_agent_label = getattr(request.user, "token_label", "") if getattr(request.user, "agent_role", None) == "acquisition_agent" else ""
        if acquisition_agent_label:
            allowed = {str(ext).lower() for ext in _allowed_acquisition_extensions()}
            extension = Path(filename).suffix.lower()
            if extension not in allowed:
                raise ValidationError({"filename": "This acquisition extension is not enabled by the site administrator."})
        run_id = request.data.get("run") or None
        staged_route = None
        if acquisition_agent_label and incoming_metadata.get("importer") == "staged_upload_agent":
            agent = AcquisitionAgent.objects.filter(token_label=acquisition_agent_label, active=True).first()
            if not agent:
                raise PermissionDenied("This acquisition-agent token is not assigned to an active acquisition agent.")
            staged_route = AcquisitionRoute.objects.filter(
                pk=incoming_metadata.get("route_id"),
                agent=agent,
                project=project,
                status=AcquisitionRouteStatus.ACTIVE,
            ).select_related("worklist", "experiment", "processing_pipeline").first()
            if not staged_route:
                raise PermissionDenied("This acquisition agent is not assigned to the requested active acquisition route.")
            if staged_route.mode == AcquisitionRouteMode.WORKLIST:
                if not staged_route.worklist_id:
                    raise ValidationError({"route": "The active worklist route has no worklist."})
                if not intended_filename:
                    raise ValidationError({"expected_filename": "A worklist upload must name its assigned expected file."})
                entries = list(
                    staged_route.worklist.entries.filter(is_active=True, expected_filename__iexact=intended_filename)
                    .select_related("run")[:2]
                )
                if len(entries) != 1:
                    raise ValidationError({"expected_filename": "This filename is not uniquely assigned in the route worklist."})
                if request.data.get("run") and str(request.data["run"]) != str(entries[0].run_id):
                    raise ValidationError({"run": "The requested run does not match this route's worklist entry."})
                incoming_metadata.update({
                    "mode": staged_route.mode,
                    "worklist_id": staged_route.worklist_id,
                    "run_id": entries[0].run_id,
                })
                run_id = entries[0].run_id
            else:
                if not staged_route.experiment_id:
                    raise ValidationError({"route": "The active ad hoc route has no experiment."})
                requested_experiment = incoming_metadata.get("experiment_id")
                if requested_experiment and str(requested_experiment) != str(staged_route.experiment_id):
                    raise ValidationError({"experiment": "The requested experiment does not match this route."})
                if run_id and not Run.objects.filter(pk=run_id, sample__experiment_id=staged_route.experiment_id).exists():
                    raise ValidationError({"run": "The requested run does not belong to this route's experiment."})
                incoming_metadata.update({
                    "mode": staged_route.mode,
                    "experiment_id": staged_route.experiment_id,
                    "worklist_id": staged_route.worklist_id,
                    "processing_pipeline_id": staged_route.processing_pipeline_id,
                })

        try:
            size_bytes = int(request.data.get("size_bytes"))
        except (TypeError, ValueError) as exc:
            raise ValidationError({"size_bytes": "A positive size_bytes value is required."}) from exc
        if size_bytes <= 0:
            raise ValidationError({"size_bytes": "A positive size_bytes value is required."})

        delivery_mode = str(request.data.get("delivery_mode") or "direct").strip().lower()
        if delivery_mode == "watcher":
            delivery_mode = "acquisition_agent"
        if delivery_mode not in {"direct", "acquisition_agent"}:
            raise ValidationError({"delivery_mode": "delivery_mode must be direct or acquisition_agent (watcher is accepted as a legacy value)."})

        if run_id and not Run.objects.filter(pk=run_id, sample__experiment__project=project).exists():
            raise ValidationError({"run": "Run must belong to the selected project."})
        if not run_id and intended_filename and incoming_metadata.get("mode") != AcquisitionRouteMode.ADHOC:
            matched_run = _resolve_run_for_expected_filename(project_id=project.id, filename=intended_filename)
            if matched_run:
                run_id = matched_run.id
        if not run_id and incoming_metadata.get("mode") == "adhoc" and incoming_metadata.get("experiment_id"):
            experiment = Experiment.objects.filter(pk=incoming_metadata["experiment_id"], project=project).first()
            if not experiment:
                raise ValidationError({"metadata": "The ad hoc experiment must belong to the selected project."})
            relative_path = str(incoming_metadata.get("source_relative_path") or filename).replace("\\", "/")
            relative_stem = relative_path.rsplit(".", 1)[0]
            sample_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", relative_stem)[-240:] or "uploaded-sample"
            sample, _ = Sample.objects.get_or_create(experiment=experiment, name=sample_name)
            run, _ = Run.objects.get_or_create(sample=sample, run_name=relative_path[:240], defaults={"expected_filename": filename})
            run_id = run.id
            folder_worklist = staged_route.worklist if staged_route and (staged_route.metadata or {}).get("watch_all_files") else None
            if folder_worklist:
                next_position = (folder_worklist.entries.order_by("-position").values_list("position", flat=True).first() or 0) + 1
                WorklistEntry.objects.get_or_create(
                    run=run,
                    defaults={
                        "worklist": folder_worklist,
                        "position": next_position,
                        "expected_filename": relative_path[:255],
                        "metadata": {"source_relative_path": relative_path, "watch_all_files": True},
                    },
                )
        matched_run = Run.objects.filter(pk=run_id, sample__experiment__project=project).select_related(
            "sample", "sample__experiment"
        ).first() if run_id else None

        if matched_run:
            diann_validation_errors = _validate_diann_pipeline_for_run(matched_run)
            if diann_validation_errors:
                raise ValidationError({"diann_settings": diann_validation_errors})

        file_role = request.data.get("file_role") or (matched_run.file_role if matched_run else RunFileRole.SAMPLE)
        if file_role not in {value for value, _label in RunFileRole.choices}:
            raise ValidationError({"file_role": "Invalid file role."})
        if matched_run:
            file_role = matched_run.file_role

        source_fingerprint = str(incoming_metadata.get("source_fingerprint") or "")
        source_relative_path = str(incoming_metadata.get("source_relative_path") or "")
        if acquisition_agent_label and staged_route and source_fingerprint and source_relative_path:
            existing_session = DirectUploadSession.objects.filter(
                project=project,
                run_id=run_id,
                filename=filename,
                size_bytes=size_bytes,
                metadata__uploader_agent=acquisition_agent_label,
                metadata__route_id=staged_route.id,
                metadata__source_relative_path=source_relative_path,
                metadata__source_fingerprint=source_fingerprint,
            ).order_by("-created_at").first()
            if existing_session:
                serializer = self.get_serializer(existing_session)
                return Response(serializer.data, status=status.HTTP_200_OK)

        chunk_size_bytes = int(request.data.get("chunk_size_bytes") or 8 * 1024 * 1024)
        chunk_count = max(1, math.ceil(size_bytes / chunk_size_bytes))
        upload_id = uuid.uuid4()
        session = DirectUploadSession.objects.create(
            project=project,
            run_id=run_id,
            upload_id=upload_id,
            filename=filename,
            intended_filename=intended_filename,
            storage_key=f"projects/{project.code}/uploads/{timezone.now():%Y%m%d}/{upload_id}/{filename}",
            content_type=request.data.get("content_type", ""),
            size_bytes=size_bytes,
            chunk_size_bytes=chunk_size_bytes,
            chunk_count=chunk_count,
            file_role=file_role,
            status=DirectUploadStatus.CREATED,
            match_metadata={
                "intended_filename": intended_filename,
                "matched_run_id": matched_run.id if matched_run else None,
                "match_source": "expected_filename" if intended_filename else "run" if run_id else "project_only",
                "delivery_mode": delivery_mode,
            },
            metadata={
                **incoming_metadata,
                "delivery_mode": delivery_mode,
                "uploader_agent": acquisition_agent_label or "",
            },
        )
        serializer = self.get_serializer(session)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["put"], url_path=r"chunks/(?P<part_number>\d+)")
    def upload_chunk(self, request, pk=None, part_number=None):
        session = self.get_object()
        if session.status == DirectUploadStatus.COMPLETE:
            serializer = self.get_serializer(session)
            return Response(serializer.data, status=status.HTTP_200_OK)

        try:
            part_number = int(part_number)
        except (TypeError, ValueError) as exc:
            raise ValidationError({"part_number": "part_number must be a positive integer."}) from exc
        if part_number < 1 or part_number > session.chunk_count:
            raise ValidationError({"part_number": "part_number is out of range for this upload session."})

        payload = request.body or b""
        if not payload:
            raise ValidationError({"chunk": "Chunk payload is required."})

        expected_size = min(session.chunk_size_bytes, session.size_bytes - (part_number - 1) * session.chunk_size_bytes)
        if len(payload) != expected_size:
            raise ValidationError(
                {
                    "chunk": (
                        f"Chunk {part_number} must be {expected_size} bytes; received {len(payload)} bytes."
                    )
                }
            )

        chunk_path = _direct_upload_chunk_path(session, part_number)
        chunk_path.parent.mkdir(parents=True, exist_ok=True)
        if chunk_path.exists() and chunk_path.read_bytes() == payload:
            session.status = DirectUploadStatus.UPLOADING
            session.save(update_fields=["status", "updated_at"])
            serializer = self.get_serializer(session)
            return Response(serializer.data, status=status.HTTP_200_OK)

        temp_path = chunk_path.with_suffix(".tmp")
        temp_path.write_bytes(payload)
        temp_path.replace(chunk_path)

        session.status = DirectUploadStatus.UPLOADING
        session.save(update_fields=["status", "updated_at"])
        serializer = self.get_serializer(session)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        session = self.get_object()
        checksum = request.data.get("checksum_sha256", "")
        if len(checksum) != 64:
            raise ValidationError({"checksum_sha256": "A 64-character SHA-256 checksum is required."})

        if session.completed_raw_file_id:
            serializer = self.get_serializer(session)
            return Response(serializer.data, status=status.HTTP_200_OK)

        run = session.run
        if not run and session.intended_filename:
            run = _resolve_run_for_expected_filename(project_id=session.project_id, filename=session.intended_filename)
        if not run:
            run = _resolve_run_for_expected_filename(project_id=session.project_id, filename=session.filename)
        file_role = run.file_role if run else session.file_role
        diann_validation_errors = _validate_diann_pipeline_for_run(run)
        if diann_validation_errors:
            raise ValidationError({"diann_settings": diann_validation_errors})

        chunk_paths = [_direct_upload_chunk_path(session, part_number) for part_number in range(1, session.chunk_count + 1)]
        missing_parts = [str(index + 1) for index, path in enumerate(chunk_paths) if not path.exists()]
        if missing_parts:
            raise ValidationError({"chunks": f"Missing uploaded chunks: {', '.join(missing_parts)}"})

        delivery_root = _direct_upload_delivery_root(session)
        destination = build_storage_path(delivery_root, Path(session.filename), checksum)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp_destination = destination.parent / f".{destination.name}.{session.upload_id}.uploading"

        digest = hashlib.sha256()
        size_bytes = 0
        with temp_destination.open("wb") as output_file:
            for path in chunk_paths:
                data = path.read_bytes()
                digest.update(data)
                size_bytes += len(data)
                output_file.write(data)

        assembled_checksum = digest.hexdigest()
        if assembled_checksum != checksum:
            temp_destination.unlink(missing_ok=True)
            raise ValidationError({"checksum_sha256": "Uploaded chunks do not match the provided checksum."})
        if size_bytes != session.size_bytes:
            temp_destination.unlink(missing_ok=True)
            raise ValidationError({"size_bytes": "Uploaded chunks do not match the expected file size."})

        delivery_mode = str((session.metadata or {}).get("delivery_mode") or "direct").strip().lower()
        directory_bundle = bool((session.metadata or {}).get("directory_bundle"))
        if delivery_mode == "acquisition_agent":
            if destination.exists():
                temp_destination.unlink(missing_ok=True)
                raise ValidationError({"storage_path": "A file already exists at the acquisition-agent inbox destination path."})
            shutil.copy2(temp_destination, destination)
            temp_destination.unlink(missing_ok=True)
            session.checksum_sha256 = checksum
            session.status = DirectUploadStatus.COMPLETE
            session.save(update_fields=["checksum_sha256", "status", "updated_at"])
            for path in chunk_paths:
                path.unlink(missing_ok=True)
            _direct_upload_cleanup(session)
            serializer = self.get_serializer(session)
            return Response(serializer.data, status=status.HTTP_200_OK)

        raw_file = RawFile.objects.filter(checksum_sha256=checksum).first()
        if not raw_file:
            if destination.exists():
                temp_destination.unlink(missing_ok=True)
                raise ValidationError({"storage_path": "A file already exists at the destination path."})
            if directory_bundle:
                staging_directory = destination.parent / f".{destination.name}.{session.upload_id}.extracting"
                shutil.rmtree(staging_directory, ignore_errors=True)
                try:
                    with zipfile.ZipFile(temp_destination) as archive:
                        for member in archive.infolist():
                            member_path = Path(member.filename)
                            if member.is_dir():
                                continue
                            if member_path.is_absolute() or ".." in member_path.parts:
                                raise ValidationError({"upload": "Directory bundle contains an unsafe path."})
                            if (member.external_attr >> 16) & 0o170000 == 0o120000:
                                raise ValidationError({"upload": "Directory bundle contains a symlink."})
                        archive.extractall(staging_directory)
                except zipfile.BadZipFile as exc:
                    raise ValidationError({"upload": "Directory bundle is not a valid ZIP archive."}) from exc
                extracted_root = staging_directory / str((session.metadata or {}).get("original_directory") or session.filename)
                if not extracted_root.exists() or not extracted_root.is_dir():
                    candidates = [child for child in staging_directory.iterdir() if child.is_dir()]
                    if len(candidates) != 1:
                        shutil.rmtree(staging_directory, ignore_errors=True)
                        raise ValidationError({"upload": "Directory bundle must contain one acquisition directory."})
                    extracted_root = candidates[0]
                extracted_root.rename(destination)
                shutil.rmtree(staging_directory, ignore_errors=True)
                temp_destination.unlink(missing_ok=True)
            else:
                shutil.copy2(temp_destination, destination)
                temp_destination.unlink(missing_ok=True)
            raw_file = RawFile.objects.create(
                run=run,
                source_path=f"direct-upload:{session.upload_id}",
                storage_path=str(destination),
                filename=session.filename,
                checksum_sha256=checksum,
                size_bytes=session.size_bytes,
                imported_at=timezone.now(),
                status=RawFileStatus.IMPORTED,
                file_role=file_role,
                match_confidence=1.0 if run else 0.0,
                metadata={
                    "direct_upload_session": session.id,
                    "direct_upload_storage_key": session.storage_key,
                    "intended_filename": session.intended_filename,
                    "file_role": file_role,
                    "matched_run_id": run.id if run else None,
                    **session.metadata,
                },
            )
        else:
            temp_destination.unlink(missing_ok=True)

        record_raw_file_import(
            raw_file,
            message="Raw file completed through direct upload delivery.",
            payload={
                "direct_upload_session_id": session.id,
                "storage_path": str(destination),
                "checksum_sha256": checksum,
                "size_bytes": session.size_bytes,
                "delivery_mode": delivery_mode,
            },
        )
        with transaction.atomic():
            if run:
                processing_job = _queue_processing_job_for_raw_file(raw_file)
                _queue_spectra_conversion_job_for_raw_file(raw_file, processing_job=processing_job)
                update_worklist_status_for_run(run)
            else:
                _record_file_match_exception(
                    raw_file,
                    reason="Upload was stored but could not be matched to a planned run.",
                    project=session.project,
                    metadata=session.match_metadata,
                )
                processing_job = None
        session.checksum_sha256 = checksum
        session.completed_raw_file = raw_file
        session.status = DirectUploadStatus.COMPLETE
        session.save(update_fields=["checksum_sha256", "completed_raw_file", "status", "updated_at"])
        for path in chunk_paths:
            path.unlink(missing_ok=True)
        _direct_upload_cleanup(session)
        serializer = self.get_serializer(session)
        return Response(serializer.data, status=status.HTTP_200_OK)


class RawFileDerivativeViewSet(AuthenticatedModelViewSet):
    queryset = RawFileDerivative.objects.select_related(
        "raw_file",
        "raw_file__run",
        "raw_file__run__sample",
        "raw_file__run__sample__experiment",
        "raw_file__run__sample__experiment__project",
        "created_by_job",
    )
    serializer_class = RawFileDerivativeSerializer
    scope_lab_lookup = "raw_file__run__sample__experiment__project__lab_id"
    scope_project_lookup = "raw_file__run__sample__experiment__project"
    write_scope_project_path = "raw_file.run.sample.experiment.project"
    write_scope_lab_path = "raw_file.run.sample.experiment.project.lab"
    search_fields = ("raw_file__filename", "path", "checksum_sha256", "format")
    ordering_fields = ("derivative_type", "status", "format", "size_bytes", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        raw_file_filter = self.request.query_params.get("raw_file")
        if raw_file_filter:
            queryset = queryset.filter(raw_file_id=raw_file_filter)
        project_filter = self.request.query_params.get("project")
        if project_filter:
            queryset = queryset.filter(raw_file__run__sample__experiment__project_id=project_filter)
        derivative_type_filter = self.request.query_params.get("derivative_type")
        if derivative_type_filter:
            queryset = queryset.filter(derivative_type=derivative_type_filter)
        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        return queryset

    @action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        derivative = self.get_object()
        return _managed_file_response(derivative.path)


class ProcessingJobArtifactViewSet(AuthenticatedModelViewSet):
    queryset = ProcessingJobArtifact.objects.select_related(
        "job",
        "job__run",
        "job__raw_file",
        "job__run__sample",
        "job__run__sample__experiment",
        "job__run__sample__experiment__project",
    )
    serializer_class = ProcessingJobArtifactSerializer
    scope_lab_lookup = "job__run__sample__experiment__project__lab_id"
    scope_project_lookup = "job__run__sample__experiment__project"
    write_scope_project_path = "job.run.sample.experiment.project"
    write_scope_lab_path = "job.run.sample.experiment.project.lab"
    search_fields = ("job__run__run_name", "job__raw_file__filename", "path", "checksum_sha256", "format")
    ordering_fields = ("artifact_type", "format", "size_bytes", "retained", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        job_filter = self.request.query_params.get("job")
        if job_filter:
            queryset = queryset.filter(job_id=job_filter)
        raw_file_filter = self.request.query_params.get("raw_file")
        if raw_file_filter:
            queryset = queryset.filter(job__raw_file_id=raw_file_filter)
        run_filter = self.request.query_params.get("run")
        if run_filter:
            queryset = queryset.filter(job__run_id=run_filter)
        project_filter = self.request.query_params.get("project")
        if project_filter:
            queryset = queryset.filter(job__run__sample__experiment__project_id=project_filter)
        artifact_type_filter = self.request.query_params.get("artifact_type")
        if artifact_type_filter:
            queryset = queryset.filter(artifact_type=artifact_type_filter)
        retained_filter = self.request.query_params.get("retained")
        if retained_filter in {"1", "true", "True"}:
            queryset = queryset.filter(retained=True)
        elif retained_filter in {"0", "false", "False"}:
            queryset = queryset.filter(retained=False)
        return queryset

    @action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        artifact = self.get_object()
        return _managed_file_response(artifact.path)

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        artifact = self.get_object()
        path = _resolve_managed_read_path(artifact.path)
        if not path.is_file():
            raise ValidationError({"file": "This artifact is not available."})
        suffix = path.suffix.lower()
        if suffix not in {".log", ".txt", ".csv", ".tsv", ".pr", ".pg", ".parquet"}:
            raise ValidationError({"file": "Preview is not available for this file type."})
        try:
            if suffix == ".parquet":
                import pyarrow.parquet as parquet

                parquet_file = parquet.ParquetFile(path)
                columns = parquet_file.schema.names
                table = next(parquet_file.iter_batches(batch_size=200), None)
                rows = table.to_pylist() if table is not None else []
                content = None
                truncated = parquet_file.metadata.num_rows > len(rows)
            elif suffix in {".csv", ".tsv", ".pr", ".pg"}:
                delimiter = "\t" if suffix in {".tsv", ".pr", ".pg"} else ","
                with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
                    reader = csv.reader(handle, delimiter=delimiter)
                    columns = next(reader, [])
                    preview_rows = list(itertools.islice(reader, 201))
                    truncated = len(preview_rows) > 200
                    rows = [dict(zip(columns, row, strict=False)) for row in preview_rows[:200]]
                content = None
            else:
                with path.open("r", encoding="utf-8", errors="replace") as handle:
                    content = handle.read(500_000)
                columns = []
                rows = []
                truncated = path.stat().st_size > 500_000
        except (OSError, ValueError, ImportError) as exc:
            raise ValidationError({"file": "This file could not be previewed."}) from exc
        return Response({
            "filename": path.name,
            "format": suffix.lstrip("."),
            "columns": columns,
            "rows": rows,
            "content": content,
            "truncated": truncated,
        })


class AcquisitionWorklistViewSet(AuthenticatedModelViewSet):
    queryset = AcquisitionWorklist.objects.select_related("experiment", "configuration", "generated_by")
    serializer_class = AcquisitionWorklistSerializer
    scope_lab_lookup = "experiment__project__lab_id"
    scope_project_lookup = "experiment__project"
    write_scope_project_path = "experiment.project"
    write_scope_lab_path = "experiment.project.lab"
    search_fields = ("name", "notes", "experiment__name", "experiment__project__code")
    ordering_fields = ("name", "status", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        project_filter = self.request.query_params.get("project")
        if project_filter:
            queryset = queryset.filter(experiment__project_id=project_filter)
        experiment_filter = self.request.query_params.get("experiment")
        if experiment_filter:
            queryset = queryset.filter(experiment_id=experiment_filter)
        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        return queryset

    @action(detail=True, methods=["post"])
    def freeze(self, request, pk=None):
        worklist = self.get_object()
        if worklist.status not in {WorklistStatus.DRAFT, WorklistStatus.READY} or worklist.frozen_at:
            raise ValidationError({"status": "Only an unfrozen draft or ready worklist can be frozen."})
        if not worklist.entries.filter(is_active=True).exists():
            raise ValidationError({"entries": "A worklist must contain at least one active entry."})
        pair_errors = validate_hye_worklist_pairs(worklist)
        if pair_errors:
            raise ValidationError({"hye_pairs": pair_errors})
        if worklist.entries.filter(is_active=True).filter(
            Q(file_role=RunFileRole.HYE) | Q(qc_program=QcProgram.HYE) | Q(qc_standard__analysis_type="hye_ratio")
        ).exists():
            metadata = {**(worklist.metadata or {})}
            metadata["hye_target_profile"] = metadata.get("hye_target_profile") or hye_target_profile_snapshot()
            worklist.metadata = metadata
        worklist.status = WorklistStatus.READY
        worklist.frozen_at = timezone.now()
        worklist.frozen_by = request.user
        worklist.save(update_fields=["status", "frozen_at", "frozen_by", "metadata", "updated_at"])
        return Response(self.get_serializer(worklist).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["get"], url_path="export")
    def export(self, request, pk=None):
        worklist = self.get_object()
        # ``format`` is reserved by DRF content negotiation and values such
        # as ``ms`` are interpreted as an invalid renderer, producing a 404.
        export_type = str(request.query_params.get("export_format") or "ms").strip().lower()
        content = _worklist_export_csv(worklist, export_type)
        filename = f"{worklist.name.replace(' ', '_')}_{export_type.upper()}.csv"
        response = HttpResponse(content, content_type="text/csv; charset=utf-8", status=status.HTTP_200_OK)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["X-Worklist-Revision"] = str(worklist.revision)
        response["X-Worklist-Frozen"] = "true" if worklist.frozen_at else "false"
        return response

    @action(detail=True, methods=["get"], url_path="generated-csv")
    def generated_csv(self, request, pk=None):
        worklist = self.get_object()
        export_type = str(request.query_params.get("export_format") or "ms").strip().lower()
        if export_type not in {"ms", "lc"}:
            raise ValidationError({"export_format": "export_format must be 'ms' or 'lc'."})
        artifacts = (worklist.metadata or {}).get("generator_artifacts") or {}
        filename = artifacts.get(f"{export_type}_filename")
        relative_directory = artifacts.get("directory")
        if not filename or not relative_directory:
            raise ValidationError({"worklist": "This worklist has no generated instrument CSV artifacts."})
        root = Path(settings.MEDIA_ROOT).resolve()
        path = (root / relative_directory / Path(filename).name).resolve()
        if root not in path.parents or not path.is_file():
            raise ValidationError({"worklist": "The generated artifact is unavailable."})
        project_code = worklist.experiment.project.code
        filename_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", project_code).strip("_-") or worklist.name
        download_name = f"{filename_stem}_{export_type}.csv"
        return FileResponse(path.open("rb"), as_attachment=True, filename=download_name, content_type="text/csv")

    @action(detail=True, methods=["get"], url_path="source-workbook")
    def source_workbook(self, request, pk=None):
        worklist = self.get_object()
        artifacts = (worklist.metadata or {}).get("generator_artifacts") or {}
        directory = artifacts.get("directory")
        filename = artifacts.get("source_workbook")
        if not directory or not filename:
            raise ValidationError({"worklist": "This worklist has no saved source workbook."})
        root = Path(settings.MEDIA_ROOT).resolve()
        path = (root / directory / Path(filename).name).resolve()
        if root not in path.parents or not path.is_file():
            raise ValidationError({"worklist": "The source workbook is unavailable."})
        return FileResponse(
            path.open("rb"),
            as_attachment=True,
            filename=Path(filename).name,
            content_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream",
        )


class HyeTargetProfileViewSet(AuthenticatedModelViewSet):
    queryset = HyeTargetProfile.objects.all()
    serializer_class = HyeTargetProfileSerializer
    write_requires_admin = True
    search_fields = ("name", "version")
    ordering_fields = ("name", "version", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        active = self.request.query_params.get("active")
        if active is not None:
            queryset = queryset.filter(active=active.lower() in {"true", "1", "yes"})
        return queryset


class QcStandardViewSet(AuthenticatedModelViewSet):
    queryset = QcStandard.objects.all()
    serializer_class = QcStandardSerializer
    write_requires_admin = True
    search_fields = ("code", "name", "description")
    ordering_fields = ("name", "code", "version", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        active = self.request.query_params.get("active")
        if active is not None:
            queryset = queryset.filter(active=active.lower() in {"true", "1", "yes"})
        elif not is_admin(self.request.user):
            queryset = queryset.filter(active=True)
        return queryset


class ReferenceAssetViewSet(AuthenticatedModelViewSet):
    queryset = ReferenceAsset.objects.select_related("project", "experiment", "uploaded_by")
    serializer_class = ReferenceAssetSerializer
    parser_classes = (MultiPartParser, FormParser)
    http_method_names = ("get", "head", "options", "post")
    search_fields = ("filename", "checksum_sha256", "asset_type", "project__code", "experiment__name")
    ordering_fields = ("filename", "asset_type", "created_at", "updated_at", "size_bytes")

    def get_queryset(self):
        queryset = self.queryset if is_admin(self.request.user) else self.queryset.filter(active=True)
        if is_admin(self.request.user):
            return queryset
        project_ids = accessible_project_ids(self.request.user)
        return queryset.filter(
            Q(uploaded_by=self.request.user, project__isnull=True)
            | Q(project_id__in=project_ids)
            | Q(experiment__project_id__in=project_ids)
        ).distinct()

    @action(detail=True, methods=["post"], url_path="pair-fasta", parser_classes=(JSONParser,))
    def pair_fasta(self, request, pk=None):
        """Record which FASTA a spectral library was generated or selected for."""
        library = self.get_object()
        if library.asset_type != ReferenceAssetType.SPECTRAL_LIBRARY:
            raise ValidationError({"asset": "Choose a spectral-library asset."})
        if library.project_id:
            if not _can_manage_project_diann(request.user, library.project):
                raise PermissionDenied("Only project DIA-NN managers can pair reference assets.")
        elif not is_admin(request.user) and library.uploaded_by_id != request.user.id:
            raise PermissionDenied("Only the uploader or an administrator can pair this reference asset.")

        fasta_id = _int_or_none(request.data.get("fasta_reference_asset_id"))
        if not fasta_id:
            raise ValidationError({"fasta_reference_asset_id": "Choose the FASTA associated with this library."})
        fasta = _find_reference_asset(
            fasta_id,
            ReferenceAssetType.FASTA,
            user=request.user,
            project=library.project,
            experiment=library.experiment,
        )
        if not fasta:
            raise ValidationError({"fasta_reference_asset_id": "The selected FASTA is unavailable."})

        fasta_metadata = fasta.metadata or {}
        organisms = fasta_metadata.get("organisms") or []
        if isinstance(organisms, str):
            organisms = [organisms]
        if not organisms:
            species = str(fasta_metadata.get("organism") or "").strip().lower()
            organism_aliases = {
                "homo sapiens": "human",
                "mus musculus": "mouse",
                "rattus norvegicus": "rat",
                "sus scrofa": "pig",
                "saccharomyces cerevisiae": "yeast",
                "escherichia coli": "ecoli",
            }
            if species in organism_aliases:
                organisms = [organism_aliases[species]]
        metadata = dict(library.metadata or {})
        metadata.update({
            "paired_fasta_asset_id": fasta.id,
            "paired_fasta_filename": fasta.filename,
            "paired_fasta_path": fasta.storage_path,
            "paired_fasta_checksum_sha256": fasta.checksum_sha256,
            "paired_fasta_organisms": organisms,
        })
        library.metadata = metadata
        library.save(update_fields=["metadata", "updated_at"])
        return Response(self.get_serializer(library).data)

    @action(detail=True, methods=["post"], url_path="set-active")
    def set_active(self, request, pk=None):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can change shared reference asset status.")
        asset = self.get_object()
        asset.active = bool(request.data.get("active", False))
        asset.save(update_fields=["active", "updated_at"])
        return Response(self.get_serializer(asset).data)

    def create(self, request, *args, **kwargs):
        raise MethodNotAllowed("POST", detail="Upload reference assets through /reference-assets/upload/.")

    @action(detail=False, methods=["post"], url_path="upload", parser_classes=(MultiPartParser, FormParser))
    def upload(self, request):
        uploaded = request.FILES.get("file")
        if uploaded is None:
            raise ValidationError({"file": "Provide the FASTA or spectral-library file in the 'file' field."})
        asset_type = str(request.data.get("asset_type") or "").strip().lower()
        if asset_type not in {ReferenceAssetType.FASTA, ReferenceAssetType.SPECTRAL_LIBRARY}:
            raise ValidationError({"asset_type": "asset_type must be 'fasta' or 'spectral_library'."})
        fasta_organisms = _normalize_organisms(request.data.get("organisms")) if asset_type == ReferenceAssetType.FASTA and request.data.get("organisms") else []
        filename = re.split(r"[/\\]", str(uploaded.name or ""))[-1]
        suffix = Path(filename).suffix.lower()
        allowed = {".fasta", ".fa", ".faa", ".fna"} if asset_type == ReferenceAssetType.FASTA else {".speclib", ".parquet", ".tsv", ".lib"}
        if suffix not in allowed:
            raise ValidationError({"file": f"Unsupported {asset_type} filename extension: {suffix or '(none)'}."})
        size_limit = int(getattr(settings, "MSCONNECT_REFERENCE_MAX_UPLOAD_BYTES", 25 * 1024**3))
        if uploaded.size <= 0 or uploaded.size > size_limit:
            raise ValidationError({"file": f"File size must be between 1 byte and {size_limit} bytes."})

        project_id = _int_or_none(request.data.get("project"))
        experiment_id = _int_or_none(request.data.get("experiment"))
        scope = str(request.data.get("scope") or "experiment").strip().lower()
        if scope not in {"experiment", "project"}:
            raise ValidationError({"scope": "scope must be 'experiment' or 'project'."})
        project = Project.objects.filter(pk=project_id).first() if project_id else None
        experiment = Experiment.objects.select_related("project").filter(pk=experiment_id).first() if experiment_id else None
        if project_id and project is None:
            raise ValidationError({"project": "Project does not exist."})
        if experiment_id and experiment is None:
            raise ValidationError({"experiment": "Experiment does not exist."})
        if experiment:
            if project and experiment.project_id != project.id:
                raise ValidationError({"experiment": "Experiment does not belong to the selected project."})
            project = project or experiment.project
        if scope == "experiment" and (project or experiment) and experiment is None:
            raise ValidationError({"experiment": "Experiment-scoped assets require an experiment."})
        if project and not _can_manage_project_diann(request.user, project):
            raise PermissionDenied("Only members of the project lab can upload project reference assets.")

        root = Path(settings.PROCESSOR_SHARED_STORAGE_ROOT).resolve() / "reference-assets" / asset_type
        root.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        temp_name = None
        total_size = 0
        try:
            with tempfile.NamedTemporaryFile(prefix=".upload-", dir=root, delete=False) as temporary:
                temp_name = temporary.name
                for chunk in uploaded.chunks():
                    total_size += len(chunk)
                    if total_size > size_limit:
                        raise ValidationError({"file": f"File exceeds the {size_limit}-byte upload limit."})
                    digest.update(chunk)
                    temporary.write(chunk)
            if asset_type == ReferenceAssetType.FASTA:
                with open(temp_name, "rb") as fasta_file:
                    if not fasta_file.read(1) == b">":
                        raise ValidationError({"file": "The uploaded FASTA must begin with a FASTA header ('>')."})
            checksum = digest.hexdigest()
            destination_dir = root / checksum[:2]
            destination_dir.mkdir(parents=True, exist_ok=True)
            safe_filename = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._") or "reference"
            destination = destination_dir / f"{checksum}_{safe_filename}"
            if destination.exists():
                existing = ReferenceAsset.objects.filter(storage_path=str(destination)).first()
                if (
                    existing
                    and existing.uploaded_by_id == request.user.id
                    and existing.project_id == (project.id if project else None)
                    and existing.experiment_id == (experiment.id if scope == "experiment" and experiment else None)
                    and existing.scope == scope
                ):
                    os.unlink(temp_name)
                    temp_name = None
                    return Response(self.get_serializer(existing).data, status=status.HTTP_200_OK)
                destination = destination_dir / f"{checksum}_{uuid.uuid4().hex}_{safe_filename}"
            os.replace(temp_name, destination)
            asset = ReferenceAsset.objects.create(
                asset_type=asset_type,
                filename=filename,
                storage_path=str(destination),
                checksum_sha256=checksum,
                size_bytes=total_size,
                uploaded_by=request.user,
                project=project,
                experiment=experiment if scope == "experiment" else None,
                scope=scope,
                metadata={
                    "content_type": uploaded.content_type or "application/octet-stream",
                    **({"organisms": fasta_organisms} if fasta_organisms else {}),
                },
            )
        except Exception:
            if temp_name and os.path.exists(temp_name):
                os.unlink(temp_name)
            raise
        return Response(self.get_serializer(asset).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"], url_path="download")
    def download(self, request, pk=None):
        asset = self.get_object()
        return _managed_file_response(asset.storage_path, filename=asset.filename)


class AnalysisBatchViewSet(AuthenticatedModelViewSet):
    queryset = AnalysisBatch.objects.select_related("project", "experiment", "pipeline", "created_by")
    serializer_class = AnalysisBatchSerializer
    scope_lab_lookup = "project__lab_id"
    scope_project_lookup = "project"
    write_scope_project_path = "project"
    search_fields = ("project__code", "experiment__name", "pipeline__name", "error_message")
    ordering_fields = ("status", "executor", "created_at", "updated_at", "finished_at")
    http_method_names = ("get", "head", "options")

    def get_queryset(self):
        queryset = super().get_queryset()
        project_id = self.request.query_params.get("project")
        experiment_id = self.request.query_params.get("experiment")
        status_filter = self.request.query_params.get("status")
        if project_id:
            queryset = queryset.filter(project_id=project_id)
        if experiment_id:
            queryset = queryset.filter(experiment_id=experiment_id)
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        return queryset


class WorklistEntryViewSet(AuthenticatedModelViewSet):
    queryset = WorklistEntry.objects.select_related("worklist", "run", "run__sample")
    serializer_class = WorklistEntrySerializer
    scope_lab_lookup = "worklist__experiment__project__lab_id"
    scope_project_lookup = "worklist__experiment__project"
    write_scope_project_path = "worklist.experiment.project"
    write_scope_lab_path = "worklist.experiment.project.lab"
    search_fields = (
        "expected_filename",
        "hye_pair_label",
        "block_label",
        "notes",
        "run__run_name",
        "run__sample__name",
    )
    ordering_fields = ("position", "file_role", "expected_filename", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        project_filter = self.request.query_params.get("project")
        if project_filter:
            queryset = queryset.filter(worklist__experiment__project_id=project_filter)
        worklist_filter = self.request.query_params.get("worklist")
        if worklist_filter:
            queryset = queryset.filter(worklist_id=worklist_filter)
        file_role_filter = self.request.query_params.get("file_role")
        if file_role_filter:
            queryset = queryset.filter(file_role=file_role_filter)
        qc_program_filter = self.request.query_params.get("qc_program")
        if qc_program_filter:
            queryset = queryset.filter(qc_program=qc_program_filter)
        pair_filter = self.request.query_params.get("hye_pair_label")
        if pair_filter:
            queryset = queryset.filter(hye_pair_label=pair_filter)
        return queryset


class PipelineEventViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = (permissions.IsAuthenticated,)
    queryset = PipelineEvent.objects.select_related("project", "experiment", "actor")
    serializer_class = PipelineEventSerializer
    pagination_class = OptionalPageNumberPagination
    filter_backends = (filters.OrderingFilter,)
    ordering_fields = ("created_at", "event_type")
    ordering = ("-created_at", "-id")

    def get_queryset(self):
        queryset = super().get_queryset()
        if not is_admin(self.request.user):
            queryset = queryset.filter(project_id__in=accessible_project_ids(self.request.user))
        project = self.request.query_params.get("project")
        experiment = self.request.query_params.get("experiment")
        event_type = self.request.query_params.get("event_type")
        if project:
            queryset = queryset.filter(project_id=project)
        if experiment:
            queryset = queryset.filter(experiment_id=experiment)
        if event_type:
            queryset = queryset.filter(event_type=event_type)
        return queryset


class ProcessingPipelineViewSet(AuthenticatedModelViewSet):
    queryset = ProcessingPipeline.objects.all()
    serializer_class = ProcessingPipelineSerializer
    write_requires_admin = True
    search_fields = ("name", "version", "container_image")
    ordering_fields = ("name", "version", "created_at", "updated_at")


class DeploymentReleaseViewSet(AuthenticatedModelViewSet):
    queryset = DeploymentRelease.objects.all()
    serializer_class = DeploymentReleaseSerializer
    write_requires_admin = True
    search_fields = ("version", "channel", "image", "digest", "release_notes")
    ordering_fields = ("version", "channel", "active", "created_at", "updated_at")

    @action(detail=True, methods=["post"])
    def promote(self, request, pk=None):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can promote deployment releases.")
        release = self.get_object()
        DeploymentRelease.objects.filter(channel=release.channel, active=True).exclude(pk=release.pk).update(active=False)
        release.active = True
        release.save(update_fields=["active", "updated_at"])
        record_pipeline_event(
            event_type=PipelineEventType.SETTINGS_UPDATED, actor=request.user,
            message=f"Promoted release {release.version}",
            payload={"release_id": release.id, "action": "promote", "channel": release.channel},
        )
        return Response(self.get_serializer(release).data)

    @action(detail=True, methods=["post"])
    def rollout(self, request, pk=None):
        """Set desired state and ask selected agents to perform an upgrade."""
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can roll out deployment releases.")
        release = self.get_object()
        node_ids = request.data.get("node_ids")
        if node_ids is not None and (not isinstance(node_ids, list) or not node_ids):
            raise ValidationError({"node_ids": "Provide a non-empty list of node IDs, or omit it for all nodes."})
        nodes = ProcessingNode.objects.all()
        if node_ids is not None:
            nodes = nodes.filter(id__in=node_ids)
            if nodes.count() != len(set(node_ids)):
                raise ValidationError({"node_ids": "One or more processing nodes do not exist."})
        control_parameters = {
            "profile": release.version,
            "release_version": release.version,
            "image": release.image,
            "digest": release.digest,
            "channel": release.channel,
        }
        requested_at = timezone.now().isoformat()
        for node in nodes:
            node.desired_release = release
            node.release_status = "pending"
            node.release_error = ""
            node.metadata = {
                **(node.metadata or {}),
                "control": {
                    "id": str(uuid.uuid4()),
                    "command": "upgrade",
                    "status": "requested",
                    "requested_by": request.user.username,
                    "requested_at": requested_at,
                    "reason": str(request.data.get("reason") or "").strip(),
                    "parameters": control_parameters,
                },
            }
            node.save(update_fields=["desired_release", "release_status", "release_error", "metadata", "updated_at"])
        record_pipeline_event(
            event_type=PipelineEventType.SETTINGS_UPDATED, actor=request.user,
            message=f"Rolled out release {release.version}",
            payload={"release_id": release.id, "action": "rollout", "node_ids": [node.id for node in nodes]},
        )
        return Response(
            {
                "release": self.get_serializer(release).data,
                "nodes": ProcessingNodeSerializer(nodes, many=True).data,
                "requested_at": requested_at,
            },
            status=status.HTTP_202_ACCEPTED,
        )

    @action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        """Verify rollout health and optionally queue rollback for failed nodes."""
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can verify deployment releases.")
        release = self.get_object()
        node_ids = request.data.get("node_ids")
        nodes = ProcessingNode.objects.filter(desired_release=release)
        if node_ids is not None:
            if not isinstance(node_ids, list) or not node_ids:
                raise ValidationError({"node_ids": "Provide a non-empty list of node IDs."})
            nodes = nodes.filter(id__in=node_ids)
        stale_seconds = max(30, int(request.data.get("stale_seconds") or 180))
        rollback = request.data.get("rollback", True) is not False
        previous = (
            DeploymentRelease.objects.filter(channel=release.channel)
            .exclude(pk=release.pk)
            .order_by("-created_at")
            .first()
        )
        now = timezone.now()
        results = []
        for node in nodes:
            healthy = (
                node.reported_release == release.version
                and node.release_status == "current"
                and node.last_heartbeat_at
                and (now - node.last_heartbeat_at).total_seconds() <= stale_seconds
            )
            if healthy:
                results.append({"node_id": node.id, "status": "healthy", "release": release.version})
                continue
            if rollback and previous:
                node.desired_release = previous
                node.release_status = "rollback_pending"
                node.release_error = f"Release {release.version} failed verification."
                node.metadata = {
                    **(node.metadata or {}),
                    "control": {
                        "id": str(uuid.uuid4()),
                        "command": "upgrade",
                        "status": "requested",
                        "requested_by": request.user.username,
                        "requested_at": now.isoformat(),
                        "reason": "Automatic rollback after failed release verification.",
                        "parameters": {
                            "profile": previous.version,
                            "release_version": previous.version,
                            "image": previous.image,
                            "digest": previous.digest,
                            "channel": previous.channel,
                        },
                    },
                }
                node.save(update_fields=["desired_release", "release_status", "release_error", "metadata", "updated_at"])
                results.append({"node_id": node.id, "status": "rollback_pending", "release": previous.version})
            else:
                node.release_status = "failed"
                node.release_error = f"Release {release.version} failed verification."
                node.save(update_fields=["release_status", "release_error", "updated_at"])
                results.append({"node_id": node.id, "status": "failed", "release": release.version})
        record_pipeline_event(
            event_type=PipelineEventType.SETTINGS_UPDATED, actor=request.user,
            message=f"Verified release {release.version}",
            payload={"release_id": release.id, "action": "verify", "results": results},
        )
        if any(result["status"] in {"failed", "rollback_pending"} for result in results):
            send_notification(
                subject=f"MSConnect release verification: {release.version}",
                message=f"Release {release.version} verification produced failures. Results: {json.dumps(results)}",
            )
        return Response({"release": release.version, "results": results, "rollback_release": previous.version if previous else None})


class AcquisitionAgentViewSet(AuthenticatedModelViewSet):
    queryset = AcquisitionAgent.objects.select_related("ms_instrument")
    serializer_class = AcquisitionAgentSerializer
    write_requires_admin = True
    search_fields = ("name", "token_label", "source_root")
    ordering_fields = ("name", "source_root_status", "last_seen_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        if is_admin(self.request.user):
            return queryset
        lab_ids = active_lab_ids(self.request.user)
        if not lab_ids:
            return queryset.none()
        return queryset.filter(
            Q(ms_instrument__facility__labs__id__in=lab_ids)
            | Q(routes__project__lab_id__in=lab_ids)
        ).distinct()

    @action(detail=True, methods=["post"], url_path="propose-source-root")
    def propose_source_root(self, request, pk=None):
        agent = self.get_object()
        value = str(request.data.get("source_root") or "").strip()
        if not value:
            raise ValidationError({"source_root": "A source_root is required."})
        agent.proposed_source_root = value
        agent.source_root_status = AcquisitionSourceRootStatus.PENDING
        agent.config_version += 1
        agent.save(update_fields=["proposed_source_root", "source_root_status", "config_version", "updated_at"])
        return Response(AcquisitionAgentSerializer(agent).data)

    @action(detail=True, methods=["post"], url_path="approve-source-root")
    def approve_source_root(self, request, pk=None):
        agent = self.get_object()
        if not agent.proposed_source_root:
            raise ValidationError({"source_root": "There is no proposed source root."})
        agent.source_root = agent.proposed_source_root
        agent.proposed_source_root = ""
        agent.source_root_status = AcquisitionSourceRootStatus.APPROVED
        agent.config_version += 1
        agent.save(update_fields=["source_root", "proposed_source_root", "source_root_status", "config_version", "updated_at"])
        return Response(AcquisitionAgentSerializer(agent).data)


class AcquisitionRouteViewSet(AuthenticatedModelViewSet):
    queryset = AcquisitionRoute.objects.select_related("agent", "project", "worklist", "experiment", "processing_pipeline")
    serializer_class = AcquisitionRouteSerializer
    scope_project_lookup = "project"
    write_scope_project_path = "project"
    write_requires_admin = True
    search_fields = ("name", "agent__name", "project__code", "source_prefix")
    ordering_fields = ("name", "agent__name", "project__code", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        project_id = self.request.query_params.get("project")
        if project_id:
            queryset = queryset.filter(project_id=project_id)
        return queryset

    @action(detail=True, methods=["post"])
    def finish(self, request, pk=None):
        route = self.get_object()
        route.status = AcquisitionRouteStatus.PAUSED
        route.metadata = {**(route.metadata or {}), "finished_at": timezone.now().isoformat(), "finished_by": request.user.get_username()}
        route.save(update_fields=["status", "metadata", "updated_at"])
        return Response(AcquisitionRouteSerializer(route).data)


class ProcessingNodeViewSet(AuthenticatedModelViewSet):
    queryset = ProcessingNode.objects.all()
    serializer_class = ProcessingNodeSerializer
    write_requires_admin = True
    write_requires_admin = True
    search_fields = ("name", "node_type", "container_image", "endpoint_url")
    ordering_fields = ("name", "node_type", "status", "last_heartbeat_at", "created_at", "updated_at")

    def get_queryset(self):
        queryset = super().get_queryset()
        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        node_type_filter = self.request.query_params.get("node_type")
        if node_type_filter:
            queryset = queryset.filter(node_type=node_type_filter)
        return queryset

    @action(detail=True, methods=["post"], url_path="control")
    def control(self, request, pk=None):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can control processing nodes.")
        node = self.get_object()
        command = str(request.data.get("command") or "").strip()
        valid_commands = {"start", "pause", "resume", "drain", "restart", "stop", "upgrade", "reconfigure", "diagnostics"}
        if command not in valid_commands:
            raise ValidationError({"command": "Unsupported processing-node command."})
        parameters = request.data.get("parameters") or {}
        if not isinstance(parameters, dict):
            raise ValidationError({"parameters": "Command parameters must be an object."})
        if command in {"upgrade", "reconfigure"} and not parameters.get("profile"):
            raise ValidationError({"parameters": "An approved profile is required for upgrade or reconfigure."})
        reason = str(request.data.get("reason") or "").strip()
        control = {
            "id": str(uuid.uuid4()),
            "command": command,
            "status": "requested",
            "requested_by": request.user.username,
            "requested_at": timezone.now().isoformat(),
            "reason": reason,
            "parameters": parameters,
        }
        node.metadata = {**(node.metadata or {}), "control": control}
        node.save(update_fields=["metadata", "updated_at"])
        ProcessingNodeEvent.objects.create(
            node=node, event_type="control_requested", command=command,
            requested_by=request.user, result={"parameters": parameters, "reason": reason},
        )
        return Response(ProcessingNodeSerializer(node).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["get"])
    def events(self, request, pk=None):
        node = self.get_object()
        events = node.events.select_related("requested_by")[:100]
        return Response(ProcessingNodeEventSerializer(events, many=True).data)

    @action(detail=True, methods=["post"])
    def diagnostics(self, request, pk=None):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can run node diagnostics.")
        node = self.get_object()
        checks = request.data.get("checks") or ["api", "storage", "engine"]
        if not isinstance(checks, list) or not all(isinstance(check, str) for check in checks):
            raise ValidationError({"checks": "Checks must be a list of names."})
        event = ProcessingNodeEvent.objects.create(
            node=node, event_type="diagnostic_requested", command="diagnostics",
            requested_by=request.user, result={"checks": checks},
        )
        return Response(ProcessingNodeEventSerializer(event).data, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"], url_path="mark-offline")
    def mark_offline(self, request, pk=None):
        if not is_admin(request.user):
            raise PermissionDenied("Only admins can mark processing nodes offline.")
        node = self.get_object()
        node.status = ProcessingNodeStatus.OFFLINE
        node.metadata = {
            **(node.metadata or {}),
            "control": {
                "id": str(uuid.uuid4()),
                "command": "mark-offline",
                "status": "applied",
                "requested_by": request.user.username,
                "requested_at": timezone.now().isoformat(),
                "reason": str(request.data.get("reason") or "").strip(),
            },
        }
        node.save(update_fields=["status", "metadata", "updated_at"])
        return Response(ProcessingNodeSerializer(node).data, status=status.HTTP_200_OK)

    @action(detail=False, methods=["get"])
    def overview(self, request):
        queryset = self.filter_queryset(self.get_queryset())
        now = timezone.now()
        stale_count = sum(
            1
            for node in queryset
            if not node.last_heartbeat_at or (now - node.last_heartbeat_at).total_seconds() > 180
        )
        return Response(
            {
                "total": queryset.count(),
                "by_status": list(queryset.values("status").annotate(count=Count("id")).order_by("status")),
                "by_type": list(queryset.values("node_type").annotate(count=Count("id")).order_by("node_type")),
                "stale": stale_count,
            }
        )


class ProcessingJobViewSet(AuthenticatedModelViewSet):
    queryset = ProcessingJob.objects.select_related(
        "run",
        "run__sample",
        "run__sample__experiment",
        "run__sample__experiment__project",
        "pipeline",
        "raw_file",
        "node",
    )
    serializer_class = ProcessingJobSerializer
    scope_lab_lookup = "run__sample__experiment__project__lab_id"
    scope_project_lookup = "run__sample__experiment__project"
    write_scope_project_path = "run.sample.experiment.project"
    write_scope_lab_path = "run.sample.experiment.project.lab"
    search_fields = (
        "run__run_name",
        "raw_file__filename",
        "pipeline__name",
        "pipeline__version",
        "log_path",
        "error_message",
        "node__name",
    )
    ordering_fields = ("status", "started_at", "finished_at", "created_at", "updated_at")

    def get_queryset(self):
        conversion_job_ids = ProcessingJob.objects.filter(metadata__purpose="spectra_conversion").values_list("id", flat=True)
        conversion_pipeline_ids = ProcessingPipeline.objects.filter(
            Q(parameters__adapter="msconvert") | Q(parameters__adapter="proteowizard")
        ).values_list("id", flat=True)
        queryset = super().get_queryset().exclude(pk__in=conversion_job_ids).exclude(pipeline_id__in=conversion_pipeline_ids)
        project_filter = self.request.query_params.get("project")
        if project_filter:
            queryset = queryset.filter(run__sample__experiment__project_id=project_filter)
        run_filter = self.request.query_params.get("run")
        if run_filter:
            queryset = queryset.filter(run_id=run_filter)
        raw_file_filter = self.request.query_params.get("raw_file")
        if raw_file_filter:
            queryset = queryset.filter(raw_file_id=raw_file_filter)
        pipeline_filter = self.request.query_params.get("pipeline")
        if pipeline_filter:
            queryset = queryset.filter(pipeline_id=pipeline_filter)
        node_filter = self.request.query_params.get("node")
        if node_filter:
            queryset = queryset.filter(node_id=node_filter)
        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        active = self.request.query_params.get("active")
        if active in {"1", "true", "True"}:
            queryset = queryset.filter(
                status__in=(
                    ProcessingStatus.QUEUED,
                    ProcessingStatus.ASSIGNED,
                    ProcessingStatus.RUNNING,
                    ProcessingStatus.RETRYING,
                )
            )
        return queryset

    @action(detail=True, methods=["get"], url_path="live-log")
    def live_log(self, request, pk=None):
        job = self.get_object()
        return Response(
            {
                "job_id": job.id,
                "status": job.status,
                "log": job.live_log,
                "updated_at": job.live_log_updated_at,
                "sequence": job.live_log_sequence,
            }
        )

    @action(detail=False, methods=["get"])
    def overview(self, request):
        queryset = self.filter_queryset(self.get_queryset())
        active_statuses = (
            ProcessingStatus.QUEUED,
            ProcessingStatus.ASSIGNED,
            ProcessingStatus.RUNNING,
            ProcessingStatus.RETRYING,
        )
        return Response(
            {
                "total": queryset.count(),
                "active": queryset.filter(status__in=active_statuses).count(),
                "failed": queryset.filter(status=ProcessingStatus.FAILED).count(),
                "by_status": list(queryset.values("status").annotate(count=Count("id")).order_by("status")),
                "by_pipeline": list(
                    queryset.values("pipeline_id", "pipeline__name", "pipeline__version")
                    .annotate(count=Count("id"))
                    .order_by("pipeline__name", "pipeline__version")
                ),
                "by_node": list(
                    queryset.values("node_id", "node__name")
                    .annotate(count=Count("id"))
                    .order_by("node__name", "node_id")
                ),
            }
        )


class ProteinViewSet(AuthenticatedModelViewSet):
    queryset = Protein.objects.all()
    serializer_class = ProteinSerializer


class PeptideViewSet(AuthenticatedModelViewSet):
    queryset = Peptide.objects.all()
    serializer_class = PeptideSerializer


class ProteinIdentificationViewSet(AuthenticatedModelViewSet):
    queryset = ProteinIdentification.objects.select_related("job", "protein")
    serializer_class = ProteinIdentificationSerializer
    scope_lab_lookup = "job__run__sample__experiment__project__lab_id"
    scope_project_lookup = "job__run__sample__experiment__project"
    write_scope_project_path = "job.run.sample.experiment.project"
    write_scope_lab_path = "job.run.sample.experiment.project.lab"


class PeptideIdentificationViewSet(AuthenticatedModelViewSet):
    queryset = PeptideIdentification.objects.select_related("job", "peptide")
    serializer_class = PeptideIdentificationSerializer
    scope_lab_lookup = "job__run__sample__experiment__project__lab_id"
    scope_project_lookup = "job__run__sample__experiment__project"
    write_scope_project_path = "job.run.sample.experiment.project"
    write_scope_lab_path = "job.run.sample.experiment.project.lab"


class ProteinQuantViewSet(AuthenticatedModelViewSet):
    queryset = ProteinQuant.objects.select_related("job", "protein")
    serializer_class = ProteinQuantSerializer
    scope_lab_lookup = "job__run__sample__experiment__project__lab_id"
    scope_project_lookup = "job__run__sample__experiment__project"
    write_scope_project_path = "job.run.sample.experiment.project"
    write_scope_lab_path = "job.run.sample.experiment.project.lab"


class PeptideQuantViewSet(AuthenticatedModelViewSet):
    queryset = PeptideQuant.objects.select_related("job", "peptide")
    serializer_class = PeptideQuantSerializer
    scope_lab_lookup = "job__run__sample__experiment__project__lab_id"
    scope_project_lookup = "job__run__sample__experiment__project"
    write_scope_project_path = "job.run.sample.experiment.project"
    write_scope_lab_path = "job.run.sample.experiment.project.lab"
