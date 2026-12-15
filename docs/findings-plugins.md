# Findings AI plugins

MSConnect vendors the Findings Workflow packages for Claude Code and Codex under `plugins/`:

- [Claude Code plugin and install guide](../plugins/findings-claude/README.md)
- [Codex plugin and install guide](../plugins/findings-codex/README.md)
- [Shared workflow guidance](../plugins/shared/README.md)

The Claude package is based on Michael Riffle's `findings-ai-collab-workflow`; the Codex package is its Codex adaptation. Both retain the upstream Apache-2.0 license and attribution in their package folders.

The repository-level Claude marketplace is `.claude-plugin/marketplace.json`. The Codex local marketplace catalog is `plugins/marketplace.json`. Add the matching local marketplace to the corresponding client, then launch that client from the selected study workspace. Plugin installation does not choose an experiment path; the user's selected study folder and its project instructions provide that context.

Signing in authenticates the client. It does not install a plugin, set a working directory, or make direct model API calls run a local plugin. MSConnect does not currently install or launch either client automatically.
