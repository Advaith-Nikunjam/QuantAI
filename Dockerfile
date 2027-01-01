FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m -u 10001 quantai && mkdir /app/data && chown quantai:quantai /app/data
COPY backend ./backend
COPY frontend ./frontend
COPY research_lab/results ./research_lab/results
COPY infra/paper_feedback_journal.py infra/coindcx_candidate_study.py ./infra/
ENV PYTHONPATH=/app/backend
USER quantai
EXPOSE 8000
CMD ["python","-m","uvicorn","quantai.api:app","--host","0.0.0.0","--port","8000"]
