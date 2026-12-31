FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
COPY demo_video.py ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY main.py database.py project_variables.py project_builds.py public_previews.py publication.py admin.py monitoring.py personal_draft.py image_assets.py media_storage.py project_editor.py project_video.py record_sections.py portfolio_entry.py api_errors.py authorization.py portfolio_storage.py owner_dashboard.py alembic.ini ./
COPY migrations/ ./migrations/
COPY project_secrets.py preview_sync.py publish_pipeline.py publish_worker.py static_publisher.py site_content.py preview_diagnostics.py portrait_check.py alt_text.py github_token.py lumi.py resume_import.py failure_explainer.py chatbot.py ./
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
