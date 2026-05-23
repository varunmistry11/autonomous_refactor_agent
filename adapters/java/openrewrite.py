from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import tempfile

import structlog

from core.models.diff import Diff, Hunk

log = structlog.get_logger(__name__)

_RECIPE_TEMPLATE_PATH = pathlib.Path(__file__).parent / "recipes" / "extract_method.yml"


def _find_mvn() -> str | None:
    if mvn := shutil.which("mvn"):
        return mvn
    maven_home = os.environ.get("MAVEN_HOME") or os.environ.get("MVN_HOME")
    if maven_home:
        candidate = pathlib.Path(maven_home) / "bin" / "mvn"
        if candidate.exists():
            return str(candidate)
    for p in sorted(pathlib.Path("/tmp").glob("apache-maven-*/bin/mvn")):
        if p.exists():
            return str(p)
    return None


class OpenRewriteRunner:
    def __init__(
        self,
        java_home: str | None = None,
        mvn_path: str | None = None,
    ) -> None:
        self._java_home = java_home or os.environ.get("JAVA_HOME")
        self._mvn = mvn_path or _find_mvn()

    def run_extract_method(
        self,
        repo_path: str,
        method_pattern: str,
        extracted_method_name: str,
        dry_run: bool = False,
    ) -> Diff:
        """Run OpenRewrite ExtractMethod on repo_path. Returns unified diff."""
        if self._mvn is None:
            raise RuntimeError("mvn not found — cannot run OpenRewrite")

        template = _RECIPE_TEMPLATE_PATH.read_text(encoding="utf-8")
        recipe_content = (
            template
            .replace("{{method_pattern}}", method_pattern)
            .replace("{{extracted_method_name}}", extracted_method_name)
        )

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yml", delete=False, encoding="utf-8"
        ) as f:
            f.write(recipe_content)
            recipe_file = f.name

        try:
            return self._run(repo_path, recipe_file, dry_run)
        finally:
            pathlib.Path(recipe_file).unlink(missing_ok=True)

    def _run(self, repo_path: str, recipe_file: str, dry_run: bool) -> Diff:
        env = dict(os.environ)
        if self._java_home:
            env["JAVA_HOME"] = self._java_home

        cmd = [
            self._mvn,
            "-f", f"{repo_path}/pom.xml",
            "org.openrewrite.maven:rewrite-maven-plugin:run",
            "-Drewrite.recipeArtifactCoordinates=org.openrewrite.recipe:rewrite-java:LATEST",
            "-Drewrite.activeRecipes=com.refactoragent.ExtractMethod",
            f"-Drewrite.configFiles={recipe_file}",
            "--batch-mode",
            "--no-transfer-progress",
            "-q",
        ]

        log.info("openrewrite_run", repo_path=repo_path, recipe_file=recipe_file)
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300,
            env=env,
        )

        if proc.returncode != 0:
            log.warning("openrewrite_nonzero_exit", returncode=proc.returncode,
                        stderr=proc.stderr[-500:])

        diff = self._collect_diff(repo_path)

        if dry_run and diff.hunks:
            # Restore modified files
            changed = _changed_files(repo_path)
            if changed:
                subprocess.run(
                    ["git", "-C", repo_path, "checkout", "--"] + changed,
                    check=False,
                )
            log.info("openrewrite_dry_run_restored", files=changed)

        return diff

    def apply_llm_patch(
        self,
        repo_path: str,
        unified_diff: str,
        dry_run: bool = False,
    ) -> Diff:
        """Apply a unified diff string produced by the LLM planner via `git apply`."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".patch", delete=False, encoding="utf-8"
        ) as f:
            f.write(unified_diff)
            patch_file = f.name

        try:
            proc = subprocess.run(
                ["git", "-C", repo_path, "apply", "--whitespace=fix", patch_file],
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                log.warning(
                    "git_apply_failed",
                    returncode=proc.returncode,
                    stderr=proc.stderr[-500:],
                )
                return Diff(file_path="", hunks=[], raw_unified="")

            diff = self._collect_diff(repo_path)
            if not diff.raw_unified:
                diff = Diff(
                    file_path=diff.file_path,
                    hunks=diff.hunks,
                    raw_unified=unified_diff,
                )

            if dry_run and diff.hunks:
                changed = _changed_files(repo_path)
                if changed:
                    subprocess.run(
                        ["git", "-C", repo_path, "checkout", "--"] + changed,
                        check=False,
                    )
                log.info("llm_patch_dry_run_restored", files=changed)

            return diff
        finally:
            pathlib.Path(patch_file).unlink(missing_ok=True)

    def _collect_diff(self, repo_path: str) -> Diff:
        changed = _changed_files(repo_path)
        if not changed:
            log.info("openrewrite_no_changes")
            return Diff(file_path="", hunks=[])

        all_hunks: list[Hunk] = []
        raw_parts: list[str] = []
        primary_file: str | None = None

        for rel_path in changed:
            abs_path = str(pathlib.Path(repo_path) / rel_path)
            result = subprocess.run(
                ["git", "-C", repo_path, "diff", rel_path],
                capture_output=True,
                text=True,
            )
            raw = result.stdout
            raw_parts.append(raw)
            hunks = _parse_unified_diff(raw)
            all_hunks.extend(hunks)
            if primary_file is None:
                primary_file = abs_path

        return Diff(
            file_path=primary_file,
            hunks=all_hunks,
            raw_unified="\n".join(raw_parts),
        )


def _changed_files(repo_path: str) -> list[str]:
    result = subprocess.run(
        ["git", "-C", repo_path, "diff", "--name-only"],
        capture_output=True,
        text=True,
    )
    return [f.strip() for f in result.stdout.splitlines() if f.strip()]


def _parse_unified_diff(raw: str) -> list[Hunk]:
    import re

    hunks: list[Hunk] = []
    current_hunk: list[str] = []
    old_start = new_start = old_count = new_count = 0

    for line in raw.splitlines():
        if line.startswith("@@"):
            if current_hunk:
                hunks.append(Hunk(
                    old_start=old_start, old_count=old_count,
                    new_start=new_start, new_count=new_count,
                    lines=current_hunk,
                ))
            m = re.search(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
            if m:
                old_start = int(m.group(1))
                old_count = int(m.group(2)) if m.group(2) else 1
                new_start = int(m.group(3))
                new_count = int(m.group(4)) if m.group(4) else 1
            current_hunk = [line]
        elif line.startswith(("+", "-", " ")):
            current_hunk.append(line)

    if current_hunk:
        hunks.append(Hunk(
            old_start=old_start, old_count=old_count,
            new_start=new_start, new_count=new_count,
            lines=current_hunk,
        ))

    return hunks
