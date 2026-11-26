"""Read-only CloudFront inventory gate; never tags or changes resources."""
import argparse
import json
from pathlib import Path
import re
import subprocess

import boto3

ACCOUNT = "750544086628"


def verify_inventory(distributions, protected, account=ACCOUNT, environment="dev"):
    pattern = rf"arn:aws:cloudfront::{account}:distribution/[A-Z0-9]+"
    if any(not re.fullmatch(pattern, arn) for arn in protected):
        raise ValueError("Protection entries must be exact distribution ARNs in the expected account")
    required = []
    for item in distributions:
        arn, tags = item["arn"], item["tags"]
        if not re.fullmatch(pattern, arn):
            raise ValueError("Inventory contains an unexpected account or distribution ARN")
        preview = all(tags.get(key) == value for key, value in {
            "Project": "livefolio", "Environment": environment, "Workstream": "Previews"
        }.items())
        if not preview:
            required.append(arn)
    missing = sorted(set(required) - set(protected))
    if missing:
        raise ValueError("Unprotected non-preview distributions: " + ", ".join(missing))
    return {"account": account, "environment": environment, "distributions": distributions,
            "protected_platform_distribution_arns": sorted(set(protected)), "passed": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="livefolio-infra")
    parser.add_argument("--protected-arn", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    credentials = json.loads(subprocess.check_output([
        "aws", "configure", "export-credentials", "--profile", args.profile, "--format", "process"
    ], text=True))
    session = boto3.Session(aws_access_key_id=credentials["AccessKeyId"],
                            aws_secret_access_key=credentials["SecretAccessKey"],
                            aws_session_token=credentials["SessionToken"], region_name="us-east-1")
    if session.client("sts").get_caller_identity()["Account"] != ACCOUNT:
        raise RuntimeError("Unexpected AWS account")
    client = session.client("cloudfront")
    inventory = []
    for page in client.get_paginator("list_distributions").paginate():
        for item in page.get("DistributionList", {}).get("Items", []):
            tags = client.list_tags_for_resource(Resource=item["ARN"])["Tags"].get("Items", [])
            inventory.append({"arn": item["ARN"], "tags": {tag["Key"]: tag["Value"] for tag in tags}})
    result = verify_inventory(inventory, args.protected_arn)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Inventory gate passed: {len(inventory)} distributions; no AWS changes.")


if __name__ == "__main__":
    main()
