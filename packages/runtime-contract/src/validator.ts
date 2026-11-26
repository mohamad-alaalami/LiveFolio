import { readFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020, { type ErrorObject } from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import type { PreviewDeploymentRequest, ValidationIssue, ValidationResult } from "./types.js";

const moduleDirectory = dirname(fileURLToPath(import.meta.url));
const schemaPath = resolve(moduleDirectory, "../../../contracts/preview-deployment-request.schema.json");
let compiledValidator: Awaited<ReturnType<typeof loadValidator>> | undefined;

async function loadValidator() {
  const schema = JSON.parse(await readFile(schemaPath, "utf8")) as object;
  const ajv = new Ajv2020({ allErrors: true, strict: true });
  addFormats(ajv);
  return ajv.compile<PreviewDeploymentRequest>(schema);
}

function schemaIssue(error: ErrorObject): ValidationIssue {
  return { path: error.instancePath || "/", message: error.message ?? "is invalid" };
}

function isSafeRelativePath(value: string): boolean {
  if (value.startsWith("/") || value.startsWith("\\") || /^[A-Za-z]:/.test(value)) return false;
  return !value.split(/[\\/]/).some((segment) => segment === "..");
}

function semanticIssues(request: PreviewDeploymentRequest): ValidationIssue[] {
  const issues: ValidationIssue[] = [];
  let repositoryUrl: URL | undefined;
  try { repositoryUrl = new URL(request.repositoryUrl); } catch { /* schema reports invalid URI */ }
  if (repositoryUrl && (repositoryUrl.protocol !== "https:" || repositoryUrl.hostname.toLowerCase() !== "github.com")) {
    issues.push({ path: "/repositoryUrl", message: "must be a public HTTPS GitHub repository URL" });
  }
  if (!isSafeRelativePath(request.dockerfilePath)) {
    issues.push({ path: "/dockerfilePath", message: "must stay inside the repository" });
  }
  for (const secretName of request.secretNames) {
    if (Object.hasOwn(request.environmentVariables, secretName)) {
      issues.push({ path: "/secretNames", message: `${secretName} cannot be both a normal variable and a secret` });
    }
  }
  return issues;
}

export async function validateRequestObject(input: unknown): Promise<ValidationResult> {
  compiledValidator ??= await loadValidator();
  const validate = compiledValidator;
  if (!validate(input)) return { valid: false, issues: (validate.errors ?? []).map(schemaIssue) };
  const issues = semanticIssues(input);
  return issues.length === 0 ? { valid: true, request: input } : { valid: false, issues };
}

export async function validateRequestText(text: string): Promise<ValidationResult> {
  try {
    return validateRequestObject(JSON.parse(text));
  } catch (error) {
    return { valid: false, issues: [{ path: "/", message: `invalid JSON: ${(error as Error).message}` }] };
  }
}

export async function validateRequestFile(path: string): Promise<ValidationResult> {
  return validateRequestText(await readFile(path, "utf8"));
}
