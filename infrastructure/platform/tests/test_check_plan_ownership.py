"""Tests for check_plan_ownership. Run from the repository root:

    python -m unittest discover -s infrastructure/platform/tests -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))

from check_plan_ownership import find_violations  # noqa: E402

SCRIPT = os.path.join(os.path.dirname(__file__), "check_plan_ownership.py")

PLATFORM_TAGS = {"Project": "livefolio", "Workstream": "Platform"}
# Matches the tags used by infrastructure/previews/ on the HJ branch.
PREVIEW_TAGS = {"Project": "livefolio", "Workstream": "Previews"}


def change(address, actions, before=None, after=None, importing=None):
    detail = {"actions": actions, "before": before, "after": after}
    if importing:
        detail["importing"] = importing
    return {"address": address, "change": detail}


def plan(*changes, configuration=None):
    return {
        "format_version": "1.2",
        "resource_changes": list(changes),
        "configuration": configuration or {"root_module": {}},
    }


class AllowedPlans(unittest.TestCase):
    def test_empty_plan(self):
        self.assertEqual(find_violations(plan()), [])

    def test_platform_resource_create(self):
        result = find_violations(
            plan(
                change(
                    "aws_s3_bucket.media",
                    ["create"],
                    after={
                        "bucket": "livefolio-dev-platform-media",
                        "tags_all": PLATFORM_TAGS,
                    },
                )
            )
        )
        self.assertEqual(result, [])

    def test_boundary_policy_that_denies_previews_is_allowed(self):
        # The platform boundary policy mentions preview patterns with wildcards
        # in order to deny them. That must not be mistaken for a preview resource.
        policy = json.dumps(
            {
                "Statement": [
                    {
                        "Effect": "Deny",
                        "Resource": [
                            "arn:aws:sqs:*:*:livefolio-*-previews-*",
                            "arn:aws:s3:::*/previews/*",
                            "arn:aws:ssm:*:*:parameter/livefolio/*/previews/*",
                            "arn:aws:logs:*:*:log-group:/livefolio/*/preview*",
                        ],
                    }
                ]
            }
        )
        result = find_violations(
            plan(
                change(
                    "aws_iam_policy.platform_boundary",
                    ["create"],
                    after={
                        "name": "livefolio-dev-platform-permissions-boundary",
                        "policy": policy,
                        "tags_all": PLATFORM_TAGS,
                    },
                )
            )
        )
        self.assertEqual(result, [])

    def test_untouched_preview_resource_is_ignored(self):
        result = find_violations(
            plan(
                change(
                    "aws_sqs_queue.x",
                    ["no-op"],
                    before={"name": "livefolio-dev-previews-builds"},
                    after={"name": "livefolio-dev-previews-builds"},
                )
            )
        )
        self.assertEqual(result, [])


class RejectedPlans(unittest.TestCase):
    def test_create_with_preview_tag(self):
        result = find_violations(
            plan(
                change(
                    "aws_sqs_queue.x",
                    ["create"],
                    after={"name": "some-queue", "tags_all": PREVIEW_TAGS},
                )
            )
        )
        self.assertEqual(len(result), 1)
        self.assertIn("Workstream=Previews", result[0])

    def test_delete_of_preview_tagged_resource(self):
        result = find_violations(
            plan(
                change(
                    "aws_ecs_cluster.x",
                    ["delete"],
                    before={"name": "cluster", "tags": PREVIEW_TAGS},
                    after=None,
                )
            )
        )
        self.assertEqual(len(result), 1)

    def test_update_of_preview_named_resource(self):
        result = find_violations(
            plan(
                change(
                    "aws_ecr_repository.x",
                    ["update"],
                    before={"name": "livefolio-dev-previews-images"},
                    after={"name": "livefolio-dev-previews-images"},
                )
            )
        )
        self.assertEqual(len(result), 2)

    def test_preview_arn_attribute(self):
        result = find_violations(
            plan(
                change(
                    "aws_iam_role_policy_attachment.x",
                    ["create"],
                    after={
                        "role": "livefolio-dev-platform-backend",
                        "policy_arn": "arn:aws:iam::000000000000:policy/livefolio-dev-previews-runtime",
                    },
                )
            )
        )
        self.assertEqual(len(result), 1)

    def test_preview_tag_is_matched_case_insensitively(self):
        for value in ("Previews", "previews", "PREVIEWS"):
            result = find_violations(
                plan(
                    change(
                        "aws_sqs_queue.x",
                        ["create"],
                        after={"tags_all": {"Workstream": value}},
                    )
                )
            )
            self.assertEqual(len(result), 1, value)

    def test_preview_codebuild_log_group(self):
        result = find_violations(
            plan(
                change(
                    "aws_cloudwatch_log_group.x",
                    ["update"],
                    before={"name": "/livefolio/dev/preview-builds"},
                    after={"name": "/livefolio/dev/preview-builds"},
                )
            )
        )
        self.assertEqual(len(result), 2)

    def test_actual_preview_stack_resource_names(self):
        # Names taken from infrastructure/previews/ on the HJ branch.
        for address, attribute in (
            ("aws_dynamodb_table.preview_state", "livefolio-dev-previews-state"),
            ("aws_sqs_queue.deployment", "livefolio-dev-previews-deployment"),
            ("aws_ecr_repository.previews", "livefolio-dev-previews-images"),
            ("aws_iam_role.codebuild", "livefolio-dev-previews-codebuild"),
            ("aws_codebuild_project.preview", "livefolio-dev-previews-build"),
        ):
            result = find_violations(
                plan(change(address, ["create"], after={"name": attribute}))
            )
            self.assertEqual(len(result), 1, address)

    def test_preview_ssm_parameter(self):
        result = find_violations(
            plan(
                change(
                    "aws_ssm_parameter.x",
                    ["create"],
                    after={"name": "/livefolio/dev/previews/policy"},
                )
            )
        )
        self.assertEqual(len(result), 1)

    def test_import_of_preview_resource(self):
        result = find_violations(
            plan(
                change(
                    "aws_sqs_queue.x",
                    ["no-op"],
                    before={"name": "livefolio-dev-previews-builds"},
                    after={"name": "livefolio-dev-previews-builds"},
                    importing={"id": "livefolio-dev-previews-builds"},
                )
            )
        )
        self.assertTrue(result)

    def test_remote_state_reading_preview_state(self):
        configuration = {
            "root_module": {
                "resources": [
                    {
                        "address": "data.terraform_remote_state.previews",
                        "mode": "data",
                        "type": "terraform_remote_state",
                        "expressions": {
                            "config": {
                                "constant_value": {
                                    "bucket": "some-bucket",
                                    "key": "previews/dev/terraform.tfstate",
                                }
                            }
                        },
                    }
                ]
            }
        }
        result = find_violations(plan(configuration=configuration))
        self.assertEqual(len(result), 1)
        self.assertIn("reads preview Terraform state", result[0])


class CommandLine(unittest.TestCase):
    def run_script(self, plan_data):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "plan.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(plan_data, handle)
            return subprocess.run(
                [sys.executable, SCRIPT, path], capture_output=True, text=True
            )

    def test_exit_zero_for_clean_plan(self):
        self.assertEqual(self.run_script(plan()).returncode, 0)

    def test_exit_one_for_violation(self):
        bad = plan(change("aws_sqs_queue.x", ["create"], after={"tags": PREVIEW_TAGS}))
        completed = self.run_script(bad)
        self.assertEqual(completed.returncode, 1)
        self.assertIn("aws_sqs_queue.x", completed.stderr)


if __name__ == "__main__":
    unittest.main()
