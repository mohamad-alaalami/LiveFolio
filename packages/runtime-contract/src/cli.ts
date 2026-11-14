import { resolve } from "node:path";
import { validateRequestFile } from "./validator.js";

const requestPath = resolve(process.argv[2] ?? "preview-deployment-request.json");
const result = await validateRequestFile(requestPath);
if (result.valid) {
  console.log(`Valid LiveFolio preview deployment request: ${requestPath}`);
} else {
  console.error(`Invalid LiveFolio preview deployment request: ${requestPath}`);
  for (const issue of result.issues) console.error(`- ${issue.path}: ${issue.message}`);
  process.exitCode = 1;
}
