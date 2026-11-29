# Cognito user pool, managed login domain, public app client and admin group (I08, #49).
#
# Every setting below is derived from the application code on main:
#
#   Backend (apps/api/authorization.py, main.py)
#     * verifies RS256 ACCESS tokens issued by the pool: issuer = pool endpoint,
#       token_use = "access", client_id claim = this app client
#     * admin rights come from the "cognito:groups" claim containing COGNITO_ADMIN_GROUP
#
#   Frontend (apps/web/src/auth.js, useAccount.ts)
#     * Cognito managed login, authorization code flow with PKCE, scope "openid" only
#     * endpoints /oauth2/authorize, /signup, /forgotPassword, /oauth2/token, /logout
#     * public client (no secret); redirect_uri and logout_uri are the same landing URL
#     * rejects a token response with expires_in above 86400 seconds
#
# infrastructure/platform/tests/check_cognito_plan.py re-checks these facts against
# a plan and against the code, so a drift fails before anything is applied.

resource "aws_cognito_user_pool" "main" {
  name = "${local.name_prefix}-users"

  # Essentials is the current default tier and includes managed login.
  # Direct sign-in is free for the first 10,000 monthly active users.
  user_pool_tier = "ESSENTIALS"

  # Protects every user record from an accidental destroy. Turn this off
  # deliberately (and with approval) before replacing or deleting the pool.
  deletion_protection = "ACTIVE"

  # Developers register themselves (hosted /signup). Admin rights are never
  # self-service: they require membership of the admin group, which only an
  # IAM principal can grant.
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  admin_create_user_config {
    allow_admin_create_user_only = false
  }

  username_configuration {
    case_sensitive = false
  }

  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = true
    temporary_password_validity_days = 7
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  # Cognito's built-in email sender: free, but limited to 50 messages per day.
  # Move to Amazon SES (a separate approval) if sign-ups outgrow that.
  email_configuration {
    email_sending_account = "COGNITO_DEFAULT"
  }

  verification_message_template {
    default_email_option = "CONFIRM_WITH_CODE"
  }

  # Authenticator-app MFA is free. It is optional because the app does not ask
  # users to enrol; no SMS is configured, so no SMS charges are possible.
  mfa_configuration = "OPTIONAL"

  software_token_mfa_configuration {
    enabled = true
  }
}

# Managed login lives on a Cognito-provided domain. A custom domain would need
# an ACM certificate and a CloudFront distribution and is not part of this change.
resource "aws_cognito_user_pool_domain" "main" {
  domain       = local.cognito_domain_prefix
  user_pool_id = aws_cognito_user_pool.main.id

  # 2 = managed login (the current experience). Needs the branding resource below.
  managed_login_version = 2
}

# Sign-in on our own address (for example auth.livefolio.site) instead of *.amazoncognito.com.
# Kept alongside the prefix domain above, so old links keep working. The certificate is the
# existing *.<portfolio_domain> wildcard. DNS lives at Cloudflare: a DNS-only CNAME from the
# auth name to the cognito_custom_domain_dns_target output.
resource "aws_cognito_user_pool_domain" "custom" {
  count = var.auth_domain == "" ? 0 : 1

  domain                = var.auth_domain
  user_pool_id          = aws_cognito_user_pool.main.id
  certificate_arn       = aws_acm_certificate_validation.portfolios[0].certificate_arn
  managed_login_version = 2
}

resource "aws_cognito_user_pool_client" "web" {
  name         = "${local.name_prefix}-web"
  user_pool_id = aws_cognito_user_pool.main.id

  # Public browser client: the frontend token exchange sends no client secret.
  generate_secret = false

  # Authorization code flow with PKCE and the openid scope only, as auth.js requests.
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid"]
  supported_identity_providers         = ["COGNITO"]

  # auth.js uses the current page URL for both redirect_uri and logout_uri, so the
  # two lists are identical. The local dev and preview servers run on 127.0.0.1
  # (vite.config.js); see local.cognito_callback_urls. Exact URLs only: Cognito
  # does not allow wildcards.
  callback_urls = local.cognito_callback_urls
  logout_urls   = local.cognito_callback_urls

  # No password-over-the-wire or admin flows. SRP and refresh keep the managed
  # login screens and any future SDK client working.
  explicit_auth_flows = [
    "ALLOW_USER_SRP_AUTH",
    "ALLOW_REFRESH_TOKEN_AUTH",
  ]

  # The access token lifetime must stay under 86,400 s (auth.js refuses more).
  # The browser discards the refresh token, so it is kept short.
  access_token_validity  = 60
  id_token_validity      = 60
  refresh_token_validity = 1

  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "days"
  }

  enable_token_revocation       = true
  prevent_user_existence_errors = "ENABLED"
}

# Cognito's own default look. Required for a managed login (version 2) domain,
# otherwise the login pages show an error. Can be restyled later at no cost.
resource "aws_cognito_managed_login_branding" "web" {
  user_pool_id = aws_cognito_user_pool.main.id
  client_id    = aws_cognito_user_pool_client.web.id

  use_cognito_provided_values = true

  depends_on = [aws_cognito_user_pool_domain.main]
}

# The only group the application code uses. Membership is granted by hand with
# an IAM principal (admin-add-user-to-group); there is no self-service path.
# A "developers" group is not needed: every signed-in user is a developer.
resource "aws_cognito_user_group" "admin" {
  name         = var.cognito_admin_group_name
  user_pool_id = aws_cognito_user_pool.main.id
  description  = "LiveFolio administrators. Read by the API as COGNITO_ADMIN_GROUP."
}
