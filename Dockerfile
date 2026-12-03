# OfficeAI_Mock: a deterministic AI for testing OfficeAssistant end to end.
# It has no AI provider. A control port records prompts, scripts replies, writes
# files and calls OfficeBuild's MCP tools. It is never used for a real person.

FROM python:3.12-slim-bookworm

LABEL org.opencontainers.image.title="OfficeAI Mock" \
      org.opencontainers.image.description="A deterministic mock AI for testing OfficeAssistant end to end" \
      org.opencontainers.image.source="https://github.com/officefloor/OfficeAI_Mock" \
      org.opencontainers.image.licenses="Apache-2.0"

RUN useradd --uid 1000 --user-group --create-home --home-dir /home/assistant --shell /bin/bash assistant \
 && mkdir -p /work \
 && chown -R assistant:assistant /home/assistant /work

ENV HOME=/home/assistant \
    OFFICEASSISTANT_WORK=/work \
    OFFICEBUILD_MCP_URL=http://officeassistant:7879/mcp \
    OFFICEASSISTANT_AI_NAME="Mock AI" \
    PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src

USER assistant

# 8080 is the AI interface, reached by OfficeAssistant over the Docker network.
# 8090 is the control port, published only for the end to end tests.
EXPOSE 8080 8090

HEALTHCHECK --interval=10s --timeout=5s --start-period=5s \
	CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/status', timeout=3)"

ENTRYPOINT ["python", "-m", "officeai_mock"]
