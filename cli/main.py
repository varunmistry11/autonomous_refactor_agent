from __future__ import annotations

import json
import sys

import click
import structlog

# Route structlog output to stderr so stdout stays clean for JSON/text output
structlog.configure(
    logger_factory=structlog.PrintLoggerFactory(file=__import__("sys").stderr)
)

log = structlog.get_logger(__name__)


@click.group()
def cli() -> None:
    """Autonomous Refactor Agent — analyze and refactor Java codebases."""


@cli.command()
@click.option(
    "--repo",
    required=True,
    type=click.Path(exists=True),
    help="Path to a Maven Java repository.",
)
@click.option(
    "--language",
    default="java",
    show_default=True,
    help="Target language (currently only 'java').",
)
@click.option(
    "--top",
    default=10,
    show_default=True,
    help="Number of top candidates to display.",
)
@click.option(
    "--output",
    type=click.Choice(["json", "text"]),
    default="text",
    show_default=True,
    help="Output format.",
)
@click.option(
    "--skip-coverage",
    is_flag=True,
    help="Skip JaCoCo coverage loading (useful when mvn test hasn't been run).",
)
@click.option(
    "--l2",
    "use_l2",
    is_flag=True,
    default=False,
    help="Run L2 LLM classification via Gemini Flash (requires GEMINI_API_KEY).",
)
def analyze(
    repo: str,
    language: str,
    top: int,
    output: str,
    skip_coverage: bool,
    use_l2: bool,
) -> None:
    """Analyze a Java repository and output ranked smell candidates."""
    # Import adapter here to trigger register_adapter side-effect
    import importlib

    try:
        importlib.import_module(f"adapters.{language}.adapter")
    except ModuleNotFoundError:
        click.echo(f"Error: no adapter found for language '{language}'", err=True)
        sys.exit(1)

    from adapters.base import get_adapter
    from core.smell_detector.l1_metrics import detect_l1
    from core.smell_detector.prioritizer import prioritize

    adapter = get_adapter(language)

    click.echo(f"Parsing repository: {repo}", err=True)
    try:
        code_graph = adapter.parse_repo(repo)
    except RuntimeError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)

    click.echo(
        f"Found {sum(1 for u in code_graph.nodes.values() if u.kind == 'class')} classes, "
        f"{sum(1 for u in code_graph.nodes.values() if u.kind == 'method')} methods.",
        err=True,
    )

    click.echo("Computing metrics (PMD)...", err=True)
    metrics = adapter.compute_metrics(code_graph)
    code_graph.metrics.update(metrics)
    click.echo(f"Metrics computed for {len(metrics)} units.", err=True)

    if not skip_coverage:
        click.echo("Loading coverage (JaCoCo)...", err=True)
        coverage = adapter.get_coverage(repo)
        code_graph.coverage.update(coverage)
        if coverage:
            click.echo(f"Coverage loaded for {len(coverage)} units.", err=True)

    click.echo("Detecting smells (L1)...", err=True)
    candidates = detect_l1(code_graph)
    click.echo(f"L1 found {len(candidates)} candidates.", err=True)

    if use_l2:
        import os

        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            click.echo(
                "Warning: GEMINI_API_KEY not set — skipping L2 classification.", err=True
            )
        else:
            from core.smell_detector.l2_classifier import classify_candidates

            click.echo("Running L2 LLM classification (Gemini Flash)...", err=True)
            try:
                candidates = classify_candidates(candidates, code_graph, api_key=api_key)
                skipped = sum(1 for c in candidates if c.l2_skipped)
                classified = len(candidates) - skipped
                click.echo(
                    f"L2 classification complete: {classified} classified, {skipped} skipped.",
                    err=True,
                )
            except Exception as e:
                click.echo(f"Warning: L2 classification failed — {e}", err=True)

    ranked = prioritize(candidates, code_graph)[:top]
    click.echo(f"Showing top {len(ranked)} candidates.", err=True)

    if output == "json":
        result = [_candidate_to_dict(c) for c in ranked]
        click.echo(json.dumps(result, indent=2))
    else:
        _print_text_report(ranked)


@cli.command()
@click.option(
    "--repo",
    required=True,
    type=click.Path(exists=True),
    help="Path to a Maven Java repository.",
)
@click.option(
    "--smell",
    default=None,
    help="Filter by smell type (e.g. long_method, god_class).",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Plan and show diff but do not commit.",
)
@click.option(
    "--language",
    default="java",
    show_default=True,
    help="Target language (currently only 'java').",
)
@click.option(
    "--skip-coverage",
    is_flag=True,
    help="Skip JaCoCo coverage loading.",
)
@click.option(
    "--no-l2",
    is_flag=True,
    help="Skip L2 LLM classification.",
)
@click.option(
    "--use-l3",
    "use_l3",
    is_flag=True,
    default=False,
    help="Run L3 intent mismatch detection (requires GEMINI_API_KEY and git history).",
)
@click.option(
    "--max-candidates",
    default=None,
    type=int,
    help="Max smell candidates to process per run (default: from config, typically 5).",
)
def run(
    repo: str,
    smell: str | None,
    dry_run: bool,
    language: str,
    skip_coverage: bool,
    no_l2: bool,
    use_l3: bool,
    max_candidates: int | None,
) -> None:
    """Run the full refactoring pipeline on a repository."""
    import importlib

    try:
        importlib.import_module(f"adapters.{language}.adapter")
    except ModuleNotFoundError:
        click.echo(f"Error: no adapter found for language '{language}'", err=True)
        sys.exit(1)

    from core.agent import build_graph
    from core.config import get_config as _get_config

    graph = build_graph()
    initial_state = {
        "repo_path": repo,
        "language": language,
        "failure_count": 0,
        "candidate_index": 0,
        "max_candidates": max_candidates if max_candidates is not None else _get_config().max_candidates,
        "session_log": [],
        "dry_run": dry_run,
        "use_l2": not no_l2,
        "use_l3": use_l3,
        "skip_coverage": skip_coverage,
        "smell_filter": smell,
    }

    click.echo(f"Starting refactoring pipeline on: {repo}", err=True)
    if dry_run:
        click.echo("Dry run mode — no commits will be made.", err=True)

    result = graph.invoke(initial_state)

    test_results = result.get("test_results")
    transformation_plan = result.get("transformation_plan")
    session_log = result.get("session_log", [])

    if dry_run and transformation_plan is not None:
        click.echo("Dry run complete.")
        click.echo(f"  Candidate: {result.get('current_candidate', {}).unit_id if result.get('current_candidate') else 'n/a'}")
        click.echo(f"  Rationale: {transformation_plan.rationale}")
        click.echo(f"  Risk tier: {result.get('risk_tier')}")
        diffs = result.get("workspace_diffs", [])
        total_hunks = sum(len(d.hunks) for d in diffs)
        click.echo(f"  Hunks in diff: {total_hunks}")
    elif test_results and test_results.success and session_log:
        click.echo("Refactoring complete. Tests pass.")
        for entry in session_log:
            click.echo(f"  Branch: {entry.get('branch')}")
            click.echo(f"  Unit:   {entry.get('unit_id')}")
    elif transformation_plan is None:
        click.echo("No actionable candidates found or plan could not be produced.")
    elif result.get("pending_human_approval"):
        approval_id = result.get("approval_id", "")
        click.echo("Refactoring plan requires human approval (YELLOW tier).")
        click.echo(f"  Rationale: {transformation_plan.rationale}")
        if approval_id:
            click.echo(f"  Approve:  refactor-agent approve {approval_id}")
            click.echo(f"  Reject:   refactor-agent approve {approval_id} --reject")
    else:
        click.echo("Refactoring could not be applied (RED tier or test failure).")
        if test_results:
            click.echo(f"  Tests: {test_results.passed} passed, {test_results.failed} failed, "
                       f"{test_results.errors} errors")


@cli.command()
@click.option(
    "--host",
    default="127.0.0.1",
    show_default=True,
    help="Host to bind the approval API server.",
)
@click.option(
    "--port",
    default=8000,
    type=int,
    show_default=True,
    help="Port for the approval API server.",
)
def serve(host: str, port: int) -> None:
    """Start the human approval API server."""
    import uvicorn

    from api.server import app

    click.echo(f"Starting approval API at http://{host}:{port}", err=True)
    uvicorn.run(app, host=host, port=port)


@cli.command()
@click.argument("approval_id")
@click.option(
    "--reject",
    is_flag=True,
    help="Reject instead of approve.",
)
@click.option(
    "--reason",
    default="",
    help="Rejection reason (only with --reject).",
)
def approve(approval_id: str, reject: bool, reason: str) -> None:
    """Approve or reject a pending refactoring plan by ID."""
    from api.models import ApprovalStatus
    from api.store import load_record, update_status

    record = load_record(approval_id)
    if record is None:
        click.echo(f"No pending record found: {approval_id}", err=True)
        sys.exit(1)

    status = ApprovalStatus.REJECTED if reject else ApprovalStatus.APPROVED
    update_status(approval_id, status, rejection_reason=reason)
    verb = "rejected" if reject else "approved"
    click.echo(f"Plan {approval_id} {verb}.")


def _candidate_to_dict(c) -> dict:
    return {
        "unit_id": c.unit_id,
        "file_path": c.file_path,
        "smell_types": [s.value for s in c.smell_types],
        "triggered_rules": {k: round(v, 1) for k, v in c.triggered_rules.items()},
        "l1_score": round(c.l1_score, 3),
        "l2_confidence": round(c.l2_confidence, 3),
        "l2_skipped": c.l2_skipped,
        "priority": round(c.priority, 4),
        "caller_count": c.caller_count,
        "coverage": round(c.coverage, 3),
    }


def _print_text_report(candidates) -> None:
    if not candidates:
        click.echo("No smell candidates found above thresholds.")
        return

    has_l2 = any(c.l2_confidence > 0.0 for c in candidates)

    if has_l2:
        click.echo(f"\n{'#':<4} {'Smells':<20} {'Priority':<10} {'L1':<6} {'L2':<6} {'Unit ID'}")
        click.echo("-" * 108)
        for i, c in enumerate(candidates, 1):
            smells = ", ".join(s.value for s in c.smell_types)
            l2_str = f"{c.l2_confidence:.3f}" if not c.l2_skipped else "skip"
            click.echo(
                f"{i:<4} {smells:<20} {c.priority:<10.4f} {c.l1_score:<6.3f} {l2_str:<6} {c.unit_id}"
            )
    else:
        click.echo(f"\n{'#':<4} {'Smells':<20} {'Priority':<10} {'L1':<6} {'Unit ID'}")
        click.echo("-" * 100)
        for i, c in enumerate(candidates, 1):
            smells = ", ".join(s.value for s in c.smell_types)
            click.echo(
                f"{i:<4} {smells:<20} {c.priority:<10.4f} {c.l1_score:<6.3f} {c.unit_id}"
            )
