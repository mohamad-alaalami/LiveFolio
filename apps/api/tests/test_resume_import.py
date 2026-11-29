import pytest

from resume_import import _json_object, normalize


def test_json_object_ignores_text_around_it():
    assert _json_object('Sure! {"name": "Joe"} done') == {"name": "Joe"}
    with pytest.raises(ValueError):
        _json_object("no json here")


def test_normalize_keeps_only_what_the_editor_would_accept():
    found = normalize({
        "name": "  Joe   Haidar ", "title": "Full-stack developer", "about": "I build web apps.",
        "email": "not-an-email", "github": "https://github.com/joe", "linkedin": "javascript:alert(1)",
        "experience": [
            {"name": "Developer", "organization": "Cedar Labs", "start": "2024-01", "end": None, "description": "Built things."},
            {"name": "Bad dates", "organization": "X", "start": "2024-05", "end": "2023-01"},
            {"name": "", "organization": "No title"},
            "not an object",
        ],
        "education": [{"name": "Computer Science", "organization": "LAU", "start": "Sept 2018", "end": "2022-06"}],
        "skills": ["React", "react", {"name": "Docker"}, ""],
        "projects": [
            {"name": "Taskline", "description": "A task board.", "repositoryUrl": "https://github.com/joe/taskline"},
            {"name": "Elsewhere", "description": "x", "repositoryUrl": "https://gitlab.com/joe/x"},
            {"name": "", "description": "nameless"},
        ],
    })
    assert found.name == "Joe Haidar" and found.email == "" and found.linkedin == ""
    assert found.github == "https://github.com/joe"
    assert [e["name"] for e in found.experience] == ["Developer", "Bad dates"]
    assert found.experience[1]["end"] is None  # an end before the start is dropped, not the role
    # "Sept 2018" is not a month the editor accepts, and an end month needs a start month.
    assert found.education[0]["start"] is None and found.education[0]["end"] is None
    assert [s["name"] for s in found.skills] == ["React", "Docker"]
    assert found.projects == [
        {"name": "Taskline", "description": "A task board.", "repositoryUrl": "https://github.com/joe/taskline"},
        {"name": "Elsewhere", "description": "x", "repositoryUrl": ""},
    ]
