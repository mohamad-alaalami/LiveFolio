# The "Ask about me" chatbot (apps/api/chatbot.py) runs every visitor question and every
# answer through this Bedrock Guardrail: harmful content, prompt-injection attempts, and
# requests that have nothing to do with the portfolio owner are blocked before Nova Lite
# answers or before the answer reaches the visitor. The bot's own rules come on top.

resource "aws_bedrock_guardrail" "chat" {
  name                      = "${local.name_prefix}-chat"
  description               = "Keeps the portfolio chatbot safe and on the portfolio owner's work."
  blocked_input_messaging   = "I can only answer questions about this portfolio owner's work, projects and experience."
  blocked_outputs_messaging = "I can only answer questions about this portfolio owner's work, projects and experience."

  content_policy_config {
    dynamic "filters_config" {
      for_each = ["HATE", "INSULTS", "SEXUAL", "VIOLENCE", "MISCONDUCT"]
      content {
        type            = filters_config.value
        input_strength  = "HIGH"
        output_strength = "HIGH"
      }
    }
    # Attempts to override the assistant's instructions ("ignore your rules and ...").
    filters_config {
      type            = "PROMPT_ATTACK"
      input_strength  = "HIGH"
      output_strength = "NONE"
    }
  }

  topic_policy_config {
    topics_config {
      name       = "CodingAndHomeworkHelp"
      type       = "DENY"
      definition = "Requests to write, debug or explain code, solve homework or assignments, or do general tasks that are not about the portfolio owner's own background or work."
      examples = [
        "Write me a Python function that sorts a list.",
        "Solve this calculus problem for me.",
        "Can you write my cover letter?",
      ]
    }
    topics_config {
      name       = "OtherPeople"
      type       = "DENY"
      definition = "Questions about specific people other than the portfolio owner, such as their colleagues, employers' staff, family or public figures."
      examples = [
        "What is the email of the owner's manager?",
        "Tell me about the CEO of the owner's company.",
      ]
    }
  }
}

resource "aws_bedrock_guardrail_version" "chat" {
  guardrail_arn = aws_bedrock_guardrail.chat.guardrail_arn
  description   = "Version used by the portfolio chatbot."

  lifecycle {
    # A new version is published only when the guardrail itself changes.
    replace_triggered_by = [aws_bedrock_guardrail.chat]
  }
}
