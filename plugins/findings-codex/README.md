# Findings Workflow for Codex

This is the Codex package for the Findings Workflow. It guides a scientific study from study design through data verification, analysis, findings, independent validation, and reporting. The package includes its Codex manifest, skills, hook, project-instructions template, and runtime resources.

Adapted from Michael Riffle's upstream `mriffle/findings-ai-collab-workflow`; upstream material is licensed under Apache-2.0. See the adjacent [`LICENSE`](LICENSE).

## Install and enable the local plugin

1. Add the local marketplace catalog (replace the path with this repository's absolute path):

   ```sh
   codex plugin marketplace add /path/to/msconnect2/plugins
   ```

2. In Codex's Plugins Directory, choose the `Findings Workflow Local` marketplace and install **Findings Workflow**. The catalog at [`plugins/marketplace.json`](../marketplace.json) points to `plugins/findings-codex/`.
3. In the selected study project, create or edit `.codex/config.toml` to enable this plugin for that project:

   ```toml
   [plugins."findings-workflow@findings-local"]
   enabled = true
   ```

4. Launch Codex from the study project folder. Put experiment matrices and metadata in that project's `data/` folder. Invoke `$findings-init` to scaffold the study, or `$findings-status` if it is already initialized.

The init skill creates the project structure, initializes the findings graph and workflow state, and writes `AGENTS.md` from [the project template](templates/project-AGENTS.md). It keeps existing files and reports which files it skipped.

The marketplace path installs the plugin package; it does not select the study project folder for you. The `.codex/config.toml` entry enables it only for the selected project. To disable it there, set `enabled = false` or remove that table; uninstalling the plugin is a separate action in the Plugins Directory.

Signing in to an AI service does not install or enable this plugin, change the working directory, or select experiment files. API calls go directly to an API endpoint and do not launch the Codex client or run this plugin. Installation, project selection, and data placement are explicit setup steps.

## Workflow skills

Invoke the matching skill when you want to enter a stage:

| Skill | Purpose |
|---|---|
| `$findings-init` | Initialize a study project. |
| `$findings-setup-env` | Set up the project-local Python environment. |
| `$findings-stage0-science` | Capture the study question and design. |
| `$findings-stage1-metadata` | Understand and validate metadata. |
| `$findings-stage2-data` | Characterize the data matrix and preprocessing. |
| `$findings-stage3-loaders` | Verify loaders, sample pairing, and QC; pass the integrity gate. |
| `$findings-stage4-explore` | Explore data and record candidate findings. |
| `$findings-stage5-validate` | Independently validate a finding; include its id in the request. |
| `$findings-stage6-report` | Compile a report from selected findings. |
| `$findings-status` | Show workflow progress and findings status. |

The package also exposes specialist guidance skills such as `$findings-statistician`, `$findings-verifier`, `$findings-figure-generator`, `$findings-findings-manager`, and `$findings-report-reviewer`. Use them for the matching bounded task. These are reusable role instructions; Codex does not run them in isolated subagent sessions.

## Enforcement and platform notes

The Codex plugin includes a pre-tool hook that blocks obvious Bash writes under `data/` in initialized projects. It is a best-effort guard for shell commands. The Claude Code package has additional Write/Edit hooks for finding invariants and promoted-script checks; those event-specific guards are not enabled by this Codex hook configuration. In Codex, follow the stage preconditions and finding/statistical review skills for those checks.

The plugin reuses the repository's conventions, templates, Python analysis code, and research/figure/statistical skills. Some platform behaviors differ: Codex workflow entry points are skills rather than slash commands, and the Codex package supplies project instructions as `AGENTS.md`.

## Updating

Refresh the local marketplace source with `codex plugin marketplace upgrade findings-local` and update or reinstall the plugin from the Plugins Directory. Workflow projects record the engine version in `findings/manifest.md`; update between studies or at a stage boundary so provenance stays clear.
