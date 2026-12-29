import { readFileSync } from "node:fs";
import { invokeFoundry, toolDefinition, readContract, seatTools } from "./index.js";
import { workflowModelResult } from "./model-result.js";
import { createAnalysisRuntime } from "./analysis-runtime.js";
import { createCompletionRuntime } from "./completion-runtime.js";
import { installFinalDeliveryRuntime } from "./final-delivery-runtime.js";
import { hideDeveloperSections } from "./seat-prompt.js";
import { FINANCE_TOOLS } from "./finance-tools.js";

export const FINANCE_SHORTCUTS = readContract("shortcuts").shortcuts;
const PROFILE = JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf8"))
  .dsh.foundry.profiles.analysis;
const { tools, builtins } = readContract("analysis_tools");
const { tools: metadata } = readContract("seat_rosters");
const declared = seatTools("analysis").filter(name => !Object.hasOwn(builtins, name));
const json = JSON.stringify;
const analysisArgs = {
  "method-resource": (input) => ["method-resource", "--skill", input.skill, "--resource", input.resource],
  "analysis-state": () => ["analysis-state"],
  "analysis-refresh": () => ["analysis-refresh"],
  "dataset-add": (input) => ["dataset-add", "--path", input.path, "--name", input.name, "--meta", json(input.meta ?? {})],
  "dataset-read": (input) => ["dataset-read", "--dataset", input.dataset],
  "dataset-display-rename": (input) => ["dataset-display-rename", "--dataset", input.dataset, "--name", input.name],
  "analysis-save": (input) => ["analysis-save", "--spec", json(input.spec)],
  "analysis-run": (input) => ["analysis-run", "--analysis", input.analysis],
  "analysis-script": (input) => ["analysis-script", "--spec", json(input.spec)],
  "analysis-script-start": (input) => ["analysis-script-start", "--spec", json(input.spec)],
  "analysis-jobs": () => ["analysis-job-list"],
  "analysis-job-output": (input) => ["analysis-job-show", "--job", input.job],
  "analysis-draft": (input) => ["analysis-draft", "--spec", json(input.spec)],
  "analysis-export": (input) => ["analysis-export", "--draft", input.draft, "--format", input.format, ...(input.mode === undefined ? [] : ["--mode", input.mode])],
  "analysis-method-save": (input) => ["analysis-method-save", "--analysis", input.analysis, "--name", input.name],
  "analysis-method-apply": (input) => [
    "analysis-method-apply", "--method", input.method, "--bindings", json(input.bindings),
    ...(input.parameters === undefined ? [] : ["--parameters", json(input.parameters)]),
    ...(input.question === undefined ? [] : ["--question", input.question]),
  ],
};
const SPECS = { ...FINANCE_TOOLS };
for (const [name, spec] of Object.entries(tools)) {
  const { kind, runtime } = metadata[name];
  if (!runtime && !analysisArgs[name]) throw new Error("missing foundry argument adapter: " + name);
  SPECS[name] = { ...spec, kind, runtime, argv: analysisArgs[name] };
}

export const name = "finance-skill-foundry-analysis";
export const inject = ["tools", "subagents", "agents"];

function runtimeParts(runtime) {
  return typeof runtime === "function" ? { analysis: runtime } : (runtime ?? {});
}

function foundryArgs(tool, input) {
  const args = SPECS[tool].argv(input);
  if (tool !== "save_explanation_draft" || !input?._completion_operation) return args;
  if (!input?._completion_call_id) throw new Error("save_explanation_draft completion call id is required");
  const [command, ...rest] = args;
  return [
    command,
    "--completion-operation", String(input._completion_operation),
    "--completion-call-id", String(input._completion_call_id),
    ...rest,
  ];
}

export function definitions(runtime, invoke = invokeFoundry) {
  if (JSON.stringify(declared) !== JSON.stringify(PROFILE.tools)
      || JSON.stringify(allowlist()) !== JSON.stringify([...PROFILE.tools, ...PROFILE.harnessTools])
      || JSON.stringify(seatTools("childTools")) !== JSON.stringify(PROFILE.childTools)
      || !declared.length || declared.length !== Object.keys(SPECS).length
      || declared.some((tool) => !Object.hasOwn(SPECS, tool))) {
    throw new Error("analysis tool metadata drifted from package.json");
  }
  const parts = runtimeParts(runtime);
  return declared.map((tool) => {
    const run = (input, exec) => SPECS[tool].runtime
      ? (parts.analysis ? parts.analysis(tool, input, exec) : Promise.reject(new Error("analysis runtime is unavailable")))
      : invoke(foundryArgs(tool, input), exec);
    return toolDefinition(tool, {
      ...SPECS[tool], requireSession: true,
      modelText: (raw) => workflowModelResult(tool, raw),
      execute: (input, exec) => parts.completion
        ? parts.completion(tool, input, exec, run)
        : run(input, exec),
    });
  });
}

export function allowlist() {
  return seatTools("analysis");
}

export function apply(ctx) {
  installFinalDeliveryRuntime(ctx);
  const runtime = {
    analysis: createAnalysisRuntime(ctx, seatTools("childTools")),
    completion: createCompletionRuntime(ctx),
  };
  for (const definition of definitions(runtime)) ctx.tools.register(definition);
  // Restrictions filter inherited tools for actual sessions as well as the
  // standing preset. An empty allowlist would hide this preset's own tools
  // after an agent joins it, so deny the current GLOBAL layer explicitly.
  const denied = ctx.tools.schemas().map((tool) => tool.name).filter((tool) => tool !== "run_code");
  if (denied.length) ctx.tools.restrict({ deny: denied });
  const allowed = new Set([...allowlist(), "report"]);
  // Keep late registrations from acquiring execution authority in a live task.
  ctx.tools.guard((exec) => allowed.has(exec.name)
    ? runtime.completion.refusalAfterHalt(exec)
    : `analysis cannot execute ${exec.name}`);
  hideDeveloperSections(ctx);
}
