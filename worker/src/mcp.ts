// Stateless MCP server: implemented in milestone 4.2.
import { json, type Env } from "./index";

export async function handleMcp(_request: Request, _env: Env, _ctx: ExecutionContext): Promise<Response> {
  return json({ jsonrpc: "2.0", id: null, error: { code: -32601, message: "MCP server not deployed yet" } }, 501);
}
