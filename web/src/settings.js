// What the build was told. Vite writes these values into the page, so they are no secrets: everyone
// who opens the page can read them. For a deployed stack, copy them from what "sam deploy" prints.

const env = import.meta.env ?? {}; // there is none under "npm test"

export const settings = read(env);
export const settingsProblems = problemsWith(settings);

export function read(env) {
  const value = (name) => (env[name] ?? "").trim();
  const [userPoolId, clientId] = [value("VITE_USER_POOL_ID"), value("VITE_USER_POOL_CLIENT_ID")];
  // While developing, the local API is the default. Not with a user pool: the local API knows no
  // accounts, so then the address was forgotten.
  const local = env.DEV && !userPoolId && !clientId ? "http://localhost:8000" : "";
  return { api: (value("VITE_API_URL") || local).replace(/\/$/, ""), userPoolId, clientId };
}

/** What has to be fixed before the app can start, in words. An empty list is good. */
export function problemsWith({ api, userPoolId, clientId }) {
  const problems = [];
  if (!api) problems.push("VITE_API_URL is missing.");
  // Only the API on your own computer knows the demo sign-in. Any other one wants a real account.
  const real = userPoolId || clientId || (api && !isOnThisComputer(api));
  if (real && !userPoolId) problems.push("VITE_USER_POOL_ID is missing.");
  if (real && !clientId) problems.push("VITE_USER_POOL_CLIENT_ID is missing.");
  if (userPoolId && !/^[a-z0-9-]+_[A-Za-z0-9]+$/.test(userPoolId)) {
    problems.push(`VITE_USER_POOL_ID should look like ap-south-1_AbCdEf123, not "${userPoolId}".`);
  }
  return problems;
}

function isOnThisComputer(address) {
  try {
    return ["localhost", "127.0.0.1", "[::1]"].includes(new URL(address).hostname);
  } catch {
    return false;
  }
}
