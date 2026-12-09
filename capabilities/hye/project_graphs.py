"""Authenticated project image views using the shared QC renderer."""
import errno
import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import Project
from core.permissions import accessible_project_ids, is_admin
from . import config, plot_renderer

GRAPH_TITLES = (
    ("boxplot_all_pairs.png", "Protein ratios by QC pair"),
    ("boxplot_by_species.png", "Protein ratios by species"),
    ("protein_counts_by_pair.png", "Protein counts"),
    ("peptide_counts_by_pair.png", "Peptide counts"),
)


def project_plot_data(request):
    """Reuse exactly the project permissions and filters of the QC details API."""
    from core.api import QcApiMixin

    try:
        project_id = int(request.query_params.get("project", ""))
    except (ValueError, TypeError):
        raise ValidationError({"project": "Choose a project."}) from None
    project = get_object_or_404(Project, pk=project_id)
    if not is_admin(request.user) and project.pk not in accessible_project_ids(request.user):
        raise PermissionDenied("This project is outside your access scope.")
    scope = QcApiMixin()
    scope.request = request
    pairs = []
    scope.hye_payload(graph_pairs=pairs)
    return project.pk, pairs


def _context(request):
    project_id, pairs = project_plot_data(request)
    # Cache by data AND renderer version; changed dates, filters or styling get new images.
    digest = hashlib.sha256(plot_renderer.__file__.encode())
    digest.update(Path(plot_renderer.__file__).read_bytes())
    digest.update(json.dumps([asdict(pair) for pair in pairs], sort_keys=True).encode())
    return pairs, digest.hexdigest(), Path(config.OUTPUT_DIR) / "projects" / str(project_id)


def _ensure_images(pairs, fingerprint, root):
    target = root / fingerprint
    if not (target / "manifest.json").is_file():
        root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".render-", dir=root) as temporary:
            files = plot_renderer.generate_graphs(pairs, temporary)
            names = [Path(file).name for file in files]
            (Path(temporary) / "manifest.json").write_text(json.dumps(names))
            try:
                os.rename(temporary, target)
            except OSError as exc:
                # Another worker may have completed the identical immutable image set.
                if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not (target / "manifest.json").is_file():
                    raise
    return target, json.loads((target / "manifest.json").read_text())


class ProjectHyeGraphsView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        pairs, fingerprint, root = _context(request)
        _, names = _ensure_images(pairs, fingerprint, root)
        filters = {key: request.query_params[key] for key in
                   ("project", "experiment", "worklist", "machine", "instrument", "run", "start", "end", "date_from", "date_to")
                   if request.query_params.get(key)}
        query = urlencode(filters)
        return Response({"graphs": [
            {"filename": name, "title": title,
             "url": f"/api/capabilities/hye/project-graphs/{fingerprint}/{name}/?{query}"}
            for name, title in GRAPH_TITLES if name in names
        ]})


class ProjectHyeGraphImageView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request, fingerprint, filename):
        if filename not in plot_renderer.GRAPH_NAMES:
            raise Http404("Unknown graph.")
        # Recheck project access and the filtered data fingerprint on every image request.
        pairs, expected, root = _context(request)
        if fingerprint != expected:
            raise Http404("The chart data has changed. Refresh the chart list.")
        target, names = _ensure_images(pairs, fingerprint, root)
        if filename not in names:
            raise Http404("No chart data is available.")
        response = FileResponse((target / filename).open("rb"), content_type="image/png")
        response["Cache-Control"] = "private, no-cache"
        return response
