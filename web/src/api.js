import { session, SignedOut } from "./session.js";
import { settings } from "./settings.js";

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
    answer = await session.send((whoIAm) =>
      fetch(settings.api + path, {
        method,
        headers: { ...whoIAm, ...(body ? { "Content-Type": "application/json" } : {}) },
        body: body ? JSON.stringify(body) : undefined,
        signal: AbortSignal.timeout(20_000),
      }),
    );
  } catch (problem) {
    if (problem instanceof SignedOut) throw new ApiProblem("SIGNED_OUT", problem.message);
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
