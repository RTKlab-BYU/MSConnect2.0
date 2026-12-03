export const FINDINGS_WORKFLOW_COMMANDS = [
  "/plugin marketplace add mriffle/findings-ai-collab-workflow",
  "/plugin install findings-workflow@findings-workflow",
  "/findings-workflow:init",
  "/findings-workflow:setup-env",
  "/findings-workflow:stage0-science",
  "/findings-workflow:stage1-metadata",
  "/findings-workflow:stage2-data",
  "/findings-workflow:stage3-loaders",
  "/findings-workflow:stage4-explore",
  "/findings-workflow:stage5-validate <finding-id>",
  "/findings-workflow:stage6-report research",
  "/findings-workflow:status",
] as const;
