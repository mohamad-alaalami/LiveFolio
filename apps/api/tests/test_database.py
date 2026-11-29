import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import errors, sql
from psycopg.types.json import Jsonb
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


@pytest.fixture(autouse=True)
def static_site(tmp_path, monkeypatch):
    # Published portfolios are written as static files; tests use a local directory.
    monkeypatch.setenv("PUBLISHED_DIR", str(tmp_path / "site"))
    monkeypatch.delenv("PUBLISHED_BUCKET", raising=False)
    monkeypatch.delenv("PUBLISHED_DISTRIBUTION_ID", raising=False)
    return tmp_path / "site"


def finish_jobs(dsn, rounds=60):
    """Run the publishing worker until nothing is left to do (delays skipped)."""
    from publish_pipeline import run_once

    with psycopg.connect(dsn) as db:
        for _ in range(rounds):
            db.execute("""UPDATE publish_jobs SET next_attempt_at = now(), lease_until = NULL
                          WHERE state IN ('PENDING', 'BUILDING', 'PUBLISHING')""")
            db.commit()
            if not run_once(db):
                return
    raise AssertionError("publish jobs did not finish")


def publish_now(client, headers, dsn, expect="SUCCEEDED"):
    accepted = client.post("/api/portfolio/publication", headers=headers)
    assert accepted.status_code == 202
    finish_jobs(dsn)
    status = client.get("/api/portfolio/publication", headers=headers).json()
    assert status["job"]["state"] == expect, status
    return status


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


def test_demo_video_daily_counts_and_cascade(db):
    from demo_video import counts
    owner = create_user(db, "video-quota-owner")
    portfolio = create_portfolio(db, owner, "video-quota")
    project = create_project(db, portfolio)
    other = create_project(db, portfolio)
    def job(pid, state, produced=False, kind="film", yesterday=False):
        db.execute("""INSERT INTO demo_video_jobs(id,portfolio_id,project_id,kind,state,language,produced,fingerprint,created_at)
            VALUES (%s,%s,%s,%s,%s,'en-US',%s,'test',now() - %s::interval)""",
            (uuid4(), portfolio, pid, kind, state, produced, "1 day" if yesterday else "0 days"))
    job(project, "ACCEPTED", True)
    job(project, "DISCARDED", True)
    job(project, "FAILED")
    job(project, "RUNNING")
    job(project, "READY", True, yesterday=True)
    job(project, "READY", kind="plan")
    job(other, "READY", True)
    assert counts(db, portfolio, project) == {"projectRemaining": 0, "accountRemaining": 6, "runsRemaining": 2, "plansRemaining": 9}
    db.execute("DELETE FROM projects WHERE id=%s", (project,))
    assert db.execute("SELECT count(*) FROM demo_video_jobs WHERE project_id=%s", (project,)).fetchone()[0] == 0


def test_demo_video_owner_flow_idempotency_and_acceptance(database, monkeypatch):
    from fastapi.testclient import TestClient
    from authorization import Identity
    from main import create_app
    import demo_video as video
    import lumi
    from io import BytesIO
    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setattr(lumi, "_github_readme", lambda *_: "A task board")
    monkeypatch.setattr(lumi, "_github_token_for", lambda *_: None)
    monkeypatch.setattr(video, "eligibility", lambda *_: ("deploy", ("video-flow", {"name": "Owner"})))
    plan = {"language": "en-US", "steps": [{"action": "scroll", "narration": "Explore the board."}]}
    remote_jobs, starts, stored = {}, [], []
    def remote(method, path, payload=None):
        if path.endswith('/configuration'): return {"languages": [{"code": "en-US", "name": "English"}]}
        if method == "POST":
            starts.append(payload)
            kind = "plan" if path.endswith('/plans') else "film"
            remote_id = kind + '-' + uuid4().hex
            remote_jobs[remote_id] = {"kind": kind, "state": "READY", **({"plan": plan} if kind == "plan" else
                {"result": {"videoUrl": "https://draft.s3.us-east-1.amazonaws.com/video.mp4", "skipped": []}})}
            return {"jobId": remote_id}
        if method == "DELETE": return None
        return remote_jobs[path.rsplit('/', 1)[1]]
    monkeypatch.setattr(video, "preview_request", remote)
    monkeypatch.setattr(video, "store_video", lambda key, stream, content: stored.append((key, stream.read(), content)))
    class Download(BytesIO):
        status = 200
    class Opener:
        def open(self, *args, **kwargs): return Download(b'\0\0\0\x18ftypisom' + b'\0'*24)
    monkeypatch.setattr(video, "build_opener", lambda *_: Opener())
    class Verifier:
        def verify(self, token): return Identity("https://issuer.example.test/pool", token, False)
    with TestClient(create_app(Verifier())) as client:
        headers = {"Authorization": "Bearer video-flow-owner"}
        client.post('/api/portfolio', headers=headers, json={"subdomain": "video-flow"})
        with psycopg.connect(dsn) as db:
            portfolio = db.execute("SELECT id FROM portfolios WHERE subdomain='video-flow'").fetchone()[0]
            pid = create_project(db, portfolio)
        base = f'/api/projects/{pid}/ai-video'
        assert client.get(base+'/limits').status_code == 401
        draft = {"requestId": str(uuid4()), "language": "en-US"}
        response = client.post(base+'/plan', headers=headers, json=draft)
        assert response.status_code == 200, response.text
        plan_id = response.json()['jobId']
        assert client.post(base+'/plan', headers=headers, json=draft).json()['jobId'] == plan_id
        assert len(starts) == 1
        assert client.get(base+'/'+plan_id, headers=headers).json()['plan'] == plan
        filmed = client.post(base+'/film', headers=headers, json={"requestId": str(uuid4()), "language": "en-US", "planJobId": plan_id, "plan": plan})
        assert filmed.status_code == 200, filmed.text
        film_id = filmed.json()['jobId']
        assert client.get(base+'/'+film_id, headers={"Authorization": "Bearer stranger"}).status_code == 404
        accepted = client.post(base+'/'+film_id+'/accept', headers=headers, json={"replace": False})
        assert accepted.status_code == 200, accepted.text
        assert stored[0][0] == f'project-videos/{portfolio}/{pid}/{film_id}.mp4'
        assert client.post(base+'/'+film_id+'/accept', headers=headers, json={}).status_code == 200
        assert len(stored) == 1
        with psycopg.connect(dsn) as db:
            assert db.execute("SELECT produced,state FROM demo_video_jobs WHERE id=%s", (film_id,)).fetchone() == (True, 'ACCEPTED')
        # The flag marks the current video as Lumi's; removing the video clears it.
        def listed():
            return next(p for p in client.get('/api/portfolio/projects', headers=headers).json() if p["id"] == str(pid))
        assert listed()["aiVideoJobId"] == film_id and listed()["hasVideo"]
        assert client.delete(f'/api/portfolio/projects/{pid}/video', headers=headers).status_code == 204
        assert "aiVideoJobId" not in listed() and not listed()["hasVideo"]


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


def test_retired_templates_move_to_their_replacements(database):
    # 0010 moves Spotlight to Classic; 0011 then moves Classic and Split to Index.
    _, _, engine, config = database
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0009_refresh_published_types")
        owners, portfolios = [], {}
        for template in ("spotlight", "split"):
            owner = connection.exec_driver_sql(
                "INSERT INTO users (cognito_issuer, cognito_subject) "
                "VALUES ('https://issuer.example.test/pool', %(subject)s) RETURNING id",
                {"subject": f"{template}-owner"}).scalar_one()
            owners.append(owner)
            snapshot = f'{{"template": "{template}", "name": "Ada"}}'
            portfolios[template] = connection.exec_driver_sql("""
                INSERT INTO portfolios (owner_id, subdomain, draft, published_1, active_slot, is_published)
                VALUES (%(owner)s, %(subdomain)s, %(snapshot)s, %(snapshot)s, 1, true)
                RETURNING id""", {"owner": owner, "subdomain": f"{template}-site", "snapshot": snapshot}).scalar_one()
        connection.exec_driver_sql("""
            INSERT INTO publish_jobs (portfolio_id, action, state, snapshot)
            VALUES (%(portfolio)s, 'publish', 'PENDING', '{"template": "spotlight"}')""",
            {"portfolio": portfolios["spotlight"]})
        connection.commit()

        def templates(portfolio):
            draft, published = connection.exec_driver_sql(
                "SELECT draft, published_1 FROM portfolios WHERE id = %(id)s", {"id": portfolio}).one()
            assert draft["name"] == published["name"] == "Ada"
            return draft["template"], published["template"]

        try:
            command.upgrade(config, "0010_retire_spotlight")
            assert templates(portfolios["spotlight"]) == ("classic", "classic")
            assert templates(portfolios["split"]) == ("split", "split")
            connection.commit()
            command.upgrade(config, "head")
            for portfolio in portfolios.values():
                assert templates(portfolio) == ("index", "index")
                actions = connection.exec_driver_sql(
                    "SELECT action FROM publish_jobs WHERE portfolio_id = %(id)s AND state = 'PENDING'",
                    {"id": portfolio}).scalars().all()
                assert "sync" in actions
            pending = connection.exec_driver_sql(
                "SELECT snapshot->>'template' FROM publish_jobs WHERE portfolio_id = %(id)s AND action = 'publish'",
                {"id": portfolios["spotlight"]}).scalar_one()
            assert pending == "index"
        finally:
            connection.rollback()
            for portfolio in portfolios.values():
                connection.exec_driver_sql("DELETE FROM portfolios WHERE id = %(id)s", {"id": portfolio})
            for owner in owners:
                connection.exec_driver_sql("DELETE FROM users WHERE id = %(id)s", {"id": owner})
            connection.commit()
            command.upgrade(config, "head")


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
        # A deployed site link must be https; it is saved with the project.
        assert client.post("/api/portfolio/projects", headers=owner, json={
            "name": "Insecure", "kind": "regular", "siteUrl": "http://example.com"}).status_code == 422
        project = client.post("/api/portfolio/projects", headers=owner, json={
            "name": "Example", "kind": "regular", "siteUrl": "https://example.vercel.app",
        }).json()
        assert project["siteUrl"] == "https://example.vercel.app/"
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

        # With the portrait check on, a photo without a face is refused and never stored:
        # the previous portrait stays. Project images are not portraits and are not checked.
        import portrait_check

        class NoFace:
            def detect_moderation_labels(self, **_):
                return {"ModerationLabels": []}

            def detect_faces(self, **_):
                return {"FaceDetails": []}

        monkeypatch.setenv("PORTRAIT_CHECK_REGION", "us-east-1")
        monkeypatch.setattr(portrait_check, "_rekognition", NoFace)
        landscape = BytesIO()
        Image.new("RGB", (8, 8), "green").save(landscape, "PNG")
        stored = len(list(tmp_path.rglob("*.png")))
        refused = client.put("/api/portfolio/portrait", headers=upload, content=landscape.getvalue())
        assert refused.status_code == 422 and refused.json()["error"]["code"] == "portrait_no_face"
        assert client.get("/api/portfolio/portrait", headers=owner).content == png.getvalue()
        assert len(list(tmp_path.rglob("*.png"))) == stored
        assert client.put(project_image, headers=upload, content=landscape.getvalue()).status_code == 204

        # A project image gets suggested alt text (Nova Lite), which the owner can edit or clear.
        import alt_text

        class Describe:
            def converse(self, **_):
                return {"output": {"message": {"content": [{"text": "A green test card."}]}}}

        monkeypatch.setenv("IMAGE_ALT_TEXT_REGION", "us-east-1")
        monkeypatch.setattr(alt_text, "_bedrock", Describe)
        assert client.put(project_image, headers=upload, content=landscape.getvalue()).status_code == 204
        projects = lambda: client.get("/api/portfolio/projects", headers=owner).json()[0]
        assert projects()["imageAlt"] == "A green test card."
        alt_path = project_image + "/alt"
        assert client.put(alt_path, headers=other, json={"alt": "x"}).status_code == 404
        assert client.put(alt_path, headers=owner, json={"alt": "  Taskline board,  three columns "}).status_code == 204
        assert projects()["imageAlt"] == "Taskline board, three columns"
        assert client.put(alt_path, headers=owner, json={"alt": "x" * 251}).status_code == 422
        assert client.put(alt_path, headers=owner, json={"alt": ""}).status_code == 204
        assert "imageAlt" not in projects()
        client.put(alt_path, headers=owner, json={"alt": "Kept until the image goes"})
        assert client.delete(project_image, headers=owner).status_code == 204
        assert "imageAlt" not in projects()
        assert client.put(alt_path, headers=owner, json={"alt": "No image"}).status_code == 404

        # GitHub token: stored in Secrets Manager, only the login returns to the client,
        # delete removes it. Build requests for live projects include the secret name.
        import github_token
        import json as _json

        class FakeSecrets:
            def __init__(self):
                self.store = {}

            def create_secret(self, Name, SecretString, Tags):
                self.store[Name] = SecretString

            def put_secret_value(self, SecretId, SecretString):
                self.store[SecretId] = SecretString

            def delete_secret(self, SecretId, ForceDeleteWithoutRecovery):
                self.store.pop(SecretId, None)

        class FakeGithubResponse:
            def __init__(self, body):
                self._body = body
            def read(self):
                return self._body.encode("utf-8")
            def __enter__(self):
                return self
            def __exit__(self, *_):
                pass

        monkeypatch.setenv("GITHUB_TOKEN_SECRET_PREFIX", "/livefolio/test/platform/github-tokens/")
        fake = FakeSecrets()
        monkeypatch.setattr(github_token, "_secrets_client", lambda: fake)
        monkeypatch.setattr(github_token, "urlopen", lambda req, timeout: FakeGithubResponse(_json.dumps({"login": "joe-haidar"})))

        assert client.get("/api/portfolio/github-token", headers=owner).json() == {"connected": False, "login": None}
        assert client.put("/api/portfolio/github-token", headers=owner, json={"token": "github_pat_" + "a" * 30}).json() == {"connected": True, "login": "joe-haidar"}
        stored_name = next(iter(fake.store))
        assert stored_name.startswith("/livefolio/test/platform/github-tokens/")
        assert fake.store[stored_name].startswith("github_pat_")
        assert client.get("/api/portfolio/github-token", headers=owner).json() == {"connected": True, "login": "joe-haidar"}
        # Replace.
        assert client.put("/api/portfolio/github-token", headers=owner, json={"token": "github_pat_" + "b" * 30}).status_code == 200
        assert fake.store[stored_name].startswith("github_pat_bbb")
        # Delete.
        assert client.delete("/api/portfolio/github-token", headers=owner).status_code == 204
        assert fake.store == {}
        assert client.get("/api/portfolio/github-token", headers=owner).json() == {"connected": False, "login": None}
        # Other owner has their own, empty record.
        assert client.get("/api/portfolio/github-token", headers=other).json() == {"connected": False, "login": None}

        # Lumi: suggest a polish for the project description using Nova Lite (faked).
        import lumi

        class FakeBedrock:
            def __init__(self, reply):
                self.reply = reply
                self.calls = []
            def converse(self, **request):
                self.calls.append(request)
                return {"output": {"message": {"content": [{"text": self.reply}]}}}

        monkeypatch.setenv("IMAGE_ALT_TEXT_REGION", "us-east-1")  # Lumi uses this region
        monkeypatch.setattr(lumi, "_bedrock", lambda: FakeBedrock("A task board for small teams."))
        polish = client.post("/api/portfolio/lumi/suggest", headers=owner, json={
            "action": "polish", "field": "project_description",
            "current_text": "it is a task board thingy for small teams u know",
        })
        assert polish.status_code == 200 and polish.json()["text"] == "A task board for small teams."
        # Empty text: 422 with a friendly message.
        empty = client.post("/api/portfolio/lumi/suggest", headers=owner, json={
            "action": "polish", "field": "project_description", "current_text": "   ",
        })
        assert empty.status_code == 422 and empty.json()["error"]["code"] == "empty_text"
        # Three headlines come as options.
        monkeypatch.setattr(lumi, "_bedrock", lambda: FakeBedrock("Backend engineer building reliable APIs\nAPIs, queues, databases — shipped\nFull-stack developer with a backend heart"))
        heads = client.post("/api/portfolio/lumi/suggest", headers=owner, json={"action": "headlines", "field": "title"})
        assert heads.status_code == 200 and len(heads.json()["options"]) == 3

        # Resume import: read finds content and plans; apply fills only empty fields and
        # adds only entries the portfolio does not have. The owner's own bio stays.
        import resume_import
        resume = {
            "name": "Joe Haidar", "title": "Full-stack developer", "about": "From the resume.",
            "email": "joe@example.com", "github": "https://github.com/joe", "linkedin": "",
            "experience": [{"name": "Developer", "organization": "Cedar Labs", "start": "2024-01", "end": None, "description": "Built things."}],
            "education": [], "skills": ["React", "Docker"],
            "projects": [{"name": "Example", "description": "Duplicate of an existing project.", "repositoryUrl": ""},
                         {"name": "Taskline", "description": "A task board.", "repositoryUrl": "https://github.com/joe/taskline"}],
        }
        monkeypatch.setattr(resume_import, "_bedrock", lambda: FakeBedrock("Here you go: " + _json.dumps(resume)))
        client.patch("/api/portfolio/draft/personal", headers=owner, json={"about": "My own words.", "template": "index"})
        pdf = owner | {"Content-Type": "application/pdf"}
        assert client.post("/api/portfolio/resume/read", headers=pdf, content=b"not a pdf").status_code == 415
        read = client.post("/api/portfolio/resume/read", headers=pdf, content=b"%PDF-1.7 fake resume")
        assert read.status_code == 200
        body = read.json()
        assert "about" not in body["plan"]["fill"] and {"name", "title", "email", "github"} <= set(body["plan"]["fill"])
        assert [p["name"] for p in body["plan"]["add"]["projects"]] == ["Taskline"]
        applied = client.post("/api/portfolio/resume/apply", headers=owner, json=body["found"]).json()
        assert applied["added"] == {"experience": 1, "education": 0, "skills": 2, "projects": 1}
        personal = client.get("/api/portfolio/draft/personal", headers=owner).json()
        assert personal["about"] == "My own words." and personal["name"] == "Joe Haidar"
        records = client.get("/api/portfolio/records", headers=owner).json()
        assert [s["name"] for s in records["skills"]] == ["React", "Docker"]
        # Applying again changes nothing: everything is already there.
        again = client.post("/api/portfolio/resume/apply", headers=owner, json=body["found"]).json()
        assert again["filled"] == [] and set(again["added"].values()) == {0}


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
        with psycopg.connect(dsn) as conn:
            stored, published = conn.execute("""
                SELECT draft, published_1 FROM portfolios WHERE subdomain = 'draft-owner'
            """).fetchone()
            assert stored["portraitKey"] == "private-key"
            assert stored["skills"] == [{"name": "Python"}]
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
        assert client.post("/api/portfolio", headers=owner, json={"subdomain": "publish-owner"}).status_code == 201
        assert client.get(public).status_code == 404
        assert client.patch(draft, headers=owner, json={"name": "Original"}).status_code == 204
        project = client.post("/api/portfolio/projects", headers=owner,
                              json={"kind": "regular", "name": "First project"}).json()
        assert client.post(action, headers=owner).status_code == 202
        assert not client.get(public).status_code == 200  # nothing is public until the worker finishes
        assert publish_now(client, owner, dsn)["published"]
        assert client.patch(draft, headers=owner, json={"name": "New draft"}).status_code == 204
        assert client.delete(f"/api/portfolio/projects/{project['id']}", headers=owner).status_code == 204
        published = client.get(public)
        assert published.headers["Cache-Control"] == "no-store"
        assert published.json()["name"] == "Original"
        assert published.json()["projects"] == [{"id": project["id"], "kind": "regular", "name": "First project",
                                                 "repositoryUrl": None, "description": "", "screenshotUrl": None,
                                                 "siteUrl": None, "demoUsername": "", "demoPassword": ""}]
        assert client.delete(action, headers=owner).status_code == 204
        assert client.get(public).status_code == 404
        assert client.post("/api/portfolio", headers=other, json={"subdomain": "publish-owner"}).status_code == 409
        publish_now(client, owner, dsn)
        assert client.get(public).json() == {"name": "New draft", "template": "index", "projects": []}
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
            result = publish_now(client, owner, dsn)
            assert client.get(public).json()["name"] == name
            return result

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
            publish_now(client, headers, dsn)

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
                    INSERT INTO deployments(project_id, commit_sha, image_ref, build_job_id, build_request)
                    VALUES (%s, 'abc', 'image', %s, %s) RETURNING id
                """, (project_id, "job-test-" + project_id, Jsonb({
                    "repositoryUrl": "https://github.com/example/app", "revision": "main",
                    "dockerfilePath": "Dockerfile", "containerPort": 8000, "healthCheckPath": "/health",
                    "environmentVariables": {}}))).fetchone()[0]
                conn.execute("UPDATE projects SET current_deployment_id = %s WHERE id = %s",
                             (deployment_id, project_id))

        live, pending, another = (project(name) for name in ("Live", "Pending", "Another"))
        launch_project = min(live, another)
        regular = project("Regular", kind="regular")
        foreign_id = project("Foreign", headers=foreign)
        for project_id in (live, pending, another, foreign_id):
            deploy(project_id)
        visit_path = f"{public}/preview/visit"
        visit_body = {"requestId": str(uuid4())}
        assert client.post(visit_path, json=visit_body).status_code == 404
        publish_now(client, owner, dsn)
        publish_now(client, foreign, dsn)
        no_build = project("No build")  # created after publishing: not in the published snapshot
        assert client.delete(f"{project_path}/{live}", headers=owner).status_code == 204
        draft_id = project("Draft")
        deploy(draft_id)
        project_info = client.get(public).json()["projects"]
        assert {p["id"] for p in project_info if p.get("canLaunch")} == {live, pending, another}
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
        beat = f"{public}/preview/heartbeat"
        assert client.put(beat, json={"visitorSessionId": sid, "activeProjectId": foreign_id}).status_code == 404
        assert client.put(beat, json={"visitorSessionId": sid, "activeProjectId": launch_project}).status_code == 204
        assert heartbeats[-1]["activeProjectId"] == launch_project
        assert len(starts) == 1
        assert active_tasks == {launch_project}
        on_demand = max(live, another)
        assert on_demand not in active_tasks
        launch_project = on_demand
        assert client.post(action(on_demand), json={**launch_body, "requestId": str(uuid4())}).json() == {"state": "STARTING"}
        assert active_tasks == {live, another}
        state = "READY"
        assert client.get(action(launch_project, "status")).json() == {"state": "READY", "url": preview_url + "/"}
        preview_url = "https://d123example.cloudfront.net.evil.example"
        assert client.get(action(launch_project, "status")).status_code == 503
        state = "FAILED"
        assert client.get(action(launch_project, "status")).json() == {"state": "FAILED"}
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


def test_preview_sync_retries_and_protects_both_publication_slots(database, monkeypatch):
    from fastapi import HTTPException
    from psycopg.types.json import Jsonb
    import preview_sync

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)
    with psycopg.connect(dsn) as db:
        # This module shares a disposable schema; earlier API tests enqueue work.
        db.execute("DELETE FROM preview_sync_jobs")
        owner = create_user(db, "sync-owner")
        portfolio = create_portfolio(db, owner, "sync-owner")
        project = create_project(db, portfolio)
        db.execute("UPDATE projects SET retired = true, details = %s WHERE id = %s",
                   (Jsonb({"secretVersionId": "a" * 64}), project))
        publish_draft(db, owner, portfolio, {"projects": [{"id": str(project)}]})
        publish_draft(db, owner, portfolio, {"projects": []})
        preview_sync.enqueue(db, project_id=project)
    calls, fail, race = [], True, False

    def request(method, path, body, **kwargs):
        calls.append((path, body))
        if fail:
            raise HTTPException(503)
        if race:
            with psycopg.connect(dsn) as other:
                preview_sync.enqueue(other, project_id=project)
        return {"projectId": str(project), "portfolioId": str(portfolio), "retainedVersionIds": ["a" * 64]}

    monkeypatch.setattr(preview_sync, "preview_request", request)
    preview_sync.run_once()
    with psycopg.connect(dsn) as db:
        assert db.execute("SELECT attempts, lease_token FROM preview_sync_jobs WHERE project_id = %s", (project,)).fetchone() == (1, None)
        db.execute("UPDATE preview_sync_jobs SET next_attempt_at = now() WHERE project_id = %s", (project,))
    fail = False
    preview_sync.run_once()
    assert all(path.endswith("/secrets/retention") for path, _ in calls)
    assert calls[-1][1]["keepVersionIds"] == ["a" * 64]
    with psycopg.connect(dsn) as db:
        assert db.execute("SELECT 1 FROM preview_sync_jobs WHERE project_id = %s", (project,)).fetchone() is None
        publish_draft(db, owner, portfolio, {"projects": []})
        preview_sync.enqueue(db, project_id=project)
    race = True
    preview_sync.run_once()
    assert calls[-1][0] == f"/v1/project-domains/{project}/retire"
    with psycopg.connect(dsn) as db:
        assert db.execute("SELECT lease_token FROM preview_sync_jobs WHERE project_id = %s", (project,)).fetchone() == (None,)
    race = False
    preview_sync.run_once()
    with psycopg.connect(dsn) as db:
        assert db.execute("SELECT 1 FROM preview_sync_jobs WHERE project_id = %s", (project,)).fetchone() is None


def test_late_build_result_does_not_replace_newer_selected_deployment(db):
    from project_builds import BuildStatus, record_build_status
    owner = create_user(db, "late-build-owner")
    portfolio = create_portfolio(db, owner, "late-build-owner")
    project = create_project(db, portfolio)
    old = create_deployment(db, project)
    new = create_deployment(db, project, "new", "new-image")
    db.execute("UPDATE deployments SET created_at = now() - interval '1 minute' WHERE id = %s", (old,))
    db.execute("UPDATE projects SET current_deployment_id = %s WHERE id = %s", (new, project))
    status = BuildStatus(jobId="old-job", projectId=project, portfolioId=portfolio, state="IMAGE_READY", commitSha="old", imageUri="old-image")
    assert record_build_status(db, project, old, status, new) == new
    assert db.execute("SELECT current_deployment_id FROM projects WHERE id = %s", (project,)).fetchone()[0] == new


def test_preview_sync_recovers_submission_and_finishes_without_browser_polling(database, monkeypatch):
    from fastapi import HTTPException
    from psycopg.types.json import Jsonb
    import preview_sync

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)
    request_id = uuid4()
    with psycopg.connect(dsn) as db:
        db.execute("DELETE FROM preview_sync_jobs")
        portfolio = create_portfolio(db, create_user(db, "sync-build-owner"), "sync-build-owner")
        project = create_project(db, portfolio)
        request = {"requestId": str(request_id), "portfolioId": str(portfolio), "projectId": str(project)}
        db.execute("INSERT INTO deployments(id, project_id, build_request, build_state) VALUES (%s, %s, %s, 'SUBMITTING')",
                   (request_id, project, Jsonb(request)))
        preview_sync.enqueue(db, project_id=project)
    attempts, accepted = [], set()

    def remote(method, path, body=None):
        if method == "POST":
            attempts.append(body["requestId"])
            accepted.add(body["requestId"])
            if len(attempts) == 1:
                raise HTTPException(503)  # AWS accepted it; the response was lost.
            return {"requestId": str(request_id), "projectId": str(project), "jobId": "job-recovered", "state": "QUEUED"}
        return {"jobId": "job-recovered", "projectId": str(project), "portfolioId": str(portfolio),
                "state": "IMAGE_READY", "commitSha": "completed", "imageUri": "completed-image"}

    monkeypatch.setattr("project_builds.preview_request", remote)
    for _ in range(4):
        preview_sync.run_once()
        with psycopg.connect(dsn) as db:
            db.execute("UPDATE preview_sync_jobs SET next_attempt_at = now()")
    assert attempts == [str(request_id), str(request_id)]
    assert len(accepted) == 1
    with psycopg.connect(dsn) as db:
        assert db.execute("SELECT build_state, build_job_id FROM deployments WHERE id = %s", (request_id,)).fetchone() == ("IMAGE_READY", "job-recovered")
        assert db.execute("SELECT current_deployment_id FROM projects WHERE id = %s", (project,)).fetchone()[0] == request_id
        assert db.execute("SELECT 1 FROM preview_sync_jobs WHERE project_id = %s", (project,)).fetchone() is None


# ---------------------------------------------------------------- publishing pipeline

class FakeBuilds:
    """Stands in for the private preview service's build endpoints."""

    def __init__(self):
        self.requests = []
        self.jobs = {}
        self.steps = ["QUEUED", "BUILDING"]
        self.outcome = "IMAGE_READY"
        self.failing = set()  # project IDs whose builds fail
        self.unavailable = False  # the preview service itself is down

    def __call__(self, method, path, payload=None, **kwargs):
        if self.unavailable:
            from fastapi import HTTPException

            raise HTTPException(503)
        if method == "POST" and path == "/v1/deployments":
            self.requests.append(payload)
            job = "job-" + payload["requestId"][:12]
            self.jobs[job] = {"project": payload["projectId"], "portfolio": payload["portfolioId"], "polls": 0,
                              "outcome": "FAILED" if payload["projectId"] in self.failing else self.outcome}
            return {"requestId": payload["requestId"], "projectId": payload["projectId"], "jobId": job, "state": "QUEUED"}
        if method == "GET" and path.startswith("/v1/deployments/"):
            job = self.jobs[path.rsplit("/", 1)[1]]
            job["polls"] += 1
            state = self.steps[job["polls"] - 1] if job["polls"] <= len(self.steps) else job["outcome"]
            body = {"jobId": path.rsplit("/", 1)[1], "projectId": job["project"],
                    "portfolioId": job["portfolio"], "state": state}
            if state == "IMAGE_READY":
                body.update(commitSha="a" * 40, imageUri="123456789012.dkr.ecr.us-east-1.amazonaws.com/p:" + "a" * 12)
            if state == "FAILED":
                body["safeFailureReason"] = "Dockerfile not found at the configured path."
            return body
        raise AssertionError(f"unexpected preview request {method} {path}")


class PipelineEnv:
    def __init__(self, database, monkeypatch, tmp_path, static_site):
        from authorization import Identity
        from fastapi.testclient import TestClient
        from main import create_app

        url, schema, _, _ = database
        self.dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
        monkeypatch.setenv("DATABASE_URL", self.dsn)
        self.media = tmp_path / "media"
        monkeypatch.setenv("PORTFOLIO_MEDIA_DIR", str(self.media))
        monkeypatch.setenv("PROJECT_VIDEO_DIR", str(self.media))
        self.site = static_site
        self.builds = FakeBuilds()
        monkeypatch.setattr("project_builds.preview_request", self.builds)

        class Verifier:
            def verify(self, token):
                return Identity("https://issuer.example.test/pool", token, token.startswith("admin"))

        self.client = TestClient(create_app(Verifier()))

    def __enter__(self):
        self.client.__enter__()
        return self

    def __exit__(self, *exc):
        return self.client.__exit__(*exc)

    def headers(self, name):
        return {"Authorization": f"Bearer {name}"}

    def site_json(self, subdomain):
        import json

        path = self.site / "published" / subdomain / "site.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def sql(self, query, args=()):
        with psycopg.connect(self.dsn) as conn:
            cursor = conn.execute(query, args)
            return cursor.fetchall() if cursor.description else []

    def tick(self):
        from publish_pipeline import run_once

        with psycopg.connect(self.dsn) as db:
            db.execute("UPDATE publish_jobs SET next_attempt_at = now(), lease_until = NULL")
            db.commit()
            return run_once(db)

    def signup(self, name, subdomain):
        headers = self.headers(name)
        created = self.client.post("/api/portfolio", headers=headers, json={"subdomain": subdomain})
        assert created.status_code == 201
        return headers, created.json()["id"]

    def live_project(self, headers, name="Live", revision="main", repository="https://github.com/example/app"):
        body = {"kind": "live", "name": name, "repositoryUrl": repository,
                "source": {"revision": revision, "dockerfilePath": "Dockerfile", "containerPort": 8000,
                           "healthCheckPath": "/health"}}
        result = self.client.post("/api/portfolio/projects", headers=headers, json=body)
        assert result.status_code == 201
        return result.json()["id"], body


@pytest.fixture
def env(database, monkeypatch, tmp_path, static_site):
    with PipelineEnv(database, monkeypatch, tmp_path, static_site) as environment:
        yield environment


def test_publish_returns_at_once_then_the_worker_writes_the_static_site(env):
    headers, portfolio_id = env.signup("static-owner", "static-one")
    assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": "Ada"}).status_code == 204
    portrait = f"portfolio-images/{portfolio_id}/portrait/{uuid4()}.png"
    (env.media / portrait).parent.mkdir(parents=True)
    (env.media / portrait).write_bytes(b"\x89PNG-portrait")
    env.sql("UPDATE portfolios SET draft = draft || jsonb_build_object('portraitKey', %s::text) WHERE id = %s",
            (portrait, portfolio_id))
    assert env.client.post("/api/portfolio/projects", headers=headers,
                           json={"kind": "regular", "name": "Notes"}).status_code == 201

    first = env.client.post("/api/portfolio/publication", headers=headers)
    second = env.client.post("/api/portfolio/publication", headers=headers)
    assert first.status_code == second.status_code == 202
    assert first.json()["publishing"] and first.json()["job"]["state"] == "PENDING"
    assert first.json()["job"]["id"] == second.json()["job"]["id"]  # one job per portfolio at a time
    assert env.site_json("static-one") is None
    assert env.client.get("/api/public/portfolios/static-one").status_code == 404

    finish_jobs(env.dsn)
    status = env.client.get("/api/portfolio/publication", headers=headers).json()
    assert status["job"]["state"] == "SUCCEEDED" and status["published"] and not status["publishing"]
    content = env.site_json("static-one")
    name = portrait.rsplit("/", 1)[1]
    assert content["name"] == "Ada"
    assert content["portraitUrl"] == f"/published/static-one/media/{name}"
    assert content["projects"][0]["name"] == "Notes"
    assert (env.site / "published" / "static-one" / "media" / name).read_bytes() == b"\x89PNG-portrait"
    assert "portraitKey" not in content  # internal storage keys are never published
    assert env.sql("SELECT static_job_id IS NOT NULL FROM portfolios WHERE id = %s", (portfolio_id,)) == [(True,)]


def test_publish_builds_only_projects_whose_settings_changed(env):
    headers, portfolio_id = env.signup("build-owner", "build-one")
    project_id, body = env.live_project(headers)

    assert env.client.post("/api/portfolio/publication", headers=headers).status_code == 202
    env.tick()  # plan the builds
    env.tick()  # submit
    assert len(env.builds.requests) == 1
    status = env.client.get("/api/portfolio/publication", headers=headers).json()
    assert status["job"]["state"] == "BUILDING"
    assert status["job"]["projects"][0]["state"] in ("QUEUED", "SUBMITTING")
    assert env.site_json("build-one") is None  # nothing public while the build runs
    finish_jobs(env.dsn)
    assert env.client.get("/api/portfolio/publication", headers=headers).json()["job"]["state"] == "SUCCEEDED"
    assert env.site_json("build-one")["projects"][0]["canLaunch"] is True
    first_image = env.sql("SELECT current_deployment_id FROM projects WHERE id = %s", (project_id,))

    publish_now(env.client, headers, env.dsn)  # unchanged settings: the image is reused
    assert len(env.builds.requests) == 1
    job = env.client.get("/api/portfolio/publication", headers=headers).json()["job"]
    assert job["projects"] == [{"name": "Live", "state": "READY", "reused": True, "failure": None}]
    assert env.sql("SELECT current_deployment_id FROM projects WHERE id = %s", (project_id,)) == first_image

    body["source"]["revision"] = "release"  # changed settings: one new build
    assert env.client.put(f"/api/portfolio/projects/{project_id}", headers=headers, json=body).status_code == 200
    publish_now(env.client, headers, env.dsn)
    assert len(env.builds.requests) == 2
    assert env.builds.requests[1]["revision"] == "release"
    assert env.sql("SELECT current_deployment_id FROM projects WHERE id = %s", (project_id,)) != first_image


def test_failed_rebuild_fails_the_whole_publish_and_keeps_the_previous_version_and_image(env):
    headers, portfolio_id = env.signup("fail-owner", "fail-one")
    project_id, body = env.live_project(headers)
    assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": "Version one"}).status_code == 204
    publish_now(env.client, headers, env.dsn)
    working = env.sql("SELECT current_deployment_id FROM projects WHERE id = %s", (project_id,))
    slots = env.sql("SELECT active_slot, published_1, published_2 FROM portfolios WHERE id = %s", (portfolio_id,))

    body["source"]["revision"] = "broken"
    assert env.client.put(f"/api/portfolio/projects/{project_id}", headers=headers, json=body).status_code == 200
    assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": "Version two"}).status_code == 204
    env.builds.failing.add(project_id)
    status = publish_now(env.client, headers, env.dsn, expect="FAILED")

    assert status["job"]["failureCode"] == "BUILD_FAILED" and status["published"] and not status["publishing"]
    assert "Live: Dockerfile not found at the configured path." in status["job"]["failure"]
    assert "nothing was published" in status["job"]["failure"]
    assert status["job"]["projects"][0]["state"] == "FAILED"
    assert env.site_json("fail-one")["name"] == "Version one"  # the previous version is untouched
    assert env.site_json("fail-one")["projects"][0]["canLaunch"] is True
    assert env.client.get("/api/public/portfolios/fail-one").json()["name"] == "Version one"
    assert env.sql("SELECT current_deployment_id FROM projects WHERE id = %s", (project_id,)) == working
    assert env.sql("SELECT active_slot, published_1, published_2 FROM portfolios WHERE id = %s", (portfolio_id,)) == slots

    env.builds.failing.clear()  # the owner fixes the project and publishes again
    publish_now(env.client, headers, env.dsn)
    assert env.site_json("fail-one")["name"] == "Version two"
    assert env.sql("SELECT current_deployment_id FROM projects WHERE id = %s", (project_id,)) != working


def test_every_failing_project_is_reported_and_nothing_is_published_the_first_time(env):
    headers, portfolio_id = env.signup("part-owner", "part-one")
    good, _ = env.live_project(headers, name="Good", repository="https://github.com/example/good")
    bad, _ = env.live_project(headers, name="Bad", repository="https://github.com/example/bad")
    worse, _ = env.live_project(headers, name="Worse", repository="https://github.com/example/worse")
    assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": "Partial"}).status_code == 204
    env.builds.failing.update({bad, worse})
    status = publish_now(env.client, headers, env.dsn, expect="FAILED")

    states = {item["name"]: item for item in status["job"]["projects"]}
    assert states["Good"]["state"] == "READY"
    assert states["Bad"]["state"] == states["Worse"]["state"] == "FAILED"
    assert "2 live projects could not be built" in status["job"]["failure"]
    assert "Bad: Dockerfile not found" in status["job"]["failure"] and "Worse: Dockerfile not found" in status["job"]["failure"]
    assert not status["published"]  # a first publication stays unpublished
    assert env.site_json("part-one") is None
    assert env.client.get("/api/public/portfolios/part-one").status_code == 404
    assert env.sql("SELECT is_published, published_1, published_2 FROM portfolios WHERE id = %s", (portfolio_id,)) == [(False, None, None)]
    # The image that did build is kept, so retrying does not build it again.
    assert env.sql("SELECT current_deployment_id IS NOT NULL FROM projects WHERE id = %s", (good,)) == [(True,)]

    env.builds.failing.clear()
    before = len(env.builds.requests)
    publish_now(env.client, headers, env.dsn)
    assert len(env.builds.requests) == before + 2  # only the two that failed are built again
    assert {item["name"]: item.get("canLaunch") for item in env.site_json("part-one")["projects"]} == {
        "Good": True, "Bad": True, "Worse": True}

    # Rollback still works after a failed publish in between.
    assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": "Second"}).status_code == 204
    publish_now(env.client, headers, env.dsn)
    env.builds.failing.add(bad)
    env.sql("UPDATE projects SET details = jsonb_set(details, '{source,revision}', '\"x\"') WHERE id = %s", (bad,))
    publish_now(env.client, headers, env.dsn, expect="FAILED")
    assert env.client.post("/api/portfolio/publication/rollback", headers=headers).status_code == 200
    finish_jobs(env.dsn)
    assert env.site_json("part-one")["name"] == "Partial"


def test_rollback_unpublish_and_admin_disable_update_the_static_site(env):
    headers, portfolio_id = env.signup("pipe-sync-owner", "pipe-sync-one")
    admin = env.headers("admin-person")

    def publish(name):
        assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": name}).status_code == 204
        publish_now(env.client, headers, env.dsn)

    publish("A")
    publish("B")
    assert env.site_json("pipe-sync-one")["name"] == "B"
    assert env.client.post("/api/portfolio/publication/rollback", headers=headers).status_code == 200
    assert env.site_json("pipe-sync-one")["name"] == "B"  # the worker has not run yet
    finish_jobs(env.dsn)
    assert env.site_json("pipe-sync-one")["name"] == "A"

    disabled = env.client.put(f"/api/admin/portfolios/{portfolio_id}/visibility", headers=admin, json={"disabled": True})
    assert disabled.status_code == 200
    finish_jobs(env.dsn)
    assert env.site_json("pipe-sync-one") is None
    restored = env.client.put(f"/api/admin/portfolios/{portfolio_id}/visibility", headers=admin, json={"disabled": False})
    assert restored.status_code == 200
    finish_jobs(env.dsn)
    assert env.site_json("pipe-sync-one")["name"] == "A"

    assert env.client.delete("/api/portfolio/publication", headers=headers).status_code == 204
    finish_jobs(env.dsn)
    assert env.site_json("pipe-sync-one") is None
    folder = env.site / "published" / "pipe-sync-one"
    assert not folder.exists() or not any(path.is_file() for path in folder.rglob("*"))


def test_old_media_is_pruned_but_the_rollback_version_keeps_its_media(env):
    headers, portfolio_id = env.signup("media-owner", "media-one")
    keys = []
    for index in range(3):
        key = f"portfolio-images/{portfolio_id}/portrait/{uuid4()}.png"
        (env.media / key).parent.mkdir(parents=True, exist_ok=True)
        (env.media / key).write_bytes(b"image-" + str(index).encode())
        keys.append(key)

    def publish_with(key):
        env.sql("UPDATE portfolios SET draft = draft || jsonb_build_object('portraitKey', %s::text) WHERE id = %s",
                (key, portfolio_id))
        publish_now(env.client, headers, env.dsn)

    def media_files():
        folder = env.site / "published" / "media-one" / "media"
        return {path.name for path in folder.glob("*")} if folder.exists() else set()

    publish_with(keys[0])
    publish_with(keys[1])
    assert media_files() == {key.rsplit("/", 1)[1] for key in keys[:2]}  # both versions stay restorable
    publish_with(keys[2])
    assert media_files() == {key.rsplit("/", 1)[1] for key in keys[1:]}  # the oldest is gone


def test_storage_failure_keeps_the_previous_version(env, monkeypatch):
    import static_publisher

    headers, _ = env.signup("store-owner", "store-one")
    assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": "Stable"}).status_code == 204
    publish_now(env.client, headers, env.dsn)
    assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": "Never shown"}).status_code == 204

    def failing(subdomain, content):
        raise static_publisher.PublishError("The static site could not be written. It will be retried.")

    with monkeypatch.context() as patch:
        patch.setattr(static_publisher, "write_site", failing)
        assert env.client.post("/api/portfolio/publication", headers=headers).status_code == 202
        for _ in range(40):
            env.tick()
            state = env.sql("SELECT state FROM publish_jobs WHERE action = 'publish' ORDER BY created_at DESC LIMIT 1")[0][0]
            if state == "FAILED":
                break
        assert state == "FAILED"
    finish_jobs(env.dsn)
    status = env.client.get("/api/portfolio/publication", headers=headers).json()
    assert status["job"]["failureCode"] == "STORAGE"
    assert env.site_json("store-one")["name"] == "Stable"
    assert env.client.get("/api/public/portfolios/store-one").json()["name"] == "Stable"


def test_incomplete_live_project_fails_the_publish_and_disabled_portfolios_cannot_publish(env):
    headers, portfolio_id = env.signup("check-owner", "check-one")
    project_id, _ = env.live_project(headers)
    env.sql("UPDATE projects SET details = details - 'source' WHERE id = %s", (project_id,))
    status = publish_now(env.client, headers, env.dsn, expect="FAILED")
    assert status["job"]["failureCode"] == "BUILD_FAILED"
    assert "GitHub repository and Dockerfile" in status["job"]["failure"] and "Live" in status["job"]["failure"]
    assert not status["published"] and env.site_json("check-one") is None
    assert not env.builds.requests
    env.sql("UPDATE portfolios SET is_disabled = true WHERE id = %s", (portfolio_id,))
    assert env.client.post("/api/portfolio/publication", headers=headers).status_code == 403


def test_workers_running_together_do_one_job_once(env):
    from concurrent.futures import ThreadPoolExecutor

    headers, portfolio_id = env.signup("race-owner", "race-one")
    env.live_project(headers)
    with ThreadPoolExecutor(max_workers=4) as pool:
        posts = list(pool.map(lambda _: env.client.post("/api/portfolio/publication", headers=headers), range(4)))
    assert {post.status_code for post in posts} == {202}
    assert len({post.json()["job"]["id"] for post in posts}) == 1  # four clicks, one job
    for _ in range(40):
        with ThreadPoolExecutor(max_workers=3) as pool:  # three workers ticking at once
            list(pool.map(lambda _: env.tick(), range(3)))
        if env.sql("SELECT state FROM publish_jobs WHERE portfolio_id = %s AND action = 'publish'",
                   (portfolio_id,))[0][0] == "SUCCEEDED":
            break
    assert env.sql("SELECT state FROM publish_jobs WHERE portfolio_id = %s AND action = 'publish'",
                   (portfolio_id,)) == [("SUCCEEDED",)]
    assert sum(1 for request in env.builds.requests if request["portfolioId"] == portfolio_id) == 1  # never built twice
    assert env.site_json("race-one")["projects"][0]["canLaunch"] is True


def test_a_crashed_worker_loses_its_lease_and_another_finishes_the_job(env):
    from publish_pipeline import claim, run_once

    headers, portfolio_id = env.signup("crash-owner", "crash-one")
    assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": "After crash"}).status_code == 204
    finish_jobs(env.dsn)  # other tests' leftovers are done
    assert env.client.post("/api/portfolio/publication", headers=headers).status_code == 202
    (job_id,) = [row[0] for row in env.sql(
        "SELECT id FROM publish_jobs WHERE portfolio_id = %s AND action = 'publish'", (portfolio_id,))]
    with psycopg.connect(env.dsn) as db:
        _, taken = claim(db)  # a worker takes the job ... and dies without releasing it
        assert job_id in [row[0] for row in taken]
        assert run_once(db) == 0  # nobody else may touch it while the lease is valid
    assert env.sql("SELECT state FROM publish_jobs WHERE id = %s", (job_id,)) == [("PENDING",)]
    env.sql("UPDATE publish_jobs SET lease_until = now() - interval '1 second' WHERE id = %s", (job_id,))
    finish_jobs(env.dsn)
    assert env.site_json("crash-one")["name"] == "After crash"


def test_errors_between_steps_are_retried_without_publishing_twice_or_losing_the_old_version(env, monkeypatch):
    import static_publisher

    headers, portfolio_id = env.signup("retry-owner", "retry-one")
    assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": "Old"}).status_code == 204
    publish_now(env.client, headers, env.dsn)
    assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": "New"}).status_code == 204

    calls = {"invalidate": 0}
    real = static_publisher.invalidate

    def flaky(subdomain, everything=False):
        calls["invalidate"] += 1
        if calls["invalidate"] <= 2:
            raise static_publisher.PublishError("The CDN could not be invalidated.")
        return real(subdomain, everything=everything)

    monkeypatch.setattr(static_publisher, "invalidate", flaky)
    assert env.client.post("/api/portfolio/publication", headers=headers).status_code == 202
    finish_jobs(env.dsn)
    assert env.site_json("retry-one")["name"] == "New"
    assert env.sql("SELECT state, attempts FROM publish_jobs WHERE action = 'publish' ORDER BY created_at DESC LIMIT 1")[0][0] == "SUCCEEDED"
    published = env.sql("SELECT published_1->>'name', published_2->>'name' FROM portfolios WHERE id = %s", (portfolio_id,))
    assert sorted(published[0]) == ["New", "Old"]  # exactly two slots, each version once


def test_failed_media_copy_leaves_the_old_site_and_database_untouched(env, monkeypatch):
    import static_publisher

    headers, portfolio_id = env.signup("copy-owner", "copy-one")
    assert env.client.patch("/api/portfolio/draft/personal", headers=headers, json={"name": "Stable"}).status_code == 204
    publish_now(env.client, headers, env.dsn)
    key = f"portfolio-images/{portfolio_id}/portrait/{uuid4()}.png"
    env.sql("UPDATE portfolios SET draft = draft || jsonb_build_object('portraitKey', %s::text, 'name', 'Broken') WHERE id = %s",
            (key, portfolio_id))

    def failing(subdomain, media_key):
        raise static_publisher.PublishError("A media file could not be copied.")

    monkeypatch.setattr(static_publisher, "copy_media", failing)
    assert env.client.post("/api/portfolio/publication", headers=headers).status_code == 202
    for _ in range(60):
        env.tick()
        if env.sql("SELECT state FROM publish_jobs WHERE action = 'publish' ORDER BY created_at DESC LIMIT 1")[0][0] == "FAILED":
            break
    status = env.client.get("/api/portfolio/publication", headers=headers).json()
    assert status["job"]["state"] == "FAILED" and status["job"]["failureCode"] == "STORAGE"
    assert env.site_json("copy-one")["name"] == "Stable"  # no half-published portfolio
    assert env.client.get("/api/public/portfolios/copy-one").json()["name"] == "Stable"
    assert status["published"] and status["canRollback"] is False


def test_preview_service_outage_delays_the_build_and_publishing_resumes(env):
    headers, _ = env.signup("outage-owner", "outage-one")
    env.live_project(headers)
    assert env.client.post("/api/portfolio/publication", headers=headers).status_code == 202
    env.builds.unavailable = True
    for _ in range(5):
        env.tick()
    status = env.client.get("/api/portfolio/publication", headers=headers).json()
    assert status["publishing"] and env.site_json("outage-one") is None
    env.builds.unavailable = False
    finish_jobs(env.dsn)
    assert env.site_json("outage-one")["projects"][0]["canLaunch"] is True


def test_admin_project_diagnostics_read_one_projects_logs_with_limits_and_redaction(env, monkeypatch):
    import time

    import preview_diagnostics as diagnostics

    headers, _ = env.signup("diag-owner", "diag-one")
    project_id, _ = env.live_project(headers, name="Diag app")
    other_id, _ = env.live_project(headers, name="Other", repository="https://github.com/example/other")
    env.builds.failing.add(project_id)
    publish_now(env.client, headers, env.dsn, expect="FAILED")
    admin = env.headers("admin-diag")
    monkeypatch.setenv("MONITORING_AWS_REGION", "us-east-1")
    monkeypatch.setenv(diagnostics.TASK_LOG_GROUP, "/livefolio/dev/preview-tasks")
    diagnostics._calls.clear()
    now = int(time.time() * 1000)
    seen = []

    class Logs:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def filter_log_events(self, **params):
            seen.append(params)
            return {"events": [
                {"timestamp": now - 2000, "logStreamName": f"project/{project_id}/preview/aaaabbbbccccdddd",
                 "message": "listening on 8000 password=hunter2"},
                {"timestamp": now - 1000, "logStreamName": f"project/{project_id}/preview/aaaabbbbccccdddd",
                 "message": "Traceback: boom\n  File app.py"},
            ]}

    monkeypatch.setattr(diagnostics, "monitoring_client", lambda service: Logs())

    listing = env.client.get("/api/admin/monitoring/projects?failed=true", headers=admin).json()["items"]
    mine = [item for item in listing if item["portfolio"] == "diag-one"]
    assert [item["name"] for item in mine] == ["Diag app"]
    assert mine[0]["buildState"] == "FAILED" and len(listing) <= 25

    report = env.client.get(f"/api/admin/monitoring/projects/{project_id}/logs?minutes=30&limit=50", headers=admin)
    assert report.status_code == 200 and report.headers["Cache-Control"] == "no-store"
    body = report.json()
    assert body["state"] == "available" and body["name"] == "Diag app" and body["portfolio"] == "diag-one"
    assert body["build"]["state"] == "FAILED"
    assert [line["message"] for line in body["lines"]][0].startswith("Traceback: boom")  # newest first
    assert "hunter2" not in str(body) and "redacted" in str(body)
    (query,) = seen
    assert query["logGroupName"] == "/livefolio/dev/preview-tasks"
    assert query["logStreamNamePrefix"] == f"project/{project_id}/"  # one project's streams only
    assert query["limit"] == 50 and query["endTime"] - query["startTime"] == 30 * 60 * 1000
    assert str(other_id) not in str(query)

    for bad in ("minutes=0", "minutes=999", "limit=0", "limit=5000"):
        assert env.client.get(f"/api/admin/monitoring/projects/{project_id}/logs?{bad}", headers=admin).status_code == 422
    assert env.client.get(f"/api/admin/monitoring/projects/{uuid4()}/logs", headers=admin).status_code == 404
    assert env.client.get(f"/api/admin/monitoring/projects/{project_id}/logs", headers=env.headers("someone")).status_code == 403
    assert env.client.get(f"/api/admin/monitoring/projects/{project_id}/logs",
                          headers=env.headers("diag-owner")).status_code == 403  # owners cannot read platform logs

    monkeypatch.delenv(diagnostics.TASK_LOG_GROUP)
    assert env.client.get(f"/api/admin/monitoring/projects/{project_id}/logs", headers=admin).json()["state"] == "not_configured"


def test_developers_read_diagnostics_for_their_own_projects_only(env, monkeypatch):
    import time

    import preview_diagnostics as diagnostics

    mine, _ = env.signup("dev-one", "dev-diag-one")
    theirs, _ = env.signup("dev-two", "dev-diag-two")
    own_project, _ = env.live_project(mine, name="Mine")
    other_project, _ = env.live_project(theirs, name="Theirs")
    monkeypatch.setenv("MONITORING_AWS_REGION", "us-east-1")
    monkeypatch.setenv(diagnostics.TASK_LOG_GROUP, "/livefolio/dev/preview-tasks")
    diagnostics._calls.clear()
    seen = []

    class Logs:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def filter_log_events(self, **params):
            seen.append(params)
            return {"events": [{"timestamp": int(time.time() * 1000), "logStreamName": f"project/{own_project}/preview/abcdabcdabcd",
                                "message": "started token=abc123secret"}]}

    monkeypatch.setattr(diagnostics, "monitoring_client", lambda service: Logs())
    own = env.client.get(f"/api/portfolio/projects/{own_project}/diagnostics", headers=mine)
    assert own.status_code == 200 and own.json()["name"] == "Mine" and own.json()["state"] == "available"
    assert "abc123secret" not in own.text and seen[0]["logStreamNamePrefix"] == f"project/{own_project}/"
    # Another developer's project, an unknown one, and anonymous callers never reach CloudWatch.
    for path, who, code in ((other_project, mine, 404), (str(uuid4()), mine, 404), (own_project, theirs, 404)):
        assert env.client.get(f"/api/portfolio/projects/{path}/diagnostics", headers=who).status_code == code
    assert env.client.get(f"/api/portfolio/projects/{own_project}/diagnostics").status_code == 401
    assert len(seen) == 1
    # Developers cannot use the administrator routes.
    assert env.client.get(f"/api/admin/monitoring/projects/{own_project}/logs", headers=mine).status_code == 403
    assert env.client.get("/api/admin/monitoring/projects", headers=mine).status_code == 403


def test_owner_activity_is_idempotent_and_isolated(database, monkeypatch):
    from fastapi.testclient import TestClient
    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)

    class Verifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    mine = {"Authorization": "Bearer activity-owner"}
    theirs = {"Authorization": "Bearer activity-other"}
    with TestClient(create_app(Verifier())) as client:
        assert client.get("/api/portfolio/dashboard").status_code == 401
        assert client.get("/api/portfolio/dashboard", headers=mine).status_code == 404
        portfolio = client.post("/api/portfolio", headers=mine,
                                json={"subdomain": "activity-owner"}).json()["id"]
        client.post("/api/portfolio", headers=theirs,
                    json={"subdomain": "activity-other"})
        with psycopg.connect(dsn) as connection:
            owner_id = connection.execute("SELECT owner_id FROM portfolios WHERE id = %s", (portfolio,)).fetchone()[0]
            assert publish_draft(connection, owner_id, portfolio, {"projects": []})
        path = "/api/public/portfolios/activity-owner/views"
        first = str(uuid4())
        assert client.post(path, json={"requestId": first}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert client.post(path, json={"requestId": first}).status_code == 204
        assert client.post(path, json={"requestId": first}).status_code == 204
        assert client.post(path, json={"requestId": str(uuid4())}).status_code == 204
        activity = client.get("/api/portfolio/dashboard", headers=mine)
        assert activity.headers["Cache-Control"] == "no-store"
        assert activity.json()["totalViews"] == 2
        assert activity.json()["viewsLast30Days"] == 2
        assert sum(day["views"] for day in activity.json()["dailyViews"]) == 2
        assert client.get("/api/portfolio/dashboard", headers=theirs).json()["totalViews"] == 0


def test_chatbot_answers_visitors_within_limits_and_records_questions(database, monkeypatch):
    from fastapi.testclient import TestClient

    import chatbot
    from authorization import Identity
    from main import create_app

    url, schema, _, _ = database
    dsn = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("IMAGE_ALT_TEXT_REGION", "us-east-1")
    monkeypatch.setattr(chatbot, "VISITOR_LIMIT", 2)

    class Reply:
        def __init__(self):
            self.text = '{"answer": "Chat Owner built Orbit.", "answered": true}'
        def converse(self, **request):
            return {"output": {"message": {"content": [{"text": self.text}]}}, "stopReason": "end_turn"}
    bedrock = Reply()
    monkeypatch.setattr(chatbot, "_bedrock", lambda: bedrock)

    class TestVerifier:
        def verify(self, token):
            return Identity("https://issuer.example.test/pool", token, False)

    with TestClient(create_app(TestVerifier())) as client:
        owner = {"Authorization": "Bearer chat-owner"}
        assert client.post("/api/portfolio", headers=owner, json={"subdomain": "chat-site"}).status_code == 201
        assert client.get("/api/portfolio/chatbot", headers=owner).json()["enabled"] is False
        # Not published and not enabled: visitors get nothing.
        assert client.get("/api/public/portfolios/chat-site/chatbot").json() == {"enabled": False}
        with psycopg.connect(dsn, autocommit=True) as db:
            db.execute("""UPDATE portfolios SET published_1 = %s, active_slot = 1, is_published = true
                          WHERE subdomain = 'chat-site'""",
                       (psycopg.types.json.Jsonb({"name": "Chat Owner", "email": "owner@example.test", "projects": []}),))
        assert client.get("/api/public/portfolios/chat-site/chatbot").json() == {"enabled": False}
        settings = client.put("/api/portfolio/chatbot", headers=owner, json={"enabled": True, "notes": "Open to internships."}).json()
        assert settings["enabled"] and settings["notes"] == "Open to internships."
        assert client.get("/api/public/portfolios/chat-site/chatbot").json() == {"enabled": True, "name": "Chat Owner", "firstName": "Chat"}

        visitor = {"question": "What did they build?", "visitorId": "visitor-abcdef12"}
        first = client.post("/api/public/portfolios/chat-site/ask", json=visitor).json()
        assert first == {"answer": "Chat Owner built Orbit.", "answered": True, "limited": False}
        bedrock.text = '{"answer": "I don\'t know that. You can email Chat.", "answered": false}'
        assert client.post("/api/public/portfolios/chat-site/ask", json=visitor | {"question": "GPA?"}).json()["answered"] is False
        limited = client.post("/api/public/portfolios/chat-site/ask", json=visitor | {"question": "One more?"}).json()
        assert limited["limited"] and "owner@example.test" in limited["answer"]
        # Another visitor still gets answers.
        assert client.post("/api/public/portfolios/chat-site/ask", json={"question": "Hi", "visitorId": "visitor-zzzzzz99"}).json()["limited"] is False

        recent = client.get("/api/portfolio/chatbot/questions", headers=owner).json()["questions"]
        assert [(q["question"], q["answered"]) for q in recent][::-1] == [("What did they build?", True), ("GPA?", False), ("Hi", False)]
        # The owner's test chat is neither counted nor recorded.
        bedrock.text = '{"answer": "Chat Owner is open to internships.", "answered": true}'
        assert client.post("/api/portfolio/chatbot/test", headers=owner, json={"question": "Available?"}).json()["answered"]
        assert len(client.get("/api/portfolio/chatbot/questions", headers=owner).json()["questions"]) == 3
        # Switched off: visitors are refused again.
        client.put("/api/portfolio/chatbot", headers=owner, json={"enabled": False, "notes": ""})
        assert client.post("/api/public/portfolios/chat-site/ask", json=visitor).status_code == 404
