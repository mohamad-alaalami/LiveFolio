import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import errors, sql
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from portfolio_storage import publish_draft, read_published, rollback_publication, save_draft


@pytest.fixture(scope="module")
def database():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests.")
    schema = f"a02_test_{uuid4().hex}"
    engine = create_engine(
        make_url(url).set(drivername="postgresql+psycopg"),
        connect_args={"options": f"-c search_path={schema}"},
    )
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
        with engine.connect() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            command.upgrade(config, "head")
        yield url, schema, engine, config
    finally:
        with psycopg.connect(url, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        engine.dispose()


@pytest.fixture
def db(database):
    url, schema, _, _ = database
    with psycopg.connect(url, options=f"-c search_path={schema}") as connection:
        try:
            yield connection
        finally:
            connection.rollback()


def create_user(db, subject):
    return db.execute(
        "INSERT INTO users (cognito_issuer, cognito_subject) VALUES (%s, %s) RETURNING id",
        ("https://issuer.example.test/pool", subject),
    ).fetchone()[0]


def create_portfolio(db, owner, subdomain):
    return db.execute(
        "INSERT INTO portfolios (owner_id, subdomain) VALUES (%s, %s) RETURNING id",
        (owner, subdomain),
    ).fetchone()[0]


def create_project(db, portfolio, kind="live"):
    return db.execute(
        "INSERT INTO projects (portfolio_id, kind) VALUES (%s, %s) RETURNING id",
        (portfolio, kind),
    ).fetchone()[0]


def create_deployment(db, project, commit_sha=None, image_ref=None):
    return db.execute(
        "INSERT INTO deployments (project_id, commit_sha, image_ref) VALUES (%s, %s, %s) RETURNING id",
        (project, commit_sha, image_ref),
    ).fetchone()[0]


def test_unique_identity_owner_and_subdomain(db):
    owner = create_user(db, "owner")
    other = create_user(db, "other")
    create_portfolio(db, owner, "owner")

    with pytest.raises(errors.UniqueViolation), db.transaction():
        create_user(db, "owner")
    with pytest.raises(errors.UniqueViolation), db.transaction():
        create_portfolio(db, owner, "duplicate-owner")
    with pytest.raises(errors.UniqueViolation), db.transaction():
        create_portfolio(db, other, "owner")
    with pytest.raises(errors.CheckViolation), db.transaction():
        create_portfolio(db, other, "Invalid_Name")


def test_project_cannot_select_another_project_or_unbuilt_deployment(db):
    owner = create_user(db, "owner")
    other_owner = create_user(db, "other")
    portfolio = create_portfolio(db, owner, "owner")
    other_portfolio = create_portfolio(db, other_owner, "other")
    project = create_project(db, portfolio)
    create_project(db, portfolio, kind="regular")
    other_project = create_project(db, other_portfolio)
    working = create_deployment(db, project, "commit-one", "registry/app@digest-one")
    unfinished = create_deployment(db, project)
    other_deployment = create_deployment(db, other_project, "commit-two", "registry/app@digest-two")
    select_deployment = "UPDATE projects SET current_deployment_id = %s WHERE id = %s"

    db.execute(select_deployment, (working, project))
    for invalid_deployment in (unfinished, other_deployment):
        with pytest.raises(errors.ForeignKeyViolation), db.transaction():
            db.execute(select_deployment, (invalid_deployment, project))
    with pytest.raises(errors.ForeignKeyViolation), db.transaction():
        create_project(db, uuid4())
    with pytest.raises(errors.ForeignKeyViolation), db.transaction():
        create_deployment(db, uuid4())
    assert db.execute(
        "SELECT current_deployment_id FROM projects WHERE id = %s", (project,)
    ).fetchone()[0] == working


def test_only_owner_can_write_and_public_read_uses_live_snapshot(db):
    owner = create_user(db, "owner")
    other = create_user(db, "other")
    portfolio = create_portfolio(db, owner, "owner")
    assert read_published(db, "owner") is None
    assert not save_draft(db, other, portfolio, {"title": "Other"})
    assert not publish_draft(db, other, portfolio)
    assert save_draft(db, owner, portfolio, {"title": "Original"})
    assert publish_draft(db, owner, portfolio)
    assert not rollback_publication(db, owner, portfolio)

    assert save_draft(db, owner, portfolio, {"title": "Edited"})
    assert read_published(db, "owner") == {"title": "Original"}
    assert publish_draft(db, owner, portfolio)
    assert not rollback_publication(db, other, portfolio)
    assert read_published(db, "owner") == {"title": "Edited"}

    db.execute("UPDATE portfolios SET is_disabled = true WHERE id = %s", (portfolio,))
    assert read_published(db, "owner") is None
    assert not publish_draft(db, owner, portfolio)


def test_rollback_and_failed_publish_preserve_live_version(db):
    owner = create_user(db, "owner")
    portfolio = create_portfolio(db, owner, "owner")
    project = create_project(db, portfolio)
    deployment = create_deployment(db, project, "commit-one", "registry/app@digest-one")
    db.execute("UPDATE projects SET current_deployment_id = %s WHERE id = %s", (deployment, project))

    for title in ("Original", "Edited"):
        assert save_draft(db, owner, portfolio, {"title": title})
        assert publish_draft(db, owner, portfolio)
    assert rollback_publication(db, owner, portfolio)
    assert read_published(db, "owner") == {"title": "Original"}

    assert save_draft(db, owner, portfolio, {"title": "Third"})
    with pytest.raises(RuntimeError, match="publish failed"), db.transaction():
        assert publish_draft(db, owner, portfolio)
        raise RuntimeError("publish failed")
    assert read_published(db, "owner") == {"title": "Original"}
    assert db.execute("SELECT published_2 FROM portfolios WHERE id = %s", (portfolio,)).fetchone()[0] == {
        "title": "Edited"
    }

    assert publish_draft(db, owner, portfolio)
    assert read_published(db, "owner") == {"title": "Third"}
    assert rollback_publication(db, owner, portfolio)
    assert read_published(db, "owner") == {"title": "Original"}
    assert db.execute(
        "SELECT current_deployment_id FROM projects WHERE id = %s", (project,)
    ).fetchone()[0] == deployment


def test_database_rejects_empty_active_slot(db):
    owner = create_user(db, "owner")
    portfolio = create_portfolio(db, owner, "owner")
    for slot in (1, 2, 3):
        with pytest.raises(errors.CheckViolation), db.transaction():
            db.execute("UPDATE portfolios SET active_slot = %s WHERE id = %s", (slot, portfolio))


def test_migration_downgrade_and_upgrade(database):
    _, _, engine, config = database
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")
        command.upgrade(config, "head")
        assert connection.exec_driver_sql("SELECT count(*) FROM portfolios").scalar_one() == 0


def test_two_slot_sequence_keeps_only_current_and_previous(db):
    owner = create_user(db, "owner")
    portfolio = create_portfolio(db, owner, "owner")

    for title in ("A", "B"):
        assert save_draft(db, owner, portfolio, {"title": title})
        assert publish_draft(db, owner, portfolio)
    assert rollback_publication(db, owner, portfolio)
    assert read_published(db, "owner") == {"title": "A"}

    assert save_draft(db, owner, portfolio, {"title": "B revised"})
    assert publish_draft(db, owner, portfolio)
    assert rollback_publication(db, owner, portfolio)
    for title in ("C", "D"):
        assert save_draft(db, owner, portfolio, {"title": title})
        assert publish_draft(db, owner, portfolio)
    assert read_published(db, "owner") == {"title": "D"}
    assert rollback_publication(db, owner, portfolio)
    assert read_published(db, "owner") == {"title": "C"}


def test_portfolio_owner_uses_verified_identity(db):
    from fastapi import HTTPException

    from authorization import Identity, require_portfolio_owner

    owner = create_user(db, "owner")
    portfolio = create_portfolio(db, owner, "owner")
    issuer = "https://issuer.example.test/pool"
    assert require_portfolio_owner(db, Identity(issuer, "owner", False), portfolio) == owner

    for identity in (
        Identity(issuer, "stranger", False),
        Identity(issuer, "stranger", True),
        Identity("https://another.example.test/pool", "owner", False),
    ):
        with pytest.raises(HTTPException) as denied:
            require_portfolio_owner(db, identity, portfolio)
        assert denied.value.status_code == 404


def test_portfolio_entry_creates_once_and_only_returns_the_signed_in_account(database, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    monkeypatch.setenv("DATABASE_URL", psycopg.conninfo.make_conninfo(
        url, options=f"-c search_path={schema}"
    ))
    monkeypatch.setenv("RESERVED_PORTFOLIO_SUBDOMAINS", "platform")

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    with TestClient(create_app(TestVerifier())) as client:
        owner = {"Authorization": "Bearer entry-owner"}
        other = {"Authorization": "Bearer entry-other"}
        assert client.get("/api/portfolio").status_code == 401
        assert client.post("/api/portfolio", json={"subdomain": "example"}).status_code == 401
        assert client.get("/api/portfolio", headers=owner).json() is None
        assert client.post("/api/portfolio", headers=owner, json={"subdomain": "Not Valid"}).status_code == 422
        assert client.post("/api/portfolio", headers=owner, json={"subdomain": "example", "owner_id": "other"}).status_code == 422
        assert client.post("/api/portfolio", headers=owner, json={"subdomain": "platform"}).status_code == 409

        def create(name):
            return client.post("/api/portfolio", headers=owner, json={"subdomain": name})

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(create, ["entry-one", "entry-two"]))
        assert sorted([first.status_code, second.status_code]) == [200, 201]
        assert first.json() == second.json()
        returning = client.get("/api/portfolio", headers=owner)
        assert returning.json() == first.json()
        assert returning.headers["Cache-Control"] == "no-store"
        assert client.get("/api/portfolio", headers=other).json() is None
        collision = client.post("/api/portfolio", headers=other, json={"subdomain": first.json()["subdomain"]})
        assert collision.status_code == 409


def test_record_sections_persist_in_order_and_are_owner_scoped(db, database, monkeypatch):
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    monkeypatch.setenv("DATABASE_URL", psycopg.conninfo.make_conninfo(
        url, options=f"-c search_path={schema}"
    ))

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    owner = {"Authorization": "Bearer records-owner"}
    other = {"Authorization": "Bearer records-other"}
    path = "/api/portfolio/records"

    with TestClient(create_app(TestVerifier())) as client:
        assert client.get(path).status_code == 401
        assert client.patch(path, json={"section": "skills", "entries": []}).status_code == 401
        assert client.get(path, headers=owner).status_code == 404
        assert client.post("/api/portfolio", headers=owner, json={"subdomain": "record-test"}).status_code == 201
        assert client.get(path, headers=owner).json() == {"education": [], "experience": [], "skills": []}

        def save(section, entries):
            return client.patch(path, headers=owner, json={"section": section, "entries": entries})

        assert save("education", [{"name": "BS", "organization": "AUB"}]).status_code == 200
        assert save("experience", [{"name": "Engineer", "organization": "Example"}]).status_code == 200
        assert save("skills", [{"name": "Python"}, {"name": "SQL"}]).status_code == 200
        assert save("skills", [{"name": "SQL"}, {"name": "Python 3"}]).status_code == 200
        assert save("education", [{"name": "BS", "organization": "AUB", "start": "2025-01", "end": "2024-12"}]).status_code == 422
        assert save("skills", [{"name": "  "}]).status_code == 422
        assert save("profile", []).status_code == 422
        assert client.get(path, headers=other).status_code == 404
        assert client.patch(path, headers=other, json={"section": "skills", "entries": []}).status_code == 404

        saved = client.get(path, headers=owner)
        assert saved.headers["Cache-Control"] == "no-store"
        assert [item["name"] for item in saved.json()["skills"]] == ["SQL", "Python 3"]
        assert saved.json()["experience"][0]["name"] == "Engineer"
        assert saved.json()["education"][0]["organization"] == "AUB"
        assert save("skills", [{"name": "SQL"}]).json()["skills"] == [{"name": "SQL"}]

    with db.transaction():
        # This test uses HTTP transactions, so remove its dedicated account and portfolio.
        db.execute("DELETE FROM portfolios WHERE subdomain = 'record-test'")
        db.execute("DELETE FROM users WHERE cognito_subject = 'records-owner'")
    db.commit()


def test_project_editor_saves_videos_and_checks_ownership(database, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    monkeypatch.setenv("DATABASE_URL", psycopg.conninfo.make_conninfo(
        url, options=f"-c search_path={schema}"
    ))

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    monkeypatch.delenv("PROJECT_VIDEO_BUCKET", raising=False)
    monkeypatch.setenv("PROJECT_VIDEO_DIR", str(tmp_path))
    path = "/api/portfolio/projects"
    owner = {"Authorization": "Bearer project-owner"}
    other = {"Authorization": "Bearer project-other"}
    regular = {"name": "Notes", "kind": "regular"}
    live = {
        "name": "Live notes", "kind": "live",
        "repositoryUrl": "https://github.com/example/notes",
        "source": {
            "revision": "main", "dockerfilePath": "Dockerfile",
            "containerPort": 8000, "healthCheckPath": "/health",
        },
    }

    with TestClient(create_app(TestVerifier())) as client:
        assert client.get(path).status_code == 401
        assert client.post(path, json=regular).status_code == 401
        assert client.post("/api/portfolio", headers=owner, json={"subdomain": "projects-test"}).status_code == 201
        assert client.post("/api/portfolio", headers=other, json={"subdomain": "projects-other"}).status_code == 201
        for invalid in [
            regular | {"videoUrl": "javascript:alert(1)"},
            live | {"source": None},
            live | {"repositoryUrl": "https://example.com/example/notes"},
            live | {"source": live["source"] | {"dockerfilePath": "../Dockerfile"}},
        ]:
            assert client.post(path, headers=owner, json=invalid).status_code == 422

        for project in (regular, live):
            created = client.post(path, headers=owner, json=project)
            assert created.status_code == 201
            item_path = f"{path}/{created.json()['id']}"
            assert not created.json()["hasVideo"]
            assert not created.json()["hasDeployment"]
            assert client.get(path, headers=other).json() == []
            assert client.put(item_path, headers=other, json=project).status_code == 404
            assert client.delete(item_path, headers=other).status_code == 404
            video_path = item_path + "/video"
            mp4 = b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00"
            upload_headers = owner | {"Content-Type": "video/mp4"}
            assert client.put(video_path, headers=other | {"Content-Type": "video/mp4"}, content=mp4).status_code == 404
            assert client.put(video_path, headers=upload_headers, content=b"invalid").status_code == 422
            assert client.put(video_path, headers=owner, content=mp4).status_code == 415
            assert client.put(video_path, headers=upload_headers, content=mp4).json() == {"hasVideo": True}
            with monkeypatch.context() as scoped:
                scoped.setattr("project_editor.MAX_VIDEO_BYTES", len(mp4))
                assert client.put(video_path, headers=upload_headers, content=mp4).status_code == 200
                assert client.put(video_path, headers=upload_headers, content=mp4 + b"x").status_code == 413
            assert client.get(video_path, headers=other).status_code == 404
            assert client.get(video_path, headers=owner).content == mp4
            edited = project | {"name": "Updated"}
            assert client.put(item_path, headers=owner, json=edited).json()["hasVideo"]
            assert client.delete(video_path, headers=owner).status_code == 204
            assert client.get(video_path, headers=owner).status_code == 404
            assert client.delete(item_path, headers=owner).status_code == 204
            assert client.get(path, headers=owner).json() == []


def test_owner_image_uploads_validate_and_persist(database, monkeypatch, tmp_path):
    from io import BytesIO

    from fastapi.testclient import TestClient
    from PIL import Image

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    monkeypatch.setenv("DATABASE_URL", psycopg.conninfo.make_conninfo(
        url, options=f"-c search_path={schema}"
    ))
    monkeypatch.delenv("PORTFOLIO_MEDIA_BUCKET", raising=False)
    monkeypatch.setenv("PORTFOLIO_MEDIA_DIR", str(tmp_path))

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    owner = {"Authorization": "Bearer image-owner"}
    other = {"Authorization": "Bearer image-other"}
    png = BytesIO()
    Image.new("RGB", (8, 8)).save(png, "PNG")
    upload = owner | {"Content-Type": "image/png"}
    with TestClient(create_app(TestVerifier())) as client:
        for headers, name in ((owner, "image-owner"), (other, "image-other")):
            assert client.post("/api/portfolio", headers=headers, json={"subdomain": name}).status_code == 201
        project = client.post("/api/portfolio/projects", headers=owner, json={
            "name": "Example", "kind": "regular",
        }).json()
        project_image = f"/api/portfolio/projects/{project['id']}/image"
        for path in ("/api/portfolio/portrait", project_image):
            assert client.put(path, content=png.getvalue()).status_code == 401
            assert client.put(path, headers=owner, content=png.getvalue()).status_code == 415
            assert client.put(path, headers=upload, content=b"invalid").status_code == 422
            assert client.put(path, headers=upload, content=b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
            assert client.put(path, headers=upload, content=png.getvalue()).status_code == 204
            assert client.get(path, headers=owner).content == png.getvalue()
            assert client.get(path, headers=other).status_code == 404
        unauthorized_upload = other | {"Content-Type": "image/png"}
        assert client.put(project_image, headers=unauthorized_upload, content=png.getvalue()).status_code == 404
        assert client.delete(project_image, headers=other).status_code == 404
        project = client.get("/api/portfolio/projects", headers=owner).json()[0]
        assert project["hasImage"] and "imageKey" not in project
        assert client.delete(project_image, headers=owner).status_code == 204
        assert client.get(project_image, headers=owner).status_code == 404


def test_personal_draft_autosave_does_not_modify_published_snapshot(database, monkeypatch):
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    owner = {"Authorization": "Bearer draft-owner"}
    other = {"Authorization": "Bearer draft-other"}
    path = "/api/portfolio/draft/personal"
    with TestClient(create_app(TestVerifier())) as client:
        assert client.patch(path, json={"name": "Unauthorized"}).status_code == 401
        for headers, label in ((owner, "draft-owner"), (other, "draft-other")):
            assert client.post("/api/portfolio", headers=headers, json={"subdomain": label}).status_code == 201
        with psycopg.connect(dsn) as conn:
            conn.execute("""
                UPDATE portfolios SET
                    draft = '{"portraitKey":"private-key","skills":[{"name":"Python"}]}',
                    published_1 = '{"about":"old"}', active_slot = 1, is_published = true
                WHERE subdomain = 'draft-owner'
            """)
        assert client.patch(path, headers=owner, json={"about": "New biography"}).status_code == 204
        assert client.patch(path, headers=owner, json={"name": "Sam"}).status_code == 204
        assert client.patch(path, headers=owner, json={"website": "javascript:alert(1)"}).status_code == 422
        assert client.patch(path, headers=owner, json={"published_1": {"about": "bad"}}).status_code == 422
        draft = client.get(path, headers=owner)
        assert draft.json()["about"] == "New biography"
        assert draft.json()["name"] == "Sam"
        assert draft.headers["Cache-Control"] == "no-store"
        assert "portraitKey" not in draft.json()
        assert client.get(path, headers=other).json()["about"] == ""
        assert client.patch(path, headers=owner, json={"template": "split"}).status_code == 204
        assert client.get(path, headers=owner).json()["template"] == "split"
        assert client.patch(path, headers=owner, json={"template": "unknown"}).status_code == 422
        with psycopg.connect(dsn) as conn:
            stored, published = conn.execute("""
                SELECT draft, published_1 FROM portfolios WHERE subdomain = 'draft-owner'
            """).fetchone()
            assert stored["portraitKey"] == "private-key"
            assert stored["skills"] == [{"name": "Python"}]
            assert stored["template"] == "split"
            assert published == {"about": "old"}


def test_admin_overview_and_stop_use_database_project_identity(db, database, monkeypatch):
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)
    with psycopg.connect(dsn) as connection:
        owner = create_user(connection, "admin-overview-owner")
        portfolio = create_portfolio(connection, owner, "admin-overview")
        project = create_project(connection, portfolio)

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, token == "admin")

    def stop(method, path, body):
        if method == "GET":
            assert path == f"/v1/previews/{project}"
            return {"projectId": str(project), "portfolioId": str(portfolio), "state": "READY",
                    "previewSessionId": "preview-original", "taskArn": "internal"}
        assert (method, path) == ("POST", "/v1/previews/stop")
        assert body["portfolioId"] == str(portfolio)
        assert body["projectId"] == str(project)
        return {"projectId": str(project), "state": "STOPPED", "taskArn": "internal",
                "previewSessionId": "preview-original"}

    monkeypatch.setattr("admin.preview_request", stop)
    with TestClient(create_app(TestVerifier())) as client:
        admin = {"Authorization": "Bearer admin"}
        developer = {"Authorization": "Bearer developer"}
        path = f"/api/admin/projects/{project}/stop"
        body = {"previewSessionId": "preview-original"}
        assert client.post(path, headers=developer, json=body).status_code == 403
        assert client.post(f"/api/admin/projects/{uuid4()}/stop", headers=admin, json=body).status_code == 404
        assert client.post(path, headers=admin, json=body).json() == {"projectId": str(project), "state": "STOPPED"}
        overview = client.get("/api/admin/overview?limit=100", headers=admin)
        assert overview.headers["Cache-Control"] == "no-store"
        assert any(item["id"] == str(project) for item in overview.json()["projects"])


def test_publication_copies_only_saved_data_and_preserves_reservation(database, monkeypatch):
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    owner = {"Authorization": "Bearer publish-owner"}
    other = {"Authorization": "Bearer publish-other"}
    public = "/api/public/portfolios/publish-owner"
    action = "/api/portfolio/publication"
    draft = "/api/portfolio/draft/personal"

    with TestClient(create_app(TestVerifier())) as client:
        assert client.post(action).status_code == 401
        assert client.delete(action).status_code == 401
        assert client.post(action, headers=other).status_code == 404
        assert client.post("/api/portfolio", headers=owner, json={"subdomain": "invalid.host"}).status_code == 422
        assert client.post("/api/portfolio", headers=owner, json={"subdomain": "publish-owner", "template": "spotlight"}).status_code == 201
        assert client.get(public).status_code == 404
        assert client.patch(draft, headers=owner, json={"name": "Original"}).status_code == 204
        project = client.post("/api/portfolio/projects", headers=owner,
                              json={"kind": "regular", "name": "First project"}).json()
        assert client.post(action, headers=owner).json()["published"]
        assert client.patch(draft, headers=owner, json={"name": "New draft"}).status_code == 204
        assert client.delete(f"/api/portfolio/projects/{project['id']}", headers=owner).status_code == 204
        published = client.get(public)
        assert published.headers["Cache-Control"] == "no-store"
        assert published.json()["name"] == "Original"
        assert published.json()["template"] == "spotlight"
        assert published.json()["projects"] == [{"id": project["id"], "kind": "regular", "name": "First project",
                                                 "repositoryUrl": None, "description": "", "screenshotUrl": None}]
        assert client.delete(action, headers=owner).status_code == 204
        assert client.get(public).status_code == 404
        assert client.post("/api/portfolio", headers=other, json={"subdomain": "publish-owner"}).status_code == 409
        assert client.post(action, headers=owner).status_code == 200
        assert client.get(public).json() == {"name": "New draft", "template": "spotlight", "projects": []}
        with psycopg.connect(dsn) as conn:
            conn.execute("UPDATE portfolios SET is_disabled = true WHERE subdomain = 'publish-owner'")
        assert client.get(public).status_code == 404
        assert client.post(action, headers=owner).status_code == 403


def test_publication_rollback_keeps_exactly_two_versions(database, monkeypatch):
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    owner = {"Authorization": "Bearer rollback-owner"}
    other = {"Authorization": "Bearer rollback-other"}
    publication = "/api/portfolio/publication"
    rollback = publication + "/rollback"
    draft = "/api/portfolio/draft/personal"
    public = "/api/public/portfolios/rollback-owner"
    with TestClient(create_app(TestVerifier())) as client:
        assert client.post(rollback).status_code == 401
        assert client.post(rollback, headers=other).status_code == 404
        assert client.post("/api/portfolio", headers=owner, json={"subdomain": "rollback-owner"}).status_code == 201
        assert client.post("/api/portfolio", headers=other, json={"subdomain": "rollback-other"}).status_code == 201
        assert client.post(rollback, headers=owner).status_code == 409

        def publish_version(name):
            assert client.patch(draft, headers=owner, json={"name": name}).status_code == 204
            result = client.post(publication, headers=owner)
            assert result.status_code == 200
            assert client.get(public).json()["name"] == name
            return result.json()

        assert not publish_version("A")["canRollback"]
        assert client.post(rollback, headers=owner).status_code == 409
        assert publish_version("B")["canRollback"]
        assert client.post(rollback, headers=other).status_code == 409
        assert client.get(public).json()["name"] == "B"
        assert client.post(rollback, headers=owner).status_code == 200
        assert client.get(public).json()["name"] == "A"
        assert client.get(draft, headers=owner).json()["name"] == "B"
        publish_version("B prime")
        assert client.post(rollback, headers=owner).status_code == 200
        assert client.get(public).json()["name"] == "A"
        publish_version("C")
        publish_version("D")
        with psycopg.connect(dsn) as conn:
            active, first, second = conn.execute("""
                SELECT active_slot, published_1->>'name', published_2->>'name'
                FROM portfolios WHERE subdomain = 'rollback-owner'
            """).fetchone()
        assert {first, second} == {"C", "D"}
        assert (first, second)[active - 1] == "D"
        assert client.get(publication, headers=owner).json()["canRollback"]
        assert client.post(rollback, headers=owner).status_code == 200
        assert client.get(public).json()["name"] == "C"
        assert client.get(draft, headers=owner).json()["name"] == "D"
        assert client.delete(publication, headers=owner).status_code == 204
        assert not client.get(publication, headers=owner).json()["canRollback"]
        assert client.post(rollback, headers=owner).status_code == 409
        assert client.get(public).status_code == 404


def test_public_portfolio_reads_only_the_requested_active_snapshot(database, monkeypatch):
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    with TestClient(create_app(TestVerifier())) as client:
        owners = {}
        for label in ("a17-hasan", "a17-malek"):
            headers = {"Authorization": f"Bearer {label}"}
            owners[label] = headers
            project = {"kind": "regular", "name": f"{label} project"}
            assert client.post("/api/portfolio", headers=headers, json={"subdomain": label}).status_code == 201
            assert client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": label}).status_code == 204
            assert client.post("/api/portfolio/projects", headers=headers, json=project).status_code == 201
            assert client.post("/api/portfolio/publication", headers=headers).status_code == 200

        public = "/api/public/portfolios"
        for label in owners:
            response = client.get(f"{public}/{label}")
            assert response.status_code == 200
            assert response.headers["Cache-Control"] == "no-store"
            assert response.json()["name"] == label
            assert [project["name"] for project in response.json()["projects"]] == [f"{label} project"]
        assert client.get(f"{public}/a17-missing").status_code == 404
        assert client.delete("/api/portfolio/publication", headers=owners["a17-hasan"]).status_code == 204
        assert client.get(f"{public}/a17-hasan").status_code == 404
        assert client.get(f"{public}/a17-malek").json()["name"] == "a17-malek"


def test_live_build_retry_and_failed_redeploy_keep_working_image(database, monkeypatch):
    from fastapi import HTTPException
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    owner = {"Authorization": "Bearer deploy-owner"}
    other = {"Authorization": "Bearer deploy-other"}
    submissions = []
    build_status = "BUILDING"

    def preview(method, path, payload=None):
        if method == "POST":
            assert path == "/v1/deployments"
            submissions.append(payload)
            if len(submissions) == 1:
                raise HTTPException(503)
            return {
                "requestId": payload["requestId"], "projectId": payload["projectId"],
                "jobId": f"job-{len(submissions)}", "state": "QUEUED",
            }
        return {
            "jobId": path.rsplit("/", 1)[-1], "projectId": submissions[-1]["projectId"],
            "portfolioId": submissions[-1]["portfolioId"], "state": build_status,
            "commitSha": "commit-a", "imageUri": "registry/sample@sha256:abc",
        }

    monkeypatch.setattr("project_builds.preview_request", preview)
    with TestClient(create_app(TestVerifier())) as client:
        for headers, name in ((owner, "deploy-owner"), (other, "deploy-other")):
            assert client.post("/api/portfolio", headers=headers, json={"subdomain": name}).status_code == 201
        projects = "/api/portfolio/projects"
        regular = client.post(projects, headers=owner, json={"name": "Regular", "kind": "regular"}).json()
        assert client.post(f"{projects}/{regular['id']}/deployment", headers=owner).status_code == 409
        live = client.post(projects, headers=owner, json={
            "name": "Live", "kind": "live", "repositoryUrl": "https://github.com/example/live",
            "source": {"revision": "main", "dockerfilePath": "Dockerfile",
                       "containerPort": 8000, "healthCheckPath": "/health"},
        }).json()
        path = f"{projects}/{live['id']}/deployment"
        variables = f"{projects}/{live['id']}/variables"
        first_config = {"environmentVariables": {"NODE_ENV": "production", "LOG_LEVEL": "info"}}
        next_config = {"environmentVariables": {"NODE_ENV": "production", "FEATURE_ENABLED": "true"}}
        assert client.get(variables).status_code == 401
        assert client.put(variables, json=first_config).status_code == 401
        assert client.get(variables, headers=other).status_code == 404
        assert client.put(variables, headers=other, json=first_config).status_code == 404
        assert client.put(f"{projects}/{regular['id']}/variables", headers=owner, json=first_config).status_code == 404
        assert client.get(variables, headers=owner).json() == {"environmentVariables": {}}
        for invalid in (
            {"environmentVariables": {"invalid-name": "test"}},
            {"environmentVariables": {"LOG_LEVEL": 1}},
            {"environmentVariables": {}, "secrets": {"EXAMPLE": "test"}},
        ):
            assert client.put(variables, headers=owner, json=invalid).status_code == 422
        assert client.put(variables, headers=owner, json=first_config).status_code == 204
        saved = client.get(variables, headers=owner)
        assert saved.json() == first_config
        assert saved.headers["Cache-Control"] == "no-store"
        assert "environmentVariables" not in client.get(projects, headers=owner).text
        assert submissions == []
        assert client.post(path).status_code == 401
        assert client.post(path, headers=other).status_code == 404
        assert client.get(path, headers=owner).json() == {"state": None, "hasDeployment": False}
        assert client.post(path, headers=owner).status_code == 503
        assert client.get(path, headers=owner).json()["state"] == "SUBMITTING"
        assert client.put(variables, headers=owner, json=next_config).status_code == 204
        assert client.get(variables, headers=owner).json() == next_config
        assert len(submissions) == 1
        assert client.post(path, headers=owner).status_code == 202
        assert submissions[0] == submissions[1]
        assert submissions[1]["environmentVariables"] == first_config["environmentVariables"]
        assert client.post(path, headers=owner).json()["state"] == "QUEUED"
        assert len(submissions) == 2
        assert client.get(path, headers=owner).json()["state"] == "BUILDING"
        build_status = "IMAGE_READY"
        assert client.get(path, headers=owner).json() == {"state": "IMAGE_READY", "hasDeployment": True}
        with psycopg.connect(dsn) as conn:
            working = conn.execute("SELECT current_deployment_id FROM projects WHERE id = %s",
                                   (live["id"],)).fetchone()[0]
        assert client.post(path, headers=owner).status_code == 202
        assert submissions[2]["requestId"] != submissions[1]["requestId"]
        assert submissions[2]["environmentVariables"] == next_config["environmentVariables"]
        assert submissions[2]["secretNames"] == []
        build_status = "FAILED"
        assert client.get(path, headers=owner).json() == {"state": "FAILED", "hasDeployment": True}
        with psycopg.connect(dsn) as conn:
            assert conn.execute("SELECT current_deployment_id FROM projects WHERE id = %s",
                                (live["id"],)).fetchone()[0] == working


def test_public_launch_prewarms_only_published_ready_projects_and_reuses_runtime(database, monkeypatch):
    from uuid import uuid4

    from fastapi import HTTPException
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    owner = {"Authorization": "Bearer preview-owner"}
    foreign = {"Authorization": "Bearer preview-foreign"}
    project_path = "/api/portfolio/projects"
    publication = "/api/portfolio/publication"
    public = "/api/public/portfolios/preview-owner"
    visits = {}
    starts = []
    active_tasks = set()
    heartbeats = []
    state = "STARTING"
    preview_url = "https://d123example.cloudfront.net"

    def preview(method, path, payload=None, **kwargs):
        if path.startswith("/v1/project-domains/"):
            project_id = path.rsplit("/", 1)[-1]
            assert project_id in {live, pending, another}
            return {
                "portfolioId": portfolio_id, "projectId": project_id,
                "state": "PROVISIONING" if project_id == pending else "READY",
            }
        if path == "/v1/portfolio-visits":
            assert payload["portfolioId"] == portfolio_id
            assert payload["projectIds"] == sorted([live, another])
            assert payload["deploymentJobIds"] == {project: "job-test-" + project for project in payload["projectIds"]}
            session = visits.setdefault(payload["requestId"], {"id": "vs-" + uuid4().hex, "allowed": payload["projectIds"]})
            # The preview service owns prewarm policy and reuses an already-running task.
            active_tasks.add(payload["projectIds"][0])
            return {
                "portfolioId": portfolio_id, "visitorSessionId": session["id"],
                "policy": {"startupTimeoutSeconds": 180, "heartbeatIntervalSeconds": 30},
                "previews": [{"taskArn": "internal"}],
            }
        if path == "/v1/visitor-sessions/heartbeat":
            heartbeats.append(payload)
            return {}
        if path == "/v1/previews/start":
            assert method == "POST"
            assert payload["portfolioId"] == portfolio_id
            assert payload["deploymentJobId"] == "job-test-" + payload["projectId"]
            allowed = next((session["allowed"] for session in visits.values()
                            if session["id"] == payload["visitorSessionId"]), [])
            if payload["projectId"] not in allowed:
                raise HTTPException(403)
            active_tasks.add(payload["projectId"])
            starts.append(payload)
        else:
            assert method == "GET" and path == f"/v1/previews/{launch_project}"
        return {
            "projectId": launch_project, "portfolioId": portfolio_id, "state": state,
            "previewUrl": preview_url, "taskArn": "internal",
        }

    monkeypatch.setattr("public_previews.preview_request", preview)
    with TestClient(create_app(TestVerifier())) as client:
        portfolio_id = client.post("/api/portfolio", headers=owner,
                                   json={"subdomain": "preview-owner"}).json()["id"]
        client.post("/api/portfolio", headers=foreign, json={"subdomain": "preview-foreign"})

        def project(name, headers=owner, kind="live"):
            data = {"kind": kind, "name": name}
            if kind == "live":
                data.update(repositoryUrl="https://github.com/example/app", source={
                    "revision": "main", "dockerfilePath": "Dockerfile",
                    "containerPort": 8000, "healthCheckPath": "/health",
                })
            result = client.post(project_path, headers=headers, json=data)
            assert result.status_code == 201
            return result.json()["id"]

        def deploy(project_id):
            with psycopg.connect(dsn) as conn:
                deployment_id = conn.execute("""
                    INSERT INTO deployments(project_id, commit_sha, image_ref, build_job_id)
                    VALUES (%s, 'abc', 'image', %s) RETURNING id
                """, (project_id, "job-test-" + project_id)).fetchone()[0]
                conn.execute("UPDATE projects SET current_deployment_id = %s WHERE id = %s",
                             (deployment_id, project_id))

        live, pending, another, no_build = (project(name) for name in ("Live", "Pending", "Another", "No build"))
        launch_project = min(live, another)
        regular = project("Regular", kind="regular")
        foreign_id = project("Foreign", headers=foreign)
        for project_id in (live, pending, another, foreign_id):
            deploy(project_id)
        visit_path = f"{public}/preview/visit"
        visit_body = {"requestId": str(uuid4())}
        assert client.post(visit_path, json=visit_body).status_code == 404
        assert client.post(publication, headers=owner).status_code == 200
        assert client.post(publication, headers=foreign).status_code == 200
        assert client.delete(f"{project_path}/{live}", headers=owner).status_code == 204
        draft_id = project("Draft")
        deploy(draft_id)
        project_info = client.get(public).json()["projects"]
        assert {p["id"] for p in project_info if p.get("canLaunch")} == {live, pending, another}
        views_path = f"{public}/views"
        view_id = str(uuid4())
        assert client.post(views_path, json={"requestId": view_id},
                           headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert client.post(views_path, json={"requestId": view_id}).status_code == 204
        assert client.post(views_path, json={"requestId": view_id}).status_code == 204
        assert client.post(views_path, json={"requestId": str(uuid4())}).status_code == 204
        assert client.get("/api/portfolio/dashboard").status_code == 401
        assert client.get("/api/portfolio/dashboard", headers=foreign).json()["totalViews"] == 0
        activity = client.get("/api/portfolio/dashboard", headers=owner)
        assert activity.headers["Cache-Control"] == "no-store"
        assert activity.json()["totalViews"] == 2
        assert activity.json()["viewsLast30Days"] == 2
        assert sum(day["views"] for day in activity.json()["dailyViews"]) == 2
        assert client.post(visit_path, json={**visit_body, "projectIds": [foreign_id]}).status_code == 422
        assert client.post(visit_path, json=visit_body, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert not visits

        first = client.post(visit_path, json=visit_body)
        assert first.status_code == 200
        assert first.headers["Cache-Control"] == "no-store"
        assert client.post(visit_path, json=visit_body).json() == first.json()
        second = client.post(visit_path, json={"requestId": str(uuid4())})
        assert second.json()["visitorSessionId"] != first.json()["visitorSessionId"]
        assert active_tasks == {launch_project}
        assert not starts
        sid = first.json()["visitorSessionId"]
        launch_body = {"visitorSessionId": sid, "requestId": str(uuid4())}

        def action(project_id, name="launch"):
            return f"{public}/preview/projects/{project_id}/{name}"

        for blocked in (regular, no_build, foreign_id, draft_id):
            assert client.post(action(blocked), json=launch_body).status_code == 404
        assert client.post(action(pending), json=launch_body).json() == {"state": "DOMAIN_PENDING"}
        assert client.post(action(launch_project), json={**launch_body, "visitorSessionId": "vs-" + "0" * 32}).status_code == 403
        assert client.post(action(launch_project), json=launch_body).json() == {"state": "STARTING"}
        assert client.post(action(launch_project), json=launch_body).json() == {"state": "STARTING"}
        activity = client.get("/api/portfolio/dashboard", headers=owner).json()
        assert activity["totalPreviewLaunches"] == 1
        assert client.get("/api/portfolio/dashboard", headers=foreign).json()["totalPreviewLaunches"] == 0
        beat = f"{public}/preview/heartbeat"
        assert client.put(beat, json={"visitorSessionId": sid, "activeProjectId": foreign_id}).status_code == 404
        assert client.put(beat, json={"visitorSessionId": sid, "activeProjectId": launch_project}).status_code == 204
        assert heartbeats[-1]["activeProjectId"] == launch_project
        assert len(starts) == 2
        assert active_tasks == {launch_project}
        on_demand = max(live, another)
        assert on_demand not in active_tasks
        launch_project = on_demand
        assert client.post(action(on_demand), json={**launch_body, "requestId": str(uuid4())}).json() == {"state": "STARTING"}
        assert client.get("/api/portfolio/dashboard", headers=owner).json()["totalPreviewLaunches"] == 2
        assert active_tasks == {live, another}
        state = "READY"
        assert client.get(action(launch_project, "status")).json() == {"state": "READY", "url": preview_url + "/"}
        preview_url = "https://d123example.cloudfront.net.evil.example"
        assert client.get(action(launch_project, "status")).status_code == 503
        state = "FAILED"
        assert client.get(action(launch_project, "status")).json() == {"state": "FAILED"}
        assert client.post(action(launch_project), json={**launch_body, "requestId": str(uuid4())}).json() == {"state": "FAILED"}
        assert client.get("/api/portfolio/dashboard", headers=owner).json()["totalPreviewLaunches"] == 2
        assert client.delete(publication, headers=owner).status_code == 204
        assert client.get(action(launch_project, "status")).status_code == 404
        assert client.post(action(launch_project), json=launch_body).status_code == 404


def test_admin_summary_reports_current_counts_and_handles_missing_upstream(db, monkeypatch):
    from fastapi import HTTPException
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app
    from portfolio_entry import portfolio_db

    before = db.execute("""
        SELECT (SELECT count(*) FROM users),
               (SELECT count(*) FROM portfolios WHERE is_published AND NOT is_disabled),
               (SELECT count(*) FROM deployments WHERE build_state = 'FAILED')
    """).fetchone()
    live = create_portfolio(db, create_user(db, "summary-owner"), "summary-live")
    disabled = create_portfolio(db, create_user(db, "summary-disabled"), "summary-disabled")
    create_user(db, "summary-no-portfolio")
    for portfolio, owner in db.execute(
        "SELECT id, owner_id FROM portfolios WHERE id IN (%s, %s)", (live, disabled)
    ):
        publish_draft(db, owner, portfolio)
    db.execute("UPDATE portfolios SET is_disabled = true WHERE id = %s", (disabled,))
    project = create_project(db, live)
    image = create_deployment(db, project, "ok", "private-image")
    db.execute("UPDATE projects SET current_deployment_id = %s WHERE id = %s", (image, project))
    failed = create_deployment(db, project)
    pending = create_deployment(db, project)
    db.execute("UPDATE deployments SET build_state = 'FAILED', created_at = now() WHERE id = %s", (failed,))
    db.execute("""
        UPDATE deployments SET build_state = 'BUILDING', build_job_id = 'job-summary',
            created_at = now() + interval '1 second' WHERE id = %s
    """, (pending,))

    def preview(method, path):
        assert method == "GET"
        if path == f"/v1/previews/{project}":
            return {"projectId": str(project), "portfolioId": str(live), "state": "HEALTH_CHECKING",
                    "taskArn": "private-task"}
        if path == "/v1/deployments/job-summary":
            return {"projectId": str(project), "portfolioId": str(live), "state": "FAILED",
                    "jobId": "job-summary", "secretNames": ["PRIVATE_NAME"]}
        if path.startswith("/v1/previews/"):
            return {"projectId": path.rsplit("/", 1)[-1], "state": "STOPPED"}
        if path.startswith("/v1/deployments/"):
            job = path.rsplit("/", 1)[-1]
            actual_project = db_pending_projects[job]
            return {"projectId": str(actual_project), "jobId": job, "state": "BUILDING"}
        pytest.fail(f"Unexpected request {path}")

    db_pending_projects = dict(db.execute("""
        SELECT build_job_id, project_id FROM deployments
        WHERE build_state IN ('QUEUED', 'VALIDATING', 'BUILDING') AND build_job_id IS NOT NULL
    """))
    monkeypatch.setattr("admin.preview_request", preview)

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, token == "admin")

    # Keep fixtures isolated in the test transaction even when the route releases
    # its read transaction before fetching status.
    from unittest.mock import patch

    app = create_app(TestVerifier())
    app.dependency_overrides[portfolio_db] = lambda: db
    with patch.object(type(db), "commit", autospec=True), TestClient(app) as client:
        path = "/api/admin/overview/summary"
        admin = {"Authorization": "Bearer admin"}
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"Authorization": "Bearer developer"}).status_code == 403
        response = client.get(path, headers=admin)
        assert response.headers["Cache-Control"] == "no-store"
        body = response.json()
        assert body["users"] == before[0] + 3
        assert body["publishedPortfolios"] == before[1] + 1
        assert body["runningPreviews"] == 1
        assert body["failedDeployments"] == before[2] + 2
        assert body["recentActivity"][0]["id"] == str(pending)
        assert body["recentActivity"][0]["state"] == "FAILED"
        assert len(body["recentActivity"]) <= 10
        assert all(value not in response.text for value in ("private-task", "private-image", "PRIVATE_NAME"))

        def unavailable(*args):
            raise HTTPException(503)

        monkeypatch.setattr("admin.preview_request", unavailable)
        degraded = client.get(path, headers=admin).json()
        assert degraded["publishedPortfolios"] == body["publishedPortfolios"]
        assert degraded["runningPreviews"] is None
        assert degraded["failedDeployments"] is None
        assert degraded["recentActivity"][0]["state"] == "BUILDING"

        monkeypatch.setattr("admin.STATUS_LIMIT", 0)
        monkeypatch.setattr("admin.preview_request", lambda *args: pytest.fail("Status limit was exceeded"))
        limited = client.get(path, headers=admin).json()
        assert limited["runningPreviews"] is None
        assert limited["failedDeployments"] is None


def test_admin_portfolio_filter_disable_restore_and_audit(database, monkeypatch):
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)
    with psycopg.connect(dsn) as db:
        owner = create_user(db, "a24-alice")
        alice = create_portfolio(db, owner, "a24-alice")
        publish_draft(db, owner, alice, {"name": "Original"})
        publish_draft(db, owner, alice, {"name": "Published version"})
        save_draft(db, owner, alice, {"name": "Private draft"})
        other = create_user(db, "a24-bob")
        bob = create_portfolio(db, other, "a24-bob")
        publish_draft(db, other, bob, {"name": "Bob"})
        draft = create_portfolio(db, create_user(db, "a24-draft"), "a24-draft")
        no_portfolio = create_user(db, "a24-awaiting")

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, token == "admin-a24")

    path = f"/api/admin/portfolios/{alice}/visibility"
    public = "/api/public/portfolios/a24-alice"
    other_public = "/api/public/portfolios/a24-bob"
    headers = {"Authorization": "Bearer admin-a24"}
    developer = {"Authorization": "Bearer a24-alice"}
    with TestClient(create_app(TestVerifier())) as client:
        def users(**params):
            response = client.get("/api/admin/users", params={"q": "A24", **params}, headers=headers)
            assert response.status_code == 200
            assert response.headers["Cache-Control"] == "no-store"
            return response.json()

        assert client.get("/api/admin/users").status_code == 401
        assert client.put(path, headers=developer, json={"disabled": True}).status_code == 403
        assert client.put(path, headers=headers, json={"disabled": "true"}).status_code == 422
        assert client.put(f"/api/admin/portfolios/{uuid4()}/visibility", headers=headers,
                          json={"disabled": True}).status_code == 404
        assert client.put(f"/api/admin/portfolios/{draft}/visibility", headers=headers,
                          json={"disabled": True}).status_code == 409
        assert [item["portfolio"]["id"] for item in users(status="published")["items"]] == [str(alice), str(bob)]
        assert users(limit=1)["hasMore"]
        assert users(limit=1, offset=1)["items"][0]["portfolio"]["id"] == str(bob)
        assert users(q="a24-bob")["items"][0]["portfolio"]["subdomain"] == "a24-bob"
        assert users(q="%")["items"] == []
        assert users(status="no-portfolio")["items"] == [
            {"id": str(no_portfolio), "subject": "a24-awaiting", "portfolio": None},
        ]
        assert client.get(public).json()["name"] == "Published version"

        for _ in range(2):
            disabled = client.put(path, headers=headers, json={"disabled": True})
            assert disabled.json()["disabled"]
            assert disabled.headers["Cache-Control"] == "no-store"
        assert client.get(public).status_code == 404
        assert client.get(other_public).json()["name"] == "Bob"
        assert users(status="disabled")["items"][0]["portfolio"]["id"] == str(alice)
        assert client.post("/api/portfolio/publication", headers=developer).status_code == 403

        restored = client.put(path, headers=headers, json={"disabled": False})
        assert restored.status_code == 200
        assert restored.json()["disabled"] is False
        assert client.get(public).json()["name"] == "Published version"
        assert client.get(other_public).json()["name"] == "Bob"

    with psycopg.connect(dsn) as db:
        assert db.execute("""
            SELECT actor_issuer, actor_subject, action
            FROM portfolio_audit_events WHERE portfolio_id = %s ORDER BY created_at
        """, (alice,)).fetchall() == [
            ("https://issuer.example.test/pool", "admin-a24", "DISABLED"),
            ("https://issuer.example.test/pool", "admin-a24", "RESTORED"),
        ]
        assert db.execute("SELECT count(*) FROM portfolio_audit_events WHERE portfolio_id = %s",
                          (bob,)).fetchone() == (0,)
        assert db.execute("SELECT draft->>'name', published_1->>'name', active_slot FROM portfolios WHERE id = %s",
                          (alice,)).fetchone() == ("Private draft", "Original", 2)


def test_admin_deployment_history_refresh_retry_and_audit(database, monkeypatch):
    from fastapi import HTTPException
    from fastapi.testclient import TestClient
    from psycopg.types.json import Jsonb

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)
    with psycopg.connect(dsn) as db:
        owner = create_user(db, "a25-owner")
        portfolio = create_portfolio(db, owner, "a25-preview")
        project = create_project(db, portfolio)
        working = create_deployment(db, project, "last", "last-image")
        db.execute("UPDATE projects SET current_deployment_id = %s WHERE id = %s", (working, project))
        failed = uuid4()
        configuration = {"requestId": str(failed), "portfolioDeploymentId": str(failed),
                         "projectId": str(project), "portfolioId": str(portfolio),
                         "repositoryUrl": "https://github.com/example/project", "revision": "main",
                         "environmentVariables": {"EXAMPLE": "private-setting"}}
        db.execute("""
            INSERT INTO deployments (id, project_id, build_request, build_state, build_job_id, created_at)
            VALUES (%s, %s, %s, 'BUILDING', 'old-job', now() + interval '1 millisecond')
        """, (failed, project, Jsonb(configuration)))

    class Verifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, token == "admin-a25")

    posted = []
    retry_state = "BUILDING"
    unavailable = False

    def preview(method, path, payload=None):
        if method == "POST":
            posted.append(payload)
            if len(posted) == 1:
                raise HTTPException(503)
            return {"requestId": payload["requestId"], "jobId": "retry-job", "projectId": str(project),
                    "state": "QUEUED"}
        if unavailable:
            raise HTTPException(503)
        job = path.rsplit("/", 1)[-1]
        return {"jobId": job, "portfolioId": str(portfolio), "projectId": str(project),
                "state": "FAILED" if job == "old-job" else retry_state,
                "safeFailureReason": "Container build failed", "commitSha": "next", "imageUri": "next-image"}

    monkeypatch.setattr("project_builds.preview_request", preview)
    with TestClient(create_app(Verifier())) as client:
        base = "/api/admin/deployments"
        detail = f"{base}/{failed}"
        retry = detail + "/retry"
        admin = {"Authorization": "Bearer admin-a25"}
        developer = {"Authorization": "Bearer a25-owner"}
        assert client.get(base).status_code == 401
        assert client.post(retry, headers=developer).status_code == 403
        assert client.get(f"{base}/{uuid4()}", headers=admin).status_code == 404
        assert client.post(f"{base}/{working}/retry", headers=admin).status_code == 409
        assert client.post(retry, headers=admin).status_code == 409
        unavailable = True
        history = client.get(base, headers=admin).json()["items"]
        original = next(item for item in history if item["id"] == str(failed))
        assert original["state"] == "BUILDING" and original["statusUnavailable"]
        unavailable = False
        assert next(item for item in client.get(base, headers=admin).json()["items"]
                    if item["id"] == str(failed))["state"] == "FAILED"
        current = client.get(detail, headers=admin)
        assert current.json()["canRetry"]
        assert current.json()["failureReason"] == "Container build failed"
        assert "private-setting" not in current.text and "imageUri" not in current.text

        assert client.post(retry, headers=admin).status_code == 503
        assert client.get(detail, headers=admin).json()["canRetry"]
        submitted = client.post(retry, headers=admin)
        assert submitted.status_code == 202
        retry_id = submitted.json()["id"]
        assert submitted.json()["state"] == "QUEUED"
        assert client.post(retry, headers=admin).json()["id"] == retry_id
        assert len(posted) == 2 and posted[0] == posted[1]
        assert posted[1] == configuration | {"requestId": retry_id, "portfolioDeploymentId": retry_id}
        assert not client.get(detail, headers=admin).json()["canRetry"]
        assert client.post(f"{base}/{retry_id}/retry", headers=admin).status_code == 409
        retry_state = "FAILED"
        assert client.get(f"{base}/{retry_id}", headers=admin).json()["canRetry"]
        assert client.get(f"{base}/{working}", headers=admin).json()["current"]

    with psycopg.connect(dsn) as db:
        assert db.execute("""
            SELECT retry_of, retry_actor_subject, build_state FROM deployments WHERE id = %s
        """, (retry_id,)).fetchone() == (failed, "admin-a25", "FAILED")
        assert db.execute("SELECT build_state FROM deployments WHERE id = %s", (failed,)).fetchone() == ("FAILED",)


def test_admin_containers_lists_live_tasks_and_stops_only_selected_session(database, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from fastapi import HTTPException
    from fastapi.testclient import TestClient

    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)
    with psycopg.connect(dsn) as db:
        first = create_portfolio(db, create_user(db, "a26-alice"), "a26-alice")
        second = create_portfolio(db, create_user(db, "a26-bob"), "a26-bob")
        project = create_project(db, first)
        other = create_project(db, second)
        idle = create_project(db, second)
        for entry in (project, other, idle):
            image = create_deployment(db, entry, "sha", "image")
            db.execute("UPDATE projects SET current_deployment_id = %s WHERE id = %s", (image, entry))
        db.execute("""UPDATE projects SET details = '{"name": "Weather"}' WHERE id = %s""", (project,))

    started = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()
    previews = {
        str(project): {"portfolioId": str(first), "state": "READY", "previewSessionId": "preview-a",
                       "taskArn": "internal-task-a", "startedAt": started},
        str(other): {"portfolioId": str(second), "state": "HEALTH_CHECKING", "previewSessionId": "preview-b",
                     "taskArn": "internal-task-b", "startedAt": started},
    }
    stops = []
    offline = False

    def preview(method, path, body):
        if offline:
            raise HTTPException(503)
        if method == "GET":
            target = path.rsplit("/", 1)[-1]
            return {"projectId": target, **previews.get(target, {"state": "STOPPED"})}
        assert (method, path) == ("POST", "/v1/previews/stop")
        assert body["projectId"] == str(project)
        assert body["portfolioId"] == str(first)
        stops.append(body)
        previews[str(project)]["state"] = "STOPPED"
        return {"projectId": str(project), **previews[str(project)]}

    monkeypatch.setattr("admin.preview_request", preview)

    class Verifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, token == "admin-a26")

    with TestClient(create_app(Verifier())) as client:
        admin = {"Authorization": "Bearer admin-a26"}
        developer = {"Authorization": "Bearer a26-alice"}
        base = "/api/admin/containers"
        stop = f"/api/admin/projects/{project}/stop"
        assert client.get(base).status_code == 401
        assert client.get(base, headers=developer).status_code == 403
        assert client.post(stop, headers=developer, json={"previewSessionId": "preview-a"}).status_code == 403
        monkeypatch.setattr("admin.container_page_size", 1)
        first_page = client.get(base, headers=admin).json()
        assert first_page["hasMore"]
        monkeypatch.setattr("admin.container_page_size", 100)
        response = client.get(base, headers=admin)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        visible = response.json()["items"]
        assert [entry["projectId"] for entry in visible] == [str(project), str(other)]
        assert visible[0]["owner"] == "a26-alice" and visible[0]["project"] == "Weather"
        assert visible[0]["runtimeSeconds"] >= 180
        assert [entry["state"] for entry in visible] == ["READY", "HEALTH_CHECKING"]
        assert "internal-task" not in response.text

        assert client.post(stop, headers=admin, json={"previewSessionId": "replaced"}).status_code == 409
        assert not stops
        offline = True
        assert client.get(base, headers=admin).status_code == 503
        assert client.post(stop, headers=admin, json={"previewSessionId": "preview-a"}).status_code == 503
        offline = False
        for _ in range(2):
            assert client.post(stop, headers=admin, json={"previewSessionId": "preview-a"}).json()["state"] == "STOPPED"
        assert len(stops) == 1
        assert [entry["projectId"] for entry in client.get(base, headers=admin).json()["items"]] == [str(other)]


def test_project_secret_staging_and_configuration_redeploy(database, monkeypatch):
    from fastapi.testclient import TestClient
    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)
    calls, jobs = [], {}

    class Verifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    def preview(method, path, payload=None):
        calls.append((method, path, payload))
        if path.endswith("/secrets"):
            assert payload["values"] == {"API_KEY": "sensitive-verification-value"}
            return {"projectId": project, "portfolioId": portfolio, "versionId": "a" * 64, "names": ["API_KEY"]}
        if method == "POST":
            job = "job-integration-one" if path == "/v1/deployments" else "config-integration-one"
            jobs[job] = payload
            assert not any(key.startswith("_") for key in payload)
            return {"requestId": payload["requestId"], "projectId": project, "jobId": job,
                    "state": "QUEUED" if job.startswith("job-") else "IMAGE_READY"}
        job = path.rsplit("/", 1)[-1]
        return {"jobId": job, "projectId": project, "portfolioId": portfolio,
                "state": "IMAGE_READY", "commitSha": "pinned-commit", "imageUri": "pinned-image"}

    monkeypatch.setattr("project_secrets.preview_request", preview)
    monkeypatch.setattr("project_builds.preview_request", preview)
    with TestClient(create_app(Verifier())) as client:
        owner = {"Authorization": "Bearer integration-secret-owner"}
        foreign = {"Authorization": "Bearer integration-secret-other"}
        portfolio = client.post("/api/portfolio", headers=owner, json={"subdomain": "integration-secret-owner"}).json()["id"]
        client.post("/api/portfolio", headers=foreign, json={"subdomain": "integration-secret-other"})
        project = client.post("/api/portfolio/projects", headers=owner, json={
            "kind": "live", "name": "Secret app", "repositoryUrl": "https://github.com/example/app",
            "source": {"revision": "main", "dockerfilePath": "Dockerfile", "containerPort": 8000, "healthCheckPath": "/health"},
        }).json()["id"]
        base = f"/api/portfolio/projects/{project}"
        assert client.post(base + "/deployment", headers=owner).status_code == 202
        assert client.get(base + "/deployment", headers=owner).json()["hasDeployment"]
        with psycopg.connect(dsn) as db:
            previous = db.execute("SELECT current_deployment_id FROM projects WHERE id = %s", (project,)).fetchone()[0]
        body = {"requestId": str(uuid4()), "values": {"API_KEY": "sensitive-verification-value"}}
        assert client.put(base + "/secrets", json=body).status_code == 401
        assert client.put(base + "/secrets", headers=foreign, json=body).status_code == 404
        assert client.put(base + "/secrets", headers=owner, json=body).status_code == 204
        response = client.get(base + "/secrets", headers=owner)
        assert response.json() == {"names": ["API_KEY"]}
        assert "sensitive-verification-value" not in response.text
        listed = client.get("/api/portfolio/projects", headers=owner).text
        assert "secretNames" not in listed and "secretVersionId" not in listed and "secretRevision" not in listed
        assert client.put(base + "/variables", headers=owner, json={"environmentVariables": {"API_KEY": "ordinary"}}).status_code == 422
        with psycopg.connect(dsn) as db:
            details, selected = db.execute("SELECT details, current_deployment_id FROM projects WHERE id = %s", (project,)).fetchone()
            assert "sensitive-verification-value" not in str(details)
            assert selected == previous
        assert client.post(base + "/deployment", headers=owner).status_code == 202
        assert client.get(base + "/deployment", headers=owner).json()["state"] == "IMAGE_READY"
        assert len([call for call in calls if call[:2] == ("POST", "/v1/deployments")]) == 1
        assert any(call[1] == f"/v1/projects/{project}/redeploy" and call[2]["secretNames"] == ["API_KEY"] for call in calls)
        assert client.put(base + "/secrets", headers=owner, json={"requestId": str(uuid4()), "values": {}}).status_code == 204
        assert client.get(base + "/secrets", headers=owner).json() == {"names": []}
        with psycopg.connect(dsn) as db:
            details = db.execute("SELECT details FROM projects WHERE id = %s", (project,)).fetchone()[0]
            assert "secretVersionId" not in details


def test_environment_values_migrate_to_project_secret_and_deploy_as_names(database, monkeypatch):
    from fastapi.testclient import TestClient
    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)
    calls = []

    class Verifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    def stage(method, path, payload):
        calls.append((path, payload))
        return {"projectId": project, "portfolioId": portfolio, "versionId": "b" * 64,
                "names": sorted(payload["values"])}

    def build(method, path, payload):
        calls.append((path, payload))
        return {"requestId": payload["requestId"], "projectId": project,
                "jobId": "job-environment", "state": "QUEUED"}

    monkeypatch.setattr("project_secrets.preview_request", stage)
    monkeypatch.setattr("project_builds.preview_request", build)
    with TestClient(create_app(Verifier())) as client:
        owner = {"Authorization": "Bearer environment-owner"}
        foreign = {"Authorization": "Bearer environment-foreign"}
        portfolio = client.post("/api/portfolio", headers=owner,
                                json={"subdomain": "environment-owner"}).json()["id"]
        client.post("/api/portfolio", headers=foreign, json={"subdomain": "environment-foreign"})
        project = client.post("/api/portfolio/projects", headers=owner, json={
            "kind": "live", "name": "Environment app", "repositoryUrl": "https://github.com/example/app",
            "source": {"revision": "main", "dockerfilePath": "Dockerfile",
                       "containerPort": 8000, "healthCheckPath": "/health"},
        }).json()["id"]
        base = f"/api/portfolio/projects/{project}"
        legacy = {"environmentVariables": {"NODE_ENV": "production"}}
        assert client.put(base + "/variables", headers=owner, json=legacy).status_code == 204
        assert client.get(base + "/environment", headers=foreign).status_code == 404
        assert client.get(base + "/environment", headers=owner).json() == {
            "names": [], "legacyVariables": legacy["environmentVariables"]}
        assert client.put(base + "/environment", headers=owner, json={
            "requestId": str(uuid4()), "values": {"NODE_ENV": ""}}).status_code == 422
        assert not calls
        values = {"NODE_ENV": "production", "DATABASE_URL": "postgresql://example"}
        body = {"requestId": str(uuid4()), "values": values}
        assert client.put(base + "/environment", headers=owner, json=body).status_code == 204
        assert calls[0][0] == f"/v1/projects/{project}/secrets"
        assert calls[0][1]["values"] == values
        response = client.get(base + "/environment", headers=owner)
        assert response.headers["Cache-Control"] == "no-store"
        assert response.json() == {"names": sorted(values), "legacyVariables": {}}
        with psycopg.connect(dsn) as db:
            details = db.execute("SELECT details FROM projects WHERE id = %s", (project,)).fetchone()[0]
            assert "environmentVariables" not in details
            assert all(value not in str(details) for value in values.values())
        assert client.post(base + "/deployment", headers=owner).status_code == 202
        assert calls[1][0] == "/v1/deployments"
        assert calls[1][1]["environmentVariables"] == {}
        assert calls[1][1]["secretNames"] == sorted(values)


def test_publish_queues_each_live_build_without_requiring_environment_values(database, monkeypatch):
    from uuid import UUID
    from fastapi.testclient import TestClient
    from authorization import Identity
    from main import create_app
    from preview_sync import process_project

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)

    class Verifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    owner = {"Authorization": "Bearer publish-build-owner"}
    with TestClient(create_app(Verifier())) as client:
        assert client.post("/api/portfolio", headers=owner,
                           json={"subdomain": "publish-build-owner"}).status_code == 201
        projects = "/api/portfolio/projects"
        source = {"revision": "main", "dockerfilePath": "Dockerfile",
                  "containerPort": 8000, "healthCheckPath": "/health"}
        live = client.post(projects, headers=owner, json={
            "kind": "live", "name": "Live", "repositoryUrl": "https://github.com/example/app",
            "source": source,
        }).json()["id"]
        regular = client.post(projects, headers=owner,
                              json={"kind": "regular", "name": "Recorded"}).json()["id"]
        published = client.post("/api/portfolio/publication", headers=owner)
        assert published.status_code == 200
        assert published.json()["liveProjects"] == [{"id": live, "name": "Live"}]
        public_build = f"/api/public/portfolios/publish-build-owner/projects/{live}/build"
        assert client.get(public_build).json() == {"state": "SUBMITTING"}
        assert client.get(f"/api/public/portfolios/publish-build-owner/projects/{regular}/build").status_code == 404
        with psycopg.connect(dsn) as db:
            rows = db.execute("SELECT build_request, build_state FROM deployments WHERE project_id = %s", (live,)).fetchall()
            assert len(rows) == 1 and rows[0][1] == "SUBMITTING"
            assert rows[0][0]["environmentVariables"] == {}
            assert rows[0][0]["secretNames"] == []
        assert client.post("/api/portfolio/publication", headers=owner).status_code == 200
        with psycopg.connect(dsn) as db:
            assert db.execute("SELECT count(*) FROM deployments WHERE project_id = %s", (live,)).fetchone()[0] == 1
        assert client.put(f"{projects}/{live}", headers=owner, json={
            "kind": "live", "name": "Live", "repositoryUrl": "https://github.com/example/app",
            "source": source | {"revision": "next"},
        }).status_code == 200
        assert client.post("/api/portfolio/publication", headers=owner).status_code == 200
        with psycopg.connect(dsn) as db:
            jobs = db.execute("SELECT build_request FROM deployments WHERE project_id = %s ORDER BY created_at", (live,)).fetchall()
            assert len(jobs) == 1
            first = db.execute("SELECT id FROM deployments WHERE project_id = %s", (live,)).fetchone()[0]
            db.execute("UPDATE deployments SET build_state = 'IMAGE_READY', commit_sha = 'abc', image_ref = 'image' WHERE id = %s", (first,))
            db.execute("UPDATE projects SET current_deployment_id = %s WHERE id = %s", (first, live))
            process_project(db, UUID(live))
            jobs = db.execute("SELECT build_request FROM deployments WHERE project_id = %s ORDER BY created_at", (live,)).fetchall()
            assert len(jobs) == 2
            assert jobs[-1][0]["revision"] == "next"
