"""Authenticated API entry points for the HYE analysis pipeline."""

from rest_framework import permissions, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import UserRole
from core.permissions import is_admin, user_role

from .main import main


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
        if not is_admin(request.user) and user_role(request.user) != UserRole.PI:
            raise PermissionDenied("Only administrators and PIs can run HYE analysis.")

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
