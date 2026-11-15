variable "aws_account_id" {
  description = "ID of the team's shared AWS account. Supplied via an uncommitted tfvars file."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.aws_account_id))
    error_message = "aws_account_id must be a 12-digit AWS account ID."
  }
}

variable "aws_region" {
  description = "Agreed LiveFolio region. Fixed to us-east-1 by team decision."
  type        = string
  default     = "us-east-1"

  validation {
    condition     = var.aws_region == "us-east-1"
    error_message = "LiveFolio is fixed to us-east-1. Changing the region requires a team decision."
  }
}

variable "owner" {
  description = "Value of the Owner tag for platform-owned resources."
  type        = string
  default     = "HasanDokmak"
}
