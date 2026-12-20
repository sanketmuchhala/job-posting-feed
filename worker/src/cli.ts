// Terminal tables, Markdown and browser redirects: implemented in milestone 4.3.
import { json, type Env } from "./index";

export const CLI_ROUTES = new Set(["ai", "h1b", "remote", "fresh", "backend"]);

export async function handleCli(_request: Request, _env: Env, _ctx: ExecutionContext, _route: string): Promise<Response> {
  return json({ error: "not deployed yet" }, 501);
}
