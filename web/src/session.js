// Who is using this page. This is the only file that knows, so real sign-in has one place to go:
// signIn() would open the Cognito sign-in page, and authHeaders() would return the ID token as
// { Authorization: token }. Nothing else in the app would change.

const KEY = "blanket-run-person";
export const ROLES = ["coordinator", "organiser", "volunteer"];

let person = null;

export function loadPerson() {
  // ?role=volunteer&name=Ravi signs in directly: handy for a demo with three windows side by side.
  const asked = new URLSearchParams(window.location.search);
  if (isPerson({ role: asked.get("role"), name: asked.get("name") })) {
    return signIn({ role: asked.get("role"), name: asked.get("name") });
  }
  // Each tab remembers its own person. A new tab starts with the last one used.
  const saved = read(window.sessionStorage) ?? read(window.localStorage);
  return saved ? signIn(saved) : null;
}

export function signIn({ role, name }) {
  person = { role, name: name.trim().slice(0, 60) };
  for (const store of [window.sessionStorage, window.localStorage]) {
    try {
      store.setItem(KEY, JSON.stringify(person));
    } catch {
      // Private windows may refuse to store. Then you choose your role again next time.
    }
  }
  return person;
}

export function signOut() {
  person = null;
  window.sessionStorage.removeItem(KEY);
  window.localStorage.removeItem(KEY);
}

export function authHeaders() {
  if (!person) return {};
  // A header cannot hold a name in Hindi, so it travels percent-encoded.
  return { "X-Demo-User": encodeURIComponent(person.name), "X-Demo-Role": person.role };
}

function read(store) {
  try {
    const saved = JSON.parse(store.getItem(KEY));
    return isPerson(saved) ? saved : null;
  } catch {
    return null;
  }
}

function isPerson(value) {
  return Boolean(ROLES.includes(value?.role) && typeof value.name === "string" && value.name.trim());
}
