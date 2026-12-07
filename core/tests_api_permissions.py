import hashlib
import json
import subprocess
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.signing import TimestampSigner
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from core.agent_tokens import hash_agent_token
from core.assistant_credentials import decrypt_api_key
from core.models import (
    AcquisitionAgent,
    AcquisitionWorklist,
    AnalysisPreset,
    DeploymentRelease,
    DeploymentSetting,
    DirectUploadSession,
    Experiment,
    Facility,
    FileMatchException,
    Instrument,
    InstrumentConfiguration,
    InstrumentType,
    Lab,
    LabMembership,
    PeptideQuant,
    ProcessingJob,
    ProcessingJobArtifact,
    ProcessingNode,
    ProcessingNodeEvent,
    ProcessingNodeStatus,
    ProcessingPipeline,
    ProcessingStatus,
    Project,
    ProjectMembership,
    ProteinQuant,
    QcProgram,
    RawFile,
    RawFileArchive,
    RawFileDerivative,
    ReleaseChannel,
    Run,
    RunFileRole,
    Sample,
    SampleManifest,
    University,
    UserProfile,
    UserRole,
    WorklistEntry,
)
from core.services.worklist_generation import GeneratedWorklist

User = get_user_model()


class HealthEndpointTests(TestCase):
    def test_healthz_is_public(self):
        response = APIClient().get("/healthz/")
        data = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["status"], "ok")

    def test_readyz_reports_storage_and_database(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            incoming = root / "incoming"
            raw = root / "raw"
            results = root / "results"
            media = root / "media"
            for path in (incoming, raw, results, media):
                path.mkdir()

            with override_settings(
                INCOMING_RAW_ROOT=str(incoming),
                RAW_FILE_STORAGE_ROOT=str(raw),
                RESULTS_ROOT=str(results),
                MEDIA_ROOT=str(media),
            ):
                response = APIClient().get("/readyz/")
                data = json.loads(response.content)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["checks"]["database"]["ok"])
        self.assertTrue(data["checks"]["results_root"]["ok"])

    def test_admin_storage_inventory_reports_mounted_roots_and_archive_data(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            paths = {name: root / name for name in ("incoming", "raw", "results", "media", "archive", "backup")}
            for path in paths.values():
                path.mkdir()
            raw_file = RawFile.objects.create(
                source_path=str(paths["incoming"] / "unassigned.raw"),
                storage_path=str(paths["raw"] / "unassigned.raw"),
                filename="unassigned.raw",
                size_bytes=128,
                status="imported",
            )
            RawFileArchive.objects.create(
                raw_file=raw_file,
                archive_path=str(paths["archive"] / "unassigned.zip"),
                original_storage_path=raw_file.storage_path,
                status="failed",
                error_message="copy target unavailable",
            )
            admin = User.objects.create(username="storage-admin", is_staff=True, is_superuser=True)
            client = APIClient()
            client.force_authenticate(user=admin)
            with override_settings(
                INCOMING_RAW_ROOT=str(paths["incoming"]),
                RAW_FILE_STORAGE_ROOT=str(paths["raw"]),
                RESULTS_ROOT=str(paths["results"]),
                MEDIA_ROOT=str(paths["media"]),
                MSCONNECT_ARCHIVE_ROOTS=[str(paths["archive"])],
                MSCONNECT_BACKUP_ROOTS=[str(paths["backup"])],
            ):
                response = client.get("/api/admin/storage/")

        self.assertEqual(response.status_code, 200, response.data)
        roles = {item["role"] for item in response.data["storage"]}
        self.assertEqual(roles, {"incoming", "raw", "results", "media", "archive", "backup"})
        self.assertTrue(all(item["exists"] for item in response.data["storage"]))
        self.assertEqual(response.data["files"]["count"], 1)
        self.assertEqual(response.data["archives"]["counts_by_status"], {"failed": 1})
        self.assertEqual(response.data["archives"]["results"][0]["project_code"], "Unassigned")


class ApiPermissionTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        self.university = University.objects.create(name="BYU")
        self.facility = Facility.objects.create(university=self.university, name="Proteomics Core", slug="proteomics")
        self.lab_a = Lab.objects.create(facility=self.facility, name="Lab A", slug="lab-a")
        self.lab_b = Lab.objects.create(facility=self.facility, name="Lab B", slug="lab-b")

        self.pi_user = self._create_user("pi-user", UserRole.PI)
        self.researcher = self._create_user("researcher", UserRole.RESEARCHER)
        self.collaborator = self._create_user("collaborator", UserRole.COLLABORATOR)
        self.admin = self._create_user("admin-user", UserRole.ADMIN)
        self.external = self._create_user("external", UserRole.RESEARCHER)

        LabMembership.objects.create(user=self.pi_user, lab=self.lab_a, role=UserRole.PI)
        LabMembership.objects.create(user=self.researcher, lab=self.lab_a, role=UserRole.RESEARCHER)
        LabMembership.objects.create(user=self.collaborator, lab=self.lab_a, role=UserRole.COLLABORATOR)
        LabMembership.objects.create(user=self.external, lab=self.lab_b, role=UserRole.RESEARCHER)

        self.project_a = Project.objects.create(lab=self.lab_a, title="Project A", code="P-A", pi=self.pi_user, owner=self.researcher)
        self.project_b = Project.objects.create(lab=self.lab_b, title="Project B", code="P-B", pi=self.external, owner=self.external)
        ProjectMembership.objects.create(project=self.project_a, user=self.collaborator)

    def _create_user(self, username, role):
        user = User.objects.create_user(username=username, password="password123")
        UserProfile.objects.create(user=user, global_role=role)
        return user

    def test_processor_agent_key_is_hash_only_and_activates_without_server_restart(self):
        admin_client = APIClient()
        admin_client.force_authenticate(user=self.admin)
        created = admin_client.post(
            "/api/admin/agents/",
            {"role": "processor", "name": "diann-wsl-test", "engine": "diann"},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        setup_script = created.data["instructions"]["install_and_check"]
        self.assertIn("http://testserver/api", setup_script)
        self.assertIn("for attempt in {0..12}; do", setup_script)
        self.assertIn("sleep 5", setup_script)
        self.assertIn("within 60 seconds", setup_script)
        self.assertIn('sudo mkdir -p -- "$path"', setup_script)
        token = created.data["token"]
        node = ProcessingNode.objects.get(name="diann-wsl-test")
        self.assertEqual(node.agent_token_hash, hash_agent_token(token))
        self.assertNotIn("agent_token_hash", created.data)
        self.assertNotEqual(node.agent_token_hash, token)

        machine_client = APIClient()
        machine_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        first_ping = machine_client.get("/api/agents/ping/")
        self.assertEqual(first_ping.status_code, 200, first_ping.data)
        self.assertEqual(first_ping.data["agent_role"], "processor")

        # Activation is automatic at creation; the legacy endpoint remains idempotent.
        ready = admin_client.post(f"/api/admin/agents/processor/{node.id}/ready/", {}, format="json")
        self.assertEqual(ready.status_code, 200, ready.data)
        ping = machine_client.get("/api/agents/ping/")
        self.assertEqual(ping.status_code, 200, ping.data)
        self.assertEqual(ping.data["agent_role"], "processor")

        mismatched_name = machine_client.post(
            "/api/agents/heartbeat/",
            {"name": "different-computer", "node_type": "diann", "status": ProcessingNodeStatus.IDLE},
            format="json",
        )
        self.assertEqual(mismatched_name.status_code, 403)
        mismatch_engine = machine_client.post(
            "/api/agents/heartbeat/",
            {"name": node.name, "node_type": "fragpipe", "status": ProcessingNodeStatus.IDLE},
            format="json",
        )
        self.assertEqual(mismatch_engine.status_code, 403)

        heartbeat = machine_client.post(
            "/api/agents/heartbeat/",
            {"name": node.name, "node_type": "diann", "status": ProcessingNodeStatus.IDLE},
            format="json",
        )
        self.assertEqual(heartbeat.status_code, 200, heartbeat.data)

    def test_native_diann_processor_setup_generates_samba_mount_walkthrough(self):
        admin_client = APIClient()
        admin_client.force_authenticate(user=self.admin)
        created = admin_client.post(
            "/api/admin/agents/",
            {
                "role": "processor",
                "name": "diann-native-test",
                "engine": "diann",
                "runtime": "host",
                "samba_server": "msconnect.tailnet.test",
                "raw_share": "msconnect-raw",
                "results_share": "msconnect-results",
                "shared_share": "msconnect-shared",
                "raw_root": "/mnt/msconnect/raw",
                "results_root": "/mnt/msconnect/results",
                "shared_root": "/mnt/msconnect/shared",
            },
            format="json",
        )

        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["runtime"], "host")
        instructions = created.data["instructions"]
        self.assertEqual(instructions["runtime"], "host")
        self.assertEqual(instructions["samba"]["server"], "msconnect.tailnet.test")
        setup_script = instructions["install_and_check"]
        self.assertIn("cifs-utils", setup_script)
        self.assertIn("/etc/samba/msconnect-credentials", setup_script)
        self.assertIn("mode 600", setup_script)
        self.assertIn("//msconnect.tailnet.test/msconnect-raw", setup_script)
        self.assertIn("file_mode=0640,ro", setup_script)
        self.assertIn("//msconnect.tailnet.test/msconnect-results", setup_script)
        self.assertIn("file_mode=0660,rw", setup_script)
        self.assertIn("discover --env-file", setup_script)
        self.assertIn("install-windows-diann.ps1", setup_script)
        self.assertIn("Reuse saved SMB credentials?", setup_script)
        self.assertIn("26.10.6", setup_script)
        self.assertIn("/healthz/", setup_script)
        self.assertIn('msconnect_diann_processor.py" check', setup_script)
        self.assertIn('row.get("version") == "2.7.0"', setup_script)
        self.assertIn('cd "$repo_dir"', setup_script)
        self.assertIn(r"MSCONNECT_DIANN_SEARCH_ROOTS=C:\DIA-NN", setup_script)
        self.assertIn(
            "MSCONNECT_DIANN_NEXTFLOW_WORKFLOW=/mnt/c/MSConnect2/nextflow/diann/main.nf",
            setup_script,
        )
        installer_script = (Path(__file__).resolve().parents[1] / "ops" / "install-windows-diann.ps1").read_text()
        self.assertIn("649b064713b009d5cf8c6bc7f8052729c89cf635130bd1fd1e7e4acc139dcddf", installer_script)
        self.assertNotIn("docker info", setup_script)
        syntax = subprocess.run(["bash", "-n"], input=setup_script, capture_output=True, text=True, check=False)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        node = ProcessingNode.objects.get(name="diann-native-test")
        self.assertEqual(node.settings["runtime"], "host")
        self.assertEqual(node.settings["samba_mounts"]["results"], "msconnect-results")

    def test_watcher_key_activates_only_for_its_assigned_instrument(self):
        admin_client = APIClient()
        admin_client.force_authenticate(user=self.admin)
        instrument = Instrument.objects.create(
            facility=self.facility,
            nickname="Watcher Test MS",
            instrument_type=InstrumentType.MS,
        )
        created = admin_client.post(
            "/api/admin/agents/",
            {
                "role": "watcher",
                "name": "watcher-computer-test",
                "ms_instrument": instrument.id,
                "spool_root": "/var/lib/msconnect/spool",
                "api_url": "http://10.55.69.67:8083",
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        setup_script = created.data["instructions"]["install_and_check"]
        self.assertIn('"http://10.55.69.67:8083/api"', setup_script)
        self.assertNotIn("MSCONNECT_ACQUISITION_SOURCE_ROOT", setup_script)
        self.assertNotIn("MSCONNECT_ALLOWED_SOURCE_ROOTS", setup_script)
        self.assertIn("acquisition-agent-read-probe.txt", setup_script)
        token = created.data["token"]
        agent = AcquisitionAgent.objects.get(name="watcher-computer-test")
        self.assertEqual(agent.agent_token_hash, hash_agent_token(token))
        self.assertTrue(agent.active)
        self.assertEqual(agent.provisioning_status, "ready")

        machine_client = APIClient()
        machine_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        first_ping = machine_client.get("/api/agents/ping/")
        self.assertEqual(first_ping.status_code, 200, first_ping.data)
        self.assertEqual(first_ping.data["agent_role"], "watcher")
        self.assertEqual(first_ping.data["canonical_agent_role"], "acquisition_agent")
        ready = admin_client.post(f"/api/admin/agents/acquisition_agent/{agent.id}/ready/", {}, format="json")
        self.assertEqual(ready.status_code, 200, ready.data)
        self.assertTrue(AcquisitionAgent.objects.get(pk=agent.id).active)
        ping = machine_client.get("/api/agents/ping/")
        self.assertEqual(ping.status_code, 200, ping.data)
        self.assertEqual(ping.data["agent_role"], "watcher")
        self.assertEqual(ping.data["canonical_agent_role"], "acquisition_agent")

    def test_current_user_allows_accounts_without_email(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.get("/api/auth/me/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["username"], self.admin.username)
        self.assertEqual(response.data["email"], "")
        self.assertEqual(response.data["global_role"], UserRole.ADMIN)

    def test_admin_can_invite_user_with_shareable_setup_link_without_email_verification(self):
        self.client.force_authenticate(user=self.admin)
        with patch("core.api.send_mail") as send_mail_mock:
            response = self.client.post(
                "/api/admin/user-access/",
                {
                    "username": "new-researcher",
                    "email": "new-researcher@example.org",
                    "lab": self.lab_a.id,
                    "global_role": UserRole.RESEARCHER,
                    "membership_role": UserRole.RESEARCHER,
                },
                format="json",
            )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(response.data["user"]["is_active"])
        self.assertFalse(response.data["email_sent"])
        self.assertIn("/app/accept-invite/", response.data["invite_url"])
        send_mail_mock.assert_not_called()
        invited = User.objects.get(username="new-researcher")
        self.assertFalse(invited.has_usable_password())
        self.assertTrue(LabMembership.objects.filter(user=invited, lab=self.lab_a, active=True).exists())

        parts = response.data["invite_url"].rstrip("/").split("/")
        uid, token = parts[-2:]
        activation = self.client.post(
            "/api/auth/accept-invitation/",
            {"uid": uid, "token": token, "password": "M5connect!SecurePass2026"},
            format="json",
        )
        self.assertEqual(activation.status_code, 200, activation.data)
        invited.refresh_from_db()
        self.assertTrue(invited.is_active)
        self.assertTrue(invited.check_password("M5connect!SecurePass2026"))
        self.assertIsNone(invited.profile.email_verified_at)

    def test_only_admin_can_list_or_create_account_access(self):
        self.client.force_authenticate(user=self.researcher)
        listing = self.client.get("/api/admin/user-access/")
        creation = self.client.post(
            "/api/admin/user-access/",
            {"username": "nope", "email": "nope@example.org", "lab": self.lab_a.id},
            format="json",
        )
        self.assertEqual(listing.status_code, 403)
        self.assertEqual(creation.status_code, 403)

    def test_admin_can_grant_application_admin_and_lab_membership_roles(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.patch(
            f"/api/admin/user-access/{self.researcher.id}/",
            {
                "lab_id": self.lab_b.id,
                "global_role": UserRole.ADMIN,
                "membership_role": UserRole.PI,
                "membership_active": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.researcher.profile.refresh_from_db()
        self.assertEqual(self.researcher.profile.global_role, UserRole.ADMIN)
        membership = LabMembership.objects.get(user=self.researcher, lab=self.lab_b)
        self.assertEqual(membership.role, UserRole.PI)
        self.assertTrue(membership.active)

    def test_admin_can_generate_a_setup_link_for_a_pending_account(self):
        self.client.force_authenticate(user=self.admin)
        pending = User.objects.create(username="pending-researcher", email="pending@example.org", is_active=False)
        pending.set_unusable_password()
        pending.save(update_fields=["password"])
        with patch("core.api.send_mail") as send_mail_mock:
            response = self.client.post(f"/api/admin/user-access/{pending.id}/resend-email/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["email_sent"])
        self.assertIn("/app/accept-invite/", response.data["account_url"])
        send_mail_mock.assert_not_called()

    def test_admin_can_delete_a_processor_node(self):
        admin_client = APIClient()
        admin_client.force_authenticate(user=self.admin)
        node = ProcessingNode.objects.create(name="delete-me-processor", node_type="diann")
        ProcessingNodeEvent.objects.create(node=node, event_type="heartbeat")
        response = admin_client.delete(f"/api/admin/agents/processor/{node.id}/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(ProcessingNode.objects.filter(pk=node.id).exists())
        self.assertFalse(ProcessingNodeEvent.objects.filter(node_id=node.id).exists())

    def test_admin_can_save_encrypted_assistant_credentials(self):
        admin_client = APIClient()
        admin_client.force_authenticate(user=self.admin)
        response = admin_client.post(
            "/api/admin/assistant-credentials/",
            {"provider": "openai", "api_key": "private-test-provider-key"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["configured"])
        from core.models import AssistantProviderCredential

        credential = AssistantProviderCredential.objects.get(provider="openai")
        self.assertNotIn("private-test-provider-key", credential.encrypted_api_key)
        self.assertEqual(decrypt_api_key(credential.encrypted_api_key), "private-test-provider-key")
        self.assertNotIn("private-test-provider-key", str(response.data))

    def test_email_verification_link_marks_account_verified(self):
        self.researcher.email = "researcher@example.org"
        self.researcher.save(update_fields=["email"])
        token = TimestampSigner(salt="signup-verification").sign(f"{self.researcher.id}:{self.researcher.email}")
        response = self.client.get(f"/accounts/verify-email/{token}/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["verified"])
        self.researcher.profile.refresh_from_db()
        self.assertIsNotNone(self.researcher.profile.email_verified_at)

    def test_admin_can_create_university_facility_and_lab(self):
        self.client.force_authenticate(user=self.admin)
        university_response = self.client.post(
            "/api/admin/lab-directory/",
            {"kind": "university", "name": "Example University", "abbreviation": "EU"},
            format="json",
        )
        self.assertEqual(university_response.status_code, 201, university_response.data)
        university_id = university_response.data["record"]["id"]

        facility_response = self.client.post(
            "/api/admin/lab-directory/",
            {"kind": "facility", "university": university_id, "name": "Mass Spec Core"},
            format="json",
        )
        self.assertEqual(facility_response.status_code, 201, facility_response.data)
        facility_id = facility_response.data["record"]["id"]

        lab_response = self.client.post(
            "/api/admin/lab-directory/",
            {"kind": "lab", "facility": facility_id, "name": "Proteomics Lab"},
            format="json",
        )
        self.assertEqual(lab_response.status_code, 201, lab_response.data)
        self.assertEqual(lab_response.data["record"]["slug"], "proteomics-lab")

    def test_lab_directory_and_runtime_settings_are_admin_only(self):
        self.client.force_authenticate(user=self.researcher)
        labs = self.client.get("/api/admin/lab-directory/")
        runtime = self.client.get("/api/admin/runtime-settings/")
        self.assertEqual(labs.status_code, 403)
        self.assertEqual(runtime.status_code, 403)

        self.client.force_authenticate(user=self.admin)
        with override_settings(EMAIL_HOST_USER="mail-user", EMAIL_HOST_PASSWORD="do-not-return-this"):
            runtime = self.client.get("/api/admin/runtime-settings/")
        self.assertEqual(runtime.status_code, 200)
        self.assertTrue(runtime.data["email"]["credentials_configured"])
        self.assertNotIn("EMAIL_HOST_PASSWORD", str(runtime.data))
        self.assertNotIn("do-not-return-this", str(runtime.data))

    @override_settings(
        MSCONNECT_ASSISTANT_OPENAI_API_KEY="test-key",
        MSCONNECT_ASSISTANT_OPENAI_MODELS=("gpt-test",),
        MSCONNECT_ASSISTANT_ANTHROPIC_API_KEY="",
    )
    def test_project_assistant_enforces_model_allowlist_and_private_threads(self):
        self.client.force_authenticate(user=self.researcher)
        assistant_url = f"/api/projects/{self.project_a.id}/assistant/"
        catalog = self.client.get(assistant_url)
        self.assertEqual(catalog.status_code, 200)
        self.assertEqual(catalog.data["models"], [{"provider": "openai", "model": "gpt-test"}])

        created = self.client.post(
            assistant_url,
            {"provider": "openai", "model": "gpt-test"},
            format="json",
        )
        self.assertEqual(created.status_code, 201)
        thread_url = f"{assistant_url}threads/{created.data['id']}/"

        self.client.force_authenticate(user=self.collaborator)
        self.assertEqual(self.client.get(assistant_url).data["threads"], [])
        self.assertEqual(self.client.get(thread_url).status_code, 404)

        self.client.force_authenticate(user=self.researcher)
        rejected = self.client.post(
            assistant_url,
            {"provider": "openai", "model": "not-allowed"},
            format="json",
        )
        self.assertEqual(rejected.status_code, 400)

    def test_researcher_only_sees_projects_for_member_labs(self):
        self.client.force_authenticate(user=self.researcher)
        response = self.client.get("/api/projects/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"] for item in response.data}, {self.project_a.id})

    def test_collaborator_can_read_but_cannot_write(self):
        self.client.force_authenticate(user=self.collaborator)

        response = self.client.get("/api/projects/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"] for item in response.data}, {self.project_a.id})

    def test_owner_can_add_read_only_same_lab_project_viewer(self):
        self.client.force_authenticate(user=self.researcher)
        add_response = self.client.post(
            f"/api/projects/{self.project_a.id}/members/",
            {"user": self.pi_user.id},
            format="json",
        )
        self.assertEqual(add_response.status_code, 201, add_response.data)
        self.client.force_authenticate(user=self.pi_user)
        self.assertEqual(self.client.get("/api/projects/").data[0]["id"], self.project_a.id)
        denied = self.client.patch(f"/api/projects/{self.project_a.id}/", {"title": "Not editable"}, format="json")
        self.assertEqual(denied.status_code, 403)

    def test_project_shares_do_not_grant_other_projects_or_cross_lab_users(self):
        self.client.force_authenticate(user=self.researcher)
        denied = self.client.post(
            f"/api/projects/{self.project_a.id}/members/",
            {"user": self.external.id},
            format="json",
        )
        self.assertEqual(denied.status_code, 403)
        self.client.force_authenticate(user=self.collaborator)
        self.assertEqual(self.client.get(f"/api/projects/{self.project_b.id}/").status_code, 404)

        create_response = self.client.post(
            "/api/projects/",
            data={
                "lab": self.lab_a.id,
                "title": "Should Fail",
                "code": "P-C",
                "pi": self.pi_user.id,
                "status": "active",
                "description": "",
            },
            format="json",
        )
        self.assertEqual(create_response.status_code, 403)

    def test_admin_sees_all_projects(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get("/api/projects/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"] for item in response.data}, {self.project_a.id, self.project_b.id})

    def test_project_pagination_search_and_summary_are_additive(self):
        self.client.force_authenticate(user=self.admin)

        unpaginated_response = self.client.get("/api/projects/")
        self.assertEqual(unpaginated_response.status_code, 200)
        self.assertIsInstance(unpaginated_response.data, list)

        paginated_response = self.client.get("/api/projects/?page=1&page_size=1&search=P-A")
        self.assertEqual(paginated_response.status_code, 200)
        self.assertIn("results", paginated_response.data)
        self.assertEqual(paginated_response.data["count"], 1)
        self.assertEqual(paginated_response.data["results"][0]["id"], self.project_a.id)

        summary_response = self.client.get(f"/api/projects/{self.project_a.id}/summary/")
        self.assertEqual(summary_response.status_code, 200)
        self.assertEqual(summary_response.data["project_id"], self.project_a.id)
        self.assertEqual(summary_response.data["raw_file_count"], 0)
        self.assertEqual(summary_response.data["processing_job_count"], 0)

    def test_projects_default_to_most_recent_first(self):
        self.client.force_authenticate(user=self.admin)
        older = Project.objects.create(lab=self.lab_a, title="Older Project", code="OLD-01", pi=self.pi_user)
        newer = Project.objects.create(lab=self.lab_a, title="Newer Project", code="NEW-01", pi=self.pi_user)

        response = self.client.get("/api/projects/")

        self.assertEqual(response.status_code, 200)
        self.assertGreater(
            response.data[0]["updated_at"],
            response.data[1]["updated_at"],
        )
        self.assertEqual([item["id"] for item in response.data[:2]], [newer.id, older.id])

    def test_researcher_downloads_managed_files_without_exposing_filesystem_urls(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            raw_root = root / "raw"
            results_root = root / "results"
            media_root = root / "media"
            raw_root.mkdir()
            results_root.mkdir()
            media_root.mkdir()

            experiment = Experiment.objects.create(project=self.project_a, name="Download test")
            sample = Sample.objects.create(experiment=experiment, name="Sample download")
            run = Run.objects.create(sample=sample, run_name="Download run")
            raw_path = raw_root / f"{'a' * 64}_download.raw"
            derivative_path = results_root / f"{'b' * 64}_download.mzML"
            artifact_path = results_root / "12345678-1234-1234-1234-123456789abc_download-report.tsv"
            raw_path.write_bytes(b"raw")
            derivative_path.write_bytes(b"mzml")
            artifact_path.write_bytes(b"report")
            raw_file = RawFile.objects.create(
                run=run,
                source_path="/incoming/download.raw",
                storage_path=str(raw_path),
                filename="download.raw",
                size_bytes=raw_path.stat().st_size,
                status="imported",
            )
            pipeline = ProcessingPipeline.objects.create(name="Download pipeline", version="1")
            job = ProcessingJob.objects.create(run=run, raw_file=raw_file, pipeline=pipeline, status=ProcessingStatus.COMPLETE)
            derivative = RawFileDerivative.objects.create(
                raw_file=raw_file,
                derivative_type="mzml",
                status="ready",
                path=str(derivative_path),
                size_bytes=derivative_path.stat().st_size,
            )
            artifact = ProcessingJobArtifact.objects.create(
                job=job,
                artifact_type="other",
                path=str(artifact_path),
                size_bytes=artifact_path.stat().st_size,
            )

            with override_settings(
                RAW_FILE_STORAGE_ROOT=str(raw_root),
                RESULTS_ROOT=str(results_root),
                MEDIA_ROOT=str(media_root),
            ):
                self.client.force_authenticate(user=self.researcher)
                for endpoint, expected, expected_filename in (
                    (f"/api/raw-files/{raw_file.id}/download/", b"raw", "download.raw"),
                    (f"/api/raw-file-derivatives/{derivative.id}/download/", b"mzml", "download.mzML"),
                    (f"/api/processing-job-artifacts/{artifact.id}/download/", b"report", "download-report.tsv"),
                ):
                    response = self.client.get(endpoint)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(b"".join(response.streaming_content), expected)
                    self.assertNotIn("file://", response.get("Content-Disposition", ""))
                    self.assertIn(expected_filename, response.get("Content-Disposition", ""))
                    self.assertNotIn("a" * 64, response.get("Content-Disposition", ""))
                    self.assertNotIn("b" * 64, response.get("Content-Disposition", ""))

                self.client.force_authenticate(user=self.external)
                self.assertEqual(self.client.get(f"/api/raw-files/{raw_file.id}/download/").status_code, 404)

    def test_project_rerun_latest_diann_batch_requeues_raw_job_without_conversion(self):
        self.client.force_authenticate(user=self.researcher)
        experiment = Experiment.objects.create(project=self.project_a, name="Batch rerun", created_by=self.pi_user)
        worklist = AcquisitionWorklist.objects.create(
            experiment=experiment,
            name="Batch rerun worklist",
            metadata={},
        )
        diann_pipeline = ProcessingPipeline.objects.create(
            name="DIA-NN",
            version="2.0",
            parameters={"adapter": "diann", "required_engine": "diann", "report": "diann-report.parquet"},
        )
        worklist.metadata = {**(worklist.metadata or {}), "processing_pipeline_id": diann_pipeline.id}
        worklist.save(update_fields=["metadata", "updated_at"])

        sample = Sample.objects.create(experiment=experiment, name="Sample 1")
        run = Run.objects.create(sample=sample, run_name="Run 1")
        WorklistEntry.objects.create(
            worklist=worklist,
            run=run,
            position=1,
            expected_filename="Run_1.raw",
            file_role=RunFileRole.SAMPLE,
        )
        raw_file = RawFile.objects.create(
            run=run,
            source_path="/incoming/Run_1.raw",
            storage_path="/data/raw/aa/Run_1.raw",
            filename="Run_1.raw",
            checksum_sha256="9" * 64,
            size_bytes=1024,
            imported_at=timezone.now(),
            status="imported",
        )
        ProcessingJob.objects.create(
            run=run,
            raw_file=raw_file,
            pipeline=diann_pipeline,
            status=ProcessingStatus.FAILED,
            error_message="previous failure",
        )

        response = self.client.post(f"/api/projects/{self.project_a.id}/rerun-latest-diann-batch/", data={}, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["project_id"], self.project_a.id)
        self.assertEqual(ProcessingPipeline.objects.get(pk=response.data["pipeline_id"]).name, "DIA-NN")
        self.assertEqual(response.data["converted"], 0)
        self.assertEqual(response.data["rerun"], 1)
        diann_job = ProcessingJob.objects.get(run=run, raw_file=raw_file, pipeline=diann_pipeline)
        self.assertEqual(diann_job.status, ProcessingStatus.QUEUED)
        self.assertEqual(diann_job.metadata["purpose"], "diann_rerun")
        self.assertFalse(ProcessingJob.objects.filter(run=run, raw_file=raw_file, pipeline__name="ProteoWizard msconvert").exists())

    def test_processing_dashboard_hides_spectra_conversion_jobs(self):
        self.client.force_authenticate(user=self.researcher)
        experiment = Experiment.objects.create(project=self.project_a, name="Dashboard conversion filter", created_by=self.pi_user)
        sample = Sample.objects.create(experiment=experiment, name="Sample")
        run = Run.objects.create(sample=sample, run_name="Run 1")
        raw_file = RawFile.objects.create(
            run=run,
            source_path="/incoming/sample.raw",
            storage_path="/data/raw/sample.raw",
            filename="sample.raw",
            checksum_sha256="8" * 64,
            size_bytes=100,
            status="imported",
        )
        diann = ProcessingPipeline.objects.create(name="DIA-NN", version="2.7", parameters={"adapter": "diann"})
        msconvert = ProcessingPipeline.objects.create(
            name="ProteoWizard msconvert", version="test", parameters={"adapter": "msconvert"}
        )
        diann_job = ProcessingJob.objects.create(run=run, raw_file=raw_file, pipeline=diann, status=ProcessingStatus.QUEUED)
        ProcessingJob.objects.create(
            run=run,
            raw_file=raw_file,
            pipeline=msconvert,
            status=ProcessingStatus.QUEUED,
            metadata={"purpose": "spectra_conversion"},
        )

        response = self.client.get("/api/processing-jobs/", {"project": self.project_a.id})
        overview_response = self.client.get("/api/processing-jobs/overview/", {"project": self.project_a.id})

        self.assertEqual(response.status_code, 200)
        jobs = response.data.get("results", response.data) if isinstance(response.data, dict) else response.data
        self.assertEqual([job["id"] for job in jobs], [diann_job.id])
        self.assertEqual(overview_response.status_code, 200)
        self.assertEqual(overview_response.data["total"], 1)
        self.assertEqual(overview_response.data["active"], 1)

    def test_pi_has_read_only_cross_project_portfolio_without_admin_access(self):
        experiment = Experiment.objects.create(project=self.project_b, name="Reviewer portfolio", created_by=self.external)
        sample = Sample.objects.create(experiment=experiment, name="Shared sample")
        run = Run.objects.create(sample=sample, run_name="Shared run")
        raw_file = RawFile.objects.create(
            run=run,
            source_path="/incoming/shared.raw",
            storage_path="/data/raw/shared.raw",
            filename="shared.raw",
            checksum_sha256="7" * 64,
            size_bytes=100,
            status="imported",
        )
        pipeline = ProcessingPipeline.objects.create(name="DIA-NN reviewer", version="2.7", parameters={"adapter": "diann"})
        ProcessingJob.objects.create(run=run, raw_file=raw_file, pipeline=pipeline, status=ProcessingStatus.COMPLETE)

        self.client.force_authenticate(user=self.pi_user)
        portfolio_response = self.client.get("/api/projects/portfolio/")
        project_response = self.client.get(f"/api/projects/{self.project_b.id}/researcher-status/")
        update_response = self.client.patch(
            f"/api/projects/{self.project_b.id}/",
            {"title": "Reviewer changed title"},
            format="json",
        )
        system_response = self.client.get("/api/system-health/")

        self.assertEqual(portfolio_response.status_code, 200, portfolio_response.data)
        self.assertEqual(portfolio_response.data["project_count"], 2)
        shared_project = next(item for item in portfolio_response.data["results"] if item["id"] == self.project_b.id)
        self.assertEqual(shared_project["run_count"], 1)
        self.assertEqual(shared_project["uploaded_file_count"], 1)
        self.assertEqual(shared_project["processed_run_count"], 1)
        self.assertEqual(project_response.status_code, 200, project_response.data)
        self.assertEqual(project_response.data["project"]["id"], self.project_b.id)
        self.assertEqual(update_response.status_code, 404)
        self.assertEqual(system_response.status_code, 403)

    def test_quick_start_creates_project_and_default_experiment(self):
        self.client.force_authenticate(user=self.researcher)

        response = self.client.post(
            "/api/projects/quick-start/",
            data={"title": "Researcher Quick Project", "code": "QUICK-01"},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        project = Project.objects.get(code="QUICK-01")
        self.assertEqual(project.lab_id, self.lab_a.id)
        self.assertEqual(project.pi_id, self.researcher.id)
        self.assertEqual(Experiment.objects.get(project=project).name, "Default experiment")

    def test_worklist_import_creates_and_updates_project_runs(self):
        self.client.force_authenticate(user=self.researcher)
        quick_response = self.client.post(
            "/api/projects/quick-start/",
            data={"title": "Worklist Import Project", "code": "WL-IMPORT"},
            format="json",
        )
        project_id = quick_response.data["project"]["id"]
        payload = {
            "worklist_name": "Instrument worklist",
            "rows": [
                {
                    "position": 1,
                    "sample_name": "Sample-001",
                    "run_name": "Run-001",
                    "expected_filename": "Run_001.raw",
                    "file_role": "sample",
                    "condition": "healthy",
                    "well": "A01",
                },
                {
                    "position": 2,
                    "sample_name": "HYE-A",
                    "run_name": "HYE-A-001",
                    "expected_filename": "HYE_A_001.raw",
                    "file_role": "qc",
                    "hye_pair_label": "HYE-01",
                    "well": "A02",
                },
            ],
        }

        first = self.client.post(f"/api/projects/{project_id}/import-worklist/", data=payload, format="json")
        second_payload = {
            **payload,
            "rows": [
                {**payload["rows"][0], "expected_filename": "Run_001_REINJECT.raw", "status": "planned"},
                payload["rows"][1],
            ],
        }
        second = self.client.post(f"/api/projects/{project_id}/import-worklist/", data=second_payload, format="json")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        worklist = AcquisitionWorklist.objects.get(name="Instrument worklist")
        self.assertEqual(worklist.entries.count(), 2)
        self.assertEqual(Run.objects.filter(sample__experiment__project_id=project_id).count(), 2)
        first_entry = worklist.entries.get(position=1)
        self.assertEqual(first_entry.expected_filename, "Run_001_REINJECT.raw")
        self.assertEqual(first_entry.run.expected_filename, "Run_001_REINJECT.raw")
        self.assertEqual(first_entry.metadata["well"], "A01")

    def test_worklist_exports_canonical_ms_and_lc_csv(self):
        self.client.force_authenticate(user=self.researcher)
        quick_response = self.client.post(
            "/api/projects/quick-start/",
            data={"title": "Worklist Export Project", "code": "WL-EXPORT"},
            format="json",
        )
        project_id = quick_response.data["project"]["id"]
        response = self.client.post(
            f"/api/projects/{project_id}/import-worklist/",
            data={
                "worklist_name": "Export worklist",
                "rows": [
                    {
                        "position": 1,
                        "sample_name": "Sample-001",
                        "expected_filename": "Sample_001.raw",
                        "file_role": "sample",
                        "metadata": {"ms_method": "DIA", "lc_method": "Gradient", "sample_type": "Sample"},
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        worklist_id = response.data["worklist"]["id"]

        export = self.client.get(f"/api/acquisition-worklists/{worklist_id}/export/?export_format=ms")

        self.assertEqual(export.status_code, 200)
        self.assertEqual(export["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("Sample_001.raw", export.content.decode())
        self.assertIn("DIA", export.content.decode())
        self.assertEqual(export["X-Worklist-Revision"], "1")

    def test_generate_worklist_requires_an_excel_upload(self):
        self.client.force_authenticate(user=self.researcher)
        response = self.client.post(
            f"/api/projects/{self.project_a.id}/generate-worklist/",
            data={},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("workbook", response.data)

    @patch("core.api.generate_vendor_worklists")
    def test_generate_worklist_imports_generated_runs(self, generate_mock):
        self.client.force_authenticate(user=self.researcher)
        with TemporaryDirectory() as temporary_directory, self.settings(MEDIA_ROOT=temporary_directory):
            output_directory = Path(temporary_directory) / "generated-worklists" / str(self.project_a.id)
            output_directory.mkdir(parents=True, exist_ok=True)
            ms_path = output_directory / "plate_MS.csv"
            lc_path = output_directory / "plate_LC.csv"
            csv_content = "Bracket Type=4,,,,,\nSample Type,File Name,Path,Instrument Method,Position,Inj Vol\nSample,run_001.raw,/data,method,A1,2\n"
            ms_path.write_text(csv_content, encoding="utf-8")
            lc_path.write_text(csv_content, encoding="utf-8")
            generate_mock.return_value = GeneratedWorklist(
                input_path=output_directory / "method.xlsx",
                output_directory=output_directory,
                ms_path=ms_path,
                lc_path=lc_path,
                filenames=("run_001.raw",),
                condition_names=("healthy",),
                replicate_numbers=(1,),
            )
            response = self.client.post(
                f"/api/projects/{self.project_a.id}/generate-worklist/",
                data={
                    "workbook": SimpleUploadedFile("method.xlsx", b"placeholder", content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                    "worklist_name": "Generated plate",
                },
                format="multipart",
            )
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["generator"]["run_count"], 1)
            self.assertTrue(WorklistEntry.objects.filter(worklist__name="Generated plate", expected_filename="run_001.raw").exists())
            stored_worklist = AcquisitionWorklist.objects.get(pk=response.data["worklist"]["id"])
            self.assertEqual(response.data["generator"]["ms_csv"], f"{self.project_a.code}_ms.csv")
            self.assertEqual(response.data["generator"]["lc_csv"], f"{self.project_a.code}_lc.csv")
            self.assertTrue((Path(temporary_directory) / "generated-worklists" / str(self.project_a.id) / f"{self.project_a.code}_ms.csv").is_file())
            self.assertTrue((Path(temporary_directory) / "generated-worklists" / str(self.project_a.id) / f"{self.project_a.code}_lc.csv").is_file())
            self.assertEqual(stored_worklist.metadata["generator_artifacts"]["directory"], f"generated-worklists/{self.project_a.id}")
            generated_lc = self.client.get(
                f"/api/acquisition-worklists/{response.data['worklist']['id']}/generated-csv/?export_format=lc"
            )
            self.assertEqual(generated_lc.status_code, 200)
            self.assertIn(f'{self.project_a.code}_lc.csv', generated_lc["Content-Disposition"])
            self.assertIn("run_001.raw", b"".join(generated_lc.streaming_content).decode())

    def test_imported_hye_worklist_persists_queryable_pairs_and_profile_snapshot(self):
        self.client.force_authenticate(user=self.researcher)
        response = self.client.post(
            f"/api/projects/{self.project_a.id}/import-worklist/",
            data={
                "worklist_name": "Tagged HYE worklist",
                "rows": [
                    {"position": 1, "sample_name": "HYE-A", "run_name": "HYE-A-01", "expected_filename": "hye_a.raw", "file_role": "hye", "qc_program": "hye", "hye_pair_label": "HYE-01"},
                    {"position": 2, "sample_name": "HYE-B", "run_name": "HYE-B-01", "expected_filename": "hye_b.raw", "file_role": "hye", "qc_program": "hye", "hye_pair_label": "HYE-01"},
                ],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        worklist = AcquisitionWorklist.objects.get(pk=response.data["worklist"]["id"])
        self.assertEqual(worklist.metadata["hye_target_profile"]["name"], "HYE Standard")
        self.assertEqual(worklist.metadata["hye_target_profile"]["targets"]["Homo sapiens"], {"a": 0.65, "b": 0.65})
        entries = list(worklist.entries.order_by("position"))
        self.assertEqual([(entry.qc_program, entry.hye_pair_label) for entry in entries], [("hye", "HYE-01"), ("hye", "HYE-01")])
        self.assertEqual(entries[0].metadata["file_role"], "hye")
        freeze = self.client.post(f"/api/acquisition-worklists/{worklist.id}/freeze/", format="json")
        self.assertEqual(freeze.status_code, 200, freeze.data)

    def test_freeze_rejects_incomplete_hye_pair(self):
        self.client.force_authenticate(user=self.researcher)
        response = self.client.post(
            f"/api/projects/{self.project_a.id}/import-worklist/",
            data={
                "worklist_name": "Incomplete HYE worklist",
                "rows": [
                    {"position": 1, "sample_name": "HYE-A", "expected_filename": "hye_a.raw", "file_role": "hye", "qc_program": "hye", "hye_pair_label": "HYE-01"},
                ],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        worklist_id = response.data["worklist"]["id"]
        freeze = self.client.post(f"/api/acquisition-worklists/{worklist_id}/freeze/", format="json")
        self.assertEqual(freeze.status_code, 400)
        self.assertIn("hye_pairs", freeze.data)

    def test_researcher_status_returns_single_page_run_rows(self):
        self.client.force_authenticate(user=self.researcher)
        quick_response = self.client.post(
            "/api/projects/quick-start/",
            data={"title": "Status Project", "code": "STATUS-01"},
            format="json",
        )
        project_id = quick_response.data["project"]["id"]
        experiment_id = quick_response.data["experiment"]["id"]
        self.client.post(
            f"/api/projects/{project_id}/import-worklist/",
            data={
                "worklist_name": "Status worklist",
                "rows": [
                    {
                        "position": 1,
                        "sample_name": "Sample-001",
                        "run_name": "Status Run 1",
                        "expected_filename": "Status_Run_1.raw",
                        "file_role": "sample",
                    }
                ],
            },
            format="json",
        )
        self.client.post(
            f"/api/projects/{project_id}/import-worklist/",
            data={
                "worklist_name": "Other worklist",
                "experiment_name": "Other experiment",
                "rows": [
                    {
                        "position": 1,
                        "sample_name": "Sample-002",
                        "run_name": "Other Run 1",
                        "expected_filename": "Other_Run_1.raw",
                        "file_role": "sample",
                    }
                ],
            },
            format="json",
        )

        response = self.client.get(f"/api/projects/{project_id}/researcher-status/")
        scoped_response = self.client.get(f"/api/projects/{project_id}/researcher-status/?experiment={experiment_id}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["project"]["code"], "STATUS-01")
        self.assertEqual(response.data["system_health"]["status"], "yellow")
        self.assertEqual(len(response.data["runs"]), 2)
        self.assertEqual(
            {row["run"]["expected_filename"] for row in response.data["runs"]},
            {"Status_Run_1.raw", "Other_Run_1.raw"},
        )
        self.assertEqual(scoped_response.status_code, 200)
        self.assertEqual(scoped_response.data["experiment"]["id"], experiment_id)
        self.assertEqual(scoped_response.data["summary"]["experiment_id"], experiment_id)
        self.assertEqual(len(scoped_response.data["runs"]), 1)
        self.assertEqual(scoped_response.data["runs"][0]["run"]["expected_filename"], "Status_Run_1.raw")
        self.assertEqual({row["worklist_name"] for row in response.data["runs"]}, {"Status worklist", "Other worklist"})

    def test_queue_ready_runs_queues_uploaded_unqueued_runs(self):
        self.client.force_authenticate(user=self.researcher)
        quick_response = self.client.post(
            "/api/projects/quick-start/",
            data={"title": "Queue Ready Project", "code": "QUEUE-READY"},
            format="json",
        )
        project_id = quick_response.data["project"]["id"]
        self.client.post(
            f"/api/projects/{project_id}/import-worklist/",
            data={
                "worklist_name": "Queue worklist",
                "rows": [
                    {
                        "position": 1,
                        "sample_name": "Sample-001",
                        "run_name": "Queue Run 1",
                        "expected_filename": "Queue_Run_1.raw",
                        "file_role": "sample",
                    }
                ],
            },
            format="json",
        )
        run = Run.objects.get(run_name="Queue Run 1")
        other_response = self.client.post(
            f"/api/projects/{project_id}/import-worklist/",
            data={
                "worklist_name": "Other queue worklist",
                "experiment_name": "Other queue experiment",
                "rows": [
                    {
                        "position": 1,
                        "sample_name": "Sample-002",
                        "run_name": "Queue Run 2",
                        "expected_filename": "Queue_Run_2.raw",
                        "file_role": "sample",
                    }
                ],
            },
            format="json",
        )
        other_experiment = Experiment.objects.get(pk=other_response.data["worklist"]["experiment"])
        other_run = Run.objects.get(run_name="Queue Run 2")
        RawFile.objects.create(
            run=run,
            source_path="/incoming/Queue_Run_1.raw",
            storage_path="/data/raw/Queue_Run_1.raw",
            filename="Queue_Run_1.raw",
            checksum_sha256="b" * 64,
            size_bytes=1024,
            status="imported",
            file_role="sample",
        )
        RawFile.objects.create(
            run=other_run,
            source_path="/incoming/Queue_Run_2.raw",
            storage_path="/data/raw/Queue_Run_2.raw",
            filename="Queue_Run_2.raw",
            checksum_sha256="d" * 64,
            size_bytes=1024,
            status="imported",
            file_role="sample",
        )

        response = self.client.post(
            f"/api/projects/{project_id}/queue-ready-runs/?experiment={other_experiment.id}",
            data={},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["queued"], 1)
        self.assertEqual(ProcessingJob.objects.filter(run=run, status=ProcessingStatus.QUEUED).count(), 0)
        self.assertEqual(ProcessingJob.objects.filter(run=other_run, status=ProcessingStatus.QUEUED).count(), 1)

    def test_queue_runs_only_queues_selected_uploaded_runs(self):
        self.client.force_authenticate(user=self.researcher)
        quick_response = self.client.post(
            "/api/projects/quick-start/",
            data={"title": "Queue Selected Project", "code": "QUEUE-SELECTED"},
            format="json",
        )
        project_id = quick_response.data["project"]["id"]
        self.client.post(
            f"/api/projects/{project_id}/import-worklist/",
            data={
                "worklist_name": "Queue selected worklist",
                "rows": [
                    {
                        "position": 1,
                        "sample_name": "Sample-001",
                        "run_name": "Selected Run 1",
                        "expected_filename": "Selected_Run_1.raw",
                        "file_role": "sample",
                    },
                    {
                        "position": 2,
                        "sample_name": "Sample-002",
                        "run_name": "Selected Run 2",
                        "expected_filename": "Selected_Run_2.raw",
                        "file_role": "sample",
                    },
                ],
            },
            format="json",
        )
        run_1 = Run.objects.get(run_name="Selected Run 1")
        run_2 = Run.objects.get(run_name="Selected Run 2")
        raw_1 = RawFile.objects.create(
            run=run_1,
            source_path="/incoming/Selected_Run_1.raw",
            storage_path="/data/raw/Selected_Run_1.raw",
            filename="Selected_Run_1.raw",
            checksum_sha256="c" * 64,
            size_bytes=1024,
            status="imported",
            file_role="sample",
        )
        RawFile.objects.create(
            run=run_2,
            source_path="/incoming/Selected_Run_2.raw",
            storage_path="/data/raw/Selected_Run_2.raw",
            filename="Selected_Run_2.raw",
            checksum_sha256="d" * 64,
            size_bytes=2048,
            status="imported",
            file_role="sample",
        )

        response = self.client.post(
            f"/api/projects/{project_id}/queue-runs/",
            data={"run_ids": [run_1.id]},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["requested"], 1)
        self.assertEqual(response.data["queued"], 1)
        self.assertTrue(
            ProcessingJob.objects.filter(run=run_1, raw_file=raw_1, status=ProcessingStatus.QUEUED).exists()
        )
        self.assertFalse(ProcessingJob.objects.filter(run=run_2).exists())

    def test_processing_node_control_is_admin_only_and_reports_health(self):
        node = ProcessingNode.objects.create(
            name="diann-win-01",
            node_type="diann",
            status="idle",
            metadata={"ip_address": "10.0.0.7"},
        )

        self.client.force_authenticate(user=self.researcher)
        denied_response = self.client.post(
            f"/api/processing-nodes/{node.id}/control/",
            data={"command": "pause"},
            format="json",
        )
        self.assertEqual(denied_response.status_code, 403)

        self.client.force_authenticate(user=self.admin)
        control_response = self.client.post(
            f"/api/processing-nodes/{node.id}/control/",
            data={"command": "pause", "reason": "maintenance"},
            format="json",
        )
        overview_response = self.client.get("/api/processing-nodes/overview/")

        self.assertEqual(control_response.status_code, 200)
        self.assertEqual(control_response.data["ip_address"], "10.0.0.7")
        self.assertEqual(control_response.data["health"], "red")
        self.assertEqual(control_response.data["active_control"]["command"], "pause")
        self.assertEqual(control_response.data["active_control"]["status"], "requested")
        self.assertEqual(overview_response.status_code, 200)
        self.assertEqual(overview_response.data["stale"], 1)
        self.assertEqual(ProcessingNodeEvent.objects.filter(node=node, event_type="control_requested").count(), 1)
        events_response = self.client.get(f"/api/processing-nodes/{node.id}/events/")
        self.assertEqual(events_response.status_code, 200)
        self.assertEqual(events_response.data[0]["command"], "pause")
        diagnostics_response = self.client.post(
            f"/api/processing-nodes/{node.id}/diagnostics/", data={"checks": ["api", "storage"]}, format="json"
        )
        self.assertEqual(diagnostics_response.status_code, 202)

    def test_system_health_reports_warnings_for_connected_and_downed_nodes(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            incoming = root / "incoming"
            raw = root / "raw"
            results = root / "results"
            media = root / "media"
            for path in (incoming, raw, results, media):
                path.mkdir()

            with override_settings(
                INCOMING_RAW_ROOT=str(incoming),
                RAW_FILE_STORAGE_ROOT=str(raw),
                RESULTS_ROOT=str(results),
                MEDIA_ROOT=str(media),
            ):
                experiment = Experiment.objects.create(project=self.project_a, name="Health Check Exp")
                run = Run.objects.create(
                    sample=Sample.objects.create(experiment=experiment, name="Health Sample"),
                    run_name="Health Run",
                )
                pipeline = ProcessingPipeline.objects.create(name="DIA-NN", version="1.0", container_image="diann")
                ProcessingNode.objects.create(
                    name="acquisition-agent-1",
                    node_type="acquisition_agent",
                    status="idle",
                    last_heartbeat_at=timezone.now() - timedelta(seconds=120),
                )
                processor = ProcessingNode.objects.create(
                    name="processor-1",
                    node_type="diann",
                    status="offline",
                    last_heartbeat_at=timezone.now() - timedelta(seconds=30),
                )
                raw_file = RawFile.objects.create(
                    run=run,
                    source_path="/incoming/sample.raw",
                    storage_path=str(raw / "sample.raw"),
                    filename="sample.raw",
                    status="imported",
                    size_bytes=1,
                    file_role=RunFileRole.SAMPLE,
                )
                ProcessingJob.objects.create(
                    run=run,
                    pipeline=pipeline,
                    raw_file=raw_file,
                    node=processor,
                    status=ProcessingStatus.FAILED,
                    error_message="processor failed",
                )

                self.client.force_authenticate(user=self.admin)
                response = self.client.get("/api/system-health/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "red")
        self.assertGreaterEqual(response.data["nodes"]["stale"], 1)
        self.assertGreaterEqual(response.data["nodes"]["offline"], 1)
        self.assertGreaterEqual(response.data["jobs"]["failed"], 1)
        self.assertGreaterEqual(len(response.data["alerts"]), 3)

    def test_deployment_settings_api_selects_active_prtc_pipeline(self):
        self.client.force_authenticate(user=self.admin)
        skyline_pipeline = ProcessingPipeline.objects.create(
            name="Skyline PRTC",
            version="26.1",
            parameters={"adapter": "skyline", "required_engine": "skyline"},
        )
        targeted_pipeline = ProcessingPipeline.objects.create(
            name="Skyline Targeted",
            version="26.1",
            parameters={"adapter": "skyline", "required_engine": "skyline"},
        )

        get_response = self.client.get("/api/deployment-settings/")
        self.assertEqual(get_response.status_code, 200)
        self.assertEqual(get_response.data["scope"], "site")
        self.assertEqual(get_response.data["prtc_skyline_pipeline"], None)
        self.assertEqual(get_response.data["targeted_skyline_pipeline"], None)

        patch_response = self.client.patch(
            "/api/deployment-settings/",
            data={
                "prtc_skyline_pipeline": skyline_pipeline.id,
                "targeted_skyline_pipeline": targeted_pipeline.id,
            },
            format="json",
        )

        self.assertEqual(patch_response.status_code, 200)
        self.assertEqual(patch_response.data["prtc_skyline_pipeline"], skyline_pipeline.id)
        self.assertEqual(patch_response.data["prtc_skyline_pipeline_name"], "Skyline PRTC")
        self.assertEqual(patch_response.data["targeted_skyline_pipeline"], targeted_pipeline.id)
        self.assertEqual(patch_response.data["targeted_skyline_pipeline_name"], "Skyline Targeted")
        self.assertEqual(DeploymentSetting.objects.get(scope="site").prtc_skyline_pipeline_id, skyline_pipeline.id)
        self.assertEqual(DeploymentSetting.objects.get(scope="site").targeted_skyline_pipeline_id, targeted_pipeline.id)

    def test_admin_primary_lab_label_is_publicly_visible_without_exposing_settings(self):
        self.client.force_authenticate(user=self.admin)

        update_response = self.client.patch(
            "/api/deployment-settings/",
            data={"metadata": {"instance_identity": {"primary_lab_name": "Kelly Lab"}}},
            format="json",
        )

        self.assertEqual(update_response.status_code, 200)
        self.client.force_authenticate(user=self.researcher)
        user_response = self.client.get("/api/auth/me/")

        self.assertEqual(user_response.status_code, 200)
        self.assertEqual(user_response.data["instance_label"], "Kelly Lab")
        self.assertNotIn("metadata", user_response.data)

    def test_manifest_creates_planned_runs_and_analysis_preset_is_visible(self):
        self.client.force_authenticate(user=self.researcher)
        preset = AnalysisPreset.objects.get(code="dia-library")
        response = self.client.post(
            "/api/sample-manifests/",
            data={
                "experiment": Experiment.objects.create(project=self.project_a, name="Manifest experiment").id,
                "analysis_preset": preset.id,
                "name": "April batch",
                "source_filename": "april.csv",
                "rows": [
                    {"sample_name": "Sample 01", "external_id": "EXT-01", "expected_filename": "sample01.raw", "condition": "control"},
                    {"sample_name": "Sample 02", "external_id": "EXT-02", "expected_filename": "sample02.raw", "condition": "treated"},
                ],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["row_count"], 2)
        self.assertEqual(response.data["analysis_preset_name"], preset.name)
        self.assertEqual(Run.objects.filter(sample__experiment__project=self.project_a).count(), 2)
        self.assertEqual(SampleManifest.objects.get(pk=response.data["id"]).rows.count(), 2)

    def test_unmatched_file_exception_can_be_resolved_into_a_run(self):
        self.client.force_authenticate(user=self.researcher)
        experiment = Experiment.objects.create(project=self.project_a, name="Exception experiment")
        sample = Sample.objects.create(experiment=experiment, name="Exception sample")
        run = Run.objects.create(sample=sample, run_name="Exception run", expected_filename="exception.raw")
        raw_file = RawFile.objects.create(
            source_path="/incoming/exception.raw",
            storage_path="/raw/exception.raw",
            filename="exception.raw",
            checksum_sha256="a" * 64,
            size_bytes=1,
            status="imported",
        )
        exception = FileMatchException.objects.create(raw_file=raw_file, project=self.project_a, experiment=experiment, reason="No run match")
        response = self.client.post(f"/api/file-match-exceptions/{exception.id}/resolve/", data={"run": run.id}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        raw_file.refresh_from_db()
        exception.refresh_from_db()
        self.assertEqual(raw_file.run_id, run.id)
        self.assertEqual(exception.status, "resolved")

    def test_intake_submission_requires_complete_required_fields(self):
        self.client.force_authenticate(user=self.researcher)

        response = self.client.post(
            "/api/intake-requests/",
            data={
                "lab": self.lab_a.id,
                "requested_title": "Intake request",
                "requested_code": "REQ-001",
                "objective": "Proteomics intake",
                "sample_count_estimate": 0,
                "acquisition_deadline": None,
                "institution_name": "BYU",
                "contact_name": "Research Contact",
                "contact_email": "contact@example.test",
                "invoice_email": "billing@example.test",
                "organism": "human",
                "matrix": "plasma",
                "plate_format": "96",
                "shipping_notes": "",
                "hazards_notes": "",
                "metadata": {
                    "institution": {"name": "BYU"},
                    "contact": {"name": "Research Contact", "email": "contact@example.test"},
                    "sample_planning": {
                        "organism": "human",
                        "matrix": "plasma",
                        "sample_count": 1,
                        "plate_format": "96",
                    },
                    "billing": {"invoice_email": "billing@example.test"},
                },
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("sample_count_estimate", response.data)

    def test_pre_acquisition_setup_creates_expected_worklist_and_processing_plan(self):
        self.client.force_authenticate(user=self.researcher)

        response = self.client.post(
            "/api/projects/pre-acquisition-setup/",
            data={
                "title": "Smoke Test DIA Cohort",
                "code": "SMOKE-DIA",
                "sample_count": 4,
                "healthy_count": 2,
                "diseased_count": 2,
                "hye_interval": 2,
                "fasta_path": "/data/reference/hye.fasta",
                "speclib_path": "/data/reference/hye.speclib",
                "diann_version": "1.9",
                "diann_settings": {
                    "tags": {
                        "experimental": {"q_value": 0.01},
                    }
                },
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["samples_created"], 6)
        self.assertEqual(response.data["runs_created"], 8)
        self.assertEqual(response.data["worklist_entries_created"], 8)
        self.assertEqual(len(response.data["expected_filenames"]), 8)
        self.assertTrue(response.data["expected_filenames"][0].startswith("SMOKE_DIA_001_"))

        project = Project.objects.get(code="SMOKE-DIA")
        worklist = AcquisitionWorklist.objects.get(experiment__project=project)
        self.assertEqual(worklist.status, "ready")
        self.assertEqual(worklist.entries.count(), 8)
        self.assertEqual(
            worklist.entries.filter(
                file_role=RunFileRole.HYE,
                qc_program=QcProgram.HYE,
                hye_pair_label="HYE-01",
            ).count(),
            2,
        )

        pipeline = ProcessingPipeline.objects.get(name="DIA-NN", version="1.9")
        self.assertEqual(pipeline.parameters["adapter"], "diann")
        self.assertEqual(pipeline.parameters["required_engine"], "diann")
        self.assertEqual(pipeline.parameters["required_engine_version"], "1.9")
        self.assertEqual(pipeline.parameters["executable"], "diann")
        self.assertEqual(pipeline.parameters["fasta_path"], "/data/reference/hye.fasta")
        self.assertEqual(pipeline.parameters["speclib_path"], "/data/reference/hye.speclib")
        self.assertEqual(pipeline.parameters["report"], "diann-report.parquet")
        self.assertEqual(pipeline.parameters["library"], "")
        self.assertNotIn("--individual-reports", pipeline.parameters["options"])
        self.assertIn("--individual-mass-acc", pipeline.parameters["options"])
        self.assertIn("--individual-windows", pipeline.parameters["options"])
        self.assertIn("--matrices", pipeline.parameters["options"])
        self.assertTrue(pipeline.parameters["project_level_rollup"]["enabled"])

    def test_pre_acquisition_setup_accepts_sample_rows_plate_and_reference_presets(self):
        self.client.force_authenticate(user=self.researcher)
        configuration = InstrumentConfiguration.objects.create(
            facility=self.facility,
            name="Exploris 480 DIA",
            method_name="60SPD DIA",
            column_description="Aurora 25cm",
        )

        response = self.client.post(
            "/api/projects/pre-acquisition-setup/",
            data={
                "title": "Wizard Smoke Cohort",
                "code": "WIZ-DIA",
                "sample_rows": [
                    {"sample_id": "H-001", "condition": "healthy", "well": "A01", "subject_id": "S-001"},
                    {"sample_id": "D-001", "condition": "diseased", "well": "A02", "subject_id": "S-002"},
                    {"sample_id": "H-002", "condition": "healthy", "well": "A03", "subject_id": "S-003"},
                    {"sample_id": "D-002", "condition": "diseased", "well": "A04", "subject_id": "S-004"},
                ],
                "plate_type": "96",
                "hye_interval": 2,
                "instrument_configuration": configuration.id,
                "organisms": ["human", "yeast", "ecoli"],
                "processing_preset": "DIA-NN speclib build",
                "diann_version": "1.9",
                "diann_settings": {
                    "tags": {
                        "experimental": {"q_value": 0.01},
                    }
                },
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["samples_created"], 6)
        self.assertEqual(response.data["runs_created"], 8)
        self.assertEqual(response.data["worklist_entries_created"], 8)

        worklist = AcquisitionWorklist.objects.get(experiment__project__code="WIZ-DIA")
        self.assertEqual(worklist.metadata["plate_type"], "96")
        self.assertEqual(worklist.metadata["export_targets"], ["thermo_ms_sequence", "lc_injection_sequence"])
        first_entry = worklist.entries.order_by("position").first()
        self.assertEqual(first_entry.metadata["well"], "A01")
        self.assertEqual(first_entry.metadata["condition"], "healthy")
        self.assertEqual(first_entry.run.configuration_id, configuration.id)

        pipeline = ProcessingPipeline.objects.get(name="DIA-NN", version="1.9")
        self.assertEqual(pipeline.parameters["adapter"], "diann")
        self.assertEqual(pipeline.parameters["required_engine_version"], "1.9")
        self.assertNotIn("command", pipeline.parameters)
        self.assertEqual(pipeline.parameters["reference_assets"]["organisms"], ["human", "yeast", "ecoli"])
        self.assertEqual(pipeline.parameters["reference_assets"]["refresh_policy"], "quarterly")
        self.assertEqual(pipeline.parameters["processing_preset"], "DIA-NN speclib build")
        self.assertEqual(pipeline.parameters["library_source"], "")
        self.assertTrue(pipeline.parameters["generate_speclib"])
        self.assertNotIn("--individual-reports", pipeline.parameters["options"])
        self.assertIn("--qvalue", pipeline.parameters["options"])

    def test_pre_acquisition_setup_rejects_researcher_performance_tags(self):
        self.client.force_authenticate(user=self.researcher)

        response = self.client.post(
            "/api/projects/pre-acquisition-setup/",
            data={
                "title": "Tagged DIA Cohort",
                "code": "TAG-DIA",
                "sample_count": 2,
                "healthy_count": 1,
                "diseased_count": 1,
                "hye_interval": 0,
                "processing_preset": "DIA-NN speclib build",
                "diann_version": "1.9",
                "diann_settings": {
                    "tags": {
                        "performance": {"threads": 12},
                        "experimental": {"q_value": 0.01},
                    }
                },
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("diann_settings", response.data)

    def test_site_performance_tags_override_admin_project_values(self):
        self.client.force_authenticate(user=self.admin)
        DeploymentSetting.objects.update_or_create(
            scope="site",
            defaults={"metadata": {"diann": {"performance_tags": {"threads": 8, "temp": "/site/tmp"}}}},
        )

        response = self.client.post(
            "/api/projects/pre-acquisition-preflight/",
            data={
                "title": "Site Tag Precedence",
                "code": "SITE-TAGS",
                "lab": self.lab_a.id,
                "sample_count": 1,
                "healthy_count": 1,
                "diseased_count": 0,
                "hye_interval": 0,
                "processing_preset": "DIA-NN smoke test",
                "diann_version": "2.0",
                "diann_settings": {"tags": {"performance": {"threads": 32, "temp": "/user/tmp"}}},
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["performance_tags"], {"threads": 32, "temp": "/site/tmp"})

    def test_pre_acquisition_preflight_returns_resolved_preview_without_creating_project(self):
        self.client.force_authenticate(user=self.researcher)
        project_count = Project.objects.count()

        response = self.client.post(
            "/api/projects/pre-acquisition-preflight/",
            data={
                "title": "Preview DIA Cohort",
                "code": "PREVIEW-DIA",
                "sample_count": 4,
                "healthy_count": 2,
                "diseased_count": 2,
                "hye_interval": 2,
                "processing_preset": "DIA-NN speclib build",
                "diann_version": "1.9",
                "diann_settings": {
                    "tags": {
                        "experimental": {"q_value": 0.01},
                    }
                },
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Project.objects.count(), project_count)
        self.assertEqual(response.data["title"], "Preview DIA Cohort")
        self.assertEqual(response.data["planned_runs"], 8)
        self.assertEqual(response.data["processing_preset"], "DIA-NN speclib build")
        self.assertEqual(response.data["speclib_mode"], "build")
        self.assertIn("--qvalue", response.data["options"])
        self.assertTrue(response.data["is_valid"])

    def test_pre_acquisition_preflight_accepts_shield_human_fasta_and_tempdata_sample_id(self):
        self.client.force_authenticate(user=self.researcher)
        fasta_path = Path("/Volumes/T7_Shield/msconnect/shared/reference/human.fasta")
        raw_path = Path("/Volumes/T7_Shield/tempDataMS/EN1033_TB500_NanoAG_rep1_ch2_GC13_DIA100win2uL_run42.raw")
        if not fasta_path.exists() or not raw_path.exists():
            self.skipTest("Shield volume human reference or sample raw file is not available.")

        response = self.client.post(
            "/api/projects/pre-acquisition-preflight/",
            data={
                "title": "Shield Human FASTA Preview",
                "code": "SHIELD-HUMAN",
                "sample_rows": [
                    {
                        "sample_id": raw_path.stem,
                        "condition": "healthy",
                        "well": "A01",
                        "plate": "Plate 1",
                    }
                ],
                "plate_type": "96",
                "hye_interval": 0,
                "experiment_name": "Shield preview",
                "worklist_name": "Shield preview worklist",
                "organisms": ["human"],
                "processing_preset": "DIA-NN speclib build",
                "fasta_path": str(fasta_path),
                "diann_version": "1.9",
                "diann_settings": {
                    "tags": {
                        "experimental": {"q_value": 0.01},
                    }
                },
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["reference_assets"]["fasta_path"], str(fasta_path))
        self.assertEqual(response.data["reference_assets"]["organisms"], ["human"])
        self.assertEqual(response.data["speclib_mode"], "build")
        self.assertEqual(response.data["sample_count"], 1)
        self.assertEqual(response.data["planned_runs"], 1)

    def test_project_diann_preflight_returns_site_defaults_when_no_pipeline_exists(self):
        self.client.force_authenticate(user=self.researcher)
        DeploymentSetting.objects.update_or_create(
            scope="site",
            defaults={
                "metadata": {
                    "diann": {
                        "performance_tags": {
                            "threads": 16,
                            "temp": "/scratch/diann",
                        }
                    }
                }
            },
        )

        response = self.client.get(f"/api/projects/{self.project_a.id}/diann-preflight/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["source"], "site_defaults")
        self.assertEqual(response.data["performance_tags"]["threads"], 8)
        self.assertEqual(response.data["performance_tags"]["temp"], "/scratch/diann")
        self.assertEqual(response.data["speclib_mode"], "fasta_search")
        self.assertIn("--threads", response.data["options"])
        self.assertTrue(response.data["is_valid"])

    def test_project_diann_preflight_returns_project_pipeline_snapshot(self):
        self.client.force_authenticate(user=self.researcher)
        experiment = Experiment.objects.create(project=self.project_a, name="Preflight", created_by=self.researcher)
        worklist = AcquisitionWorklist.objects.create(
            experiment=experiment,
            name="Preflight worklist",
            metadata={},
        )
        pipeline = ProcessingPipeline.objects.create(
            name="DIA-NN",
            version="2.0",
            parameters={
                "adapter": "diann",
                "required_engine": "diann",
                "processing_preset": "DIA-NN speclib reuse",
                "report": "diann-first-pass.parquet",
                "q_value": 0.005,
                "generate_speclib": False,
                "fasta_search": False,
                "library_source": "preferred_speclib_path",
                "tags": {
                    "performance": {
                        "threads": 20,
                        "temp": "/scratch/diann",
                    },
                    "experimental": {
                        "matrices": True,
                    },
                },
            },
        )
        worklist.metadata = {**(worklist.metadata or {}), "processing_pipeline_id": pipeline.id}
        worklist.save(update_fields=["metadata", "updated_at"])

        response = self.client.get(f"/api/projects/{self.project_a.id}/diann-preflight/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["source"], "project_pipeline")
        self.assertEqual(response.data["pipeline"]["id"], pipeline.id)
        self.assertEqual(response.data["diann_version"], "2.0")
        self.assertEqual(response.data["processing_preset"], "DIA-NN speclib reuse")
        self.assertEqual(response.data["speclib_mode"], "reuse")
        self.assertFalse(response.data["experimental_tags"]["generate_speclib"])
        self.assertEqual(response.data["settings"]["library_source"], "preferred_speclib_path")
        self.assertEqual(response.data["performance_tags"]["threads"], 20)
        self.assertEqual(response.data["experimental_tags"]["matrices"], True)
        self.assertIn("--qvalue", response.data["options"])

    def test_diann_settings_are_saved_per_project_sample_type(self):
        self.client.force_authenticate(user=self.researcher)
        experiment = Experiment.objects.create(project=self.project_a, name="Preset", created_by=self.researcher)
        worklist = AcquisitionWorklist.objects.create(experiment=experiment, name="Preset worklist", metadata={})
        pipeline = ProcessingPipeline.objects.create(
            name="DIA-NN", version="2.7.0",
            parameters={"adapter": "diann", "required_engine": "diann", "settings": {"q_value": 0.005}},
        )
        worklist.metadata = {"processing_pipeline_id": pipeline.id, "processing_plan": pipeline.parameters}
        worklist.save(update_fields=["metadata", "updated_at"])

        response = self.client.patch(
            f"/api/projects/{self.project_a.id}/diann-settings/?experiment={experiment.id}",
            {"sample_type": "real_sample", "settings": {"q_value": 0.01, "matrices": True}},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        pipeline.refresh_from_db()
        self.assertEqual(pipeline.parameters["diann_sample_type_presets"]["real_sample"]["tags"]["experimental"]["q_value"], 0.01)
        self.assertNotIn("qc_hye", pipeline.parameters["diann_sample_type_presets"])

    def test_direct_upload_session_issues_signed_urls_and_records_completion(self):
        self.client.force_authenticate(user=self.researcher)

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            media_root = root / "media"
            raw_root = root / "raw"
            media_root.mkdir()
            raw_root.mkdir()
            file_bytes = b"a" * 10_000_000
            checksum = hashlib.sha256(file_bytes).hexdigest()

            with override_settings(
                MEDIA_ROOT=str(media_root),
                RAW_FILE_STORAGE_ROOT=str(raw_root),
                DIRECT_UPLOAD_STAGING_ROOT=str(media_root / "direct-uploads"),
            ):
                create_response = self.client.post(
                    "/api/direct-uploads/",
                    data={
                        "project": self.project_a.id,
                        "filename": "Sample_A.raw",
                        "size_bytes": len(file_bytes),
                        "content_type": "application/octet-stream",
                        "chunk_size_bytes": 5_000_000,
                    },
                    format="json",
                )
                self.assertEqual(create_response.status_code, 201)
                self.assertEqual(create_response.data["chunk_count"], 2)
                self.assertEqual(len(create_response.data["upload_urls"]), 2)
                self.assertEqual(create_response.data["upload_urls"][0]["method"], "PUT")

                for part in create_response.data["upload_urls"]:
                    chunk = file_bytes[part["start"] : part["end"]]
                    chunk_response = self.client.put(
                        part["url"],
                        data=chunk,
                        content_type="application/octet-stream",
                    )
                    self.assertEqual(chunk_response.status_code, 200, chunk_response.content.decode("utf-8", errors="replace"))

                upload = DirectUploadSession.objects.get(id=create_response.data["id"])
                complete_response = self.client.post(
                    f"/api/direct-uploads/{upload.id}/complete/",
                    data={"checksum_sha256": checksum},
                    format="json",
                )
                self.assertEqual(complete_response.status_code, 200)
                self.assertEqual(complete_response.data["status"], "complete")
                raw_file = RawFile.objects.get(checksum_sha256=checksum, filename="Sample_A.raw")
                self.assertTrue(Path(raw_file.storage_path).exists())
                resolved_raw_root = raw_root.resolve()
                self.assertTrue(
                    Path(raw_file.storage_path).resolve().is_relative_to(resolved_raw_root),
                    f"{raw_file.storage_path} not under {resolved_raw_root}",
                )

    def test_direct_upload_session_watcher_mode_stages_into_incoming_root(self):
        self.client.force_authenticate(user=self.researcher)

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            media_root = root / "media"
            incoming_root = root / "incoming"
            raw_root = root / "raw"
            media_root.mkdir()
            incoming_root.mkdir()
            raw_root.mkdir()
            file_bytes = b"w" * 10_000_000
            checksum = hashlib.sha256(file_bytes).hexdigest()

            with override_settings(
                MEDIA_ROOT=str(media_root),
                INCOMING_RAW_ROOT=str(incoming_root),
                RAW_FILE_STORAGE_ROOT=str(raw_root),
                DIRECT_UPLOAD_STAGING_ROOT=str(media_root / "direct-uploads"),
            ):
                create_response = self.client.post(
                    "/api/direct-uploads/",
                    data={
                        "project": self.project_a.id,
                        "filename": "Watcher_Sample.raw",
                        "size_bytes": len(file_bytes),
                        "content_type": "application/octet-stream",
                        "chunk_size_bytes": 5_000_000,
                        "delivery_mode": "watcher",
                    },
                    format="json",
                )
                self.assertEqual(create_response.status_code, 201)
                self.assertEqual(create_response.data["chunk_count"], 2)

                for part in create_response.data["upload_urls"]:
                    chunk = file_bytes[part["start"] : part["end"]]
                    chunk_response = self.client.put(
                        part["url"],
                        data=chunk,
                        content_type="application/octet-stream",
                    )
                    self.assertEqual(chunk_response.status_code, 200, chunk_response.content.decode("utf-8", errors="replace"))

                upload = DirectUploadSession.objects.get(id=create_response.data["id"])
                complete_response = self.client.post(
                    f"/api/direct-uploads/{upload.id}/complete/",
                    data={"checksum_sha256": checksum},
                    format="json",
                )

            self.assertEqual(complete_response.status_code, 200)
            self.assertEqual(complete_response.data["status"], "complete")
            self.assertIsNone(complete_response.data["completed_raw_file"])
            self.assertEqual(RawFile.objects.filter(checksum_sha256=checksum).count(), 0)
            staged_file = incoming_root / checksum[:2] / f"{checksum}_Watcher_Sample.raw"
            self.assertTrue(staged_file.exists())
            self.assertEqual(staged_file.read_bytes(), file_bytes)

    def test_direct_upload_session_respects_project_scope(self):
        self.client.force_authenticate(user=self.researcher)
        response = self.client.post(
            "/api/direct-uploads/",
            data={"project": self.project_b.id, "filename": "Denied.raw", "size_bytes": 1},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_direct_upload_session_can_match_expected_filename(self):
        self.client.force_authenticate(user=self.researcher)
        experiment = Experiment.objects.create(project=self.project_a, name="Upload Match Exp")
        sample = Sample.objects.create(experiment=experiment, name="Matched Sample")
        run = Run.objects.create(
            sample=sample,
            run_name="Matched Run",
            expected_filename="Matched_Run.raw",
        )

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            media_root = root / "media"
            raw_root = root / "raw"
            media_root.mkdir()
            raw_root.mkdir()
            file_bytes = b"e" * 10
            checksum = hashlib.sha256(file_bytes).hexdigest()

            with override_settings(
                MEDIA_ROOT=str(media_root),
                RAW_FILE_STORAGE_ROOT=str(raw_root),
                DIRECT_UPLOAD_STAGING_ROOT=str(media_root / "direct-uploads"),
            ):
                create_response = self.client.post(
                    "/api/direct-uploads/",
                    data={
                        "project": self.project_a.id,
                        "filename": "Matched_Run.raw",
                        "expected_filename": "Matched_Run.raw",
                        "size_bytes": len(file_bytes),
                    },
                    format="json",
                )
                self.assertEqual(create_response.status_code, 201)
                self.assertEqual(create_response.data["run"], run.id)
                self.assertEqual(create_response.data["intended_filename"], "Matched_Run.raw")

                upload = DirectUploadSession.objects.get(id=create_response.data["id"])
                chunk_response = self.client.put(
                    create_response.data["upload_urls"][0]["url"],
                    data=file_bytes,
                    content_type="application/octet-stream",
                )
                self.assertEqual(chunk_response.status_code, 200)
                complete_response = self.client.post(
                    f"/api/direct-uploads/{upload.id}/complete/",
                    data={"checksum_sha256": checksum},
                    format="json",
                )
        self.assertEqual(complete_response.status_code, 200)
        raw_file = RawFile.objects.get(checksum_sha256=checksum)
        self.assertEqual(raw_file.run_id, run.id)
        self.assertEqual(raw_file.metadata["intended_filename"], "Matched_Run.raw")

    def test_non_admin_only_sees_own_profile(self):
        self.client.force_authenticate(user=self.researcher)
        response = self.client.get("/api/user-profiles/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["user"], self.researcher.id)

    def test_researcher_cannot_create_project_in_non_member_lab(self):
        self.client.force_authenticate(user=self.researcher)
        response = self.client.post(
            "/api/projects/",
            data={
                "lab": self.lab_b.id,
                "title": "Cross-lab Project",
                "code": "P-X",
                "pi": self.pi_user.id,
                "status": "active",
                "description": "",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_researcher_cannot_move_project_to_non_member_lab(self):
        self.client.force_authenticate(user=self.researcher)
        response = self.client.patch(
            f"/api/projects/{self.project_a.id}/",
            data={"lab": self.lab_b.id},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_researcher_can_update_project_in_member_lab(self):
        self.client.force_authenticate(user=self.researcher)
        response = self.client.patch(
            f"/api/projects/{self.project_a.id}/",
            data={"title": "Project A Updated"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.project_a.refresh_from_db()
        self.assertEqual(self.project_a.title, "Project A Updated")

    def test_qc_overview_and_details_return_hye_metrics(self):
        call_command("seed_demo_showcase", verbosity=0)
        demo_user = User.objects.get(username="parkerreyes")
        collaborator = User.objects.get(username="demo-collaborator")
        project = Project.objects.get(code="COHORT-DIA-100")
        worklist = AcquisitionWorklist.objects.get(name="Plate 1 DIA acquisition order")

        self.client.force_authenticate(user=demo_user)

        overview_response = self.client.get(
            f"/api/qc/overview/?program=hye&project={project.id}&worklist={worklist.id}"
        )
        self.assertEqual(overview_response.status_code, 200)
        self.assertEqual(overview_response.data["program"], "hye")
        self.assertEqual(overview_response.data["qc_injection_count"], 22)
        self.assertGreaterEqual(overview_response.data["complete_pair_count"], 1)

        details_response = self.client.get(
            f"/api/qc/details/?program=hye&project={project.id}&worklist={worklist.id}"
        )
        self.assertEqual(details_response.status_code, 200)
        self.assertEqual(details_response.data["program"], "hye")
        self.assertGreater(len(details_response.data["pairs"]), 0)
        self.assertEqual(details_response.data["pairs"][0]["organisms"][0]["organism"], "Homo sapiens")
        self.assertIn("machine_summaries", details_response.data)
        self.assertIn("machine_series", details_response.data)
        self.assertEqual(collaborator.profile.global_role, UserRole.COLLABORATOR)
        self.assertTrue(LabMembership.objects.filter(user=collaborator, active=True).exists())

    def test_qc_can_be_scoped_to_one_experiment(self):
        experiments = [
            Experiment.objects.create(project=self.project_a, name=f"QC experiment {index}")
            for index in (1, 2)
        ]
        worklists = []
        for index, experiment in enumerate(experiments, start=1):
            worklist = AcquisitionWorklist.objects.create(experiment=experiment, name=f"HYE worklist {index}")
            worklists.append(worklist)
            for position, mix in enumerate(("A", "B"), start=1):
                sample = Sample.objects.create(experiment=experiment, name=f"HYE-{mix}")
                run = Run.objects.create(
                    sample=sample,
                    run_name=f"QC-{index}-{mix}",
                    expected_filename=f"QC-{index}-{mix}.raw",
                    file_role=RunFileRole.HYE,
                    qc_program=QcProgram.HYE,
                    hye_pair_label=f"HYE-{index:02d}",
                )
                WorklistEntry.objects.create(
                    worklist=worklist,
                    run=run,
                    position=position,
                    file_role=RunFileRole.HYE,
                    qc_program=QcProgram.HYE,
                    expected_filename=run.expected_filename,
                    hye_pair_label=run.hye_pair_label,
                )

        self.client.force_authenticate(user=self.researcher)
        scoped_overview = self.client.get(
            f"/api/qc/overview/?program=hye&project={self.project_a.id}&experiment={experiments[0].id}"
        )
        scoped_details = self.client.get(
            f"/api/qc/details/?program=hye&project={self.project_a.id}&experiment={experiments[0].id}"
        )
        self.assertEqual(scoped_overview.status_code, 200)
        self.assertEqual(scoped_overview.data["qc_injection_count"], 2)
        self.assertEqual(scoped_details.status_code, 200)
        self.assertEqual([pair["pair_label"] for pair in scoped_details.data["pairs"]], ["HYE-01"])

        self.client.force_authenticate(user=self.collaborator)
        shared_viewer_qc = self.client.get(
            f"/api/qc/overview/?program=hye&project={self.project_a.id}&experiment={experiments[0].id}"
        )
        self.assertEqual(shared_viewer_qc.status_code, 200)
        self.assertEqual(shared_viewer_qc.data["qc_injection_count"], 2)

    def test_qc_overview_respects_lab_scope(self):
        call_command("seed_demo_showcase", verbosity=0)
        project = Project.objects.get(code="COHORT-DIA-100")
        self.client.force_authenticate(user=self.external)

        response = self.client.get(f"/api/qc/overview/?program=hye&project={project.id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["qc_injection_count"], 0)
        self.assertEqual(response.data["complete_pair_count"], 0)

    def test_qc_does_not_grant_project_access_to_every_member_of_a_lab(self):
        experiment = Experiment.objects.create(project=self.project_a, name="Private project experiment")
        worklist = AcquisitionWorklist.objects.create(experiment=experiment, name="Private QC list")
        for index, mix in enumerate(("A", "B"), start=1):
            sample = Sample.objects.create(experiment=experiment, name=f"Private HYE-{mix}")
            run = Run.objects.create(
                sample=sample,
                run_name=f"PRIVATE-{mix}",
                expected_filename=f"PRIVATE-{mix}.raw",
                file_role=RunFileRole.HYE,
                qc_program=QcProgram.HYE,
                hye_pair_label="HYE-01",
            )
            WorklistEntry.objects.create(
                worklist=worklist,
                run=run,
                position=index,
                file_role=RunFileRole.HYE,
                qc_program=QcProgram.HYE,
                expected_filename=run.expected_filename,
                hye_pair_label=run.hye_pair_label,
            )

        self.client.force_authenticate(user=self.pi_user)
        response = self.client.get(f"/api/qc/overview/?program=hye&project={self.project_a.id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["qc_injection_count"], 0)

    def test_qc_prtc_returns_skyline_job_stats(self):
        experiment = Experiment.objects.create(project=self.project_a, name="PRTC Exp")
        worklist = AcquisitionWorklist.objects.create(experiment=experiment, name="PRTC Plate")
        sample = Sample.objects.create(experiment=experiment, name="PRTC Std")
        run = Run.objects.create(
            sample=sample,
            run_name="PRTC-01",
            expected_filename="PRTC-01.raw",
            file_role=RunFileRole.PRTC,
            qc_program=QcProgram.PRTC,
        )
        worklist.entries.create(
            position=1,
            run=run,
            expected_filename="PRTC-01.raw",
            file_role=RunFileRole.PRTC,
            qc_program=QcProgram.PRTC,
        )
        raw_file = RawFile.objects.create(
            run=run,
            source_path="/incoming/PRTC-01.raw",
            storage_path="/data/raw/prtc.raw",
            filename="PRTC-01.raw",
            checksum_sha256="d" * 64,
            size_bytes=2048,
            status="processed",
            file_role=RunFileRole.PRTC,
        )
        pipeline = ProcessingPipeline.objects.create(
            name="Skyline PRTC",
            version="26.1",
            parameters={"adapter": "skyline", "required_engine": "skyline"},
        )
        ProcessingJob.objects.create(
            run=run,
            raw_file=raw_file,
            pipeline=pipeline,
            status=ProcessingStatus.COMPLETE,
            finished_at=timezone.now(),
            stats={
                "program": "prtc",
                "status": "pass",
                "expected_peptide_count": 15,
                "detected_peptide_count": 15,
                "missing_peptide_count": 0,
                "out_of_tolerance_peptide_count": 0,
                "total_area": 12345.6,
                "mean_rt_shift_seconds": 0.4,
                "max_abs_rt_shift_seconds": 1.2,
            },
        )

        self.client.force_authenticate(user=self.researcher)
        overview_response = self.client.get(f"/api/qc/overview/?program=prtc&project={self.project_a.id}")
        self.assertEqual(overview_response.status_code, 200)
        self.assertTrue(overview_response.data["configured"])
        self.assertEqual(overview_response.data["qc_injection_count"], 1)
        self.assertEqual(overview_response.data["complete_pair_count"], 1)

        details_response = self.client.get(f"/api/qc/details/?program=prtc&project={self.project_a.id}")
        self.assertEqual(details_response.status_code, 200)
        self.assertEqual(details_response.data["runs"][0]["detected_peptide_count"], 15)
        self.assertEqual(details_response.data["runs"][0]["status"], "pass")


@override_settings(
    MSCONNECT_WATCHER_TOKEN="watcher-token",
    MSCONNECT_PROCESSOR_TOKEN="processor-token",
)
class AgentApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.university = University.objects.create(name="BYU")
        self.facility = Facility.objects.create(university=self.university, name="Proteomics Core", slug="proteomics")
        self.lab = Lab.objects.create(facility=self.facility, name="Lab A", slug="lab-a")
        self.pi_user = User.objects.create_user(username="pi-agent", password="password123")
        UserProfile.objects.create(user=self.pi_user, global_role=UserRole.PI)
        LabMembership.objects.create(user=self.pi_user, lab=self.lab, role=UserRole.PI)
        self.project = Project.objects.create(lab=self.lab, title="Project A", code="P-A", pi=self.pi_user)
        self.experiment = Experiment.objects.create(project=self.project, name="Exp 1")
        self.sample = Sample.objects.create(experiment=self.experiment, name="Sample A")
        self.run = Run.objects.create(sample=self.sample, run_name="run07")

    def _watcher_client(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer watcher-token")
        return client

    def _processor_client(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer processor-token")
        return client

    def test_human_auth_cannot_call_agent_endpoint(self):
        self.client.force_authenticate(user=self.pi_user)
        response = self.client.post("/api/agents/heartbeat/", data={"name": "human", "node_type": "watcher"})
        self.assertEqual(response.status_code, 403)

    def test_invalid_agent_token_is_rejected(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer invalid-token")
        response = self.client.post("/api/agents/heartbeat/", data={"name": "bad", "node_type": "watcher"})
        self.assertEqual(response.status_code, 401)

    def test_agent_ping_reports_authenticated_role(self):
        watcher_response = self._watcher_client().get("/api/agents/ping/")
        processor_response = self._processor_client().get("/api/agents/ping/")

        self.assertEqual(watcher_response.status_code, 200)
        self.assertEqual(watcher_response.data["status"], "ok")
        self.assertEqual(watcher_response.data["agent_role"], "watcher")
        self.assertEqual(watcher_response.data["canonical_agent_role"], "acquisition_agent")
        self.assertEqual(processor_response.status_code, 200)
        self.assertEqual(processor_response.data["agent_role"], "processor")

    def test_admin_rollout_sets_desired_release_and_upgrade_control(self):
        admin = User.objects.create_user(username="release-admin", password="password123")
        UserProfile.objects.create(user=admin, global_role=UserRole.ADMIN)
        node = ProcessingNode.objects.create(name="acquisition-agent-release", node_type="acquisition_agent", status="idle")
        release = DeploymentRelease.objects.create(
            version="2026.09.0", channel="staging", image="registry.example/msconnect:2026.09.0"
        )
        self.client.force_authenticate(user=admin)
        response = self.client.post(
            f"/api/deployment-releases/{release.id}/rollout/",
            {"node_ids": [node.id], "reason": "staging validation"},
            format="json",
        )
        self.assertEqual(response.status_code, 202)
        node.refresh_from_db()
        self.assertEqual(node.desired_release_id, release.id)
        self.assertEqual(node.release_status, "pending")
        self.assertEqual(node.metadata["control"]["command"], "upgrade")

    def test_production_release_requires_immutable_digest(self):
        admin = User.objects.create_user(username="release-policy-admin", password="password123")
        UserProfile.objects.create(user=admin, global_role=UserRole.ADMIN)
        self.client.force_authenticate(user=admin)

        missing_digest = self.client.post(
            "/api/deployment-releases/",
            {"version": "2026.09.1", "channel": ReleaseChannel.PRODUCTION, "image": "registry.example/msconnect:2026.09.1"},
            format="json",
        )
        self.assertEqual(missing_digest.status_code, 400)
        self.assertIn("digest", missing_digest.data)

        mutable_image = self.client.post(
            "/api/deployment-releases/",
            {"version": "2026.09.2", "channel": ReleaseChannel.STAGING, "image": "registry.example/msconnect:latest"},
            format="json",
        )
        self.assertEqual(mutable_image.status_code, 400)

        valid = self.client.post(
            "/api/deployment-releases/",
            {
                "version": "2026.09.3",
                "channel": ReleaseChannel.PRODUCTION,
                "image": "registry.example/msconnect:2026.09.3",
                "digest": "sha256:" + "a" * 64,
            },
            format="json",
        )
        self.assertEqual(valid.status_code, 201)

    def test_processor_heartbeat_accepts_engine_type_and_acknowledges_control(self):
        processor = self._processor_client()
        ProcessingNode.objects.create(
            name="pd-win-01",
            node_type="proteome-discoverer",
            status="idle",
            metadata={"control": {"id": "ctrl-1", "command": "pause", "status": "requested"}},
        )
        node = ProcessingNode.objects.get(name="pd-win-01")
        ProcessingNodeEvent.objects.create(node=node, event_type="control_requested", command="pause")

        response = processor.post(
            "/api/agents/heartbeat/",
            data={
                "name": "pd-win-01",
                "node_type": "proteome-discoverer",
                "status": "idle",
                "metadata": {"ack_control_id": "ctrl-1", "ip_address": "10.0.0.9"},
                "settings": {"processor_shared_storage_root": r"\\nas\msconnect\results"},
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["node_type"], "proteome-discoverer")
        self.assertEqual(response.data["ip_address"], "10.0.0.9")
        self.assertEqual(response.data["active_control"]["status"], "acknowledged")
        self.assertEqual(response.data["settings"]["processor_shared_storage_root"], r"\\nas\msconnect\results")
        self.assertEqual(node.events.get(command="pause").status, "completed")

    def test_diann_inventory_endpoint_updates_paths_without_marking_busy_node_idle(self):
        token_hash = hash_agent_token("processor-token")
        node = ProcessingNode.objects.create(
            name="diann-inventory-endpoint",
            node_type="diann",
            status=ProcessingNodeStatus.BUSY,
            agent_token_hash=token_hash,
            settings={"execution_backend": "local"},
            metadata={"existing": "preserved"},
        )
        processor = self._processor_client()

        response = processor.post(
            "/api/agents/diann-inventory/",
            data={
                "name": node.name,
                "installations": [
                    {"version": "2.7.0", "windows_executable": "C:\\Program Files\\DIA-NN\\DiaNN.exe", "wsl_executable": "/mnt/c/Program Files/DIA-NN/DiaNN.exe"},
                    {"version": "2.8.1", "windows_executable": "D:\\Lab\\DiaNN\\DiaNN.exe", "wsl_executable": "/mnt/d/Lab/DiaNN/DiaNN.exe"},
                ],
                "metadata": {"mode": "native-nextflow-processor"},
                "settings": {"execution_backend": "local"},
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        node.refresh_from_db()
        self.assertEqual(node.status, ProcessingNodeStatus.BUSY)
        self.assertEqual(node.settings["diann_available_versions"], ["2.7.0", "2.8.1"])
        self.assertEqual(node.metadata["diann_installations"][1]["wsl_executable"], "/mnt/d/Lab/DiaNN/DiaNN.exe")
        self.assertEqual(node.metadata["existing"], "preserved")

    def test_processor_claim_respects_required_engine(self):
        processor = self._processor_client()
        ProcessingNode.objects.create(name="diann-1", node_type="diann", status="idle")
        ProcessingNode.objects.create(name="skyline-1", node_type="skyline", status="idle")
        raw_file = RawFile.objects.create(
            run=self.run,
            source_path="/incoming/SampleA_run07.raw",
            storage_path="/data/raw/aa/sample.raw",
            filename="SampleA_run07.raw",
            checksum_sha256="9" * 64,
            size_bytes=1024,
            status="imported",
        )
        pipeline = ProcessingPipeline.objects.create(
            name="Skyline",
            version="24.1",
            parameters={"adapter": "skyline", "document": "/shared/project.sky"},
        )
        job = ProcessingJob.objects.create(
            run=self.run,
            pipeline=pipeline,
            raw_file=raw_file,
            status=ProcessingStatus.QUEUED,
        )

        incompatible = processor.post(
            "/api/processing-jobs/claim-next/",
            data={"node_name": "diann-1"},
            format="json",
        )
        self.assertEqual(incompatible.status_code, 204)
        job.refresh_from_db()
        self.assertEqual(job.status, ProcessingStatus.QUEUED)

        compatible = processor.post(
            "/api/processing-jobs/claim-next/",
            data={"node_name": "skyline-1"},
            format="json",
        )
        self.assertEqual(compatible.status_code, 200)
        self.assertEqual(compatible.data["id"], job.id)
        self.assertEqual(compatible.data["metadata"]["required_engine"], "skyline")

    def test_processor_claim_issues_and_renews_a_lease(self):
        processor = self._processor_client()
        ProcessingNode.objects.create(name="lease-node", node_type="processor", status="idle")
        raw_file = RawFile.objects.create(
            run=self.run,
            source_path="/incoming/lease.raw",
            storage_path="/data/raw/lease.raw",
            filename="lease.raw",
            checksum_sha256="e" * 64,
            size_bytes=512,
            status="imported",
        )
        pipeline = ProcessingPipeline.objects.create(name="Lease pipeline", version="1")
        job = ProcessingJob.objects.create(run=self.run, pipeline=pipeline, raw_file=raw_file)

        response = processor.post(
            "/api/processing-jobs/claim-next/",
            data={"node_name": "lease-node"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["lease_token"])
        job.refresh_from_db()
        original_expiry = job.lease_expires_at
        renew = processor.post(
            f"/api/processing-jobs/{job.id}/renew/",
            data={"node_name": "lease-node", "lease_token": response.data["lease_token"]},
            format="json",
        )
        self.assertEqual(renew.status_code, 200)
        job.refresh_from_db()
        self.assertGreater(job.lease_expires_at, original_expiry)

    def test_processor_claim_marks_exhausted_expired_lease_failed(self):
        processor = self._processor_client()
        ProcessingNode.objects.create(name="expired-node", node_type="processor", status="idle")
        raw_file = RawFile.objects.create(
            run=self.run,
            source_path="/incoming/expired.raw",
            storage_path="/data/raw/expired.raw",
            filename="expired.raw",
            checksum_sha256="f" * 64,
            size_bytes=512,
            status="imported",
        )
        pipeline = ProcessingPipeline.objects.create(name="Expired pipeline", version="1")
        job = ProcessingJob.objects.create(
            run=self.run,
            pipeline=pipeline,
            raw_file=raw_file,
            status=ProcessingStatus.RUNNING,
            attempt_count=3,
            max_attempts=3,
            lease_token="expired-token",
            lease_expires_at=timezone.now() - timedelta(hours=1),
        )

        response = processor.post(
            "/api/processing-jobs/claim-next/",
            data={"node_name": "expired-node"},
            format="json",
        )
        self.assertEqual(response.status_code, 204)
        job.refresh_from_db()
        self.assertEqual(job.status, ProcessingStatus.FAILED)
        self.assertEqual(job.lease_token, "")

    def test_processor_claim_respects_required_engine_version(self):
        processor = self._processor_client()
        ProcessingNode.objects.create(
            name="diann-1-9-2",
            node_type="diann",
            status="idle",
            settings={"processor_engine_version": "1.9.2"},
        )
        ProcessingNode.objects.create(
            name="diann-2-1-0",
            node_type="diann",
            status="idle",
            settings={"processor_engine_version": "2.1.0"},
        )
        raw_file = RawFile.objects.create(
            run=self.run,
            source_path="/incoming/SampleA_run08.mzML",
            storage_path="/data/raw/aa/sample08.mzML",
            filename="SampleA_run08.mzML",
            checksum_sha256="8" * 64,
            size_bytes=1024,
            status="imported",
        )
        pipeline = ProcessingPipeline.objects.create(
            name="DIA-NN",
            version="2.1.0",
            parameters={"adapter": "diann", "required_engine_version": "2.1.0"},
        )
        job = ProcessingJob.objects.create(
            run=self.run,
            pipeline=pipeline,
            raw_file=raw_file,
            status=ProcessingStatus.QUEUED,
        )

        incompatible = processor.post(
            "/api/processing-jobs/claim-next/",
            data={"node_name": "diann-1-9-2"},
            format="json",
        )
        self.assertEqual(incompatible.status_code, 204)
        job.refresh_from_db()
        self.assertEqual(job.status, ProcessingStatus.QUEUED)

        compatible = processor.post(
            "/api/processing-jobs/claim-next/",
            data={"node_name": "diann-2-1-0"},
            format="json",
        )
        self.assertEqual(compatible.status_code, 200)
        self.assertEqual(compatible.data["id"], job.id)
        self.assertEqual(compatible.data["metadata"]["required_engine"], "diann")
        self.assertEqual(compatible.data["metadata"]["required_engine_version"], "2.1.0")

    def test_processor_claim_matches_any_reported_diann_version(self):
        processor = self._processor_client()
        ProcessingNode.objects.create(
            name="diann-host-inventory",
            node_type="diann",
            status="idle",
            settings={
                "execution_backend": "local",
                "processor_engine_version": "2.7.0",
                "diann_available_versions": ["2.7.0", "2.8.1"],
            },
        )
        raw_file = RawFile.objects.create(
            run=self.run,
            source_path="/incoming/SampleA_run_versioned.raw",
            storage_path="/data/raw/sample-versioned.raw",
            filename="SampleA_run_versioned.raw",
            checksum_sha256="6" * 64,
            size_bytes=1024,
            status="imported",
        )
        pipeline = ProcessingPipeline.objects.create(
            name="DIA-NN newest stable",
            version="2.8.1",
            parameters={"adapter": "diann", "required_engine_version": "2.8.1"},
        )
        job = ProcessingJob.objects.create(run=self.run, pipeline=pipeline, raw_file=raw_file, status=ProcessingStatus.QUEUED)

        response = processor.post(
            "/api/processing-jobs/claim-next/",
            data={"node_name": "diann-host-inventory"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["id"], job.id)
        self.assertEqual(response.data["metadata"]["required_engine_version"], "2.8.1")

    def test_processor_claim_accepts_raw_input_for_diann(self):
        processor = self._processor_client()
        ProcessingNode.objects.create(name="diann-1", node_type="diann", status="idle")
        raw_file = RawFile.objects.create(
            run=self.run,
            source_path="/incoming/SampleA_run09.raw",
            storage_path="/data/raw/aa/sample09.raw",
            filename="SampleA_run09.raw",
            checksum_sha256="7" * 64,
            size_bytes=1024,
            status="imported",
        )
        pipeline = ProcessingPipeline.objects.create(
            name="DIA-NN",
            version="2.0",
            parameters={"adapter": "diann", "required_engine": "diann", "report": "diann-report.parquet"},
        )
        job = ProcessingJob.objects.create(
            run=self.run,
            pipeline=pipeline,
            raw_file=raw_file,
            status=ProcessingStatus.QUEUED,
        )

        available = processor.post(
            "/api/processing-jobs/claim-next/",
            data={"node_name": "diann-1"},
            format="json",
        )
        self.assertEqual(available.status_code, 200)
        self.assertEqual(available.data["id"], job.id)

    def test_worklist_import_stores_qc_program_and_extended_roles(self):
        self.client.force_authenticate(user=self.pi_user)
        response = self.client.post(
            f"/api/projects/{self.project.id}/import-worklist/",
            data={
                "worklist_name": "Vendor sequence",
                "rows": [
                    {
                        "position": 1,
                        "sample_name": "PRTC-Std",
                        "expected_filename": "PRTC-Std.raw",
                        "file_role": "prtc",
                    },
                    {
                        "position": 2,
                        "sample_name": "Blank-01",
                        "expected_filename": "Blank-01.raw",
                        "file_role": "true blank",
                    },
                    {
                        "position": 3,
                        "sample_name": "HYE-A",
                        "expected_filename": "HYE-A.raw",
                        "file_role": "qc",
                        "qc_program": "hye",
                        "hye_pair_label": "HYE-01",
                    },
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        prtc_run = Run.objects.get(expected_filename="PRTC-Std.raw")
        blank_run = Run.objects.get(expected_filename="Blank-01.raw")
        hye_run = Run.objects.get(expected_filename="HYE-A.raw")
        self.assertEqual(prtc_run.file_role, RunFileRole.PRTC)
        self.assertEqual(prtc_run.qc_program, QcProgram.PRTC)
        self.assertTrue(prtc_run.metadata["synthetic_peptides_present"])
        self.assertEqual(blank_run.file_role, RunFileRole.TRUE_BLANK)
        self.assertEqual(blank_run.qc_program, QcProgram.NONE)
        self.assertEqual(hye_run.file_role, RunFileRole.QC)
        self.assertEqual(hye_run.qc_program, QcProgram.HYE)

    def test_watcher_import_endpoint_is_idempotent(self):
        watcher = self._watcher_client()
        with TemporaryDirectory() as storage_dir:
            storage_root = Path(storage_dir)
            file_path = storage_root / "aa" / f"{'a' * 64}_SampleA_run07.raw"
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_bytes(b"raw-data")

            with override_settings(RAW_FILE_STORAGE_ROOT=str(storage_root)):
                create_response = watcher.post(
                    "/api/agents/raw-files/import/",
                    data={
                        "source_path": "/incoming/SampleA_run07.raw",
                        "storage_path": str(file_path),
                        "filename": "SampleA_run07.raw",
                        "checksum_sha256": "a" * 64,
                        "size_bytes": len(b"raw-data"),
                        "match_run_by_name": True,
                    },
                    format="json",
                )
                self.assertEqual(create_response.status_code, 201)
                self.assertTrue(create_response.data["created"])
                raw_file = RawFile.objects.get(checksum_sha256="a" * 64)
                self.assertEqual(raw_file.run_id, self.run.id)

                second_response = watcher.post(
                    "/api/agents/raw-files/import/",
                    data={
                        "source_path": "/incoming/SampleA_run07.raw",
                        "storage_path": str(file_path),
                        "filename": "SampleA_run07.raw",
                        "checksum_sha256": "a" * 64,
                        "size_bytes": len(b"raw-data"),
                    },
                    format="json",
                )
                self.assertEqual(second_response.status_code, 200)
                self.assertFalse(second_response.data["created"])
                self.assertEqual(RawFile.objects.count(), 1)

    def test_watcher_import_queues_processing_job_for_pre_acquisition_run(self):
        self.client.force_authenticate(user=self.pi_user)
        setup_response = self.client.post(
            "/api/projects/pre-acquisition-setup/",
            data={
                "title": "Agent Smoke Cohort",
                "code": "AGENT-SMOKE",
                "sample_count": 1,
                "healthy_count": 1,
                "diseased_count": 0,
                "hye_interval": 0,
                "diann_version": "smoke-1.9",
            },
            format="json",
        )
        self.assertEqual(setup_response.status_code, 201)
        expected_filename = setup_response.data["expected_filenames"][0]

        watcher = self._watcher_client()
        with TemporaryDirectory() as storage_dir:
            storage_root = Path(storage_dir)
            file_bytes = b"raw-data"
            checksum = hashlib.sha256(file_bytes).hexdigest()
            file_path = storage_root / checksum[:2] / f"{checksum}_{expected_filename}"
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_bytes(file_bytes)

            with override_settings(RAW_FILE_STORAGE_ROOT=str(storage_root)):
                import_response = watcher.post(
                    "/api/agents/raw-files/import/",
                    data={
                        "source_path": f"/incoming/{expected_filename}",
                        "storage_path": str(file_path),
                        "filename": expected_filename,
                        "checksum_sha256": checksum,
                        "size_bytes": len(file_bytes),
                        "match_run_by_name": True,
                    },
                    format="json",
                )

        self.assertEqual(import_response.status_code, 201)
        self.assertTrue(import_response.data["created"])
        self.assertIsNotNone(import_response.data["processing_job"])

        raw_file = RawFile.objects.get(checksum_sha256=checksum)
        raw_file.run.refresh_from_db()
        job = ProcessingJob.objects.get(raw_file=raw_file, pipeline__name="DIA-NN")
        self.assertEqual(raw_file.file_role, raw_file.run.file_role)
        self.assertEqual(raw_file.status, "imported")
        self.assertEqual(raw_file.run.status, "imported")
        self.assertEqual(job.status, ProcessingStatus.QUEUED)
        self.assertEqual(job.pipeline.name, "DIA-NN")
        self.assertEqual(job.pipeline.parameters["adapter"], "diann")
        self.assertEqual(job.pipeline.parameters["required_engine"], "diann")

    def test_watcher_import_queues_diann_processing_job_without_conversion_for_raw_input(self):
        self.client.force_authenticate(user=self.pi_user)
        experiment = Experiment.objects.create(project=self.project, name="Raw import", created_by=self.pi_user)
        worklist = AcquisitionWorklist.objects.create(
            experiment=experiment,
            name="Raw import worklist",
            metadata={},
        )
        diann_pipeline = ProcessingPipeline.objects.create(
            name="DIA-NN raw",
            version="site-managed",
            parameters={"adapter": "diann", "required_engine": "diann", "report": "diann-report.parquet"},
        )
        worklist.metadata = {**(worklist.metadata or {}), "processing_pipeline_id": diann_pipeline.id}
        worklist.save(update_fields=["metadata", "updated_at"])
        sample = Sample.objects.create(experiment=experiment, name="Raw Sample")
        run = Run.objects.create(sample=sample, run_name="Raw Sample", expected_filename="Raw Sample.raw", file_role=RunFileRole.SAMPLE)
        WorklistEntry.objects.create(
            worklist=worklist,
            run=run,
            position=1,
            expected_filename="Raw Sample.raw",
            file_role=RunFileRole.SAMPLE,
        )

        watcher = self._watcher_client()
        with TemporaryDirectory() as storage_dir:
            storage_root = Path(storage_dir)
            file_bytes = b"real-raw-data"
            checksum = hashlib.sha256(file_bytes).hexdigest()
            file_path = storage_root / checksum[:2] / f"{checksum}_Raw Sample.raw"
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_bytes(file_bytes)

            with override_settings(RAW_FILE_STORAGE_ROOT=str(storage_root)):
                import_response = watcher.post(
                    "/api/agents/raw-files/import/",
                    data={
                        "source_path": "/incoming/Raw Sample.raw",
                        "storage_path": str(file_path),
                        "filename": "Raw Sample.raw",
                        "checksum_sha256": checksum,
                        "size_bytes": len(file_bytes),
                        "match_run_by_name": True,
                    },
                    format="json",
                )

        self.assertEqual(import_response.status_code, 201)
        self.assertTrue(import_response.data["created"])
        self.assertIsNotNone(import_response.data["processing_job"])

        raw_file = RawFile.objects.get(checksum_sha256=checksum)
        diann_job = ProcessingJob.objects.get(raw_file=raw_file, pipeline=diann_pipeline)
        self.assertEqual(raw_file.status, "imported")
        self.assertEqual(diann_job.status, ProcessingStatus.QUEUED)
        self.assertFalse(ProcessingJob.objects.filter(raw_file=raw_file, pipeline__name="ProteoWizard msconvert").exists())

    def test_watcher_import_routes_prtc_run_to_configured_skyline_pipeline(self):
        default_pipeline = ProcessingPipeline.objects.create(
            name="DIA-NN",
            version="default",
            parameters={"adapter": "diann", "required_engine": "diann"},
        )
        skyline_pipeline = ProcessingPipeline.objects.create(
            name="Skyline PRTC",
            version="26.1",
            parameters={
                "adapter": "skyline",
                "required_engine": "skyline",
                "required_engine_version": "26.1.0",
                "document": "/data/shared/skyline/prtc-15.sky",
                "postprocess": "skyline_prtc",
            },
        )
        worklist = AcquisitionWorklist.objects.create(
            experiment=self.experiment,
            name="PRTC sequence",
            metadata={"processing_pipeline_id": default_pipeline.id},
        )
        sample = Sample.objects.create(experiment=self.experiment, name="PRTC-Std")
        run = Run.objects.create(
            sample=sample,
            run_name="PRTC-Std",
            expected_filename="PRTC-Std.raw",
            file_role=RunFileRole.PRTC,
            qc_program=QcProgram.PRTC,
        )
        worklist.entries.create(
            position=1,
            run=run,
            expected_filename="PRTC-Std.raw",
            file_role=RunFileRole.PRTC,
            qc_program=QcProgram.PRTC,
        )

        watcher = self._watcher_client()
        with TemporaryDirectory() as storage_dir:
            storage_root = Path(storage_dir)
            file_bytes = b"prtc-raw-data"
            checksum = hashlib.sha256(file_bytes).hexdigest()
            file_path = storage_root / checksum[:2] / f"{checksum}_PRTC-Std.raw"
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_bytes(file_bytes)

            with override_settings(RAW_FILE_STORAGE_ROOT=str(storage_root)):
                DeploymentSetting.objects.update_or_create(
                    scope="site",
                    defaults={"prtc_skyline_pipeline": skyline_pipeline},
                )
                import_response = watcher.post(
                    "/api/agents/raw-files/import/",
                    data={
                        "source_path": "/incoming/PRTC-Std.raw",
                        "storage_path": str(file_path),
                        "filename": "PRTC-Std.raw",
                        "checksum_sha256": checksum,
                        "size_bytes": len(file_bytes),
                        "match_run_by_name": True,
                    },
                    format="json",
                )

        self.assertEqual(import_response.status_code, 201)
        raw_file = RawFile.objects.get(checksum_sha256=checksum)
        base_job = ProcessingJob.objects.get(raw_file=raw_file, pipeline=default_pipeline)
        job = ProcessingJob.objects.get(raw_file=raw_file, pipeline=skyline_pipeline)
        self.assertEqual(raw_file.file_role, RunFileRole.PRTC)
        self.assertEqual(job.pipeline, skyline_pipeline)
        self.assertEqual(job.metadata["routing"], "qc_standard_downstream")
        self.assertEqual(job.metadata["qc_standard_adapter"], "skyline_prtc")
        self.assertEqual(job.metadata["depends_on_job_ids"], [base_job.id])
        self.assertEqual(job.metadata["required_engine"], "skyline")

    def test_watcher_failure_endpoint_increments_seen_count(self):
        watcher = self._watcher_client()
        first = watcher.post(
            "/api/agents/ingestion-failures/",
            data={"source_path": "/incoming/missing.raw", "failure_reason": "missing"},
            format="json",
        )
        second = watcher.post(
            "/api/agents/ingestion-failures/",
            data={"source_path": "/incoming/missing.raw", "failure_reason": "still missing"},
            format="json",
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data["seen_count"], 2)

    def test_processor_claim_start_and_complete_job(self):
        processor = self._processor_client()
        raw_file = RawFile.objects.create(
            run=self.run,
            source_path="/incoming/SampleA_run07.raw",
            storage_path="/data/raw/aa/sample.raw",
            filename="SampleA_run07.raw",
            checksum_sha256="b" * 64,
            size_bytes=1024,
            status="imported",
        )
        pipeline = ProcessingPipeline.objects.create(
            name="DIA-NN",
            version="1.0",
            parameters={
                "command": ["echo", "ok"],
                "result_files": {"protein_table": "proteins.csv", "peptide_table": "peptides.tsv"},
            },
        )
        job = ProcessingJob.objects.create(
            run=self.run,
            pipeline=pipeline,
            raw_file=raw_file,
            status=ProcessingStatus.QUEUED,
        )

        claim_response = processor.post("/api/processing-jobs/claim-next/", data={"node_name": "proc-1"}, format="json")
        self.assertEqual(claim_response.status_code, 200)
        self.assertEqual(claim_response.data["id"], job.id)
        second_claim = processor.post("/api/processing-jobs/claim-next/", data={"node_name": "proc-1"}, format="json")
        self.assertEqual(second_claim.status_code, 204)

        start_response = processor.post(
            f"/api/processing-jobs/{job.id}/start/",
            data={"node_name": "proc-1", "lease_token": claim_response.data["lease_token"]},
            format="json",
        )
        self.assertEqual(start_response.status_code, 200)

        with TemporaryDirectory() as results_dir:
            proteins = Path(results_dir) / "proteins.csv"
            peptides = Path(results_dir) / "peptides.tsv"
            log_path = Path(results_dir) / "process.log"
            proteins.write_text("accession,value\nP12345,10.5\n", encoding="utf-8")
            peptides.write_text("sequence\tvalue\nPEPTIDE\t9.9\n", encoding="utf-8")
            log_path.write_text("done\n", encoding="utf-8")

            with override_settings(RESULTS_ROOT=results_dir):
                complete_response = processor.post(
                    f"/api/processing-jobs/{job.id}/complete/",
                    data={
                        "node_name": "proc-1",
                        "lease_token": claim_response.data["lease_token"],
                        "protein_table_path": str(proteins),
                        "peptide_table_path": str(peptides),
                        "log_path": str(log_path),
                    },
                    format="json",
                )

        self.assertEqual(complete_response.status_code, 200)
        job.refresh_from_db()
        raw_file.refresh_from_db()
        self.assertEqual(job.status, ProcessingStatus.COMPLETE)
        self.assertEqual(raw_file.status, "processed")
        self.assertEqual(ProteinQuant.objects.filter(job=job).count(), 1)
        self.assertEqual(PeptideQuant.objects.filter(job=job).count(), 1)
        self.assertEqual(ProcessingNode.objects.get(name="proc-1").status, "idle")

    def test_processor_complete_records_derivative_and_spectra_api_reads_index(self):
        processor = self._processor_client()
        ProcessingNode.objects.create(name="proc-2", node_type="msconvert", status="idle")
        raw_file = RawFile.objects.create(
            run=self.run,
            source_path="/incoming/SampleA_run07.raw",
            storage_path="/data/raw/aa/sample.raw",
            filename="SampleA_run07.raw",
            checksum_sha256="c" * 64,
            size_bytes=1024,
            status="imported",
        )
        pipeline = ProcessingPipeline.objects.create(
            name="ProteoWizard msconvert",
            version="test",
            parameters={"adapter": "msconvert", "output_format": "mzML"},
        )
        job = ProcessingJob.objects.create(
            run=self.run,
            pipeline=pipeline,
            raw_file=raw_file,
            status=ProcessingStatus.QUEUED,
        )

        claim_response = processor.post("/api/processing-jobs/claim-next/", data={"node_name": "proc-2"}, format="json")
        self.assertEqual(claim_response.status_code, 200)

        with TemporaryDirectory() as results_dir:
            index_path = Path(results_dir) / "spectrum-index.json"
            log_path = Path(results_dir) / "process.log"
            index_path.write_text(
                json.dumps(
                    {
                        "spectra": [
                            {
                                "id": "scan=1",
                                "index": 0,
                                "scan_number": 1,
                                "ms_level": 2,
                                "retention_time_seconds": 42.5,
                                "base_peak_mz": 445.2,
                                "base_peak_intensity": 12000,
                                "tic": 45000,
                                "precursor_mz": 678.9,
                                "peaks": [[445.2, 12000], [500.1, 3000]],
                            }
                        ],
                        "chromatograms": {"tic": [[42.5, 45000]], "bpc": [[42.5, 12000]]},
                    }
                ),
                encoding="utf-8",
            )
            log_path.write_text("done\n", encoding="utf-8")

            with override_settings(RESULTS_ROOT=results_dir):
                complete_response = processor.post(
                    f"/api/processing-jobs/{job.id}/complete/",
                    data={
                        "node_name": "proc-2",
                        "lease_token": claim_response.data["lease_token"],
                        "log_path": str(log_path),
                        "derivatives": [
                            {
                                "derivative_type": "spectrum_index",
                                "path": str(index_path),
                                "format": "json",
                            }
                        ],
                    },
                    format="json",
                )
                self.assertEqual(complete_response.status_code, 200)
                self.client.force_authenticate(user=self.pi_user)
                spectra_response = self.client.get(f"/api/raw-files/{raw_file.id}/spectra/")
                spectrum_response = self.client.get(f"/api/raw-files/{raw_file.id}/spectra/scan=1/")
                chromatograms_response = self.client.get(f"/api/raw-files/{raw_file.id}/chromatograms/")

        self.assertEqual(
            RawFileDerivative.objects.filter(raw_file=raw_file, derivative_type="spectrum_index").count(),
            1,
        )
        self.assertEqual(spectra_response.status_code, 200)
        self.assertEqual(spectra_response.data["count"], 1)
        self.assertEqual(spectrum_response.status_code, 200)
        self.assertEqual(spectrum_response.data["spectrum"]["peaks"][0], [445.2, 12000])
        self.assertEqual(chromatograms_response.status_code, 200)
        self.assertEqual(chromatograms_response.data["chromatograms"]["tic"][0], [42.5, 45000])
