import json
import os
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from core.agents.runtime import capture_runtime_metadata, write_runtime_manifest
from core.processing.adapters import render_adapter_plan
from core.processing.diann import diann_effective_settings
from core.processing.registry import resolve_pipeline_parameters


@dataclass(frozen=True)
class PreparedJobExecution:
    command: list[str]
    env: dict[str, str]
    working_dir: Path
    results_dir: Path
    log_path: Path
    protein_table_path: Path | None
    peptide_table_path: Path | None
    stats_json_path: Path | None
    delimiter: str | None
    derivative_files: list[dict]
    artifact_files: list[dict]
    postprocess: str
    parameters: dict
    runtime_manifest_path: Path
    runtime_metadata: dict


def prepare_job_execution(job_payload: dict, *, results_root: Path) -> PreparedJobExecution:
    pipeline = job_payload.get("pipeline") or {}
    job_metadata = job_payload.get("metadata") or {}
    raw_file = job_payload.get("raw_file") or {}
    run = job_payload.get("run") or {}
    parameters = pipeline.get("parameters") or {}
    if job_metadata.get("job_kind") == "experiment_rollup":
        parameters = {**parameters, "input_files": list(job_metadata.get("input_files") or [])}
    elif (
        job_metadata.get("analysis_batch_id")
        and job_metadata.get("job_kind") == "sample"
        and not job_metadata.get("diann_library_builder")
        and not parameters.get("library")
    ):
        parameters = {**parameters, "generate_speclib": False, "fasta_search": True, "out_library": ""}
        tags = dict(parameters.get("tags") or {})
        experimental = dict(tags.get("experimental") or {})
        experimental.update({"generate_speclib": False, "fasta_search": True, "out_library": ""})
        tags["experimental"] = experimental
        parameters["tags"] = tags
    shared_library_path = str(job_metadata.get("diann_library_path") or "").strip()
    if shared_library_path:
        parameters = {
            **parameters,
            "library": shared_library_path,
            "generate_speclib": False,
            "fasta_search": False,
            "out_library": "",
        }
        tags = dict(parameters.get("tags") or {})
        experimental = dict(tags.get("experimental") or {})
        experimental.update({
            "library": shared_library_path,
            "generate_speclib": False,
            "fasta_search": False,
            "out_library": "",
        })
        tags["experimental"] = experimental
        parameters["tags"] = tags
    experiment_metadata = run.get("experiment_metadata") or {}
    project_metadata = run.get("project_metadata") or {}
    diann_metadata = experiment_metadata.get("diann") or {}
    project_diann_metadata = project_metadata.get("diann") or {}
    policy = parameters.get("speclib_policy") or {}
    build_runs = int(policy.get("build_runs") or 0)
    position = run.get("worklist_position")
    preferred_library = str(diann_metadata.get("preferred_speclib_path") or project_diann_metadata.get("preferred_speclib_path") or "")
    if parameters.get("generate_speclib") and build_runs and position and int(position) > build_runs and preferred_library:
        parameters = {**parameters, "generate_speclib": False, "fasta_search": False, "out_library": ""}
        parameters = {**parameters, "library_source": "preferred_speclib_path"}
    if not parameters.get("library") and not parameters.get("generate_speclib"):
        library_source = str(parameters.get("library_source") or "").strip()
        if library_source == "preferred_speclib_path":
            preferred_speclib_path = str(
                diann_metadata.get("preferred_speclib_path") or project_diann_metadata.get("preferred_speclib_path") or ""
            ).strip()
            if not preferred_speclib_path:
                raise ValueError(
                    "DIA-NN pipeline requested preferred speclib reuse, but the experiment has no generated speclib yet."
                )
            parameters = {**parameters, "library": preferred_speclib_path}
    parameters = resolve_pipeline_parameters(
        parameters,
        engine=parameters.get("required_engine") or parameters.get("adapter") or "",
    )
    if str(parameters.get("adapter") or parameters.get("required_engine") or "").strip().lower() in {"diann", "dia-nn"}:
        analysis_settings = parameters.get("settings") if isinstance(parameters.get("settings"), dict) else parameters
        temp_path = str(diann_effective_settings(analysis_settings).get("temp") or parameters.get("temp") or "").strip()
        if temp_path:
            Path(temp_path).expanduser().mkdir(parents=True, exist_ok=True)
    if (
        os.environ.get("MSCONNECT_DIANN_RUNTIME", "").strip().lower() == "host"
        and str(parameters.get("adapter") or parameters.get("required_engine") or "").strip().lower() in {"diann", "dia-nn"}
        and str(parameters.get("execution_mode") or "").strip().lower() == "nextflow"
    ):
        workflow = Path(
            os.environ.get("MSCONNECT_DIANN_NEXTFLOW_WORKFLOW")
            or Path(__file__).resolve().parents[2] / "nextflow" / "diann" / "main.nf"
        ).resolve()
        helper = Path(__file__).resolve().parents[1] / "processing" / "diann_search.py"
        parameters = {
            **parameters,
            "nextflow_workflow": str(workflow),
            "nextflow_config": str(workflow.with_name("nextflow.config")),
            "nextflow_version_catalog": os.environ.get("MSCONNECT_DIANN_VERSION_CATALOG")
            or parameters.get("nextflow_version_catalog", ""),
            "nextflow_profile": "local",
            "cli_script": str(helper),
        }
    raw_file_path = _select_input_path(raw_file=raw_file, parameters=parameters)
    results_dir = (results_root / "jobs" / str(job_payload["id"])).resolve()
    results_dir.mkdir(parents=True, exist_ok=True)
    log_path = (results_dir / "process.log").resolve()

    placeholders = {
        "job_id": str(job_payload["id"]),
        "raw_file_path": raw_file_path,
        "results_dir": str(results_dir),
        "run_name": str(run.get("name") or ""),
    }

    adapter = parameters.get("adapter")
    derivative_files = []
    files_to_write = {}
    if str(parameters.get("execution_mode") or "").lower() == "nextflow":
        workflow = str(parameters.get("nextflow_workflow") or "").strip()
        version = str(parameters.get("diann_version") or "").strip()
        if not workflow or not version:
            raise ValueError("Nextflow DIA-NN pipelines require nextflow_workflow and diann_version.")
        input_paths = parameters.get("input_files") or [raw_file_path]
        input_paths = [str(path) for path in input_paths if str(path).strip()]
        if not input_paths:
            raise ValueError("Nextflow DIA-NN jobs require at least one input file.")
        command = [
            str(parameters.get("nextflow_executable") or "nextflow"), "run", workflow,
            "-c", str(parameters.get("nextflow_config") or ""),
            "-profile", str(parameters.get("nextflow_profile") or "local"),
            "--diann_version", version,
            "--inputs_json", json.dumps(input_paths, separators=(",", ":")),
            "--job_id", str(job_payload["id"]),
            "--diann_options_json", json.dumps(parameters.get("options") or [], separators=(",", ":")),
            "--results_dir", str(results_dir),
        ]
        if not command[command.index("-c") + 1]:
            command[command.index("-c") : command.index("-c") + 2] = []
        if parameters.get("nextflow_version_catalog"):
            command.extend(["--version_catalog", str(parameters["nextflow_version_catalog"])])
        for key in ("fasta", "library", "cli_script"):
            value = parameters.get(key)
            if value:
                command.extend([f"--{key}", _substitute_string(str(value), placeholders, field_name=key)])
        analysis_settings = parameters.get("settings") if isinstance(parameters.get("settings"), dict) else {}
        analysis_settings = analysis_settings or parameters
        tags = analysis_settings.get("tags") or {}
        performance = tags.get("performance") or {}
        experimental = tags.get("experimental") or {}
        default_threads = min(2, max(1, os.cpu_count() or 1))
        threads = int(performance.get("threads") or experimental.get("threads") or parameters.get("threads") or default_threads)
        command.extend(["--threads", str(max(1, threads))])
        if job_metadata.get("diann_library_builder") or parameters.get("generate_speclib"):
            command.append("--generate_speclib")
        command.extend(str(value) for value in (parameters.get("nextflow_args") or []))
        result_files = parameters.get("result_files") or {}
        artifact_files = [
            {"artifact_type": "diann_report", "path": str(results_dir / "report.parquet"), "format": "parquet"},
            {"artifact_type": "other", "path": str(results_dir / "diann.log"), "format": "log"},
            {"artifact_type": "other", "path": str(results_dir / "diann-workflow-manifest.json"), "format": "json", "metadata": {"role": "diann_workflow_manifest"}},
            *list(parameters.get("artifact_files") or []),
        ]
        if parameters.get("generate_speclib") and parameters.get("fasta") and not parameters.get("library"):
            artifact_files.append({
                "artifact_type": "other",
                "path": str(results_dir / "search-library.predicted.speclib"),
                "format": "speclib",
                "metadata": {"role": "diann_speclib"},
            })
    elif adapter:
        adapter_plan = render_adapter_plan(
            adapter=str(adapter),
            parameters=parameters,
            placeholders=placeholders,
            results_dir=results_dir,
        )
        command = adapter_plan.command
        result_files = adapter_plan.result_files
        derivative_files = adapter_plan.derivative_files
        artifact_files = adapter_plan.artifact_files
        files_to_write = adapter_plan.files_to_write
    else:
        command_template = parameters.get("command")
        if not isinstance(command_template, list) or not command_template or not all(
            isinstance(item, str) and item for item in command_template
        ):
            raise ValueError("Processing pipeline parameters.command must be a non-empty string array.")
        command = [_substitute_string(item, placeholders, field_name="command") for item in command_template]
        result_files = parameters.get("result_files") or {}
        artifact_files = list(parameters.get("artifact_files") or [])

    if str(adapter).lower() in {"diann", "dia-nn"} and "--temp" in command:
        Path(command[command.index("--temp") + 1]).mkdir(parents=True, exist_ok=True)

    for path, contents in files_to_write.items():
        target = Path(path).resolve()
        if not target.is_relative_to(results_dir):
            raise ValueError("Adapter generated files must stay under the job results directory.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(contents, encoding="utf-8")

    env = os.environ.copy()
    for key, value in (parameters.get("env") or {}).items():
        env[str(key)] = _substitute_string(str(value), placeholders, field_name=f"env.{key}")
    if str(parameters.get("execution_mode") or "").lower() == "nextflow":
        attempt = int(job_payload.get("attempt_count") or 1)
        configured_work_root = Path(
            env.get("NXF_WORK_DIR") or "/mnt/c/MSConnect2/.nextflow-work"
        ).expanduser()
        env["NXF_WORK_DIR"] = str(configured_work_root / f"msconnect-job-{job_payload['id']}" / f"attempt-{attempt}")
        Path(env["NXF_WORK_DIR"]).expanduser().mkdir(parents=True, exist_ok=True)

    working_dir_value = parameters.get("working_dir")
    working_dir = _resolve_working_dir(working_dir_value, results_dir=results_dir, placeholders=placeholders)

    protein_table_path = _resolve_relative_artifact(result_files.get("protein_table"), results_dir=results_dir)
    peptide_table_path = _resolve_relative_artifact(result_files.get("peptide_table"), results_dir=results_dir)
    stats_json_path = _resolve_relative_artifact(result_files.get("stats_json"), results_dir=results_dir)
    delimiter = result_files.get("delimiter")
    if delimiter is not None and not isinstance(delimiter, str):
        raise ValueError("Processing pipeline parameters.result_files.delimiter must be a string when provided.")
    resolved_artifact_files = _resolve_declared_artifacts(artifact_files, results_dir=results_dir, placeholders=placeholders)
    resolved_derivative_files = [
        {**derivative, "path": str(Path(str(derivative.get("path") or "")).resolve())}
        for derivative in derivative_files
    ]
    output_paths = {
        "result_files": {
            key: str(path.resolve())
            for key, path in {
                "protein_table": protein_table_path,
                "peptide_table": peptide_table_path,
                "stats_json": stats_json_path,
            }.items()
            if path is not None
        },
        "artifact_files": [item["path"] for item in resolved_artifact_files],
        "derivative_files": [item["path"] for item in resolved_derivative_files],
    }

    runtime_manifest_path = (results_dir / "runtime-manifest.json").resolve()
    shared_roots = {
        "raw_file_storage_root": getattr(settings, "RAW_FILE_STORAGE_ROOT", ""),
        "results_root": str(results_root),
        "processor_shared_storage_root": getattr(settings, "PROCESSOR_SHARED_STORAGE_ROOT", ""),
    }
    runtime_metadata = capture_runtime_metadata(
        command=command,
        env=env,
        working_dir=working_dir,
        results_dir=results_dir,
        raw_file_path=placeholders["raw_file_path"],
        parameters=parameters,
        shared_roots=shared_roots,
        output_paths=output_paths,
    )
    write_runtime_manifest(runtime_manifest_path, runtime_metadata)

    return PreparedJobExecution(
        command=command,
        env=env,
        working_dir=working_dir,
        results_dir=results_dir,
        log_path=log_path,
        protein_table_path=protein_table_path,
        peptide_table_path=peptide_table_path,
        stats_json_path=stats_json_path,
        delimiter=delimiter,
        derivative_files=derivative_files,
        artifact_files=[
            *resolved_artifact_files,
            {
                "artifact_type": "other",
                "path": str(runtime_manifest_path),
                "format": "json",
                "metadata": {"role": "runtime_manifest"},
            },
        ],
        postprocess=str(parameters.get("postprocess") or ""),
        parameters=parameters,
        runtime_manifest_path=runtime_manifest_path,
        runtime_metadata=runtime_metadata,
    )


def _select_input_path(*, raw_file: dict, parameters: dict) -> str:
    raw_path = str(raw_file.get("storage_path") or "")
    if not raw_path:
        return ""

    # Keep the uploaded acquisition as DIA-NN's input. DIA-NN 2.7 supports
    # Thermo RAW and Bruker .d directly, so an optional derivative must not
    # silently change the pipeline into a conversion-first workflow.
    return raw_path


def _substitute_string(value: str, placeholders: dict[str, str], *, field_name: str) -> str:
    try:
        return value.format(**placeholders)
    except KeyError as exc:
        raise ValueError(f"Unknown placeholder {exc.args[0]!r} in {field_name}.") from exc


def _resolve_working_dir(value, *, results_dir: Path, placeholders: dict[str, str]) -> Path:
    if not value:
        return results_dir
    if not isinstance(value, str):
        raise ValueError("Processing pipeline parameters.working_dir must be a string when provided.")

    substituted = _substitute_string(value, placeholders, field_name="working_dir")
    candidate = Path(substituted)
    if not candidate.is_absolute():
        candidate = (results_dir / candidate).resolve()
    else:
        candidate = candidate.resolve()
    candidate.mkdir(parents=True, exist_ok=True)
    return candidate


def _resolve_relative_artifact(value, *, results_dir: Path) -> Path | None:
    if not value:
        return None
    if not isinstance(value, str):
        raise ValueError("Processing pipeline result file paths must be strings.")

    candidate = (results_dir / value).resolve()
    if not candidate.is_relative_to(results_dir):
        raise ValueError("Processing pipeline result file paths must stay under the job results directory.")
    return candidate


def _resolve_declared_artifacts(values, *, results_dir: Path, placeholders: dict[str, str]) -> list[dict]:
    if not values:
        return []
    if not isinstance(values, list):
        raise ValueError("Processing pipeline artifact_files must be a list.")
    resolved = []
    for index, item in enumerate(values, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Processing pipeline artifact_files[{index}] must be an object.")
        path_value = item.get("path")
        if not path_value:
            raise ValueError(f"Processing pipeline artifact_files[{index}] is missing path.")
        substituted_path = _substitute_string(str(path_value), placeholders, field_name=f"artifact_files[{index}].path")
        candidate = Path(substituted_path)
        if not candidate.is_absolute():
            candidate = (results_dir / candidate).resolve()
        else:
            candidate = candidate.resolve()
        if not candidate.is_relative_to(results_dir):
            raise ValueError("Processing pipeline artifact files must stay under the job results directory.")
        resolved.append({**item, "path": str(candidate)})
    return resolved
