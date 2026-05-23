# Autonomous Refactor Agent — Project Plan

> Java-first implementation with a language-extensible adapter architecture.
> Follow the phases in order. Do not skip ahead — each phase produces a testable artifact that the next phase builds on.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Architecture](#2-architecture)
3. [Code Structure](#3-code-structure)
4. [Component Specifications](#4-component-specifications)
5. [Implementation Phases](#5-implementation-phases)
6. [Testing Strategy](#6-testing-strategy)
7. [Technology Stack](#7-technology-stack)
8. [Key Design Decisions and Tradeoffs](#8-key-design-decisions-and-tradeoffs)
9. [Evaluation and Benchmarking](#9-evaluation-and-benchmarking)
10. [Interview Demo Checklist](#10-interview-demo-checklist)

---

## 1. Project Overview

### What It Is

An agentic system that analyzes Java codebases, identifies code smells (God Class, Feature Envy, Long Method, etc.), plans safe refactoring transformations, executes them via OpenRewrite, and verifies behavioral equivalence through test execution.

### What It Is Not

- A code formatter or linter (those operate on style, not semantics)
- A rewrite engine (it preserves behavior, not just syntax)
- A chatbot wrapper (the LLM is one component, not the architecture)
- A replacement for OpenRewrite (it sits upstream, deciding what OpenRewrite should do)

### Value Proposition

OpenRewrite executes known transformations with precision. This agent decides *which* transformations to apply, *where*, and in *what order*, using static analysis and LLM judgment. The agent solves the decision problem; OpenRewrite solves the execution problem.

### Design Principles

1. **LLM for judgment only** — if something is computable deterministically, compute it. The LLM handles irreducibly subjective tasks.
2. **Minimal footprint** — prefer smaller safe transformations over larger risky ones.
3. **Fail loud** — every failure mode produces an explicit, inspectable artifact (failure report, rollback record).
4. **Adapter-first** — Java is the first implementation of a language-extensible interface, not a hardcoded assumption.
5. **Test-gated** — no transformation is committed without passing the existing test suite.

---

## 2. Architecture

### High-Level Flow

```
Target Java Repo
      │
      ▼
┌─────────────────────────────────────────────────────────────┐
│  INGESTION PIPELINE  (deterministic, no LLM)                │
│  JavaParser → AST │ Call Graph │ JaCoCo Coverage            │
│  PMD/SpotBugs → Metrics per class/method                    │
└───────────────────────────┬─────────────────────────────────┘
                            │  Rich code representation
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  SMELL DETECTOR  (hybrid: rules + LLM)                      │
│  L1: Metric thresholds (no LLM)                             │
│  L2: LLM structured classifier (Gemini Flash)               │
│  L3: Intent mismatch — mini ReAct (Gemini Flash)            │
└───────────────────────────┬─────────────────────────────────┘
                            │  Prioritized candidate queue
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  PLANNER AGENT  (true ReAct loop, Gemini Pro)               │
│  Transformation catalog lookup                              │
│  Graph queries + coverage checks (tool calls)               │
│  Risk scoring (rule-based) → GREEN / YELLOW / RED           │
│  Output: structured plan or CANNOT_PLAN_SAFELY              │
└────────────┬──────────────┬──────────────┬──────────────────┘
             │              │              │
           GREEN          YELLOW          RED
             │              │              │
        auto-approve   await human      report only
             │         approval              │
             └──────────┬───────────────────┘
                        │  Approved plans only
                        ▼
┌─────────────────────────────────────────────────────────────┐
│  TRANSFORMATION ENGINE  (deterministic executor)            │
│  OpenRewrite recipes for mechanical ops                     │
│  LLM-guided stepwise for design-level ops                   │
│  Diff-first: produce diff before applying                   │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│  VERIFICATION ENGINE  (deterministic verifier)              │
│  Run Maven test suite                                       │
│  Static analysis delta (PMD before vs after)                │
│  Property-based tests via jqwik                             │
│  PASS → commit + generate regression test                   │
│  FAIL → rollback → return failure report to Planner         │
└─────────────────────────────────────────────────────────────┘
```

### LangGraph State Machine

The agent is orchestrated as a LangGraph graph. Each node is a pure function that takes state and returns updated state.

```
State fields:
  repo_path: str
  language: str                  # "java" — for adapter routing
  code_graph: CodeGraph
  smell_candidates: list[Candidate]
  current_candidate: Candidate
  transformation_plan: Plan
  risk_tier: Tier                # GREEN | YELLOW | RED
  pending_human_approval: bool
  workspace_diffs: list[Diff]
  test_results: TestResult
  failure_count: int             # retry budget
  session_log: list[LogEntry]

Nodes:
  ingest → detect_smells → plan → route_risk →
  [await_approval] → transform → verify →
  [commit | rollback → plan (retry)]
```

### Adapter Interface (Language Extensibility)

Every language-specific capability is behind this interface. Java implements it fully. Future languages implement the same interface.

```python
class LanguageAdapter(ABC):

    @abstractmethod
    def parse_repo(self, repo_path: str) -> CodeGraph:
        """Build AST + call graph + module dependency graph."""

    @abstractmethod
    def compute_metrics(self, code_graph: CodeGraph) -> MetricsMap:
        """Cyclomatic complexity, LOC, fan-in/out per unit."""

    @abstractmethod
    def get_coverage(self, repo_path: str) -> CoverageMap:
        """Map each method/class to its test coverage %."""

    @abstractmethod
    def apply_transformation(self, plan_step: PlanStep) -> Diff:
        """Execute one transformation step. Return the diff."""

    @abstractmethod
    def run_tests(self, repo_path: str) -> TestResult:
        """Run the full test suite. Return pass/fail + details."""

    @abstractmethod
    def compute_static_delta(self, before: MetricsMap,
                             after: MetricsMap) -> StaticDelta:
        """Compare metrics before and after transformation."""
```

---

## 3. Code Structure

```
refactor-agent/
│
├── plan.md                          # This file
├── README.md
├── pyproject.toml                   # Python deps (uv or poetry)
├── .env.example                     # GEMINI_API_KEY, etc.
│
├── core/                            # Language-agnostic agent logic
│   ├── __init__.py
│   ├── agent.py                     # LangGraph graph definition
│   ├── state.py                     # AgentState TypedDict
│   ├── nodes/                       # One file per LangGraph node
│   │   ├── __init__.py
│   │   ├── ingest_node.py
│   │   ├── detect_node.py
│   │   ├── plan_node.py
│   │   ├── route_node.py
│   │   ├── transform_node.py
│   │   ├── verify_node.py
│   │   └── commit_node.py
│   ├── smell_detector/
│   │   ├── __init__.py
│   │   ├── l1_metrics.py            # Rule-based metric thresholds
│   │   ├── l2_classifier.py         # LLM structured classification
│   │   ├── l3_intent.py             # Intent mismatch mini-ReAct
│   │   └── prioritizer.py           # Combine L1+L2+L3 into ranked queue
│   ├── planner/
│   │   ├── __init__.py
│   │   ├── catalog.py               # Transformation catalog (YAML-backed)
│   │   ├── react_planner.py         # ReAct loop with tool calls
│   │   ├── risk_scorer.py           # Rule-based GREEN/YELLOW/RED
│   │   └── tools.py                 # Planner's tool implementations
│   └── models/                      # Shared data models (dataclasses/pydantic)
│       ├── __init__.py
│       ├── code_graph.py            # CodeGraph, Node, Edge, CallSite
│       ├── candidate.py             # SmellCandidate, SmellType enum
│       ├── plan.py                  # Plan, PlanStep, Tier enum
│       ├── diff.py                  # Diff, Hunk
│       └── results.py               # TestResult, StaticDelta, VerificationResult
│
├── adapters/                        # Language-specific implementations
│   ├── __init__.py
│   ├── base.py                      # LanguageAdapter ABC + AdapterRegistry
│   ├── java/                        # Full Java implementation
│   │   ├── __init__.py
│   │   ├── adapter.py               # JavaAdapter(LanguageAdapter)
│   │   ├── parser.py                # JavaParser + Tree-sitter bridge
│   │   ├── call_graph.py            # Call graph construction
│   │   ├── coverage.py              # JaCoCo XML parser
│   │   ├── metrics.py               # PMD runner + result parser
│   │   ├── openrewrite.py           # OpenRewrite recipe runner
│   │   ├── test_runner.py           # Maven test runner
│   │   └── recipes/                 # OpenRewrite YAML recipe definitions
│   │       ├── extract_method.yml
│   │       ├── move_method.yml
│   │       └── rename_variable.yml
│   └── python/                      # Stub — future implementation
│       ├── __init__.py
│       └── adapter.py               # PythonAdapter(LanguageAdapter) — NotImplemented
│
├── catalog/                         # Transformation catalog data
│   └── transformations.yaml         # All operations with preconditions + risk
│
├── prompts/                         # All LLM prompts as versioned files
│   ├── smell_classifier.txt         # L2 classifier system prompt
│   ├── intent_mismatch.txt          # L3 intent detection prompt
│   ├── planner_system.txt           # Planner ReAct system prompt
│   └── transformation_guidance.txt  # LLM-guided transform prompt
│
├── cli/                             # Command-line interface
│   ├── __init__.py
│   └── main.py                      # Click CLI: analyze / plan / run / report
│
├── api/                             # Optional FastAPI server for human approval workflow
│   ├── __init__.py
│   ├── server.py
│   └── routes/
│       ├── approvals.py             # GET /pending, POST /approve/:id
│       └── reports.py               # GET /reports
│
├── tests/
│   ├── unit/
│   │   ├── test_l1_metrics.py
│   │   ├── test_l2_classifier.py
│   │   ├── test_risk_scorer.py
│   │   ├── test_catalog.py
│   │   └── test_java_adapter.py
│   ├── integration/
│   │   ├── test_ingestion_pipeline.py
│   │   ├── test_smell_detection_e2e.py
│   │   ├── test_transform_verify_loop.py
│   │   └── test_full_agent.py
│   ├── fixtures/
│   │   ├── java/                    # Synthetic Java files with known smells
│   │   │   ├── god_class/
│   │   │   │   ├── OrderService.java          # Bad: 300 lines, 20 methods
│   │   │   │   └── OrderService_refactored/   # Expected output
│   │   │   ├── feature_envy/
│   │   │   ├── long_method/
│   │   │   └── clean/               # Clean files — agent should not touch
│   │   └── repos/                   # Small complete Maven repos for e2e tests
│   │       ├── petclinic-mini/
│   │       └── bookstore/
│   └── benchmarks/
│       └── refactoring_miner_dataset.py  # Load RefactoringMiner ground truth
│
└── scripts/
    ├── setup_dev.sh                 # Install tools, set up env
    ├── download_benchmarks.sh       # Fetch RefactoringMiner dataset
    └── run_eval.py                  # Evaluation script: precision/recall
```

---

## 4. Component Specifications

### 4.1 Ingestion Pipeline (`adapters/java/`)

**Purpose:** Build a rich structural representation of the Java codebase before any analysis begins.

**What it produces:**

```python
@dataclass
class CodeGraph:
    nodes: dict[str, CodeUnit]      # class or method identifier → CodeUnit
    call_edges: list[CallEdge]      # caller → callee
    inheritance_edges: list[Edge]   # subclass → superclass
    coverage: CoverageMap           # unit_id → coverage %
    metrics: MetricsMap             # unit_id → MetricsDict

@dataclass
class CodeUnit:
    id: str                         # "com.example.OrderService#processOrder"
    kind: Literal["class", "method"]
    file_path: str
    start_line: int
    end_line: int
    source: str                     # raw source text
    is_public: bool
    caller_count: int               # computed from call_edges
    callee_count: int
```

**Implementation approach for call graph:**

Use JavaParser (via `py4j` bridge or by running a small Java helper JAR) to walk the AST and collect method invocations. Do not try to do this with regex or Tree-sitter alone — you need type resolution to know that `service.save(order)` calls `OrderRepository.save`, not just `save`. JavaParser's symbol solver handles this.

Alternatively, use the LSP (Language Server Protocol) with `jdtls` (Eclipse JDT Language Server) via `pylsp` for type-resolved call graph construction. This is more setup but works on any Maven/Gradle project without a helper JAR.

**Coverage:** Run `mvn test jacoco:report`, parse the XML output at `target/site/jacoco/jacoco.xml`. Map each method to its instruction coverage percentage.

**Metrics:** Run PMD with a custom ruleset via subprocess, parse the XML report. Extract: cyclomatic complexity, lines of code, number of methods per class, coupling between objects (CBO), lack of cohesion of methods (LCOM).

---

### 4.2 Smell Detector (`core/smell_detector/`)

**L1 — Metric Thresholds (no LLM):**

```python
THRESHOLDS = {
    "god_class": {
        "method_count": 20,
        "loc": 300,
        "cbo": 10,          # coupling to other classes
    },
    "long_method": {
        "loc": 50,
        "cyclomatic_complexity": 10,
        "parameter_count": 5,
    },
    "feature_envy": {
        # computed as: foreign_field_accesses / total_field_accesses > 0.5
        "foreign_access_ratio": 0.5,
    },
    "data_clumps": {
        # detected via co-occurrence of same parameter groups across methods
        "min_occurrences": 3,
    },
}
```

Every class/method that crosses a threshold gets a `SmellCandidate` with `l1_score` and the triggered rules listed.

**L2 — LLM Structured Classifier:**

Only candidates that passed L1 are sent here. The prompt is a system prompt (versioned in `prompts/smell_classifier.txt`) that instructs the model to return exactly this JSON:

```json
{
  "god_class": true,
  "feature_envy": false,
  "shotgun_surgery": false,
  "divergent_change": true,
  "data_class": false,
  "confidence": 0.85,
  "rationale": "OrderService handles payment processing, email sending, and inventory management — three distinct responsibilities."
}
```

Temperature = 0. Model = Gemini Flash (cheap, fast, sufficient for classification).

The context sent to the LLM includes: the class source (truncated to 150 lines if longer — use first 50 + last 50 + method signatures for the middle), its metrics, and its top-5 callers by name (not their source).

**L3 — Intent Mismatch (mini ReAct):**

Runs only when L2 confirms a smell AND the method name/docstring suggests a different responsibility than the code body. Triggered by a heuristic: if the method name contains only verbs from one domain (`calculate`, `compute`) but the code contains imports or calls from another domain (`EmailService`, `sendNotification`), flag for L3.

L3 is a small 2–3 step ReAct loop: the LLM can call `get_callers(method_id)` and `get_git_log(file_path)` (recent commit messages) to gather context before making its intent judgment. Cap at 3 tool calls to prevent runaway loops.

**Prioritization formula:**

```python
def priority_score(candidate: SmellCandidate) -> float:
    severity  = candidate.l1_score * 0.4 + candidate.l2_confidence * 0.4 + candidate.l3_flag * 0.2
    risk      = log(1 + candidate.caller_count) * (1 - candidate.coverage)
    value     = expected_complexity_reduction(candidate)   # heuristic
    return severity * value / (1 + risk)
```

Higher score = fix first. This naturally promotes high-impact, low-risk, well-tested candidates.

---

### 4.3 Planner Agent (`core/planner/`)

**Transformation Catalog (`catalog/transformations.yaml`):**

```yaml
transformations:
  - name: ExtractMethod
    applicable_smells: [LongMethod, DuplicateCode]
    risk_base: LOW
    preconditions:
      - cohesive_block_exists      # checked by LLM
      - single_entry_single_exit   # checked by code
    implementation:
      java: OpenRewriteExtractMethod
      python: LibCSTExtractFunction   # future
    llm_assisted: false             # pure AST if preconditions met

  - name: MoveMethod
    applicable_smells: [FeatureEnvy]
    risk_base: MEDIUM
    preconditions:
      - target_class_identified    # checked by LLM
      - no_circular_dependency     # checked by call graph
    implementation:
      java: OpenRewriteMoveMethod
    llm_assisted: true

  - name: ExtractClass
    applicable_smells: [GodClass, DivergentChange]
    risk_base: HIGH
    preconditions:
      - responsibility_clusters_identified   # checked by LLM
      - min_cluster_size: 3
    implementation:
      java: LLMGuidedExtractClass           # stepwise, method-by-method
    llm_assisted: true
    stepwise: true                          # one method at a time with verify between
```

**ReAct Planner Loop:**

The planner is a ReAct agent (model = Gemini Pro) with these tools:

```python
planner_tools = [
    get_callers(unit_id) -> list[str],
    get_callees(unit_id) -> list[str],
    get_coverage(unit_id) -> float,
    check_precondition(unit_id, precondition_name) -> bool,
    get_similar_units(unit_id) -> list[str],    # for data clumps
    estimate_transformation_scope(op_name, unit_id) -> ScopeEstimate,
]
```

The planner runs until it either produces a complete `Plan` object or returns `CANNOT_PLAN_SAFELY` with a reason. It has a max of 10 reasoning steps before it must conclude.

**Risk Scoring (pure rules, no LLM):**

```python
def compute_risk_tier(plan: Plan, graph: CodeGraph) -> Tier:
    files = len(plan.affected_files)
    coverage = min(graph.coverage[u] for u in plan.affected_units)
    max_callers = max(graph.nodes[u].caller_count for u in plan.affected_units)
    changes_public_api = any(step.changes_public_api for step in plan.steps)

    if files <= 3 and coverage >= 0.80 and max_callers <= 10 and not changes_public_api:
        return Tier.GREEN

    if files <= 10 and coverage >= 0.50 and max_callers <= 50:
        return Tier.YELLOW

    return Tier.RED
```

Thresholds are configurable via `config.yaml` at the repo root — a team with high test confidence can lower the coverage floor for GREEN.

---

### 4.4 Transformation Engine (`core/nodes/transform_node.py` + `adapters/java/openrewrite.py`)

**Diff-first principle:** The engine never modifies files directly. It produces a `Diff` object representing what would change. The diff is applied only after passing the risk gate.

**For AST-based ops (ExtractMethod, RenameVariable, InlineFunction):**

Run OpenRewrite via Maven plugin subprocess:

```bash
mvn -f {repo_path}/pom.xml openrewrite:run \
  -Drewrite.recipeArtifactCoordinates=... \
  -Drewrite.activeRecipes={recipe_name} \
  -Drewrite.options="{json_encoded_options}"
```

Capture stdout/stderr, parse the changed files, produce a `Diff`.

**For LLM-guided ops (ExtractClass, MoveMethod across modules):**

Use a stepwise approach — move one method at a time. After each method move:
1. Apply the mini-diff
2. Run the test suite
3. If tests pass, continue to next method
4. If tests fail, roll back the mini-diff and report failure

This means a failed `ExtractClass` across 10 methods rolls back at most 1 method's change, not all 10.

**Retry budget:** Max 2 retries per transformation step. On third failure, mark as CANNOT_TRANSFORM and escalate to YELLOW (human review) regardless of original tier.

---

### 4.5 Verification Engine (`core/nodes/verify_node.py`)

**Step 1 — Run existing tests:**
```bash
mvn test -f {repo_path}/pom.xml 2>&1
```
Parse Surefire XML reports. All tests must pass. Any failure → rollback.

**Step 2 — Static analysis delta:**
Run PMD before and after. Assert that cyclomatic complexity of the transformed unit did not increase. Assert that the smell score did not worsen (it should improve or stay flat).

**Step 3 — Property-based tests (jqwik), only for pure methods:**
For methods that are pure (no side effects, deterministic — detected by checking for no field mutations and no external calls), generate a jqwik test asserting the method's output distribution is identical before and after. This is generated code, added temporarily, run, then removed. The permanent regression test added to the codebase is a conventional JUnit test for the specific refactored path.

**On PASS:**
- Commit the diff to a new Git branch: `refactor/agent/{smell_type}/{unit_id}/{timestamp}`
- Add a regression test to `src/test/java/`
- Log the transformation to `session_log`

**On FAIL:**
- Roll back all file changes (restore from Git)
- Increment `failure_count` in state
- If `failure_count < 2`: return to Planner with failure context ("test X failed after step Y")
- If `failure_count >= 2`: mark candidate as BLOCKED, move to next candidate

---

### 4.6 Human Approval Workflow (`api/`)

For YELLOW-tier plans, the agent pauses and writes a pending approval record. A minimal FastAPI server exposes:

```
GET  /pending          — list plans awaiting review
GET  /pending/{id}     — full diff + explanation + risk summary
POST /approve/{id}     — approve, agent resumes
POST /reject/{id}      — reject with optional reason, agent moves on
```

The agent polls this endpoint (or uses a webhook, depending on deployment). In demo mode, you can also just run `cli approve {id}` from the terminal.

The approval record includes: the unified diff, the smell rationale, the risk breakdown (why it's YELLOW, not GREEN), and the list of tests that will be run.

---

## 5. Implementation Phases

Follow these in order. Each phase ends with a working, testable artifact.

---

### Phase 1 — Ingestion + L1 Detection (Weeks 1–2)

**Goal:** Given a Maven Java repo, produce a ranked list of smell candidates using only static analysis. No LLM calls yet.

**Tasks:**

1. Set up project structure, `pyproject.toml`, `.env.example`
2. Implement `LanguageAdapter` ABC in `adapters/base.py`
3. Implement `JavaAdapter.parse_repo()` using JavaParser via subprocess (write a small Java helper that outputs a JSON call graph, run it, parse the output)
4. Implement `JavaAdapter.get_coverage()` — run `mvn test jacoco:report`, parse XML
5. Implement `JavaAdapter.compute_metrics()` — run PMD, parse XML report
6. Implement `l1_metrics.py` with configurable thresholds
7. Implement `prioritizer.py` (L1-only scoring at this stage)
8. Write a CLI command: `refactor-agent analyze --repo /path/to/repo`
9. Output: a ranked JSON list of smell candidates with metrics

**Test:** Run against `tests/fixtures/java/god_class/OrderService.java`. Assert `OrderService` appears in the top 3 candidates. Run against `tests/fixtures/java/clean/` — assert no candidates cross thresholds.

**Deliverable:** `refactor-agent analyze` works and produces correct output on synthetic fixtures.

---

### Phase 2 — L2 LLM Classifier (Week 3)

**Goal:** Add LLM-based smell classification on top of L1 candidates.

**Tasks:**

1. Set up Gemini API client (use `google-generativeai` Python SDK)
2. Write `prompts/smell_classifier.txt` — system prompt with JSON schema
3. Implement `l2_classifier.py` — truncate long classes, build context dict, call Gemini Flash, parse JSON response, handle malformed responses
4. Add fallback: if LLM returns invalid JSON, retry once; if still invalid, keep L1 score and flag `l2_skipped=True`
5. Update `prioritizer.py` to incorporate L2 confidence
6. Update CLI output to show L2 smell labels

**Test:** Use the RefactoringMiner ground truth dataset. Take 20 pre-refactored Java classes, run the detector, assert precision >= 0.7 and recall >= 0.6 on smell type identification.

**Deliverable:** `refactor-agent analyze` now shows smell type labels with LLM confidence scores.

---

### Phase 3 — Planner + OpenRewrite for ExtractMethod (Weeks 4–6)

**Goal:** End-to-end pipeline for one transformation type: detect Long Method → plan ExtractMethod → execute via OpenRewrite → verify. This is your MVP.

**Tasks:**

1. Write `catalog/transformations.yaml` with just `ExtractMethod` to start
2. Implement `JavaAdapter.apply_transformation()` for `ExtractMethod` using OpenRewrite Maven plugin
3. Implement `JavaAdapter.run_tests()` — subprocess `mvn test`, parse Surefire XML
4. Write `prompts/planner_system.txt` — ReAct system prompt with tool descriptions
5. Implement `core/planner/tools.py` — `get_callers`, `get_coverage`, `check_precondition`
6. Implement `react_planner.py` — ReAct loop using Gemini Pro with function calling
7. Implement `risk_scorer.py`
8. Implement `transform_node.py` and `verify_node.py`
9. Wire into LangGraph: define `AgentState`, connect nodes, add edges
10. Implement rollback: `git checkout -- {affected_files}`
11. CLI command: `refactor-agent run --repo /path/to/repo --smell LongMethod --dry-run`

**Test:** Use `tests/fixtures/repos/bookstore/`. Run the full pipeline. Assert: (a) a Long Method is detected, (b) a plan is produced, (c) OpenRewrite applies the extraction, (d) Maven tests pass, (e) PMD complexity score decreases for that method.

**Deliverable:** Full pipeline working for one smell type. This is demonstrable.

---

### Phase 4 — Human Approval Workflow + More Smell Types (Weeks 7–9)

**Goal:** Add YELLOW-tier approval workflow. Add MoveMethod and ExtractClass.

**Tasks:**

1. Implement FastAPI approval server (`api/`)
2. Implement agent pause/resume for YELLOW tier (persist state to disk, poll API)
3. Add `MoveMethod` to catalog + OpenRewrite implementation
4. Add `ExtractClass` to catalog — LLM-guided stepwise implementation
5. Implement L3 intent mismatch detector (`l3_intent.py`) with git log tool
6. Add `feature_envy` detection to L1 (foreign field access ratio)
7. Test `ExtractClass` stepwise rollback: verify that a mid-extraction failure rolls back correctly
8. CLI: `refactor-agent serve` to start the approval API

**Deliverable:** All three risk tiers working. Three smell types handled. Stepwise rollback tested.

---

### Phase 5 — Evaluation, Polish, Demo Prep (Weeks 10–12)

**Goal:** Measure, document, and make it presentable.

**Tasks:**

1. Run evaluation against RefactoringMiner dataset — compute precision/recall
2. Run on a real open-source Maven project (Spring PetClinic is ideal — well-known, has tests, has real smells)
3. Build a before/after report generator: show smell score, complexity, what changed
4. Write a demo script that shows the full pipeline in under 90 seconds
5. Add LangGraph visualization output (LangGraph has built-in tracing)
6. Write README with setup instructions
7. Add `PythonAdapter` stub with `NotImplementedError` on all methods — demonstrates the extensibility point

**Deliverable:** Working system, measured results, demo-ready.

---

## 6. Testing Strategy

### Unit Tests

| Test | What it asserts |
|---|---|
| `test_l1_metrics.py` | God Class with 25 methods crosses threshold. Clean class does not. |
| `test_l2_classifier.py` | LLM returns valid JSON for a known God Class. Fallback triggers on invalid response. |
| `test_risk_scorer.py` | 2-file change with 85% coverage → GREEN. 8-file change with 45% coverage → YELLOW. |
| `test_catalog.py` | ExtractMethod preconditions check correctly for a synthetic AST. |
| `test_java_adapter.py` | JaCoCo XML parsed correctly. PMD output parsed correctly. |

### Integration Tests

| Test | What it asserts |
|---|---|
| `test_ingestion_pipeline.py` | Full ingestion on `bookstore/` produces correct call graph node count. |
| `test_smell_detection_e2e.py` | OrderService (God Class fixture) appears in top 3 candidates. Clean fixture has 0 candidates. |
| `test_transform_verify_loop.py` | ExtractMethod on LongMethod fixture passes verification. Intentionally broken transformation triggers rollback. |
| `test_full_agent.py` | Full agent run on `bookstore/` produces at least one committed refactoring with passing tests. |

### Adversarial Tests (Important)

- Feed already-clean code — assert no changes are made
- Feed code with 0% test coverage — assert all plans are RED
- Force a transformation that will fail tests — assert rollback occurs and failure is logged
- Feed a 2000-line God Class — assert the agent handles long-file truncation without crashing

### Benchmark

Run the RefactoringMiner evaluation script (`scripts/run_eval.py`):

1. Load 50 pre-refactoring Java files from the dataset
2. Run smell detector on each
3. Compare detected smell locations with ground truth refactoring locations
4. Report precision, recall, F1 per smell type
5. For a subset of 20, run the full pipeline and report test pass rate after transformation

---

## 7. Technology Stack

### Core Agent

| Component | Technology | Reason |
|---|---|---|
| Agent orchestration | LangGraph | Built for stateful multi-step agents, has visualization |
| LLM (classification) | Gemini Flash 2.0 | Fast, cheap, sufficient for structured JSON tasks |
| LLM (planning) | Gemini Pro 2.5 | Better reasoning for multi-step dependency analysis |
| LLM (transformation) | Gemini Pro 2.5 | Same — design-level transforms need quality |
| Python version | 3.11+ | Required by LangGraph |
| Async | asyncio | LLM calls are I/O-bound; parallelize L2 classification |

### Java Tooling

| Component | Technology | Reason |
|---|---|---|
| Transformation | OpenRewrite | LST-based, format-preserving, battle-tested |
| AST parsing | JavaParser | Full type resolution via symbol solver |
| Coverage | JaCoCo | Industry standard, XML output easy to parse |
| Static analysis | PMD | Scriptable, XML output, large rule set |
| Test runner | Maven Surefire | Surefire XML is easy to parse for pass/fail |
| Property-based tests | jqwik | Modern, annotation-based, generates good test cases |

### Infrastructure

| Component | Technology |
|---|---|
| Approval API | FastAPI |
| CLI | Click |
| Config | Pydantic settings + YAML |
| Logging | structlog (JSON output) |
| Git operations | GitPython |
| Data models | Pydantic v2 |

---

## 8. Key Design Decisions and Tradeoffs

### Decision 1: JavaParser via subprocess vs. Tree-sitter

**Chose:** JavaParser via subprocess (small Java helper JAR).

**Why:** Tree-sitter gives you a CST but no type resolution. `service.save(order)` looks the same whether `save` is on `OrderRepository` or `UserRepository`. For accurate call graphs you need type resolution, which requires the full Java compiler frontend. JavaParser's symbol solver does this.

**Tradeoff:** Requires a JVM and Maven in the environment. Adds setup complexity. Worth it for call graph accuracy.

### Decision 2: OpenRewrite vs. libcst/tree-sitter for transformations

**Chose:** OpenRewrite for Java transformations.

**Why:** OpenRewrite's LST is lossless — it preserves comments, whitespace, and formatting. Transforming via the AST and regenerating will mangle formatting. Diffs become unreadable. OpenRewrite produces clean diffs that humans can actually review.

**Tradeoff:** Java-only. The adapter interface abstracts this — Python would use libcst instead.

### Decision 3: LangGraph vs. a custom loop

**Chose:** LangGraph.

**Why:** State persistence (needed for pause/resume on YELLOW), built-in visualization, checkpointing for retry logic. Writing this manually is significant work for no benefit.

**Tradeoff:** Additional dependency, LangGraph API changes frequently. Pin the version.

### Decision 4: Gemini vs. GPT-4 vs. Claude

**Chose:** Gemini.

**Why:** Gemini Pro 2.5 has a 1M token context window, which matters when feeding large code files. Gemini Flash is cheaper than GPT-4o-mini for classification tasks. The project was originally specified with Gemini Flash.

**Tradeoff:** Gemini's function calling is slightly less mature than OpenAI's. Test the ReAct loop carefully — Gemini occasionally misformats tool call arguments.

### Decision 5: Git branch per transformation vs. direct commit

**Chose:** Git branch per transformation.

**Why:** Each transformation is independently reviewable and rollbackable. Direct commits to main would make rollback painful.

**Tradeoff:** Branch proliferation on large codebases. Add a branch cleanup script.

---

## 9. Evaluation and Benchmarking

### Dataset: RefactoringMiner Ground Truth

From Tsantalis et al. (2018, 2022). Contains ~80,000 validated refactoring instances across real Java open-source projects.

**Evaluation setup:**

1. Sample 100 commits where a human developer performed ExtractMethod or MoveMethod
2. Check out the repo state *before* that commit
3. Run the smell detector — does it flag the same location?
4. Run the planner — does it propose the same operation type?
5. Apply the transformation — do tests pass?

**Target metrics:**

| Metric | Minimum acceptable | Good |
|---|---|---|
| Smell detection precision | 0.65 | 0.80 |
| Smell detection recall | 0.60 | 0.75 |
| Transformation test pass rate | 0.70 | 0.85 |
| Complexity reduction (avg) | 15% | 30% |

### Dataset: QScored

~5,000 Java projects with precomputed smell labels. Use for large-scale smell detection evaluation (precision/recall at scale).

### Benchmark Repository: Spring PetClinic

A well-known, well-tested, real Maven project. Run the full agent on it and report:
- How many candidates detected
- How many plans produced
- How many GREEN-tier transformations applied automatically
- Whether all existing tests still pass after agent runs

This is your demo target — interviewers know PetClinic.

---

## 10. Interview Demo Checklist

### 90-Second Live Demo Script

1. **Show the target** — open `OrderService.java` in an editor. Point out it's 280 lines, 18 methods, handles orders, payments, and emails. "This is a textbook God Class."

2. **Run analysis** — `refactor-agent analyze --repo ./demo-repo`
   - Show the ranked candidate list in terminal
   - Point out `OrderService` is #1 with complexity 24, coverage 83%

3. **Run the agent** — `refactor-agent run --repo ./demo-repo`
   - Show LangGraph trace (use LangSmith or the built-in LangGraph visualization)
   - Each node lights up: ingest → detect → plan → GREEN → transform → verify

4. **Show the diff** — `git diff HEAD~1`
   - Clean diff, only the extracted method, formatting preserved

5. **Show tests passing** — `mvn test` output, all green

6. **Show before/after metrics** — complexity dropped from 24 to 14, method count from 18 to 12

### Key Talking Points

- "The hard part wasn't the LLM calls. It was defining behavioral equivalence and enforcing it automatically through the test-gated rollback."
- "The LLM handles judgment — is this a God Class, where are the cohesion boundaries. Code handles everything else — metrics, risk scoring, test execution."
- "OpenRewrite is the execution layer. We're the decision layer. That's what you can't get from OpenRewrite alone."
- "The adapter interface means adding Python support is a defined task — implement six methods. The agent logic doesn't change."
- "We evaluated on RefactoringMiner's ground truth: precision 0.78, recall 0.71 on ExtractMethod detection."

### Metrics to Have Ready

- Smell detection precision / recall (from RefactoringMiner evaluation)
- Transformation test pass rate
- Average complexity reduction
- Number of commits produced on PetClinic demo run
- Cost per analysis run (LLM tokens × price)
