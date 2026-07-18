import type {
  ExtensionAPI,
  ExtensionCommandContext,
  ExtensionContext,
} from "@oh-my-pi/pi-coding-agent";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const extensionRoot = dirname(fileURLToPath(import.meta.url));
const scriptPath = join(extensionRoot, "scripts", "specctl.py");
const skillPath = join(extensionRoot, "SKILL.md");
const defaultAgent = "task";
const reviewAgent = "reviewer";

const extensionGlobalState = globalThis as typeof globalThis & {
  __omp_develop_from_spec_owner?: string;
};

const MODEL_SELECTION_ENTRY = "develop-from-spec-model-selection";
const CR_AGENT_SELECTION_ENTRY = "develop-from-spec-cr-agent-selection";
const CR_AGENT_OPTIONS = [
  { label: reviewAgent, description: "Read-only code review agent" },
  { label: "scout", description: "Read-only repository investigation agent" },
  { label: "librarian", description: "Read-only library and API research agent" },
];
let activationModel: string | undefined;
let activationCRAgent: string | undefined;

type ModelReference = {
  provider: string;
  id: string;
};

type Selection = {
  agent: string;
  crAgent: string;
  model?: string;
};

type ParsedWorkflowArgs = {
  action?: string;
  positional: string[];
  agent?: string;
  crAgent?: string;
  model?: string;
  developer?: string;
  title?: string;
  compact: boolean;
};

type CommandResult = {
  ok: boolean;
  output: string;
  code: number;
};

function nonEmpty(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  const result = value.trim();
  return result.length > 0 ? result : undefined;
}

function flagString(pi: ExtensionAPI, name: string): string | undefined {
  return nonEmpty(pi.getFlag(name));
}

function tokenize(input: string): string[] {
  const tokens: string[] = [];
  let current = "";
  let quote: "'" | '"' | undefined;
  let escaped = false;

  const push = () => {
    if (current.length > 0) tokens.push(current);
    current = "";
  };

  for (const character of input.trim()) {
    if (escaped) {
      current += character;
      escaped = false;
      continue;
    }
    if (character === "\\" && quote !== "'") {
      escaped = true;
      continue;
    }
    if (quote) {
      if (character === quote) quote = undefined;
      else current += character;
      continue;
    }
    if (character === "'" || character === '"') {
      quote = character;
    } else if (/\s/.test(character)) {
      push();
    } else {
      current += character;
    }
  }
  if (escaped) current += "\\";
  push();
  return tokens;
}

function optionValue(token: string, name: string): string | undefined {
  const prefix = `${name}=`;
  return token.startsWith(prefix) ? nonEmpty(token.slice(prefix.length)) : undefined;
}

function parseWorkflowArgs(raw: string): ParsedWorkflowArgs {
  const tokens = tokenize(raw);
  const parsed: ParsedWorkflowArgs = { positional: [], compact: false };
  if (tokens[0] && !tokens[0].startsWith("-")) parsed.action = tokens.shift();

  for (let index = 0; index < tokens.length; index += 1) {
    const token = tokens[index];
    const next = () => nonEmpty(tokens[++index]);
    if (token === "--compact") {
      parsed.compact = true;
      continue;
    }
    const option = [
      ["--agent", "agent"],
      ["--cr-agent", "crAgent"],
      ["--model", "model"],
      ["--developer", "developer"],
      ["--title", "title"],
    ] as const;
    let consumed = false;
    for (const [name, key] of option) {
      const inline = optionValue(token, name);
      if (inline !== undefined) {
        parsed[key] = inline;
        consumed = true;
        break;
      }
      if (token === name) {
        const value = next();
        if (!value) throw new Error(`${name} requires a value`);
        parsed[key] = value;
        consumed = true;
        break;
      }
    }
    if (!consumed) parsed.positional.push(token);
  }
  return parsed;
}

function validateChangeId(changeId: string): string {
  if (!/^[a-z0-9][a-z0-9-]*$/.test(changeId)) {
    throw new Error("change id must use lowercase letters, digits, and hyphens");
  }
  return changeId;
}

type AgentRole = "implementation" | "cr";

function validateAgent(agent: string, role: AgentRole = "implementation"): string {
  const value = nonEmpty(agent);
  if (!value) throw new Error("agent must be a non-empty name (use self for the current session)");
  if (/[\u0000-\u001f\u007f]/.test(value)) throw new Error("agent contains control characters");
  if (role === "implementation" && value === reviewAgent) {
    throw new Error(`agent "${reviewAgent}" is reserved for independent CR; choose an implementation agent or self`);
  }
  if (role === "cr" && value === "self") {
    throw new Error("CR agent must be separate from the implementation session");
  }
  if (value.length > 120) throw new Error("agent name is too long");
  return value;
}


function concreteModelSpec(model: ModelReference | undefined): string | undefined {
  if (!model?.provider || !model.id) return undefined;
  return `${model.provider}/${model.id}`;
}

function selectedModelFromData(value: unknown): string | undefined {
  if (!value || typeof value !== "object" || !("model" in value)) return undefined;
  return nonEmpty(value.model);
}

function storedSessionModel(ctx: ExtensionContext): string | undefined {
  const branch = ctx.sessionManager.getBranch();
  for (let index = branch.length - 1; index >= 0; index -= 1) {
    const entry = branch[index];
    if (entry.type !== "custom" || entry.customType !== MODEL_SELECTION_ENTRY) continue;
    const model = selectedModelFromData(entry.data);
    if (model) return model;
  }
  return undefined;
}
function selectedAgentFromData(value: unknown): string | undefined {
  if (!value || typeof value !== "object" || !("agent" in value)) return undefined;
  return nonEmpty(value.agent);
}

function storedSessionCRAgent(ctx: ExtensionContext): string | undefined {
  const branch = ctx.sessionManager.getBranch();
  for (let index = branch.length - 1; index >= 0; index -= 1) {
    const entry = branch[index];
    if (entry.type !== "custom" || entry.customType !== CR_AGENT_SELECTION_ENTRY) continue;
    const agent = selectedAgentFromData(entry.data);
    if (agent) return agent;
  }
  return undefined;
}

function implementationModelOptions(ctx: ExtensionContext): Array<{ label: string; description: string }> {
  const current = concreteModelSpec(ctx.models.current());
  const seen = new Set<string>();
  const options: Array<{ label: string; description: string }> = [];
  for (const model of ctx.models.list()) {
    const label = concreteModelSpec(model);
    if (!label || seen.has(label)) continue;
    seen.add(label);
    options.push({
      label,
      description: label === current ? "Current session model" : "Configured model",
    });
  }
  return options.sort((left, right) => left.label.localeCompare(right.label));
}

async function applyTaskModel(
  pi: ExtensionAPI,
  ctx: ExtensionContext,
  modelSpec: string | undefined,
): Promise<void> {
  if (!modelSpec) return;
  const model = ctx.models.resolve(modelSpec);
  if (!model) {
    const available = ctx.models.list().map((item) => `${item.provider}/${item.id}`).join(", ");
    throw new Error(`unknown implementation model "${modelSpec}"${available ? `. Available: ${available}` : ""}`);
  }
  const settings = pi.pi.settings;
  const currentOverrides = settings.get("task.agentModelOverrides");
  settings.override("task.agentModelOverrides", { ...currentOverrides, task: modelSpec });
}

async function chooseActivationModel(
  pi: ExtensionAPI,
  ctx: ExtensionContext,
  forcePrompt = false,
): Promise<string | undefined> {
  const configured = flagString(pi, "dfs-model");
  const persisted = forcePrompt ? undefined : storedSessionModel(ctx);
  const options = implementationModelOptions(ctx);
  const current = concreteModelSpec(ctx.models.current());
  const fallback = configured ?? persisted ?? current ?? options[0]?.label;
  if (!fallback) {
    activationModel = undefined;
    ctx.ui.notify("No configured implementation models are available.", "warning");
    return undefined;
  }
  if (!ctx.hasUI || (configured && !forcePrompt) || persisted) {
    activationModel = fallback;
    await applyTaskModel(pi, ctx, activationModel);
    ctx.ui.setStatus("develop-from-spec-model", `model: ${activationModel}`);
    return activationModel;
  }
  const selected = await ctx.ui.select("Choose implementation model", options, {
    initialIndex: Math.max(0, options.findIndex((option) => option.label === fallback)),
    helpText: "Choose the model used by the delegated task implementation agent.",
  });
  activationModel = selected ?? fallback;
  await applyTaskModel(pi, ctx, activationModel);
  pi.appendEntry(MODEL_SELECTION_ENTRY, { model: activationModel });
  ctx.ui.setStatus("develop-from-spec-model", `model: ${activationModel}`);
  ctx.ui.notify(`Implementation model: ${activationModel}`, "info");
  return activationModel;
}

async function chooseActivationCRAgent(
  pi: ExtensionAPI,
  ctx: ExtensionContext,
  forcePrompt = false,
): Promise<string | undefined> {
  const configured = flagString(pi, "dfs-cr-agent");
  const persisted = forcePrompt ? undefined : storedSessionCRAgent(ctx);
  const fallback = validateAgent(
    configured ?? persisted ?? activationCRAgent ?? reviewAgent,
    "cr",
  );
  if (!ctx.hasUI || (configured && !forcePrompt) || persisted) {
    activationCRAgent = fallback;
    ctx.ui.setStatus("develop-from-spec-cr-agent", `agent: ${activationCRAgent}`);
    return activationCRAgent;
  }
  const selected = await ctx.ui.select("Choose CR agent", CR_AGENT_OPTIONS, {
    initialIndex: Math.max(0, CR_AGENT_OPTIONS.findIndex((option) => option.label === fallback)),
    helpText: "Choose the read-only agent that independently reviews the implementation.",
  });
  activationCRAgent = validateAgent(selected ?? fallback, "cr");
  pi.appendEntry(CR_AGENT_SELECTION_ENTRY, { agent: activationCRAgent });
  ctx.ui.setStatus("develop-from-spec-cr-agent", `agent: ${activationCRAgent}`);
  ctx.ui.notify(`CR agent: ${activationCRAgent}`, "info");
  return activationCRAgent;
}

function storedSelection(cwd: string, changeId: string): Partial<Selection> {
  try {
    const path = join(cwd, "docs", "changes", "active", validateChangeId(changeId), "change.json");
    const metadata = JSON.parse(readFileSync(path, "utf8")) as Record<string, unknown>;
    return {
      agent: nonEmpty(metadata.agent),
      crAgent: nonEmpty(metadata.cr_agent),
      model: nonEmpty(metadata.model),
    };
  } catch {
    return {};
  }
}

function resolveSelection(
  pi: ExtensionAPI,
  parsed: Pick<ParsedWorkflowArgs, "agent" | "crAgent" | "model">,
  stored: Partial<Selection> = {},
): Selection {
  return {
    agent: validateAgent(
      parsed.agent ?? flagString(pi, "dfs-agent") ?? stored.agent ?? defaultAgent,
    ),
    crAgent: validateAgent(
      parsed.crAgent ?? flagString(pi, "dfs-cr-agent") ?? stored.crAgent ?? activationCRAgent ?? reviewAgent,
      "cr",
    ),
    model: parsed.model ?? flagString(pi, "dfs-model") ?? stored.model ?? activationModel,
  };
}


async function runSpecctl(
  pi: ExtensionAPI,
  cwd: string,
  args: string[],
  signal?: AbortSignal,
): Promise<CommandResult> {
  if (!existsSync(scriptPath)) {
    return { ok: false, code: 1, output: `missing specctl entrypoint: ${scriptPath}` };
  }
  if (args.some((argument) => argument === "--root" || argument.startsWith("--root="))) {
    return { ok: false, code: 2, output: "specctl root is controlled by the active OMP session" };
  }
  const result = await pi.exec("python", [scriptPath, "--root", cwd, ...args], {
    cwd,
    signal,
  });
  const output = [result.stdout.trim(), result.stderr.trim()].filter(Boolean).join("\n");
  return { ok: result.code === 0 && !result.killed, code: result.code, output };
}

function promptFor(
  selection: Selection,
  request: string,
  changeId?: string,
  resume = false,
): string {
  const delegation =
    selection.agent === "self"
      ? "Implement only in this current session; do not delegate implementation. CR remains a separate reviewer task."
      : `Delegate implementation-only tasks through the OMP task tool using agent \"${selection.agent}\". The implementation agent must not perform CR or issue an approval verdict.`;
  const reviewLine = `After implementation, delegate CR through a separate OMP task call with agent \"${selection.crAgent}\". The reviewer is read-only and independent; it must inspect the requirements, confirmed scope/boundaries, functionality, correctness, tests/evidence, regression, security, concurrency/recovery, and observability/documentation before returning APPROVE or CHANGES_REQUESTED. Persist the latest verdict, coverage, findings, and dispositions in review.md; do not verify until CR is approved.`;
  const modelLine = selection.model
    ? `The delegated implementation agent \"${selection.agent}\" will use model \"${selection.model}\".`
    : "Use the selected task implementation model.";
  return [
    `Use the develop-from-spec workflow at ${skillPath}.`,
    "Follow its discover -> scope -> plan -> execute -> verify -> document -> close gates exactly.",
    resume
      ? `Resume active Change \"${changeId}\" and inspect its persisted status before acting.`
      : changeId
        ? `Work on the newly created Change \"${changeId}\".`
        : "Create or resume a Change only after checking for an active one.",
    `Implementation agent selection: ${selection.agent}. ${delegation}`,
    `CR agent selection: ${selection.crAgent}.`,
    modelLine,
    reviewLine,
    "Scope is a plain-language conversation: present one complete semantic flow, ask exactly one question per turn with context, options, recommendation, and impact, wait for the answer before the next, and never ask the user to edit scope.json. Before each confirmation, run specctl scope view <change-id> and show its Mermaid diagram and tables. Keep the chain REQ -> FLOW/NODE -> BOUNDARY -> TASK -> TEST -> CODE -> WIKI traceable and record only observed evidence.",
    request.trim() || "Begin with repository discovery and report the ordered input-to-consumer chain before planning.",
  ].join("\n\n");
}

function notifyResult(ctx: ExtensionCommandContext, result: CommandResult): void {
  if (!result.output) {
    ctx.ui.notify(result.ok ? "specctl completed" : "specctl failed", result.ok ? "info" : "error");
    return;
  }
  const output = result.output.length > 1200 ? `…${result.output.slice(-1200)}` : result.output;
  ctx.ui.notify(output, result.ok ? "info" : "error");
}

async function handleWorkflowCommand(
  pi: ExtensionAPI,
  raw: string,
  ctx: ExtensionCommandContext,
): Promise<void> {
  const parsed = parseWorkflowArgs(raw);
  const action = parsed.action;

  if (action === "new") {
    const changeId = validateChangeId(parsed.positional[0] ?? "");
    const title = parsed.title ?? parsed.positional.slice(1).join(" ");
    if (!title) throw new Error("new requires --title <title> or a title after the change id");
    const selection = resolveSelection(pi, parsed);
    await applyTaskModel(pi, ctx, selection.model);
    const args = ["change", "new", changeId, "--title", title, "--agent", selection.agent, "--cr-agent", selection.crAgent];
    if (selection.model) args.push("--model", selection.model);
    if (parsed.developer) args.push("--developer", parsed.developer);
    if (parsed.compact) args.push("--compact");
    const result = await runSpecctl(pi, ctx.cwd, args);
    notifyResult(ctx, result);
    if (!result.ok) return;
    pi.sendUserMessage(promptFor(selection, title, changeId));
    return;
  }

  if (action === "resume") {
    const changeId = validateChangeId(parsed.positional[0] ?? "");
    const selection = resolveSelection(pi, parsed, storedSelection(ctx.cwd, changeId));
    await applyTaskModel(pi, ctx, selection.model);
    const args = ["change", "resume", changeId];
    if (parsed.developer) args.push("--developer", parsed.developer);
    const result = await runSpecctl(pi, ctx.cwd, args);
    notifyResult(ctx, result);
    if (!result.ok) return;
    pi.sendUserMessage(promptFor(selection, "Continue from the persisted resume state.", changeId, true));
    return;
  }

  if (action === "status" || action === "doctor" || action === "check") {
    const args = action === "status"
      ? ["change", "status", validateChangeId(parsed.positional[0] ?? "")]
      : [action];
    if (action === "status" && parsed.developer) args.push("--developer", parsed.developer);
    notifyResult(ctx, await runSpecctl(pi, ctx.cwd, args));
    return;
  }

  const selection = resolveSelection(pi, parsed);
  await applyTaskModel(pi, ctx, selection.model);
  const request = [action, ...parsed.positional].filter(Boolean).join(" ");
  pi.sendUserMessage(promptFor(selection, request));
  ctx.ui.notify(`develop-from-spec started with implementation agent ${selection.agent}; CR agent ${selection.crAgent}`, "info");
}

export default function developFromSpec(pi: ExtensionAPI): void {
  const owner = extensionGlobalState.__omp_develop_from_spec_owner;
  if (owner && owner !== extensionRoot) return;
  extensionGlobalState.__omp_develop_from_spec_owner = extensionRoot;
  pi.setLabel("Develop From Spec");
  pi.registerFlag("dfs-agent", {
    type: "string",
    description: "Default OMP task agent for develop-from-spec implementation only; CR uses the reviewer agent",
  });
  pi.registerFlag("dfs-cr-agent", {
    type: "string",
    description: "CR reviewer agent for develop-from-spec (default: reviewer)",
  });
  pi.registerFlag("dfs-model", {
    type: "string",
    description: "Optional model override for develop-from-spec",
  });

  pi.on("session_start", async (_event, ctx) => {
    try {
      await chooseActivationModel(pi, ctx);
      await chooseActivationCRAgent(pi, ctx);
    } catch (error) {
      ctx.ui.notify(
        `Activation selection unavailable; using configured defaults. ${error instanceof Error ? error.message : String(error)}`,
        "warning",
      );
    }
  });

  pi.registerCommand("develop-from-spec-model", {
    description: "Choose the implementation model for develop-from-spec",
    handler: async (_args, ctx) => {
      try {
        await chooseActivationModel(pi, ctx, true);
      } catch (error) {
        ctx.ui.notify(error instanceof Error ? error.message : String(error), "error");
      }
    },
  });

  pi.registerCommand("develop-from-spec-cr-agent", {
    description: "Choose the CR agent for develop-from-spec",
    handler: async (_args, ctx) => {
      try {
        await chooseActivationCRAgent(pi, ctx, true);
      } catch (error) {
        ctx.ui.notify(error instanceof Error ? error.message : String(error), "error");
      }
    },
  });

  pi.registerCommand("develop-from-spec", {
    description: "Start or resume the traceable spec-driven workflow",
    handler: async (args, ctx) => {
      try {
        await handleWorkflowCommand(pi, args, ctx);
      } catch (error) {
        ctx.ui.notify(error instanceof Error ? error.message : String(error), "error");
      }
    },
  });

  pi.registerCommand("specctl", {
    description: "Run the bundled develop-from-spec controller",
    handler: async (args, ctx) => {
      try {
        const tokens = tokenize(args);
        if (tokens.length === 0) throw new Error("usage: /specctl <command> [args...]");
        notifyResult(ctx, await runSpecctl(pi, ctx.cwd, tokens));
      } catch (error) {
        ctx.ui.notify(error instanceof Error ? error.message : String(error), "error");
      }
    },
  });

  const { z } = pi.zod;
  pi.registerTool({
    name: "develop_from_spec",
    label: "Develop From Spec",
    description: "Guide the session through develop-from-spec, or create, resume, or inspect a Change. Use guide without a change_id to start discovery; implementation is delegated explicitly or user-configured, while CR always runs as a separate read-only reviewer task with no provider-specific fallback.",
    approval: "exec",
    parameters: z.object({
      action: z.enum(["guide", "start", "resume", "command"]).default("guide"),
      request: z.string().optional(),
      change_id: z.string().optional(),
      title: z.string().optional(),
      agent: z.string().optional(),
      cr_agent: z.string().optional(),
      model: z.string().optional(),
      developer: z.string().optional(),
      compact: z.boolean().optional(),
      args: z.array(z.string()).optional(),
    }),
    async execute(_id, params, signal, _onUpdate, ctx) {
      if (signal?.aborted) {
        return { content: [{ type: "text", text: "Cancelled" }], details: { cancelled: true } };
      }
      try {
        if (params.action === "command") {
          const args = params.args ?? [];
          if (args.length === 0) throw new Error("command action requires args");
          const result = await runSpecctl(pi, ctx.cwd, args, signal);
          return {
            content: [{ type: "text", text: result.output || (result.ok ? "specctl completed" : "specctl failed") }],
            details: { action: params.action, ...result },
            isError: !result.ok,
          };
        }

        if (params.action === "guide") {
          const selection = resolveSelection(pi, { agent: params.agent, crAgent: params.cr_agent, model: params.model });
          await applyTaskModel(pi, ctx, selection.model);
          const text = promptFor(
            selection,
            params.request ?? "Begin with repository discovery and report the ordered input-to-consumer chain before planning.",
          );
          return {
            content: [{ type: "text", text }],
            details: { action: params.action, selection },
          };
        }

        const rawChangeId = nonEmpty(params.change_id);
        if (!rawChangeId) throw new Error(`${params.action} requires change_id`);
        const changeId = validateChangeId(rawChangeId);
        const parsed = {
          agent: params.agent,
          crAgent: params.cr_agent,
          model: params.model,
          developer: params.developer,
          title: params.title,
          compact: params.compact ?? false,
          positional: [] as string[],
        };
        const selection = resolveSelection(
          pi,
          parsed,
          params.action === "resume" ? storedSelection(ctx.cwd, changeId) : {},
        );
        await applyTaskModel(pi, ctx, selection.model);
        const args = params.action === "resume"
          ? ["change", "resume", changeId]
          : ["change", "new", changeId, "--title", nonEmpty(params.title) ?? "", "--agent", selection.agent, "--cr-agent", selection.crAgent];
        if (params.action === "start" && !nonEmpty(params.title)) {
          throw new Error("start requires title");
        }
        if (selection.model && params.action === "start") args.push("--model", selection.model);
        if (params.developer) args.push("--developer", params.developer);
        if (params.compact && params.action === "start") args.push("--compact");
        const result = await runSpecctl(pi, ctx.cwd, args, signal);
        const next = promptFor(
          selection,
          params.request ?? (params.action === "resume" ? "Continue from the persisted resume state." : params.title ?? ""),
          changeId,
          params.action === "resume",
        );
        const text = [result.output, result.ok ? "Next gated prompt:" : "", result.ok ? next : ""].filter(Boolean).join("\n\n");
        return {
          content: [{ type: "text", text: text || (result.ok ? "specctl completed" : "specctl failed") }],
          details: { action: params.action, changeId, selection, ...result },
          isError: !result.ok,
        };
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        return { content: [{ type: "text", text: message }], details: { error: message }, isError: true };
      }
    },
  });
}
