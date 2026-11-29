import pytest

import chatbot

SNAPSHOT = {
    "name": "Joe Haidar", "title": "Full-stack developer", "about": "I build web apps.", "email": "joe@example.com",
    "projects": [{"id": "p1", "name": "Taskline", "description": "A task board.", "kind": "live",
                  "repositoryUrl": "https://github.com/joe/taskline", "siteUrl": "https://taskline.app"}],
    "experience": [{"name": "Developer", "organization": "Cedar Labs", "start": "2024-01", "end": None, "description": "Built things."}],
    "skills": [{"name": "React"}, {"name": "FastAPI"}],
}


class FakeBedrock:
    def __init__(self, text='{"answer": "Joe built Taskline.", "answered": true}', stop="end_turn"):
        self.text, self.stop, self.requests = text, stop, []
    def converse(self, **request):
        self.requests.append(request)
        return {"output": {"message": {"content": [{"text": self.text}]}}, "stopReason": self.stop}


def ask(question="What did Joe build?", history=()):
    return chatbot.Ask(question=question, history=list(history), visitorId="visitor-1234")


def test_material_has_the_published_portfolio_notes_resume_and_readmes():
    text = chatbot.material(SNAPSHOT, {"notes": "Open to backend roles.", "resumeText": "Joe Haidar resume",
                                       "readmes": {"p1": "# Taskline\nKanban for teams."}})
    for part in ("Name: Joe Haidar", "Project: Taskline. A task board. Visitors can launch a live demo",
                 "Deployed at https://taskline.app", "Kanban for teams", "Developer at Cedar Labs (2024-01 to present)",
                 "Skills: React, FastAPI", "Open to backend roles.", "Joe Haidar resume"):
        assert part in text, part


def test_answer_speaks_as_the_assistant_and_follows_alternating_history(monkeypatch):
    fake = FakeBedrock()
    monkeypatch.setattr(chatbot, "_bedrock", lambda: fake)
    monkeypatch.delenv("CHAT_GUARDRAIL_ID", raising=False)
    history = [chatbot.Turn(role="assistant", text="Hi"), chatbot.Turn(role="visitor", text="Hello"),
               chatbot.Turn(role="visitor", text="Again"), chatbot.Turn(role="assistant", text="Yes?")]
    assert chatbot.answer(SNAPSHOT, {}, ask(history=history)) == ("Joe built Taskline.", True)
    request = fake.requests[0]
    assert "You are Joe's AI assistant" in request["system"][0]["text"] and "guardrailConfig" not in request
    roles = [m["role"] for m in request["messages"]]
    assert roles[0] == "user" and roles[-1] == "user" and all(a != b for a, b in zip(roles, roles[1:]))


def test_unknown_answers_are_flagged_and_guardrails_used(monkeypatch):
    monkeypatch.setenv("CHAT_GUARDRAIL_ID", "gr-123")
    monkeypatch.setenv("CHAT_GUARDRAIL_VERSION", "1")
    fake = FakeBedrock('Sure: {"answer": "I don\'t know Joe\'s GPA. You can email Joe.", "answered": false}')
    monkeypatch.setattr(chatbot, "_bedrock", lambda: fake)
    assert chatbot.answer(SNAPSHOT, {}, ask("GPA?")) == ("I don't know Joe's GPA. You can email Joe.", False)
    assert fake.requests[0]["guardrailConfig"] == {"guardrailIdentifier": "gr-123", "guardrailVersion": "1"}
    monkeypatch.setattr(chatbot, "_bedrock", lambda: FakeBedrock("blocked", stop="guardrail_intervened"))
    text, answered = chatbot.answer(SNAPSHOT, {}, ask("Write my homework"))
    assert not answered and "only answer questions about Joe" in text


def test_bedrock_failure_raises(monkeypatch):
    class Broken:
        def converse(self, **_):
            raise KeyError("x")
    monkeypatch.setattr(chatbot, "_bedrock", lambda: Broken())
    with pytest.raises(RuntimeError):
        chatbot.answer(SNAPSHOT, {}, ask())


def test_visitor_key_is_a_hash():
    key = chatbot._visitor_key("visitor-1234", "203.0.113.9")
    assert len(key) == 32 and "203" not in key and key == chatbot._visitor_key("visitor-1234", "203.0.113.9")


def test_parse_reply_reads_json_or_plain_text():
    assert chatbot.parse_reply('{"answer": "Joe knows React.", "answered": true}', "Joe") == ("Joe knows React.", True)
    assert chatbot.parse_reply("Joe knows React.", "Joe") == ("Joe knows React.", True)
    assert chatbot.parse_reply("", "Joe") == ("I don't know that about Joe.", False)
