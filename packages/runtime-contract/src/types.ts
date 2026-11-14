export interface PreviewDeploymentRequest {
  version: 1;
  requestId: string;
  portfolioDeploymentId: string;
  portfolioId: string;
  projectId: string;
  repositoryUrl: string;
  revision: string;
  dockerfilePath: string;
  containerPort: number;
  healthCheckPath: string;
  environmentVariables: Record<string, string>;
  secretNames: string[];
}

export interface ValidationIssue {
  path: string;
  message: string;
}

export type ValidationResult =
  | { valid: true; request: PreviewDeploymentRequest }
  | { valid: false; issues: ValidationIssue[] };
