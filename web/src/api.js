import { authHeaders } from "./session.js";

// Set VITE_API_URL before "npm run build". While developing, the local API is the default.
const BASE = (import.meta.env.VITE_API_URL || (import.meta.env.DEV ? "http://localhost:8000" : "")).replace(/\/$/, "");
export const hasApi = BASE !== "";

/** An answer that is not a success. `message` is written for people; `body` holds the rest. */
export class ApiProblem extends Error {
  constructor(code, message, body = {}) {
    super(message);
    this.code = code;
    this.body = body;
  }
}

export async function api(method, path, body) {
  let answer;
  try {
    answer = await fetch(BASE + path, {
      method,
      headers: { ...authHeaders(), ...(body ? { "Content-Type": "application/json" } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(20_000),
    });
  } catch {
    throw new ApiProblem("OFFLINE", "No connection. Check your signal and try again.");
  }
  const data = await answer.json().catch(() => ({}));
  if (answer.ok) return data;
  if (answer.status === 429) throw new ApiProblem("THROTTLED", "It is very busy right now. Try again in a moment.");
  throw new ApiProblem(
    data.error?.code ?? "UNKNOWN",
    data.error?.message ?? "Something went wrong. Please try again.",
    data,
  );
}

export const get = (path) => api("GET", path);
export const post = (path, body) => api("POST", path, body ?? {});
export const patch = (path, body) => api("PATCH", path, body ?? {});
