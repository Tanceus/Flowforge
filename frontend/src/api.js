export function getToken() {
  return localStorage.getItem("ff_token");
}

export function setSession(auth) {
  localStorage.setItem("ff_token", auth.access_token);
  localStorage.setItem("ff_user", JSON.stringify(auth.user));
}

export function clearSession() {
  localStorage.removeItem("ff_token");
  localStorage.removeItem("ff_user");
}

export function currentUser() {
  const raw = localStorage.getItem("ff_user");
  return raw ? JSON.parse(raw) : null;
}

let sessionExpired = () => {};

export function onSessionExpired(handler) {
  sessionExpired = handler;
}

export async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body) {
    headers["Content-Type"] = "application/json";
  }
  const token = getToken();
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const response = await fetch(`/api${path}`, { ...options, headers });
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }
  if (response.status === 401 && !path.startsWith("/auth/")) {
    // Leaving the page would lose unsaved edits, so only a failed load does it.
    // The token is read on every request, so signing in from another tab is enough to retry.
    if ((options.method || "GET") !== "GET") {
      throw new Error("Your session has expired. Sign in from another tab, then try again here.");
    }
    // Another request may have handled this already, or the user may have signed in again.
    if (getToken() === token) {
      clearSession();
      sessionExpired();
    }
  }
  if (!response.ok) {
    throw new Error(formatError(data, response.status));
  }
  return data;
}

function formatError(data, status) {
  if (!data) return `Request failed (${status})`;
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) {
    return data.detail.map((item) => item.msg).join(", ");
  }
  return `Request failed (${status})`;
}

export function uid() {
  if (crypto.randomUUID) return crypto.randomUUID();
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
    const value = (Math.random() * 16) | 0;
    return (char === "x" ? value : (value & 0x3) | 0x8).toString(16);
  });
}
