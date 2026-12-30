FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip check
COPY app/ app/
COPY policies/ policies/
COPY static/ static/
RUN mkdir -p /srv/data && chown 1000:1000 /srv/data
ENV OPS_DB=/srv/data/opsledger.sqlite3
USER 1000:1000
EXPOSE 7860
CMD ["sh","-c","exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
