// jobsboard.dev Worker entry. Bound only to exact paths (wrangler.jsonc):
//   /mcp                 stateless Streamable HTTP MCP server (mcp.ts)
//   /mcp/server-card     the MCP server card as application/json (Pages would serve it as octet-stream)
//   /ai /h1b /remote /fresh /backend   terminal tables / Markdown / browser redirect (cli.ts)
import { loadStaticJson, type LoadOptions } from "./cache";
import { CLI_ROUTES, handleCli } from "./cli";
import { handleMcp } from "./mcp";

export interface Env {
  ORIGIN?: string;
}

export const CORS: Record<string, string> = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
  "access-control-allow-headers":
    "content-type, accept, authorization, mcp-protocol-version, mcp-session-id, mcp-method, mcp-name, last-event-id",
  "access-control-expose-headers": "mcp-protocol-version, mcp-session-id, etag",
  "access-control-max-age": "86400",
};

export function options(env: Env, ctx?: ExecutionContext): LoadOptions {
  return { origin: env.ORIGIN || "https://jobsboard.dev", ctx };
}

export function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", ...CORS, ...headers },
  });
}

async function serverCard(env: Env, ctx: ExecutionContext): Promise<Response> {
  const card = await loadStaticJson("/.well-known/mcp/server-card.json", options(env, ctx));
  return json(card, 200, { "cache-control": "public, max-age=900" });
}

export default {
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";
    try {
      if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
      if (path === "/mcp") return await handleMcp(request, env, ctx);
      if (path === "/mcp/server-card") return await serverCard(env, ctx);
      if (CLI_ROUTES.has(path.slice(1))) return await handleCli(request, env, ctx, path.slice(1));
      return json({ error: "not found" }, 404);
    } catch (err) {
      console.error("worker error", path, err instanceof Error ? err.message : String(err));
      return json({ error: "upstream data temporarily unavailable" }, 503, { "retry-after": "60" });
    }
  },
};
