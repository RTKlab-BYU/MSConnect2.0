# Codex skills

The `findings-*` directories contain the Codex stage entry points and specialist role guidance. Existing shared skills for statistics, figures, research, and report writing are bundled alongside them. Specialist role skills run in the active Codex conversation and **do not provide isolated agents**.

The `findings-verifier` skill requires a fresh Codex conversation with an answer-stripped task; same-context re-analysis is not described as blinded validation. The Codex hook is limited to best-effort detection of obvious Bash writes under `data/`; Claude's finding-write and promotion hooks are not enabled here.
