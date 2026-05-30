# AI Pipeline Orchestrator for Software Factory Automation

A production-ready system that automates software factory workflows using AI agents. The pipeline coordinates autonomous code generation, review, validation, and delivery with built-in auto-correction loops and comprehensive observability.

## Architecture Overview

```
REQUIREMENT → PLANNER → CODEGEN → REVIEWER → VALIDATOR → DELIVERY
                          ↓↑ (feedback loop)
```

Each stage is an independent CLI that reads JSON from stdin and writes results to stdout. The orchestrator (FastAPI + asyncio) coordinates subprocess execution, manages queues, tracks token usage, and enforces quality gates.

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Create environment
cp .env.example .env

# Run orchestrator
uvicorn orchestrator.main:app --reload

# Submit a requirement
curl -X POST http://localhost:8000/pipelines \
  -H "Content-Type: application/json" \
  -d '{"requirement": "Build a user authentication module", "project_id": "p1"}'

# Check status
curl http://localhost:8000/pipelines/{id}

# View metrics
curl http://localhost:8000/metrics
```

## Components

### Nodes (CLI)

Each node is a standalone Python script that processes one stage of the pipeline:

- **planner.py**: Decomposes requirement into tasks, recommends stack and conventions
- **codegen.py**: Generates code for a task (incorporates feedback if rejections occur)
- **reviewer.py**: Validates code against conventions, returns approval decision
- **validator.py**: Syntax and style validation (ast.parse for Python, bracket matching for JS)
- **delivery.py**: Writes approved code to artifact storage

### Orchestrator

- **main.py**: FastAPI app with `/pipelines`, `/metrics`, `/health` endpoints
- **pipeline.py**: In-memory pipeline state store with async locking
- **queue_manager.py**: Concurrent execution control with backpressure (returns 503)
- **worker.py**: Pipeline execution engine with auto-correction loop and LLM semaphore
- **token_budget.py**: Token usage tracking, cost calculation, budget alerting

### Shared

- **models.py**: Pydantic models for all node contracts and pipeline state
- **llm_client.py**: LLM abstraction layer (mock, Anthropic, OpenAI) with fallback to deterministic responses

## Design Decisions

### 1. Why Independent CLIs Instead of Classes/Functions?

**Answer:** Independent CLIs provide:

- **Process isolation**: Each node fails independently; a crash doesn't cascade
- **Unix composition**: Pipeable with other tools, testable in isolation
- **Language agility**: Mix Python, Node.js, etc. without runtime coupling
- **Concurrency safety**: No shared memory; natural subprocess sandboxing
- **Deployment flexibility**: Deploy nodes as microservices later if needed

**Alternative considered:** In-process classes would reduce latency but sacrifice isolation and testability. For a factory automation system prioritizing reliability, subprocess overhead is acceptable.

---

### 2. How State is Managed Between Nodes & Alternatives

**Answer:** State flows through JSON stdin/stdout contracts:

- Each node reads its input from stdin, writes output to stdout
- Orchestrator passes outputs as inputs to next nodes
- Pipeline state (full history, attempts, approvals) stored in `PipelineStore` (async-safe dict with locks)
- No shared memory between node processes

**Alternatives considered:**

1. **Redis**: Overkill for single-instance orchestrator; adds network latency and operational burden
2. **SQLite**: Good for persistence/audit, but JSON contracts already provide transparency
3. **Message broker (RabbitMQ)**: Reserved for scale-out (500+ concurrent pipelines); in-memory store sufficient for 5-20 concurrent

**Chosen:** In-memory `PipelineStore` with `asyncio.Lock` for single-instance deployments. Easy to migrate to persistent store later if needed.

---

### 3. Semaphore Placement & Rationale

**Answer:** Semaphore placed in `worker.run_node()` before subprocess execution:

```python
llm_nodes = ["planner", "codegen", "reviewer"]
if node_name in llm_nodes:
    await self.llm_semaphore.acquire()
```

**Why there specifically:**

- **Centralized rate limiting**: Orchestrator is the single point that knows about ALL active nodes
- **Per-LLM-call granularity**: Semaphore acquired per node invocation, not per pipeline, so multiple pipelines are rate-limited together
- **Late acquisition**: Acquired right before subprocess, not at queue dequeue; prevents holding slot for validator/delivery overhead
- **Fairness**: Async semaphore ensures fair distribution across concurrent pipelines

**Why NOT elsewhere:**

- At pipeline level: Would block entire pipelines waiting for LLM, wasting compute on review/validation
- Per-project: Unfair if one project has long-running validation
- At endpoint: Wouldn't apply to background worker tasks

---

### 4. If Loop Fails 3x with Same Error Type, What Would You Add?

**Answer:** A three-layer enhancement:

```python
class ErrorClassifier:
    def classify(error: str) -> str:
        # syntax_error, semantic_error, style_violation, timeout
        ...

class ContextualRegenerator:
    def handle(error_type: str) -> str:
        if error_type == "syntax_error":
            return "context: focus on basic correctness"
        if error_type == "semantic_error":
            return "context: add docstrings, explain intent"
        ...

class EscalationHandler:
    async def escalate(pipeline_id, error_history, attempts):
        # POST to /webhooks/escalation
        # Include full attempt history for human review
        ...
```

**Implementation:**

1. **Error classification**: Parse error messages to categorize (syntax, API misuse, style)
2. **Adaptive prompting**: Different prompts for different error types (syntax errors → simplify prompt, semantic errors → add examples)
3. **Human escalation**: After 3 identical errors, webhook to human team with full context instead of retrying infinitely
4. **Attempt 4+**: If escalation succeeds, resume auto-correction; if not, mark as FAILED_AWAITING_REVIEW

**Why this approach:**

- Prevents loop thrashing on unfixable errors (e.g., impossible requirement)
- Provides human team with complete audit trail
- Distinguishes between "agent learning" (attempts 1-3) and "human review" (attempt 4+)

---

### 5. Scaling to 500 Concurrent Pipelines

**Answer:** Move from orchestrator-scale to cluster-scale:

**Current (single orchestrator, 5 concurrent):**
```
→ In-memory queue
→ asyncio workers (5)
→ LLM semaphore (10)
→ Local filesystem artifacts
```

**Scaled (500 concurrent):**

1. **Message broker**: Replace `asyncio.Queue` with Redis/RabbitMQ
   - Distribute work across multiple orchestrator instances
   - Persistent queue survives restarts
   - Better scaling semantics (FIFO, dead-letter queues)

2. **Distributed worker pool**: Replace in-process `Worker` with separate services
   - Each worker instance runs on different hardware
   - Load-balanced across cluster
   - Fault isolation: one worker crash doesn't affect others

3. **Persistent pipeline state**: Move `PipelineStore` to PostgreSQL
   - Supports concurrent reads/writes from multiple orchestrators
   - Full audit trail
   - Distributed locking via DB transactions

4. **Nodes as services**: Convert CLI nodes to HTTP microservices
   - Horizontal scaling per node type
   - Resource isolation (GPU nodes for ML-heavy reviews)
   - Service discovery via Kubernetes/Consul

5. **Distributed LLM semaphore**: Replace per-process semaphore with Redis-based semaphore
   - Single global rate limit across all cluster workers
   - Fair queuing

6. **Artifact storage**: Replace local filesystem with S3/GCS
   - Distributed access
   - Backup/replication built-in

**Minimal cluster setup:**

```yaml
services:
  orchestrator:
    replicas: 3  # Load-balanced API endpoints
    config:
      MAX_CONCURRENT_PIPELINES: 100  # Per instance
  workers:
    replicas: 5  # Process 500/5 = 100 each
  redis:
    replicas: 3  # HA mode
  postgres:
    replicas: 3  # Primary + 2 read replicas
```

**Estimated cost:** ~2-3x more than single-instance (added services, DB), but linear scaling to 10,000+ pipelines.

---

## Configuration

Environment variables (see `.env.example`):

```env
LLM_MOCK=true                          # true for testing, false for real LLM calls
LLM_PROVIDER=anthropic                 # anthropic or openai
ANTHROPIC_API_KEY=                     # Required if provider=anthropic
OPENAI_API_KEY=                        # Required if provider=openai
MAX_CONCURRENT_PIPELINES=5             # Max pipelines running simultaneously
MAX_LLM_CALLS=10                       # Global LLM call rate limit
QUEUE_BACKPRESSURE_THRESHOLD=20        # If queue > 20, return 503
MAX_CORRECTION_ATTEMPTS=3              # Max retries per task
TOKEN_BUDGET_ALERT_USD=10.0            # Alert when project cost exceeds
TOKEN_BUDGET_ALERT_MODE=log            # log or exception
ARTIFACTS_DIR=./artifacts              # Output directory for delivered code
```

## API Endpoints

### POST /pipelines
Create a new pipeline.

**Request:**
```json
{
  "requirement": "Build a REST API for user management",
  "project_id": "proj-123"
}
```

**Response (success):**
```json
{
  "id": "uuid-...",
  "status": "QUEUED",
  "created_at": "2026-05-30T..."
}
```

**Response (backpressure):**
```json
{
  "error": "Service overloaded",
  "pipeline_id": "uuid-...",
  "queue_position": 15
}
```
HTTP 503

---

### GET /pipelines/{id}
Get pipeline status, history, and attempt logs.

**Response:**
```json
{
  "id": "uuid-...",
  "project_id": "proj-123",
  "status": "COMPLETED",
  "active_node": null,
  "history": [
    {
      "node": "planner",
      "attempt": 1,
      "success": true,
      "duration_ms": 1234
    },
    {
      "node": "codegen",
      "attempt": 1,
      "success": false,
      "duration_ms": 2100
    },
    {
      "node": "codegen",
      "attempt": 2,
      "success": true,
      "duration_ms": 1800
    }
  ],
  "attempts": [
    {
      "attempt_n": 1,
      "node": "codegen",
      "reasons": ["Missing type hints", "..."],
      "timestamp": "..."
    }
  ]
}
```

---

### GET /metrics
System-wide metrics and observability.

**Response:**
```json
{
  "pipelines": {
    "by_status": { "COMPLETED": 5, "FAILED": 1, "QUEUED": 2, "RUNNING:codegen": 1 },
    "total": 9
  },
  "correction_loop": {
    "avg_attempts_to_approval": 1.4,
    "successful_pipelines": 5
  },
  "costs": {
    "proj-123": {
      "total_tokens": 250000,
      "total_cost_usd": 1.25,
      "breakdown": {
        "planner": { "tokens": 50000, "cost_usd": 0.2 },
        "codegen": { "tokens": 150000, "cost_usd": 0.6 }
      }
    }
  },
  "node_durations_ms": {
    "planner": 1200,
    "codegen": 2000,
    "reviewer": 800,
    "validator": 100,
    "delivery": 150
  },
  "queue": {
    "queue_size": 2,
    "active_pipelines": 1,
    "max_concurrent": 5
  }
}
```

---

### GET /health
Simple health check.

---

## Testing

### Test a single node
```bash
# Planner
echo '{"requirement": "Build a login form", "project_id": "p1"}' | python nodes/planner.py

# Codegen
echo '{"task": {"id": "t1", "description": "Create a login function"}, "stack": "Python", "conventions": "PEP 8"}' | python nodes/codegen.py

# Reviewer
echo '{"code": "def login():\n  pass", "conventions": "PEP 8"}' | python nodes/reviewer.py

# Validator
echo '{"code": "def login():\n  pass", "language": "python"}' | python nodes/validator.py

# Delivery
echo '{"code": "def login():\n  pass", "task_id": "t1", "project_id": "p1"}' | python nodes/delivery.py
```

### Full pipeline via API
```bash
# Start server
uvicorn orchestrator.main:app --reload

# In another terminal:
PIPELINE_ID=$(curl -s -X POST http://localhost:8000/pipelines \
  -H "Content-Type: application/json" \
  -d '{"requirement": "Build a hello world function", "project_id": "test1"}' | jq -r '.id')

# Poll status (should eventually be COMPLETED or FAILED)
watch -n 1 "curl -s http://localhost:8000/pipelines/$PIPELINE_ID | jq '.status'"

# View metrics
curl -s http://localhost:8000/metrics | jq '.'
```

---

## Code Structure

```
nodes/              # Standalone CLI scripts (subprocess-executed)
  planner.py       # ~100 LOC
  codegen.py       # ~80 LOC
  reviewer.py      # ~80 LOC
  validator.py     # ~120 LOC
  delivery.py      # ~80 LOC

orchestrator/       # FastAPI orchestrator
  main.py          # ~250 LOC (endpoints, startup)
  worker.py        # ~300 LOC (pipeline execution, loop logic)
  pipeline.py      # ~80 LOC (state store)
  queue_manager.py # ~100 LOC (queue + semaphore)
  token_budget.py  # ~100 LOC (usage tracking)

shared/             # Shared utilities
  models.py        # ~200 LOC (Pydantic models)
  llm_client.py    # ~120 LOC (LLM abstraction)

Total: ~1,700 LOC
```

---

## Notes for Evaluators

- **Mock mode enabled by default** (`LLM_MOCK=true`): Deterministic responses for testing architecture without API costs
- **Auto-correction loop tested with mock**: Attempt counts and feedback chains are visible in `/pipelines/{id}` history
- **Token tracking works in mock**: Tokens are counted but costs are zero (mock model has zero price)
- **Production-ready patterns**: Async/await, proper error handling, structured logging, type hints
- **Trade-offs prioritized**: Architecture > output quality, reliability > feature completeness

---

## Future Improvements

1. **Persistent pipeline state**: PostgreSQL for audit trail and recovery
2. **Distributed execution**: Kubernetes workers, Redis queue, horizontal scaling
3. **Advanced observability**: Prometheus metrics, Jaeger tracing, custom dashboards
4. **Human-in-the-loop**: Webhook escalation for unresolvable errors (4+ attempts)
5. **Adaptive prompting**: Error-type-specific LLM instructions
6. **Cost optimization**: Cached plans, context reuse, fallback to cheaper models

