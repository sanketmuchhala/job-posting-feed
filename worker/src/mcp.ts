// Stateless MCP over Streamable HTTP. Every POST is self-contained: no session, no server-sent stream, no
// state between requests, so any isolate anywhere can answer and nothing needs Durable Objects.
//   POST /mcp      one JSON-RPC message -> application/json response (notifications -> 202)
//   GET/DELETE     405: there is no stream to open and no session to end
// Protocol versions: 2026-07-28 and 2025-11-25 (negotiated in initialize; requests without initialize are
// served too, since a stateless server cannot know whether one happened).
import { CORS, type Env, json, options } from "./index";
import { callTool, listTools, ToolError } from "./tools";

export const PROTOCOL_VERSIONS = ["2026-07-28", "2025-11-25"];
export const LATEST = PROTOCOL_VERSIONS[0];
export const SERVER_INFO = { name: "dev.jobsboard/jobs", title: "jobsboard.dev", version: "1.0.0" };
export const TOOLS_TTL_MS = 3_600_000;
const MAX_BODY = 64 * 1024;
const INSTRUCTIONS = "Live technology jobs from employers' own public ATS boards, refreshed hourly. Use " +
  "list_fresh_jobs for new openings, search_jobs to filter, get_job for one role's description and apply URL, " +
  "get_company_ghost_stats for an employer's observed posting patterns. Apply links go straight to the employer. " +
  "Days open and repost counts are observations of public snapshots, not statements about employer intent.";

interface RpcRequest {
  jsonrpc: "2.0";
  id?: string | number | null;
  method: string;
  params?: Record<string, unknown>;
}

function rpcError(id: RpcRequest["id"], code: number, message: string, status = 200, version?: string): Response {
  return json({ jsonrpc: "2.0", id: id ?? null, error: { code, message } }, status,
    version ? { "mcp-protocol-version": version } : {});
}

function negotiate(requested: unknown): string {
  return typeof requested === "string" && PROTOCOL_VERSIONS.includes(requested) ? requested : LATEST;
}

export async function handleMcp(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
  if (request.method === "GET" || request.method === "DELETE") {
    return new Response("This MCP server is stateless: POST JSON-RPC messages to /mcp.", {
      status: 405, headers: { ...CORS, allow: "POST, OPTIONS", "content-type": "text/plain; charset=utf-8" },
    });
  }
  if (request.method !== "POST") return rpcError(null, -32600, "use POST", 405);

  const headerVersion = request.headers.get("mcp-protocol-version");
  if (headerVersion && !PROTOCOL_VERSIONS.includes(headerVersion)) {
    return rpcError(null, -32600, `unsupported MCP-Protocol-Version ${headerVersion}; supported: ` +
      PROTOCOL_VERSIONS.join(", "), 400);
  }
  const ctype = request.headers.get("content-type") || "";
  if (!ctype.includes("application/json")) return rpcError(null, -32700, "content-type must be application/json", 415);
  const text = await request.text();
  if (text.length > MAX_BODY) return rpcError(null, -32600, "request too large", 413);

  let msg: RpcRequest;
  try {
    msg = JSON.parse(text);
  } catch {
    return rpcError(null, -32700, "parse error");
  }
  if (Array.isArray(msg)) return rpcError(null, -32600, "batches are not supported; send one message per request");
  if (!msg || msg.jsonrpc !== "2.0" || typeof msg.method !== "string") {
    return rpcError(msg?.id, -32600, "invalid JSON-RPC 2.0 request");
  }

  // Mcp-Method / Mcp-Name let proxies route and cache without parsing bodies; they must agree with the body.
  const hMethod = request.headers.get("mcp-method");
  const hName = request.headers.get("mcp-name");
  if (hMethod && hMethod !== msg.method) return rpcError(msg.id, -32600, "Mcp-Method header does not match the body", 400);
  if (hName && msg.method === "tools/call" && hName !== msg.params?.name) {
    return rpcError(msg.id, -32600, "Mcp-Name header does not match params.name", 400);
  }

  const isNotification = msg.id === undefined;
  if (isNotification) return new Response(null, { status: 202, headers: CORS });

  const version = msg.method === "initialize" ? negotiate(msg.params?.protocolVersion) : headerVersion || LATEST;
  const ok = (result: unknown, extra: Record<string, string> = {}) =>
    json({ jsonrpc: "2.0", id: msg.id, result }, 200, { "mcp-protocol-version": version, ...extra });

  switch (msg.method) {
    case "initialize":
      return ok({ protocolVersion: version, capabilities: { tools: { listChanged: false } },
        serverInfo: SERVER_INFO, instructions: INSTRUCTIONS });
    case "ping":
      return ok({});
    case "tools/list":
      return ok({ tools: listTools(), ttlMs: TOOLS_TTL_MS }, { "cache-control": "public, max-age=3600" });
    case "tools/call": {
      const name = msg.params?.name;
      if (typeof name !== "string") return rpcError(msg.id, -32602, "params.name is required", 200, version);
      try {
        return ok(await callTool(name, msg.params?.arguments, options(env, ctx)));
      } catch (err) {
        if (err instanceof ToolError) {
          if (err.message.startsWith("unknown tool")) return rpcError(msg.id, -32602, err.message, 200, version);
          return ok({ content: [{ type: "text", text: err.message }], isError: true });
        }
        throw err;
      }
    }
    case "resources/list":
      return ok({ resources: [] });
    case "prompts/list":
      return ok({ prompts: [] });
    default:
      return rpcError(msg.id, -32601, `method not found: ${msg.method}`, 200, version);
  }
}
