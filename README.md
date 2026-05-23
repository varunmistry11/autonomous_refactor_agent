# Autonomous Refactor Agent

An agentic system that analyzes Java codebases for code smells, plans safe refactoring transformations using LLM-assisted reasoning, applies them, and verifies behavioral equivalence through test execution. Human oversight is built in for higher-risk changes.

## Requirements

- Python 3.11 or later
- [uv](https://github.com/astral-sh/uv) package manager
- JDK 11 or later (for running Java analysis and tests)
- Apache Maven 3.6 or later (for OpenRewrite transforms and test execution)
- A Gemini API key (for L2 smell classification, L3 intent detection, and the ReAct planner)

PMD is downloaded automatically on first use if `PMD_HOME` is not set.

## Installation

```
git clone <repository-url>
cd autonomous_refactor_agent
uv sync
```

To include development dependencies (pytest, ruff):

```
uv sync --extra dev
```

## Configuration

Copy `.env.example` to `.env` and fill in the values, or export the variables directly:

```
GEMINI_API_KEY=your-key-here
JAVA_HOME=/path/to/jdk
MAVEN_HOME=/path/to/maven
```

Agent thresholds and limits can be tuned without touching code. Settings are read from environment variables (prefix `REFACTOR_`) or from a `refactor.toml` file in the working directory or `~/.refactor-agent/config.toml`.

Example `refactor.toml`:

```toml
max_candidates = 10
max_retries = 3

[l1]
long_method_loc = 60
god_class_method_count = 25

[tiers]
green_max_files = 5
green_min_coverage = 0.70
```

Equivalent environment variables use `__` as the nested delimiter:

```
REFACTOR_MAX_CANDIDATES=10
REFACTOR_L1__LONG_METHOD_LOC=60
REFACTOR_TIERS__GREEN_MAX_FILES=5
```

Full list of configurable keys and their defaults:

| Key | Default | Description |
|-----|---------|-------------|
| `max_candidates` | 5 | Candidates to attempt per run |
| `max_retries` | 2 | Test failure retries before skipping a candidate |
| `planner_max_iterations` | 10 | ReAct planning loop limit |
| `l1.long_method_loc` | 50 | LOC threshold for long method detection |
| `l1.long_method_cc` | 10 | Cyclomatic complexity threshold |
| `l1.long_method_params` | 5 | Parameter count threshold |
| `l1.god_class_method_count` | 20 | Method count threshold for god class |
| `l1.god_class_loc` | 300 | LOC threshold for god class |
| `l1.god_class_cbo` | 10 | Coupling between objects threshold |
| `l1.feature_envy_ratio` | 0.5 | Foreign callee ratio threshold |
| `tiers.green_max_files` | 3 | Max affected files for GREEN tier |
| `tiers.green_min_coverage` | 0.80 | Min coverage for GREEN tier |
| `tiers.green_max_callers` | 10 | Max call sites for GREEN tier |
| `tiers.yellow_max_files` | 10 | Max affected files for YELLOW tier |
| `tiers.yellow_min_coverage` | 0.50 | Min coverage for YELLOW tier |
| `tiers.yellow_max_callers` | 50 | Max call sites for YELLOW tier |

## Usage

### Analyze a repository

Detect and rank smell candidates without making any changes:

```
uv run refactor-agent analyze --repo /path/to/java-repo
```

Options:

```
--repo PATH          Path to a Maven Java repository  [required]
--top INTEGER        Number of top candidates to display  [default: 10]
--output [json|text] Output format  [default: text]
--skip-coverage      Skip JaCoCo coverage loading
--l2                 Run L2 LLM classification via Gemini Flash
--language TEXT      Target language  [default: java]
```

### Run the full refactoring pipeline

Detect smells, plan transformations, apply them, run tests, and commit passing changes:

```
uv run refactor-agent run --repo /path/to/java-repo
```

Options:

```
--repo PATH           Path to a Maven Java repository  [required]
--smell TEXT          Filter by smell type (e.g. long_method, god_class)
--dry-run             Plan and show diff but do not commit
--max-candidates INT  Max candidates to process per run
--no-l2               Skip L2 LLM classification
--use-l3              Run L3 intent mismatch detection
--skip-coverage       Skip JaCoCo coverage loading
--language TEXT       Target language  [default: java]
```

Example — dry-run on a specific smell type, processing up to 3 candidates:

```
uv run refactor-agent run \
  --repo /path/to/java-repo \
  --smell long_method \
  --dry-run \
  --max-candidates 3
```

### Human approval workflow

YELLOW-tier plans (moderate risk) are not applied automatically. Instead they are written to disk and require explicit approval before proceeding.

Start the approval API server:

```
uv run refactor-agent serve
```

List pending plans:

```
curl http://localhost:8000/pending
```

Approve or reject a plan by ID:

```
uv run refactor-agent approve <approval-id>
uv run refactor-agent approve <approval-id> --reject --reason "Needs manual review"
```

The API also exposes `GET /pending/{id}`, `POST /approve/{id}`, and `POST /reject/{id}` endpoints.

## Running Tests

```
.venv/bin/pytest tests/unit/ -q
```

Java-dependent integration tests (`test_ingestion_pipeline.py`, `test_transform_verify_loop.py`) require a working JDK and Maven installation and are skipped cleanly when those are absent.

## Architecture

The system is organized into five layers:

```
cli/            Command-line interface (analyze, run, serve, approve)
core/           Agent orchestration, smell detection, planning, models
adapters/       Language-specific tooling (Java: parser, PMD, JaCoCo, OpenRewrite, Maven)
api/            Human approval REST API (FastAPI)
catalog/        Transformation specs (transformations.yaml)
prompts/        LLM system prompts
```

### Pipeline

The agent runs as a LangGraph state machine. Each run executes the following sequence:

```
ingest -> detect_smells -> plan -> [route_risk] -> transform -> verify -> commit
                                                            \-> await_approval
                                        ^                            |
                                        |                            v
                                   advance_candidate  <-------------+
```

1. **Ingest** — parses the Java repository into a `CodeGraph` (nodes for classes and methods, call edges, file paths) using a JavaParser fat JAR via subprocess. Loads PMD metrics and JaCoCo coverage data.

2. **Detect smells** — runs L1 rule-based detection against configurable thresholds, producing ranked `SmellCandidate` objects. Optionally classifies candidates with Gemini Flash (L2) for confidence scores, and scores each candidate's git commit history for accidental complexity (L3).

3. **Plan** — a ReAct loop (up to `planner_max_iterations` steps) powered by Gemini Pro calls analysis tools (`get_callers`, `get_coverage`, `check_precondition`, etc.) before emitting a structured `Plan` with transformation steps, affected files, and rationale.

4. **Route risk** — assigns a tier based on affected file count, test coverage, and caller count. GREEN proceeds automatically; YELLOW is queued for human approval; RED is skipped.

5. **Transform** — applies the plan's steps using OpenRewrite (ExtractMethod via Maven plugin) or `git apply` on LLM-generated unified diffs (MoveMethod, ExtractClass). ExtractClass uses stepwise application: each step is applied and tested individually, with only the failing step rolled back on failure.

6. **Verify** — runs Maven tests. On failure the changed files are restored via `git checkout` and the failure count is incremented. After `max_retries` consecutive failures the candidate is skipped.

7. **Commit** — creates a timestamped branch (`refactor/agent/{smell}/{timestamp}`), stages affected files, and commits with the plan rationale as the message body.

8. **Advance** — after any terminal outcome (commit, approval queued, or retries exhausted), the agent advances to the next ranked candidate. The cycle repeats until `max_candidates` is reached or the list is exhausted.

### Smell detection

**L1 (rule-based)** detects: `god_class`, `long_method`, `feature_envy`. Detection thresholds are configurable (see Configuration above).

**L2 (LLM classification)** sends each candidate's source, metrics, and caller context to Gemini Flash. The model returns a confidence score (0–1) and may add additional smell types (`shotgun_surgery`, `divergent_change`, `data_class`).

**L3 (intent detection)** runs `git log` on the candidate's file and asks an LLM whether the commit history shows accidental growth (divergent responsibilities over time) versus focused, intentional design. Produces a `l3_flag` score (0–1) that increases priority for smells with high accidental-growth signals.

### Transformation types

| Operation | Smell targets | Method | Stepwise |
|-----------|--------------|--------|----------|
| ExtractMethod | long_method | OpenRewrite Maven plugin | No |
| MoveMethod | feature_envy | LLM-generated unified diff via `git apply` | No |
| ExtractClass | god_class, divergent_change | LLM-generated unified diff via `git apply` | Yes |

### Risk tiers

| Tier | Condition | Outcome |
|------|-----------|---------|
| GREEN | files <= 3, coverage >= 80%, callers <= 10, no public API change | Auto-applied and committed |
| YELLOW | files <= 10, coverage >= 50%, callers <= 50 | Written to approval store, pipeline continues |
| RED | Exceeds YELLOW thresholds | Skipped, logged |

Tier thresholds are configurable.

### Key modules

| Path | Purpose |
|------|---------|
| `core/agent.py` | LangGraph graph definition and node wiring |
| `core/state.py` | `AgentState` TypedDict |
| `core/config.py` | `AgentConfig` Pydantic settings (env vars + TOML) |
| `core/nodes/` | Individual graph nodes (ingest, detect, plan, transform, verify, commit, advance) |
| `core/planner/react_planner.py` | ReAct planning loop |
| `core/planner/risk_scorer.py` | Tier assignment |
| `core/smell_detector/l1_metrics.py` | Rule-based detection |
| `core/smell_detector/l2_classifier.py` | Async Gemini Flash batch classification |
| `core/smell_detector/l3_intent.py` | Git history intent scoring |
| `core/smell_detector/prioritizer.py` | Candidate ranking (severity * value / risk) |
| `adapters/java/` | JavaParser, PMD, JaCoCo, OpenRewrite, Maven test runner |
| `api/` | FastAPI approval server, file-backed record store |
| `catalog/transformations.yaml` | Transformation specs (preconditions, risk, stepwise flag) |
