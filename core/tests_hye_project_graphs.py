from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from capabilities.hye import project_graphs
from core.models import (University, Facility, Lab, Project, ProjectMembership, Experiment,
                         AcquisitionWorklist, Sample, Run, WorklistEntry, HyeRunInfo, HyeMatrixResult,
                         QcProgram, RunFileRole)


class ProjectHyeImageTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="chart-owner")
        self.viewer = get_user_model().objects.create_user(username="chart-viewer")
        self.outsider = get_user_model().objects.create_user(username="chart-outsider")
        university = University.objects.create(name="Chart university")
        facility = Facility.objects.create(university=university, name="Chart facility", slug="chart-facility")
        lab = Lab.objects.create(facility=facility, name="Chart lab", slug="chart-lab")
        self.project = Project.objects.create(lab=lab, code="CHART", title="Chart project", owner=self.owner, pi=self.owner)
        self.share = ProjectMembership.objects.create(project=self.project, user=self.viewer)
        experiment = Experiment.objects.create(project=self.project, name="Chart experiment")
        self.worklists = []
        for index in (1, 2):
            worklist = AcquisitionWorklist.objects.create(experiment=experiment, name=f"Chart {index}")
            self.worklists.append(worklist)
            infos = []
            for position, mix in enumerate(("A", "B"), start=1):
                sample, _ = Sample.objects.get_or_create(experiment=experiment, name=f"HYE-{mix}")
                run = Run.objects.create(sample=sample, run_name=f"chart-{index}-{mix}", expected_filename=f"chart-{index}-{mix}.raw",
                    file_role=RunFileRole.HYE, qc_program=QcProgram.HYE,
                    acquisition_started_at=datetime(2026, 12, index, 12, tzinfo=timezone.utc))
                WorklistEntry.objects.create(worklist=worklist, run=run, position=position, expected_filename=run.expected_filename,
                    file_role=RunFileRole.HYE, qc_program=QcProgram.HYE, hye_pair_label=f"Pair {index}")
                infos.append(HyeRunInfo.objects.create(source_key=f"chart-{index}-{mix}", run=run,
                    sample_name=run.run_name, hye_tag=f"HYE{mix}", acquisition_timestamp=run.acquisition_started_at))
            HyeMatrixResult.objects.create(a_run_info=infos[0], b_run_info=infos[1], pair_label=f"Pair {index}",
                result={"counts": {f"{kind}_{role}_count": index * value
                    for kind in ("protein", "peptide") for role, value in (("hyea", 10), ("shared", 5), ("hyeb", 9))},
                    "log2_ratios": {"Homo sapiens": [0.1, 0.2, 0.3]}, "median_b_over_a": {"Homo sapiens": 1.0}})
        self.client = APIClient()
        self.client.force_authenticate(user=self.owner)

    def test_filtered_project_uses_shared_renderer_and_cached_images(self):
        query = f"?project={self.project.pk}&worklist={self.worklists[0].pk}"
        with TemporaryDirectory() as output, patch.object(project_graphs.config, "OUTPUT_DIR", output), \
             patch.object(project_graphs.plot_renderer, "generate_graphs", wraps=project_graphs.plot_renderer.generate_graphs) as render:
            response = self.client.get('/api/capabilities/hye/project-graphs/' + query)
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(len(response.data['graphs']), 4)
            pairs = render.call_args.args[0]
            self.assertEqual(len(pairs), 1)
            self.assertEqual(pairs[0].counts['protein_hyea_count'], 10)
            self.assertEqual(pairs[0].log2_ratios['Homo sapiens'], [0.1, 0.2, 0.3])
            self.assertEqual(pairs[0].acquisition_days, ('2026-12-01',))
            url = response.data['graphs'][0]['url']
            image = self.client.get(url)
            self.assertEqual(image.status_code, 200)
            self.assertEqual(image['Content-Type'], 'image/png')
            image.close()
            self.assertEqual(render.call_count, 1)
            self.client.force_authenticate(user=self.outsider)
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_shared_access_is_checked_again_when_image_is_requested(self):
        self.client.force_authenticate(user=self.viewer)
        with TemporaryDirectory() as output, patch.object(project_graphs.config, "OUTPUT_DIR", output):
            response = self.client.get(f'/api/capabilities/hye/project-graphs/?project={self.project.pk}')
            self.assertEqual(response.status_code, 200)
            url = response.data['graphs'][0]['url']
            self.share.active = False
            self.share.save()
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_project_scope_is_required(self):
        self.assertEqual(self.client.get('/api/capabilities/hye/project-graphs/').status_code, 400)
        self.client.force_authenticate(user=None)
        self.assertIn(self.client.get(f'/api/capabilities/hye/project-graphs/?project={self.project.pk}').status_code, (401, 403))
