"""Tests for check_cognito_plan. Run from the repository root:

    python -m unittest discover -s infrastructure/platform/tests -v
"""

import copy
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))

from check_cognito_plan import code_facts, find_violations  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]

FACTS = {
    "admin_group": "admins",
    "scopes": {"openid"},
    "code_flow": True,
    "pkce": True,
    "rs256": True,
    "access_tokens_only": True,
    "client_id_claim": True,
    "vite_port_override": False,
    "dev_urls": {"http://127.0.0.1:5173/", "http://127.0.0.1:4173/"},
}

DEV_URLS = [
    "http://127.0.0.1:5173/",
    "http://localhost:5173/",
    "http://127.0.0.1:4173/",
    "http://localhost:4173/",
]


def resource(type_, **after):
    return {"type": type_, "mode": "managed", "change": {"actions": ["create"], "after": after}}


def good_plan():
    return {
        "resource_changes": [
            resource(
                "aws_cognito_user_pool",
                username_attributes=["email"],
                deletion_protection="ACTIVE",
                admin_create_user_config=[{"allow_admin_create_user_only": False}],
                sms_configuration=[],
                tags_all={"Workstream": "Platform"},
            ),
            resource(
                "aws_cognito_user_pool_client",
                generate_secret=False,
                allowed_oauth_flows=["code"],
                allowed_oauth_flows_user_pool_client=True,
                allowed_oauth_scopes=["openid"],
                supported_identity_providers=["COGNITO"],
                callback_urls=DEV_URLS + ["https://app.example.test/"],
                logout_urls=DEV_URLS + ["https://app.example.test/"],
                explicit_auth_flows=["ALLOW_USER_SRP_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"],
                access_token_validity=60,
                token_validity_units=[{"access_token": "minutes"}],
                enable_token_revocation=True,
                prevent_user_existence_errors="ENABLED",
            ),
            resource("aws_cognito_user_pool_domain", domain="livefolio-dev-auth"),
            resource("aws_cognito_user_group", name="admins"),
        ]
    }


def mutate(plan, resource_type, **changes):
    plan = copy.deepcopy(plan)
    for item in plan["resource_changes"]:
        if item["type"] == resource_type:
            item["change"]["after"].update(changes)
    return plan


class Accepted(unittest.TestCase):
    def test_matching_plan_passes(self):
        self.assertEqual(find_violations(good_plan(), FACTS), [])


class Rejected(unittest.TestCase):
    def violations(self, plan, facts=FACTS):
        return find_violations(plan, facts)

    def has(self, plan, fragment, facts=FACTS):
        self.assertTrue(
            any(fragment in problem for problem in self.violations(plan, facts)),
            self.violations(plan, facts),
        )

    def test_client_secret(self):
        self.has(mutate(good_plan(), "aws_cognito_user_pool_client", generate_secret=True), "client secret")

    def test_implicit_flow(self):
        plan = mutate(good_plan(), "aws_cognito_user_pool_client", allowed_oauth_flows=["code", "implicit"])
        self.has(plan, "allowed_oauth_flows")

    def test_extra_scope_beyond_what_the_frontend_asks_for(self):
        plan = mutate(good_plan(), "aws_cognito_user_pool_client", allowed_oauth_scopes=["openid", "email"])
        self.has(plan, "differ from auth.js")

    def test_password_flow_rejected(self):
        plan = mutate(
            good_plan(), "aws_cognito_user_pool_client",
            explicit_auth_flows=["ALLOW_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"],
        )
        self.has(plan, "ALLOW_USER_PASSWORD_AUTH")

    def test_wildcard_and_http_callbacks(self):
        urls = ["http://example.com/", "https://*.example.com/", "https://example.com/no-slash"]
        plan = mutate(good_plan(), "aws_cognito_user_pool_client", callback_urls=urls, logout_urls=urls)
        format_problems = [p for p in self.violations(plan) if "must be https" in p]
        self.assertEqual(len(format_problems), 3)

    def test_logout_urls_must_match_callbacks(self):
        plan = mutate(good_plan(), "aws_cognito_user_pool_client", logout_urls=DEV_URLS[:1])
        self.has(plan, "logout_urls must equal")

    def test_frontend_dev_origin_must_be_registered(self):
        # Only localhost registered, but the frontend serves on 127.0.0.1.
        urls = ["http://localhost:5173/", "http://localhost:4173/"]
        plan = mutate(good_plan(), "aws_cognito_user_pool_client", callback_urls=urls, logout_urls=urls)
        problems = self.violations(plan)
        self.assertEqual(
            sorted(p.split()[3] for p in problems if "frontend dev origin" in p),
            ["http://127.0.0.1:4173/", "http://127.0.0.1:5173/"],
        )

    def test_vite_port_override_is_flagged(self):
        self.has(good_plan(), "sets a port", dict(FACTS, vite_port_override=True))

    def test_access_token_too_long_for_frontend(self):
        plan = mutate(
            good_plan(), "aws_cognito_user_pool_client",
            access_token_validity=25, token_validity_units=[{"access_token": "hours"}],
        )
        self.has(plan, "access token lifetime")

    def test_wrong_admin_group_name(self):
        self.has(mutate(good_plan(), "aws_cognito_user_group", name="administrators"), "COGNITO_ADMIN_GROUP")

    def test_admin_only_signup(self):
        plan = mutate(
            good_plan(), "aws_cognito_user_pool",
            admin_create_user_config=[{"allow_admin_create_user_only": True}],
        )
        self.has(plan, "self-service sign-up")

    def test_deletion_protection_off(self):
        self.has(mutate(good_plan(), "aws_cognito_user_pool", deletion_protection="INACTIVE"), "deletion protection")

    def test_sms_is_paid(self):
        plan = mutate(good_plan(), "aws_cognito_user_pool", sms_configuration=[{"external_id": "x"}])
        self.has(plan, "SMS")

    def test_reserved_domain_word(self):
        self.has(mutate(good_plan(), "aws_cognito_user_pool_domain", domain="my-cognito-login"), "reserves")

    def test_frontend_code_drift(self):
        facts = dict(FACTS, pkce=False)
        self.has(good_plan(), "PKCE", facts)

    def test_missing_resources(self):
        self.assertTrue(find_violations({"resource_changes": []}, FACTS))


class ReadingViteConfig(unittest.TestCase):
    """code_facts must really read the dev host and ports from vite.config.js."""

    def facts_for(self, vite_config):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory) / "apps" / "web"
            web.mkdir(parents=True)
            (web / "vite.config.js").write_text(vite_config, encoding="utf-8")
            return code_facts(Path(directory))

    def test_host_is_read_for_both_servers(self):
        config = "export default { server: { host: 'myhost' }, preview: { host: 'other' } }"
        facts = self.facts_for(config)
        self.assertEqual(facts["dev_urls"], {"http://myhost:5173/", "http://other:4173/"})
        self.assertFalse(facts["vite_port_override"])

    def test_an_explicit_port_is_detected(self):
        facts = self.facts_for("export default { server: { host: 'h', port: 3000 } }")
        self.assertTrue(facts["vite_port_override"])

    def test_the_word_port_inside_other_words_is_not_a_port_setting(self):
        facts = self.facts_for("// support: none\nexport default { server: { host: 'h' } }")
        self.assertFalse(facts["vite_port_override"])


class AgainstTheRepository(unittest.TestCase):
    def test_facts_are_read_from_the_real_code(self):
        facts = code_facts(REPO_ROOT)
        self.assertEqual(facts["admin_group"], "admins")
        self.assertEqual(facts["scopes"], {"openid"})
        self.assertTrue(facts["code_flow"])
        self.assertTrue(facts["pkce"])
        self.assertTrue(facts["rs256"])
        self.assertTrue(facts["access_tokens_only"])
        self.assertTrue(facts["client_id_claim"])
        self.assertFalse(facts["vite_port_override"])
        self.assertEqual(facts["dev_urls"], {"http://127.0.0.1:5173/", "http://127.0.0.1:4173/"})


if __name__ == "__main__":
    unittest.main()
