# Switchboard · `callforge`

[![ci](https://github.com/christianescamilla15-cell/callforge/actions/workflows/ci.yml/badge.svg)](https://github.com/christianescamilla15-cell/callforge/actions/workflows/ci.yml)
[![seguridad](https://github.com/christianescamilla15-cell/callforge/actions/workflows/seguridad.yml/badge.svg)](https://github.com/christianescamilla15-cell/callforge/actions/workflows/seguridad.yml)

**English** · [Español](README.es.md)

**Measure the search before you trust the answer.**

Switchboard is a support assistant that takes a question by voice or text, looks it up in a company's articles and answers.
Six agents share the work: one sorts the question, two answer, one grades the answer, one hands over to a person and one
sums up.

A language model writes a fine answer even when the search found nothing. So the search is measured on its own, with 86
fixed questions over 40 articles. This is how often the right article came up among the first three:

| | Asked with the article's words | Asked in other words |
|---|---:|---:|
| Keywords only | 32 of 32 | 0 of 32 |
| The model in use, `nomic-embed-text` | 32 of 32 | 5 of 32 |
| The candidate, `bge-m3` | 32 of 32 | 27 of 32 |
| Control: shuffled vectors | 1 of 32 | 6 of 32 |

When people ask in other words, the model in use does no better than the control. Reading a few good answers would never
have shown it. [The full report](docs/evaluacion_rag.md) (in Spanish).

The evaluation runs on every change and can block it. It also runs against deliberate sabotage: shuffled vectors, a random
search and altered figures. If a sabotaged version passes, the check itself is broken.

## Measure it on your articles

Before you put an assistant on top of your documents, find out whether the search can find them. You need a folder of `.md`
or `.txt` files, one subject each, and a CSV with two columns: `pregunta`, the question as a customer would ask it, and
`articulo`, the file that answers it. Leave it empty when none does.

```bash
ollama pull bge-m3
PYTHONPATH=src python -m callforge.evaluation.own articles/ questions.csv --modelo bge-m3 --salida result.csv
```

It says how often the right article came up among the first three, with keywords alone and with each model, and lists what it
missed. It also repeats the count with shuffled vectors: whatever still comes out right there is luck. Everything runs on
your machine. On this repository's 40 articles it gives the same figures as the report. Its messages are in Spanish.

## What is inside

| | |
|---|---|
| Two engines for each turn | A plain state machine, which is the default, and a LangGraph adapter. 28 scripted scenarios check that both take the same path |
| A chain of model providers | Groq, then Ollama, then a deterministic one. The customer always gets a reply, and the tests run offline |
| When to call a person | A separate policy decides, not the agent |
| Several companies at once | Each one sees only its own data, with its own key |
| Voice | Whisper, hosted by Groq, to listen. Kokoro, on an ordinary CPU, to speak |
| Tests | [94 business rules](docs/reglas.md), each with its own. 347 tests run offline, and CI adds PostgreSQL |

## What it isn't

- **It hasn't served real customers.** 38 of the 40 articles are synthetic.
- **The switch to `bge-m3` is recommended, not made.** Its 27 of 32 is without a minimum similarity. With today's minimum
  (0.55) it would find 13 of 32, so that has to be tuned again, and every customer's vectors recomputed.
- **No minimum similarity fully separates** what the articles cover from what they don't.
- **WhatsApp and email are not connected.** The web chat is.

## Architecture

```mermaid
flowchart TD
    Web[Webchat / REST] -->|message| API[FastAPI Presentation]
    API --> UC[Use Cases]
    UC --> Workflow[SupportWorkflowPort<br/>state machine · LangGraph adapter]

    Workflow --> Router[RouterAgent<br/>intent + urgency]
    Router -->|technical| Trouble[TroubleshootingAgent<br/>guided steps]
    Router -->|general| Support[SupportAgent<br/>answer w/ context]
    Router -->|escalate| Escalate[EscalationAgent]

    Support --> Quality[QualityAgent<br/>score + retry]
    Trouble --> Quality
    Quality -->|low score| Workflow
    Quality -->|ok| Sum[SummarizerAgent]
    Escalate --> Sum

    Sum --> Persist[(agent_runs<br/>agent_events<br/>tickets)]

    UC -.->|retrieve| KB[Hybrid Knowledge Store<br/>embeddings + keyword fallback]
    UC -.->|LLM call| Chain[LLM Provider Chain]
    Chain --> Groq[Groq llama-3.3-70b]
    Chain -->|fallback| Ollama[Ollama local]
    Chain -->|fallback| Mock[MockProvider deterministic]

    API -.->|voice in| STT[Groq Whisper STT<br/>~0.9s]
    STT --> UC
    UC -.->|voice out| TTS{TTS Engine}
    TTS -->|default| Kokoro[Kokoro ONNX<br/>CPU RTF 0.34]
    TTS -->|cloning| Chatterbox[Chatterbox MIT<br/>:8002 isolated venv]
    Chatterbox -.->|on fail| Kokoro
```

Dependency rule: `presentation → application → domain`; `infrastructure` implements domain ports. Endpoints contain zero business logic.

The support turn sits behind one application port (`application/ports.py · SupportWorkflowPort`) with two engines: the explicit state machine (`WORKFLOW_ENGINE=state_machine`, the default, framework-free) and a LangGraph `StateGraph` adapter (`WORKFLOW_ENGINE=langgraph`, `pip install -r requirements-langgraph.txt`) that records a trace per node. Both share agents, policy and outcome builders; the parity suite proves they take the same path, make the same decisions and escalate the same way ([ADR 0005](docs/adr/0005-adaptador-langgraph.md)).

C4 model (context, containers, components), the support turn and the conversation lifecycle: [docs/arquitectura](docs/arquitectura/README.md). Design decisions: [docs/adr](docs/adr/). API contract: [docs/api/openapi.json](docs/api/openapi.json) (also live at `/docs`).

### Message flow (text)

1. **Router** classifies intent, category, urgency, frustration → picks next agent.
2. Knowledge retrieval: keyword + embeddings hybrid (`HybridKnowledgeStore`, similarity floor 0.55 calibrated empirically).
3. **Support** or **Troubleshooting** answers using ONLY that context (anti-hallucination).
4. **Quality** scores the answer. If low → 1 retry with feedback.
5. **Escalation policy** (testable dataclass, NOT inside the agent): quality_threshold, confidence_threshold, max_retries, customer-asked-for-human signal.
6. On escalate → **Escalation** generates handoff brief + **Summarizer** condenses history → creates `Ticket` + `Escalation` row.
7. Everything persists: messages, `agent_runs` (input/output/decision/confidence/latency/model/provider/tokens/cost/error), workflow events, LLM usage.

### LLM fallback chain

```
Groq (cloud, free tier) → Ollama (local) → MockProvider (deterministic)
```

If all of them fail, the customer gets a fixed message and a `fallback_used` event is logged ([infrastructure/llm/fallback.py](src/callforge/infrastructure/llm/fallback.py)).

---

## Quick start

Python 3.12, the version that CI and the Docker image use.

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
python main.py        # http://localhost:8000/docs
```

On Windows, run the lines one by one with `py -3.12 -m venv .venv`, `.venv\Scripts\activate` and `copy` instead of `cp`.

With nothing configured it answers with `MockProvider`. For real answers:
- Set `GROQ_API_KEY` in `.env` (free tier), or
- Run Ollama locally (`ollama run llama3.1`).

### Docker

```bash
docker compose up --build
docker compose --profile postgres up   # opt-in Postgres
```

### Voice

Whisper STT (Groq) + Kokoro TTS (CPU) work out of the box. For voice cloning with Chatterbox:

```powershell
python -m venv .venv-voice
.\.venv-voice\Scripts\python.exe -m pip install \
  torch==2.6.0+cu124 torchaudio==2.6.0+cu124 \
  --index-url https://download.pytorch.org/whl/cu124
.\.venv-voice\Scripts\python.exe -m pip install chatterbox-tts
.\.venv-voice\Scripts\python.exe -m uvicorn voice_server:app --port 8002
```

Endpoints:
- `POST /api/v1/voice/tts` — text → WAV
- `POST /api/v1/conversations/{id}/voice-message` — audio → STT → workflow → response + spoken reply
- WebChat UI at `/webchat` with 🎤/🔊 buttons

---

## Examples (curl)

```bash
# Health
curl http://localhost:8000/api/v1/health

# Ingest knowledge
curl -X POST http://localhost:8000/api/v1/knowledge/documents \
  -H "Content-Type: application/json" \
  -d '{"title":"Reiniciar el modem","content":"Desconecta el modem 60s y reconecta.","tags":["internet"]}'

# Start conversation
curl -X POST http://localhost:8000/api/v1/conversations/start \
  -H "Content-Type: application/json" \
  -d '{"customer_external_id":"cliente-42","customer_name":"Ana"}'

# Send message (use the returned conversation_id)
curl -X POST http://localhost:8000/api/v1/conversations/<ID>/message \
  -H "Content-Type: application/json" \
  -d '{"content":"Mi internet no funciona desde ayer"}'

# Read conversation / tickets / metrics
curl http://localhost:8000/api/v1/conversations/<ID>
curl http://localhost:8000/api/v1/tickets
curl http://localhost:8000/api/v1/metrics
```

If `API_TOKEN` is set in `.env`, add `-H "X-API-Token: <token>"` to each request (`/health` stays open for probes).

---

## Tests

```bash
pip install -r requirements-dev.txt
ruff check .
pytest                                   # 347 tests, offline (PostgreSQL ones skip without a database)
PYTHONPATH=src python -m callforge.evaluation.rag --compuerta   # RAG gate (deterministic, cached real embeddings)
```

- **One test per business rule**: [docs/reglas.md](docs/reglas.md) maps every rule (routing, quality retry, escalation, conversation lifecycle incl. invalid transitions, tenant isolation, LLM fallback order, RAG, migrations, voice) to the tests that cover it; `tests/test_reglas_doc.py` keeps the table honest.
- **Golden parity** (`tests/test_paridad_golden.py`): 7 conversations / 12 turns through the API vs. an independent oracle (`tests/golden/generar_golden.py`), multiset comparison, control figures (runs, events, tickets, tokens, cost in `Decimal`) and a negative control that must detect seeded differences.
- **Engine parity** (`tests/test_paridad_motores.py`): 28 scripted scenarios (every branch of the turn) run on the state machine and on the LangGraph adapter and must match field by field: agent sequence, each run's decision and confidence, the exact input each agent received, events, ticket/escalation and reply. The flow rules and the golden batch also run on both engines. Negative control: a mutated graph (no low-confidence escalation, no retry edge) differs in exactly the scenarios that exercise that edge.
- **RAG evaluation** (`tests/test_evaluacion_rag.py`, `python -m callforge.evaluation.rag --compuerta`): deterministic gate over the versioned eval set; it must fail with shuffled embeddings, a random retriever or altered numbers (also checked in CI). Numbers and findings: [docs/evaluacion_rag.md](docs/evaluacion_rag.md).
- **E2E per role** (`tests/e2e/`): admin, tenant operator, global token, anonymous and webchat customer; CI also runs it over real HTTP/WebSocket against the production image.
- **PostgreSQL 16**: `CALLFORGE_TEST_POSTGRES_URL=postgresql+psycopg2://... pytest tests/test_postgres.py`.
- Scripts that need a GPU, Ollama, RunPod or real API keys are manual and listed in [RUNBOOK.md](RUNBOOK.md).

## Deployment

Render Blueprint ([render.yaml](render.yaml)): Docker image from `main`, health check `/api/v1/health`. CI builds that same image, starts it with the Blueprint's variables and runs the smoke test and the E2E against it. Deploy, verification (`herramientas/humo.sh`), rollback and the Windows/nssm service: [RUNBOOK.md](RUNBOOK.md).

## Security

Every change runs CodeQL, Semgrep, Trivy (dependencies, Dockerfile and image), pip-audit (test and LangGraph dependencies, which stay out of the image), gitleaks over the whole history and an SBOM; how to report a vulnerability and how exceptions are handled: [SECURITY.md](SECURITY.md).

## Roadmap

- ✅ Alembic migrations embedded, auto-stamp at boot
- ✅ Hybrid retrieval (embeddings + keyword) with empirically-calibrated 0.55 floor
- ✅ Guided resolution: `ResolutionStep` persistent — Troubleshooting agent sees prior steps, never repeats
- ✅ Webchat (`/webchat`) + WebSocket (`/webchat/ws`) reusing same use cases
- ✅ Dashboard (`/dashboard`) over `/metrics` + tickets tray, auto-refresh
- ✅ Multi-tenant: `tenants` table + `tenant_id` scoping in repos, per-tenant API keys + metrics
- ✅ QLoRA fine-tune runbook ([FINETUNE_RUNBOOK.md](FINETUNE_RUNBOOK.md)) — Unsloth + RunPod + GGUF for Qwen3-4B specialization
- 🚧 WhatsApp / email channel adapters (Meta/SMTP creds required; pattern documented in `routes/webchat.py`)
- 🔮 Redis session/response cache (deferred until volume justifies)
- 🔮 Dedicated vector DB (ChromaDB/FAISS) when corpus exceeds ~thousands of docs

See [ROADMAP_VOZ.md](ROADMAP_VOZ.md) and [ROADMAP_FINETUNE.md](ROADMAP_FINETUNE.md) for phase-by-phase plans.

---

## License

[MIT](LICENSE) © 2026 Christian Hernández Escamilla.
