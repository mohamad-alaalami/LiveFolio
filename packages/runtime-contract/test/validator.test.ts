import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import test from "node:test";
import { validateRequestText } from "../src/validator.js";

async function fixture(name: string) { return readFile(resolve(import.meta.dirname, "fixtures", name), "utf8"); }

test("accepts one repository, Dockerfile, and container", async () => {
  const result = await validateRequestText(await fixture("valid-request.json"));
  assert.equal(result.valid, true);
  if (result.valid) assert.equal(result.request.containerPort, 3000);
});

test("rejects non-GitHub repository URLs", async () => {
  const result = await validateRequestText(await fixture("non-github-repository.json"));
  assert.equal(result.valid, false);
  if (!result.valid) assert(result.issues.some((issue) => issue.path === "/repositoryUrl"));
});

test("rejects paths escaping the repository", async () => {
  const result = await validateRequestText(await fixture("unsafe-path.json"));
  assert.equal(result.valid, false);
  if (!result.valid) assert(result.issues.some((issue) => issue.message.includes("inside the repository")));
});

test("rejects secret and environment overlap", async () => {
  const result = await validateRequestText(await fixture("secret-overlap.json"));
  assert.equal(result.valid, false);
  if (!result.valid) assert(result.issues.some((issue) => issue.message.includes("both a normal variable and a secret")));
});

test("rejects malformed JSON", async () => {
  const result = await validateRequestText("{not-json}");
  assert.equal(result.valid, false);
  if (!result.valid) assert.match(result.issues[0].message, /invalid JSON/);
});
