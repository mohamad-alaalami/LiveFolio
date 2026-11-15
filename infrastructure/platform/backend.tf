# Partial backend configuration. Real values live in an uncommitted backend.hcl:
#
#   terraform init -backend-config=backend.hcl
#
# See backend.hcl.example. The platform stack only ever uses keys under
# platform/. It never reads or writes preview-stack state.
terraform {
  backend "s3" {}
}
