import csv
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from capabilities.hye.main import main
from capabilities.hye.matrix_results import read_matrix_results
from core.api import _hye_boxplot_summary
from core.models import (
    AcquisitionWorklist,
    Experiment,
    Facility,
    HyeMatrixResult,
    Lab,
    ProcessingJob,
    ProcessingNode,
    ProcessingPipeline,
    ProcessingStatus,
    Project,
    QcProgram,
    QcStandard,
    RawFile,
    Run,
    RunFileRole,
    Sample,
    University,
)


@override_settings(MSCONNECT_PROCESSOR_TOKEN="hye-test-token")
class HyeMatrixTests(TestCase):
    def test_manual_and_live_matrix_results_match(self):
        fixture_dir = os.environ.get("HYE_TEST_FIXTURE_DIR")
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            manual = root / "manual"
            manual.mkdir()
            matrices = self._input_matrices(manual, fixture_dir)
            output = root / "manual-output"
            with patch.dict(os.environ, {"HYE_DB_PATH": str(output / "protein_analysis.db")}):
                ingested = main("ingest", input_dir=manual, output_dir=output, target_concentrations=["10ng"])
            manual_result = read_matrix_results(ingested["db_path"])
            self.assertEqual(
                list(manual_result["counts"].values()),
                [1868, 1383, 1912, 3401, 2285, 3498] if fixture_dir else [7, 6, 7, 2, 1, 2],
            )
            self.assertEqual(
                set(manual_result["log2_ratios"]),
                {"Homo sapiens", "Saccharomyces cerevisiae", "Escherichia coli"},
            )
            if fixture_dir:
                graphs = main("graphs", db_path=ingested["db_path"], output_dir=output)
                self.assertEqual(len(graphs["graph_paths"]), 4)
                self.assertTrue(all(Path(path).stat().st_size > 0 for path in graphs["graph_paths"]))

            worklist, jobs = self._create_worklist(matrices)
            experiment = worklist.experiment
            project = experiment.project
            duplicate_run = Run.objects.create(sample=jobs[1].run.sample, run_name="Duplicate HYE-B")
            duplicate = worklist.entries.create(
                run=duplicate_run, position=3, file_role=RunFileRole.HYE,
                hye_pair_label=" HYE-01 ", expected_filename="duplicate.raw",
            )
            results = root / "results"
            results.mkdir()
            agent = APIClient()
            agent.credentials(HTTP_AUTHORIZATION="Bearer hye-test-token")
            chart_client = APIClient()
            chart_client.force_authenticate(user=project.pi)
            charts_url = f"/api/qc/details/?program=hye&project={project.pk}&experiment={experiment.pk}"

            with override_settings(RESULTS_ROOT=str(results)), patch.dict(
                os.environ, {"HYE_DB_PATH": str(output / "protein_analysis.db")}
            ):
                for index, job in enumerate(jobs):
                    paths = self._job_artifacts(job, results, matrices[job.raw_file.filename], fixture_dir)
                    registered = paths if fixture_dir or index == 0 else paths[:1]
                    self._complete_job(agent, job, registered)
                    call_command("process_hye_matrices")
                    self.assertFalse(HyeMatrixResult.objects.exists())

                if not fixture_dir:
                    pending = chart_client.get(charts_url)
                    self.assertEqual(pending.status_code, 200, pending.data)
                    self.assertEqual(pending.data["entity_count_series"], [])
                    # Reconcile a file registered after job completion, with no job rerun.
                    jobs[1].artifacts.create(artifact_type="raw_output", path=str(paths[-1]))
                call_command("process_hye_matrices")
                self.assertFalse(HyeMatrixResult.objects.exists())
                self.assertEqual(chart_client.get(charts_url).data["entity_count_series"], [])

                duplicate.is_active = False
                duplicate.save(update_fields=["is_active"])
                call_command("process_hye_matrices")
                call_command("process_hye_matrices")
                stored = HyeMatrixResult.objects.get()
                self.assertEqual((stored.a_job_id, stored.b_job_id), tuple(job.pk for job in jobs))
                self.assertEqual(stored.experiment_id, experiment.pk)
                self.assertEqual(stored.worklist_id, worklist.pk)
                self.assertEqual(stored.pair_label, "HYE-01")
                self.assertEqual(stored.qc_standard_snapshot["id"], worklist.entries.first().qc_standard_id)
                self.assertEqual(stored.target_profile_snapshot["targets"]["Homo sapiens"], {"a": 0.65, "b": 0.65})
                self.assertEqual(stored.result, manual_result)

                charts = chart_client.get(charts_url)
                self.assertEqual(charts.status_code, 200, charts.data)
                series = charts.data["entity_count_series"]
                self.assertEqual(len(series), 1)
                self.assertEqual({key: series[0][key] for key in manual_result["counts"]}, manual_result["counts"])
                boxes = {
                    box["organism"]: {key: value for key, value in box.items() if key not in ("pair_key", "pair_label", "organism")}
                    for box in charts.data["protein_ratio_boxes"]
                }
                self.assertEqual(
                    boxes,
                    {organism: _hye_boxplot_summary(ratios) for organism, ratios in manual_result["log2_ratios"].items()},
                )
                other_project = Project.objects.create(lab=project.lab, title="Other Project", code="HYE-OTHER", pi=project.pi)
                outside_project = chart_client.get(f"/api/qc/details/?program=hye&project={other_project.pk}")
                self.assertEqual(outside_project.data["entity_count_series"], [])
                self.assertEqual(outside_project.data["protein_ratio_boxes"], [])
                self.assertEqual(read_matrix_results(ingested["db_path"]), manual_result)
                if not fixture_dir:
                    self._check_reprocessing(agent, chart_client, charts_url, jobs[1], paths, stored)

    def _complete_job(self, agent, job, artifacts):
        claimed = agent.post("/api/processing-jobs/claim-next/", {"node_name": "hye-node"}, format="json")
        self.assertEqual(claimed.status_code, 200, claimed.data)
        self.assertEqual(claimed.data["id"], job.pk)
        self.assertIs(claimed.data["pipeline"]["parameters"]["matrices"], True)
        self.assertIs(claimed.data["metadata"]["hye_matrix_output"], True)
        payload = {"node_name": "hye-node", "lease_token": claimed.data["lease_token"]}
        started = agent.post(f"/api/processing-jobs/{job.pk}/start/", payload, format="json")
        self.assertEqual(started.status_code, 200, started.data)
        payload["artifacts"] = [{"artifact_type": "raw_output", "path": str(path)} for path in artifacts]
        completed = agent.post(f"/api/processing-jobs/{job.pk}/complete/", payload, format="json")
        self.assertEqual(completed.status_code, 200, completed.data)

    def _check_reprocessing(self, agent, chart_client, charts_url, job, paths, stored):
        previous_completion = stored.b_finished_at
        protein_path, peptide_path = paths
        protein_path.write_text(protein_path.read_text().replace("P1_HUMAN\t10", "P1_HUMAN\t20"))
        ProcessingJob.objects.filter(pk=job.pk).update(status=ProcessingStatus.QUEUED, finished_at=None)
        self._complete_job(agent, job, [protein_path])
        call_command("process_hye_matrices")
        stored.refresh_from_db()
        self.assertEqual(stored.b_finished_at, previous_completion)
        self.assertEqual(chart_client.get(charts_url).data["entity_count_series"], [])

        job.artifacts.get(path=str(peptide_path)).save(update_fields=["updated_at"])
        call_command("process_hye_matrices")
        updated = HyeMatrixResult.objects.get()
        self.assertEqual(updated.pk, stored.pk)
        self.assertGreater(updated.b_finished_at, previous_completion)
        self.assertEqual(updated.result["counts"], stored.result["counts"])
        self.assertNotEqual(updated.result["log2_ratios"], stored.result["log2_ratios"])

    def _input_matrices(self, manual, fixture_dir):
        matrices = {}
        for mix, name in (("A", "80004.raw"), ("B", "80017.raw")):
            matrices[name] = []
            for kind in ("pg", "pr"):
                target = manual / f"{mix}.{kind}_matrix.tsv"
                matrices[name].append(target)
                if fixture_dir:
                    for path in Path(fixture_dir).glob(f"*.{kind}_matrix*.tsv"):
                        with path.open(encoding="utf-8-sig", newline="") as handle:
                            if any(column.endswith(name) for column in next(csv.reader(handle, delimiter="\t"))):
                                shutil.copyfile(path, target)
                                break
                    self.assertTrue(target.is_file(), f"No {kind} matrix found for {name} in {fixture_dir}")
                elif kind == "pg":
                    target.write_text(
                        f"Protein.Group\tProtein.Names\t{name}\n"
                        "P1\tP1_HUMAN\t10\nP2\tP2_YEAST\t20\nP3\tP3_ECOLI\t40\n"
                        "P10\tP10_HUMAN\t11\nP20\tP20_YEAST\t21\nP30\tP30_ECOLI\t41\n"
                        f"P4;{mix}\tP4_HUMAN\t5\n",
                        encoding="utf-8",
                    )
                else:
                    target.write_text(
                        f"Precursor.Id\tStripped.Sequence\t{name}\n"
                        "PEPTIDE2\tPEPTIDE\t5\nPEPTIDE3\tPEPTIDE\t10\n"
                        f"PEPTIDE{mix}2\tPEPTIDE{mix}\t20\n",
                        encoding="utf-8",
                    )
        (manual / "HYE_Metadata.txt").write_text(
            "Name\tMatrixRun\nPostBlank_HYE_A_10ng_rep3.raw\t80004.raw\nPostBlank_HYE_B_10ng_rep3.raw\t80017.raw\n",
            encoding="utf-8",
        )
        return matrices

    def _create_worklist(self, matrices):
        university = University.objects.create(name="Test University")
        facility = Facility.objects.create(university=university, name="Test Facility", slug="test")
        lab = Lab.objects.create(facility=facility, name="Test Lab", slug="test")
        pi = get_user_model().objects.create_superuser(username="hye-admin", password="hye-test")
        project = Project.objects.create(lab=lab, title="HYE Project", code="HYE-TEST", pi=pi)
        experiment = Experiment.objects.create(project=project, name="HYE")
        worklist = AcquisitionWorklist.objects.create(experiment=experiment, name="HYE Worklist")
        standard = QcStandard.objects.get(code="hye", version="1.0")
        pipeline = ProcessingPipeline.objects.create(
            name="DIA-NN", version="1", parameters={"adapter": "diann", "matrices": False},
        )
        ProcessingNode.objects.create(name="hye-node", node_type="diann")
        jobs = []
        for position, name in enumerate(matrices, start=1):
            mix = "A" if position == 1 else "B"
            sample = Sample.objects.create(experiment=experiment, name=f"HYE-{mix}")
            run = Run.objects.create(sample=sample, run_name=f"QC-{mix}")
            worklist.entries.create(
                run=run, position=position, file_role=RunFileRole.QC, qc_program=QcProgram.NONE,
                qc_standard=standard,
                hye_pair_label="HYE-01", expected_filename=name,
            )
            raw = RawFile.objects.create(
                run=run, filename=name, source_path=name, storage_path=f"/data/raw/{name}",
                size_bytes=1, checksum_sha256=str(position) * 64,
            )
            jobs.append(ProcessingJob.objects.create(
                run=run, raw_file=raw, pipeline=pipeline, status=ProcessingStatus.QUEUED,
            ))
        return worklist, jobs

    def _job_artifacts(self, job, results, matrices, fixture_dir):
        job_dir = results / str(job.pk)
        job_dir.mkdir()
        artifacts = []
        for kind, source in zip(("pg", "pr"), matrices, strict=True):
            path = job_dir / f"report.{kind}_matrix.tsv"
            if fixture_dir:
                shutil.copyfile(source, path)
            else:
                # DIA-NN may use the converted acquisition's name in the column header.
                rows = source.read_text(encoding="utf-8").replace(".raw", ".mzML")
                path.write_text(rows, encoding="utf-8")
            artifacts.append(path)
        return artifacts
