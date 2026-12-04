FROM python:3.13-slim

WORKDIR /app

COPY pyproject.toml README.md NOTICE.md ./
COPY autocomplete.py continuation.py main.py server.py smart.py ./
COPY scripts/ scripts/
COPY editor/ editor/
COPY extension/ extension/
COPY data/words_popularity.tsv data/words_popularity.tsv
COPY data/generated/ data/generated/

RUN pip install --no-cache-dir .

ENV AA_ALLOW_REMOTE=1
ENV AA_PORT=7860
ENV AA_RATE_LIMIT_PER_MIN=120
EXPOSE 7860

CMD ["python", "server.py"]
