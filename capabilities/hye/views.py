"""Authenticated API entry points for the HYE analysis pipeline."""

from pathlib import Path

from django.http import FileResponse, Http404
from rest_framework import permissions, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import UserRole
from core.permissions import is_admin, user_role

from . import config
from .main import main


HYE_GRAPHS = (
    ("boxplot_all_pairs.png", "Protein ratios by HYE pair"),
    ("boxplot_by_species.png", "Protein ratios by species"),
    ("protein_counts_by_pair.png", "Protein counts by HYE pair"),
    ("peptide_counts_by_pair.png", "Peptide counts by HYE pair"),
)


def _require_hye_database_access(user):
    if not is_admin(user) and user_role(user) != UserRole.PI:
        raise PermissionDenied("Only administrators and PIs can view HYE analysis data.")


def _pipeline_summary(stage, result):
    if stage == "graphs":
        return {
            "stage": stage,
            "db_path": result["db_path"],
            "graph_paths": result["graph_paths"],
        }

    analysis = result.get("analysis") or {}
    return {
        "stage": stage,
        "combined_file": result["combined_file"],
        "db_path": result["db_path"],
        "output_dir": result["output_dir"],
        "stored_matrix_rows": int(result["stored_matrix_rows"]),
        "pair_count": len(analysis.get("sample_pairs") or []),
        "protein_ratio_count": len(analysis.get("protein_ratios") or []),
    }


class HyePipelineView(APIView):
    """Run HYE matrix ingestion or graph generation from configured paths."""

    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        _require_hye_database_access(request.user)

        stage = str(request.data.get("stage", "")).strip().lower()
        if stage not in {"ingest", "graphs"}:
            raise ValidationError({"stage": "Choose 'ingest' or 'graphs'."})

        reset_db = request.data.get("reset_db", False)
        if not isinstance(reset_db, bool):
            raise ValidationError({"reset_db": "Expected a boolean."})
        if reset_db and not is_admin(request.user):
            raise PermissionDenied("Only administrators can reset the HYE analysis database.")

        try:
            result = main(
                stage,
                reset_db=reset_db,
                start_time=request.data.get("start_time"),
                end_time=request.data.get("end_time"),
            )
        except (FileNotFoundError, RuntimeError, ValueError) as exc:
            raise ValidationError({"hye": str(exc)}) from exc

        return Response(_pipeline_summary(stage, result), status=status.HTTP_200_OK)


class HyeGraphListView(APIView):
    """List generated HYE plots with URLs that the browser can load."""

    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        _require_hye_database_access(request.user)
        output_dir = Path(config.OUTPUT_DIR).expanduser()
        graphs = []
        for filename, title in HYE_GRAPHS:
            graph_path = output_dir / filename
            if graph_path.is_file():
                graphs.append({
                    "filename": filename,
                    "title": title,
                    "url": f"/api/capabilities/hye/graphs/{filename}/?v={graph_path.stat().st_mtime_ns}",
                })
        return Response({"graphs": graphs})


class HyeGraphImageView(APIView):
    """Serve only the known HYE graph images from the configured output folder."""

    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request, filename):
        _require_hye_database_access(request.user)
        if filename not in {name for name, _ in HYE_GRAPHS}:
            raise Http404("HYE graph not found.")
        graph_path = Path(config.OUTPUT_DIR).expanduser() / filename
        if not graph_path.is_file():
            raise Http404("HYE graph has not been generated yet.")
        return FileResponse(graph_path.open("rb"), content_type="image/png")
