FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY livefolio_preview ./livefolio_preview
COPY lambdas/coordination.py ./coordination.py

RUN addgroup --system livefolio && adduser --system --ingroup livefolio livefolio
USER livefolio

EXPOSE 8080
CMD ["uvicorn", "livefolio_preview.api:app", "--host", "0.0.0.0", "--port", "8080"]
