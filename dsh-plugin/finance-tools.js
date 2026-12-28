import { readContract } from "./index.js";

const { tools } = readContract("finance_tools");
const { tools: metadata } = readContract("seat_rosters");

// Finance CLI commands take --spec except for these legacy positional adapters
// and the parameterless reads. Keep CLI syntax out of the model-facing schema.
function argumentsFor(name, command, parameters) {
  if (name === "detail_propose") {
    return input => [command, "--detail", input.detail_id, "--mapping", JSON.stringify(input.mapping)];
  }
  if (name === "collection_run_read") return input => [command, "--run", input.run_id];
  if (name === "dashboard_read") return () => [command, "--spec", "{}"];
  if (!Object.hasOwn(parameters.properties, "spec")) return () => [command];
  return ({ spec }) => [command, "--spec", JSON.stringify(spec)];
}

export const FINANCE_TOOLS = Object.fromEntries(Object.entries(tools).map(([name, spec]) => {
  const { kind, command } = metadata[name];
  return [name, { ...spec, kind, argv: argumentsFor(name, command, spec.parameters) }];
}));
