import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { api, getToken, onSessionExpired } from "./api.js";

let expired;

beforeEach(() => {
  const store = new Map([["ff_token", "old"], ["ff_user", "{}"]]);
  globalThis.localStorage = {
    getItem: (key) => store.get(key) ?? null,
    setItem: (key, value) => store.set(key, value),
    removeItem: (key) => store.delete(key),
  };
  expired = 0;
  onSessionExpired(() => { expired += 1; });
});

function respond(status, detail, before = () => {}) {
  globalThis.fetch = async () => {
    before();
    return new Response(JSON.stringify({ detail }), { status });
  };
}

test("a rejected token on a page load ends the session once", async () => {
  respond(401, "Invalid token");
  const loads = await Promise.allSettled([api("/workflows/1"), api("/workflows/1/executions")]);
  assert.deepEqual(loads.map((load) => load.status), ["rejected", "rejected"]);
  assert.equal(getToken(), null);
  assert.equal(expired, 1);
});

test("a rejected token on a save keeps the page, so unsaved work is not lost", async () => {
  respond(401, "Invalid token");
  await assert.rejects(api("/workflows/1", { method: "PUT", body: "{}" }), /session has expired.*another tab/i);
  assert.equal(expired, 0);
});

test("a wrong password shows the login error", async () => {
  respond(401, "Incorrect email or password");
  await assert.rejects(api("/auth/login", { method: "POST", body: "{}" }), /Incorrect email or password/);
  assert.equal(expired, 0);
});

test("a late rejection does not end a newer session", async () => {
  respond(401, "Invalid token", () => localStorage.setItem("ff_token", "new"));
  await assert.rejects(api("/workflows"));
  assert.equal(getToken(), "new");
  assert.equal(expired, 0);
});

test("other errors keep the session", async () => {
  respond(404, "Workflow not found");
  await assert.rejects(api("/workflows/1"), /Workflow not found/);
  assert.equal(getToken(), "old");
  assert.equal(expired, 0);
});
