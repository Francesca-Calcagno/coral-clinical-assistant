# CORAL

## What it is

CORAL is a thesis/internship prototype for conversational access to synthetic hospital data and assisted discharge-letter drafts. It is not a medical device and is not intended for clinical use. All patient and clinical data in this repository are mock or synthetic.

## Features

- FastAPI endpoints for health checks, queries, and server-sent event query streaming.
- A local mock MCP server that serves structured data from JSON files.
- Conversational queries with patient identity handling, normalization, validation, and temporal query paths.
- A separate discharge-draft workflow using structured templates and clinical-note retrieval.
- Tests for API behavior, normalization, retrieval, and discharge-draft components.

Embedding-based retrieval is experimental and lives in standalone scripts. It is not integrated into the production application; the application retriever uses keyword-based matching.

## Architecture

```mermaid
flowchart LR
    Client --> API[FastAPI]
    API --> Pipeline[Query pipeline]
    Pipeline --> MCP[Mock MCP server]
    MCP --> JSON[JSON data]
    Pipeline --> RAG[Clinical-note retrieval]
    RAG --> Notes[Mock clinical notes]
    Pipeline --> Reply[Answer or draft]
```
## Evaluation

Thesis results on 15 synthetic scenarios, with a hand-built ground truth and a single annotator:

| Condition | Result |
|---|---|
| Recall@5, keyword → embedding retrieval | 27.8% → 78.4% |
| Narrative fact coverage, keyword → embedding retrieval | 59.8% → 79.3% |
| Narrative fact coverage, full context (no chunk selection) | 95.6% |
| Unsupported sentences, full context | 0.6% |

Embedding retrieval and full-context synthesis are experiments, not part of the application.

## Quick start

Requires Python 3.10 or later and an Anthropic API key for application startup.

```bash
python -m venv .venv
# Activate the environment, then:
pip install -r requirements.txt
```

Set `ANTHROPIC_API_KEY`. For authenticated query endpoints, configure JWT verification as described in [`docs/technical-notes.md`](docs/technical-notes.md). Start the API:

```bash
uvicorn app.main:app --reload --port 8000
```

## Tests

Run the test suite with:

```bash
python -m pytest
```

Verified on 2026-12-05 with `python -m pytest --collect-only -q`: 315 tests collected. Execution with `python -m pytest -q` completed with 315 passed in 286.49 seconds and 2 JWT insecure key length warnings. Counts may change as tests change.

## Limitations

This is a work-in-progress prototype, not a medical device or a clinically validated system. Its data is synthetic/mock and must not be treated as real patient information. Generated drafts require qualified review. Embedding-based retrieval is experimental and is not part of the production application.

## Project status

**Work in progress.**
