FROM python:3.13-slim

WORKDIR /app
RUN pip install --no-cache-dir uv

COPY pyproject.toml README.md ./
COPY src ./src
COPY benchmark_api ./benchmark_api
COPY evaluator ./evaluator
COPY scripts ./scripts

RUN uv pip install --system -e ".[providers]"

EXPOSE 8100 8200
CMD ["uvicorn", "api_qa_agent.server.app:app", "--host", "0.0.0.0", "--port", "8100"]
