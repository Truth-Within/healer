// Types generated from the backend OpenAPI schema (`pnpm types:generate`). Do not edit api.d.ts by hand.
import type { components, paths } from "./api";

export type { components, paths };
export type Schemas = components["schemas"];

/** The backend's error envelope: {"error": {"code", "message", "details"}}. */
export interface ApiErrorBody {
  error: { code: string; message: string; details?: unknown };
}
