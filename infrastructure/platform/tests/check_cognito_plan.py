"""Check that a Terraform plan's Cognito resources match the application code.

Usage:
    terraform show -json tfplan > plan.json
    python infrastructure/platform/tests/check_cognito_plan.py plan.json [repository-root]

The plan is compared with facts read from the code:
  * .env.example           COGNITO_ADMIN_GROUP  -> the Cognito group name
  * apps/web/src/auth.js   scope, response_type, PKCE -> client OAuth settings
  * apps/web/vite.config.js   dev and preview host and ports -> registered callback URLs
  * apps/api/authorization.py   RS256 access tokens, client_id claim

and with the security rules for a public browser client (no secret, no password
or admin auth flows, exact HTTPS or localhost callback URLs, no SMS).

Only the Python standard library is used.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

SECONDS_PER_UNIT = {"seconds": 1, "minutes": 60, "hours": 3600, "days": 86400}
MAX_ACCESS_TOKEN_SECONDS = 86_400  # auth.js rejects a larger expires_in
RESERVED_DOMAIN_WORDS = ("aws", "amazon", "cognito")
CALLBACK_RE = re.compile(r"^(https://|http://localhost[:/]|http://127\.0\.0\.1[:/])[^*?#]+/$")
VITE_DEFAULT_PORTS = {"server": 5173, "preview": 4173}


def _after(plan: dict[str, Any], resource_type: str) -> list[dict[str, Any]]:
    found = []
    for change in plan.get("resource_changes", []):
        if change.get("type") == resource_type and change.get("mode") == "managed":
            after = change.get("change", {}).get("after")
            if isinstance(after, dict):
                found.append(after)
    return found


def _first_block(values: dict[str, Any], name: str) -> dict[str, Any]:
    block = values.get(name)
    if isinstance(block, list) and block and isinstance(block[0], dict):
        return block[0]
    return {}


def code_facts(root: Path) -> dict[str, Any]:
    """Facts the infrastructure must satisfy, read from the application code."""
    facts: dict[str, Any] = {}

    env_example = root / ".env.example"
    if env_example.is_file():
        match = re.search(r"^COGNITO_ADMIN_GROUP=(.*)$", env_example.read_text(encoding="utf-8"), re.M)
        if match:
            facts["admin_group"] = match.group(1).strip()

    auth_js = root / "apps" / "web" / "src" / "auth.js"
    if auth_js.is_file():
        text = auth_js.read_text(encoding="utf-8")
        scope = re.search(r"scope:\s*'([^']*)'", text)
        if scope:
            facts["scopes"] = set(scope.group(1).split())
        facts["code_flow"] = "response_type: 'code'" in text
        facts["pkce"] = "code_challenge_method: 'S256'" in text

    vite = root / "apps" / "web" / "vite.config.js"
    if vite.is_file():
        text = vite.read_text(encoding="utf-8")
        facts["vite_port_override"] = bool(re.search(r"\bport\s*:", text))
        urls = set()
        for section, port in VITE_DEFAULT_PORTS.items():
            host = re.search(section + r"\s*:\s*\{[^}]*?host\s*:\s*'([^']+)'", text)
            if host:
                urls.add(f"http://{host.group(1)}:{port}/")
        facts["dev_urls"] = urls

    authorization = root / "apps" / "api" / "authorization.py"
    if authorization.is_file():
        text = authorization.read_text(encoding="utf-8")
        facts["rs256"] = "RS256" in text
        facts["access_tokens_only"] = bool(re.search(r'token_use"\]\s*!=\s*"access"', text))
        facts["client_id_claim"] = bool(re.search(r'claims\["client_id"\]\s*!=\s*self\.client_id', text))
    return facts


def find_violations(plan: dict[str, Any], facts: dict[str, Any]) -> list[str]:
    problems: list[str] = []

    pools = _after(plan, "aws_cognito_user_pool")
    clients = _after(plan, "aws_cognito_user_pool_client")
    domains = _after(plan, "aws_cognito_user_pool_domain")
    groups = _after(plan, "aws_cognito_user_group")
    for label, items in (("user pool", pools), ("app client", clients), ("domain", domains)):
        if len(items) != 1:
            problems.append(f"expected exactly one Cognito {label}, found {len(items)}")
    if problems:
        return problems
    pool, client, domain = pools[0], clients[0], domains[0]

    # --- user pool
    if pool.get("username_attributes") != ["email"]:
        problems.append("user pool must sign in with email (username_attributes = [\"email\"])")
    if _first_block(pool, "admin_create_user_config").get("allow_admin_create_user_only") is not False:
        problems.append("self-service sign-up must stay enabled (hosted /signup is used by the frontend)")
    if pool.get("deletion_protection") != "ACTIVE":
        problems.append("user pool deletion protection must be ACTIVE")
    if pool.get("sms_configuration"):
        problems.append("an SMS configuration is set; SMS messages are a paid service")
    if pool.get("tags_all", {}).get("Workstream") != "Platform":
        problems.append("user pool is not tagged Workstream=Platform")

    # --- app client: public client using the authorization code flow with PKCE
    if client.get("generate_secret"):
        problems.append("the browser app client must not have a client secret")
    if client.get("allowed_oauth_flows") != ["code"]:
        problems.append("allowed_oauth_flows must be exactly [\"code\"]")
    if client.get("allowed_oauth_flows_user_pool_client") is not True:
        problems.append("allowed_oauth_flows_user_pool_client must be true")
    if client.get("supported_identity_providers") != ["COGNITO"]:
        problems.append("supported_identity_providers must be exactly [\"COGNITO\"]")
    scopes = set(client.get("allowed_oauth_scopes") or [])
    if "scopes" in facts and scopes != facts["scopes"]:
        problems.append(f"client scopes {sorted(scopes)} differ from auth.js scopes {sorted(facts['scopes'])}")
    if not scopes:
        problems.append("the client has no OAuth scopes")

    callbacks = client.get("callback_urls") or []
    logouts = client.get("logout_urls") or []
    if not callbacks:
        problems.append("callback_urls is empty")
    if set(callbacks) != set(logouts):
        problems.append("logout_urls must equal callback_urls (auth.js uses one URL for both)")
    for url in sorted(set(callbacks) | set(logouts)):
        if not CALLBACK_RE.match(url):
            problems.append(
                f"URL {url!r} must be https:// (or http://localhost), end with '/', and contain no wildcard"
            )

    if facts.get("vite_port_override"):
        problems.append("vite.config.js sets a port; update VITE_DEFAULT_PORTS in this check")
    for url in sorted(facts.get("dev_urls", set()) - set(callbacks)):
        problems.append(f"frontend dev origin {url} (vite.config.js) is not in callback_urls")

    for flow in client.get("explicit_auth_flows") or []:
        if any(word in flow for word in ("PASSWORD", "ADMIN", "CUSTOM")):
            problems.append(f"explicit auth flow {flow} sends passwords or needs admin credentials")

    units = _first_block(client, "token_validity_units")
    access_seconds = (client.get("access_token_validity") or 0) * SECONDS_PER_UNIT.get(
        units.get("access_token", "hours"), 0
    )
    if not 0 < access_seconds <= MAX_ACCESS_TOKEN_SECONDS:
        problems.append(f"access token lifetime {access_seconds}s must be between 1 and {MAX_ACCESS_TOKEN_SECONDS}s")
    if client.get("enable_token_revocation") is not True:
        problems.append("token revocation must be enabled")
    if client.get("prevent_user_existence_errors") != "ENABLED":
        problems.append("prevent_user_existence_errors must be ENABLED")

    # --- domain
    prefix = str(domain.get("domain", ""))
    if any(word in prefix for word in RESERVED_DOMAIN_WORDS):
        problems.append(f"domain prefix {prefix!r} contains a word Cognito reserves")

    # --- admin group (the only group the code uses)
    wanted = facts.get("admin_group")
    names = [group.get("name") for group in groups]
    if not wanted:
        problems.append("COGNITO_ADMIN_GROUP is missing from .env.example")
    elif names != [wanted]:
        problems.append(f"Cognito groups {names} must be exactly [{wanted!r}] (COGNITO_ADMIN_GROUP)")

    # --- facts about the code that the settings above rely on
    if facts.get("code_flow") is False:
        problems.append("auth.js no longer uses response_type 'code'")
    if facts.get("pkce") is False:
        problems.append("auth.js no longer uses PKCE (S256)")
    if facts.get("rs256") is False:
        problems.append("authorization.py no longer requires RS256 tokens")
    if facts.get("access_tokens_only") is False:
        problems.append("authorization.py no longer requires access tokens (token_use)")
    if facts.get("client_id_claim") is False:
        problems.append("authorization.py no longer checks the client_id claim")

    return problems


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print(__doc__, file=sys.stderr)
        return 2
    root = Path(argv[2]) if len(argv) == 3 else Path(__file__).resolve().parents[3]
    with open(argv[1], encoding="utf-8") as handle:
        plan = json.load(handle)
    problems = find_violations(plan, code_facts(root))
    if problems:
        print("Cognito plan does not match the application code:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("OK: Cognito plan matches the application code.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
