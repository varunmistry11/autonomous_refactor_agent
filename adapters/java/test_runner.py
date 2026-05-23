from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import xml.etree.ElementTree as ET

import structlog

from core.models.results import TestResult

log = structlog.get_logger(__name__)


def _find_mvn() -> str | None:
    if mvn := shutil.which("mvn"):
        return mvn
    import os
    maven_home = os.environ.get("MAVEN_HOME") or os.environ.get("MVN_HOME")
    if maven_home:
        candidate = pathlib.Path(maven_home) / "bin" / "mvn"
        if candidate.exists():
            return str(candidate)
    # Check common download location used during setup
    for p in sorted(pathlib.Path("/tmp").glob("apache-maven-*/bin/mvn")):
        if p.exists():
            return str(p)
    return None


class MavenTestRunner:
    def __init__(self, mvn_path: str | None = None) -> None:
        self._mvn = mvn_path or _find_mvn()

    def run(self, repo_path: str, timeout: int = 300) -> TestResult:
        if self._mvn is None:
            log.warning("mvn_not_found", msg="Cannot run tests — mvn not on PATH")
            return TestResult(passed=0, failed=0, errors=1, skipped=0,
                              failures=[{"name": "setup", "message": "mvn not found"}])

        cmd = [self._mvn, "test", "-f", f"{repo_path}/pom.xml", "-q",
               "--batch-mode", "--no-transfer-progress"]
        log.info("running_tests", repo_path=repo_path)
        # Ensure JAVA_HOME is set so Maven can find the JDK
        env = dict(os.environ)
        if "JAVA_HOME" not in env:
            from adapters.java.parser import _find_java
            java_bin = _find_java()
            if java_bin:
                # java_bin points to .../bin/java — JAVA_HOME is two levels up
                java_home = str(pathlib.Path(java_bin).parent.parent)
                env["JAVA_HOME"] = java_home
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
            )
        except subprocess.TimeoutExpired:
            log.error("tests_timed_out", timeout=timeout)
            return TestResult(passed=0, failed=0, errors=1, skipped=0,
                              failures=[{"name": "timeout", "message": f"mvn test timed out after {timeout}s"}])

        surefire_dir = pathlib.Path(repo_path) / "target" / "surefire-reports"
        if surefire_dir.exists():
            result = _parse_surefire_reports(surefire_dir)
        else:
            # No surefire reports — infer from exit code
            if proc.returncode == 0:
                result = TestResult(passed=1, failed=0, errors=0, skipped=0, failures=[])
            else:
                stderr_tail = proc.stderr[-500:] if proc.stderr else proc.stdout[-500:]
                result = TestResult(passed=0, failed=0, errors=1, skipped=0,
                                    failures=[{"name": "build", "message": stderr_tail.strip()}])

        log.info(
            "tests_complete",
            passed=result.passed,
            failed=result.failed,
            errors=result.errors,
            success=result.success,
        )
        return result


def _parse_surefire_reports(surefire_dir: pathlib.Path) -> TestResult:
    passed = failed = errors = skipped = 0
    failures: list[str] = []

    for xml_file in surefire_dir.glob("*.xml"):
        try:
            tree = ET.parse(xml_file)
            root = tree.getroot()
            passed += int(root.attrib.get("tests", 0)) - int(root.attrib.get("failures", 0)) - \
                      int(root.attrib.get("errors", 0)) - int(root.attrib.get("skipped", 0))
            failed += int(root.attrib.get("failures", 0))
            errors += int(root.attrib.get("errors", 0))
            skipped += int(root.attrib.get("skipped", 0))

            for tc in root.iter("testcase"):
                for fail in tc.iter("failure"):
                    name = tc.attrib.get("name", "unknown")
                    cls = tc.attrib.get("classname", "")
                    msg = fail.attrib.get("message", "")
                    failures.append({"name": f"{cls}#{name}", "message": msg})
                for err in tc.iter("error"):
                    name = tc.attrib.get("name", "unknown")
                    cls = tc.attrib.get("classname", "")
                    msg = err.attrib.get("message", "")
                    failures.append({"name": f"{cls}#{name}", "message": f"ERROR {msg}"})
        except ET.ParseError as e:
            log.warning("surefire_parse_error", file=str(xml_file), error=str(e))

    return TestResult(
        passed=max(0, passed),
        failed=failed,
        errors=errors,
        skipped=skipped,
        failures=failures,
    )
