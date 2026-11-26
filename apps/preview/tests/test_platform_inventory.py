import pytest

from verification.platform_inventory import ACCOUNT, verify_inventory

ARN = f"arn:aws:cloudfront::{ACCOUNT}:distribution/EPLATFORMTEST"


def test_empty_inventory_requires_no_protection():
    assert verify_inventory([], [])["passed"]


def test_untagged_platform_requires_exact_protection():
    inventory = [{"arn": ARN, "tags": {}}]
    with pytest.raises(ValueError, match="Unprotected"):
        verify_inventory(inventory, [])
    assert verify_inventory(inventory, [ARN])["passed"]


def test_preview_tags_must_all_match():
    tags = {"Project": "livefolio", "Environment": "dev", "Workstream": "Previews"}
    assert verify_inventory([{"arn": ARN, "tags": tags}], [])["passed"]
    with pytest.raises(ValueError, match="Unprotected"):
        verify_inventory([{"arn": ARN, "tags": {**tags, "Workstream": "Platform"}}], [])


@pytest.mark.parametrize("arn", [ARN.replace(ACCOUNT, "111111111111"), ARN + "*", "*"])
def test_foreign_or_wildcard_protection_rejected(arn):
    with pytest.raises(ValueError, match="exact distribution"):
        verify_inventory([], [arn])
