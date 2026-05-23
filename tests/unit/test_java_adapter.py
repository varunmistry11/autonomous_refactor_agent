from __future__ import annotations

import json
import pathlib
import tempfile
import textwrap
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# JaCoCo coverage parser
# ---------------------------------------------------------------------------

SAMPLE_JACOCO_XML = textwrap.dedent("""\
    <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <report name="com.example">
      <package name="com/example">
        <class name="com/example/OrderService" sourcefilename="OrderService.java">
          <method name="processOrder" desc="(Lcom/example/Order;)V" line="45">
            <counter type="INSTRUCTION" missed="10" covered="90"/>
          </method>
          <method name="cancelOrder" desc="(Ljava/lang/String;)V" line="80">
            <counter type="INSTRUCTION" missed="50" covered="50"/>
          </method>
          <counter type="INSTRUCTION" missed="20" covered="280"/>
        </class>
        <class name="com/example/SimpleUtil" sourcefilename="SimpleUtil.java">
          <counter type="INSTRUCTION" missed="0" covered="30"/>
        </class>
      </package>
    </report>
""")

SAMPLE_JACOCO_WITH_DOCTYPE = textwrap.dedent("""\
    <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <!DOCTYPE report PUBLIC "-//JACOCO//DTD Report 1.1//EN" "report.dtd">
    <report name="com.example">
      <package name="com/example">
        <class name="com/example/Foo" sourcefilename="Foo.java">
          <counter type="INSTRUCTION" missed="5" covered="95"/>
        </class>
      </package>
    </report>
""")


class TestJaCoCoParser:
    def _write_xml(self, content: str) -> str:
        f = tempfile.NamedTemporaryFile(suffix=".xml", mode="w", delete=False)
        f.write(content)
        f.close()
        return f.name

    def test_parses_class_coverage(self):
        from adapters.java.coverage import _parse_jacoco

        path = self._write_xml(SAMPLE_JACOCO_XML)
        try:
            coverage = _parse_jacoco(path)
        finally:
            pathlib.Path(path).unlink()

        assert "com.example.OrderService" in coverage
        expected = 280 / (280 + 20)
        assert abs(coverage["com.example.OrderService"] - expected) < 0.001

    def test_parses_method_coverage(self):
        from adapters.java.coverage import _parse_jacoco

        path = self._write_xml(SAMPLE_JACOCO_XML)
        try:
            coverage = _parse_jacoco(path)
        finally:
            pathlib.Path(path).unlink()

        assert "com.example.OrderService#processOrder" in coverage
        assert abs(coverage["com.example.OrderService#processOrder"] - 0.9) < 0.001
        assert abs(coverage["com.example.OrderService#cancelOrder"] - 0.5) < 0.001

    def test_handles_fully_covered_class(self):
        from adapters.java.coverage import _parse_jacoco

        path = self._write_xml(SAMPLE_JACOCO_XML)
        try:
            coverage = _parse_jacoco(path)
        finally:
            pathlib.Path(path).unlink()

        assert coverage["com.example.SimpleUtil"] == 1.0

    def test_strips_doctype_declaration(self):
        """Parsing must succeed even when the file has a DOCTYPE that would trigger a network fetch."""
        from adapters.java.coverage import _parse_jacoco

        path = self._write_xml(SAMPLE_JACOCO_WITH_DOCTYPE)
        try:
            coverage = _parse_jacoco(path)
        finally:
            pathlib.Path(path).unlink()

        assert "com.example.Foo" in coverage
        assert abs(coverage["com.example.Foo"] - 0.95) < 0.001

    def test_returns_empty_when_file_missing(self):
        from adapters.java.coverage import JaCoCoParser

        parser = JaCoCoParser()
        result = parser.parse("/nonexistent/repo/path")
        assert result == {}

    def test_zero_coverage_for_uncovered(self):
        from adapters.java.coverage import _instruction_coverage
        import xml.etree.ElementTree as ET

        # Element with no INSTRUCTION counter
        elem = ET.fromstring("<method name='foo'><counter type='LINE' missed='5' covered='0'/></method>")
        assert _instruction_coverage(elem) == 0.0


# ---------------------------------------------------------------------------
# PMD metrics parser
# ---------------------------------------------------------------------------

SAMPLE_PMD_XML_V7 = textwrap.dedent("""\
    <?xml version="1.0" encoding="UTF-8"?>
    <pmd xmlns="https://pmd.sourceforge.io/report/2.0.0" version="7.3.0" timestamp="2024-01-01">
      <file name="/repo/src/main/java/com/example/OrderService.java">
        <violation beginline="1" endline="320" rule="ExcessiveClassLength"
                   class="OrderService" method="" priority="3">
          The class 'OrderService' has 320 lines of code, exceeds 1.
        </violation>
        <violation beginline="1" endline="320" rule="TooManyMethods"
                   class="OrderService" method="" priority="3">
          The class has 22 methods, exceeds 1.
        </violation>
        <violation beginline="45" endline="112" rule="CyclomaticComplexity"
                   class="OrderService" method="processOrder" priority="3">
          The method processOrder() has a cyclomatic complexity of 18.
        </violation>
      </file>
    </pmd>
""")

SAMPLE_PMD_XML_V6 = textwrap.dedent("""\
    <?xml version="1.0" encoding="UTF-8"?>
    <pmd version="6.55.0" timestamp="2024-01-01">
      <file name="/repo/src/main/java/com/example/OrderService.java">
        <violation beginline="1" endline="320" rule="ExcessiveClassLength"
                   class="OrderService" method="" priority="3">
          The class 'OrderService' has 320 lines of code, exceeds 1.
        </violation>
      </file>
    </pmd>
""")


class TestPmdParser:
    def test_numeric_extraction(self):
        from adapters.java.metrics import _extract_numeric

        assert _extract_numeric("The class has 320 lines of code") == 320.0
        assert _extract_numeric("cyclomatic complexity of 18") == 18.0
        assert _extract_numeric("22 methods") == 22.0
        assert _extract_numeric("no numbers here") is None
        assert _extract_numeric("1.5 ratio") == 1.5

    def test_parses_pmd7_namespace(self):
        from adapters.java.metrics import _parse_pmd_xml
        from core.models.code_graph import CodeGraph, CodeUnit

        graph = CodeGraph()
        cls_unit = CodeUnit(
            id="com.example.OrderService", kind="class",
            file_path="/repo/src/main/java/com/example/OrderService.java",
            start_line=1, end_line=320, source="", is_public=True,
        )
        method_unit = CodeUnit(
            id="com.example.OrderService#processOrder(Order)",
            kind="method",
            file_path="/repo/src/main/java/com/example/OrderService.java",
            start_line=45, end_line=112, source="", is_public=True,
        )
        graph.nodes[cls_unit.id] = cls_unit
        graph.nodes[method_unit.id] = method_unit

        path = tempfile.NamedTemporaryFile(suffix=".xml", mode="w", delete=False)
        path.write(SAMPLE_PMD_XML_V7)
        path.close()
        try:
            metrics = _parse_pmd_xml(path.name, graph)
        finally:
            pathlib.Path(path.name).unlink()

        assert "com.example.OrderService" in metrics
        assert metrics["com.example.OrderService"]["loc"] == 320.0
        assert metrics["com.example.OrderService"]["method_count"] == 22.0

    def test_parses_pmd6_no_namespace(self):
        from adapters.java.metrics import _parse_pmd_xml
        from core.models.code_graph import CodeGraph, CodeUnit

        graph = CodeGraph()
        cls_unit = CodeUnit(
            id="com.example.OrderService", kind="class",
            file_path="/repo/src/main/java/com/example/OrderService.java",
            start_line=1, end_line=320, source="", is_public=True,
        )
        graph.nodes[cls_unit.id] = cls_unit

        path = tempfile.NamedTemporaryFile(suffix=".xml", mode="w", delete=False)
        path.write(SAMPLE_PMD_XML_V6)
        path.close()
        try:
            metrics = _parse_pmd_xml(path.name, graph)
        finally:
            pathlib.Path(path.name).unlink()

        assert "com.example.OrderService" in metrics
        assert metrics["com.example.OrderService"]["loc"] == 320.0

    def test_returns_empty_when_pmd_not_found(self):
        from adapters.java.metrics import PmdRunner

        with patch("adapters.java.metrics._find_pmd", return_value=None):
            runner = PmdRunner()
            from core.models.code_graph import CodeGraph
            result = runner.run("/some/repo", CodeGraph())
        assert result == {}


# ---------------------------------------------------------------------------
# JavaParser subprocess bridge
# ---------------------------------------------------------------------------

_SAMPLE_JAR_OUTPUT = {
    "schema_version": "1.0",
    "repo_path": "/repo",
    "classes": [
        {
            "id": "com.example.Foo",
            "qualified_name": "com.example.Foo",
            "simple_name": "Foo",
            "file_path": "/repo/src/main/java/com/example/Foo.java",
            "start_line": 1,
            "end_line": 50,
            "is_public": True,
            "is_abstract": False,
            "is_interface": False,
            "superclass": "java.lang.Object",
            "interfaces": [],
            "method_count": 3,
            "field_count": 1,
        }
    ],
    "methods": [
        {
            "id": "com.example.Foo#bar(String)",
            "class_id": "com.example.Foo",
            "name": "bar",
            "signature": "bar(String)",
            "file_path": "/repo/src/main/java/com/example/Foo.java",
            "start_line": 10,
            "end_line": 25,
            "is_public": True,
            "is_static": False,
            "parameter_count": 1,
            "return_type": "void",
        }
    ],
    "call_edges": [
        {
            "caller_id": "com.example.Foo#bar(String)",
            "callee_id": "java.lang.System#println(String)",
            "call_site_line": 15,
            "resolved": True,
        }
    ],
    "inheritance_edges": [],
    "parse_errors": [],
}


class TestJavaParser:
    def test_raises_when_java_not_found(self):
        from adapters.java.parser import JavaParser

        with patch("adapters.java.parser._find_java", return_value=None):
            parser = JavaParser()
            with pytest.raises(RuntimeError, match="Java not found"):
                parser.parse("/some/repo")

    def test_raises_when_jar_missing(self):
        from adapters.java.parser import JavaParser

        with patch("adapters.java.parser._find_java", return_value="/usr/bin/java"), \
             patch("adapters.java.parser._JAR_PATH") as mock_jar:
            mock_jar.exists.return_value = False
            parser = JavaParser()
            with pytest.raises(RuntimeError, match="Java helper JAR not found"):
                parser.parse("/some/repo")

    def test_builds_graph_from_subprocess_output(self):
        from adapters.java.parser import JavaParser

        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = json.dumps(_SAMPLE_JAR_OUTPUT)

        with patch("adapters.java.parser._find_java", return_value="/usr/bin/java"), \
             patch("adapters.java.parser._JAR_PATH") as mock_jar, \
             patch("subprocess.run", return_value=mock_result), \
             patch("adapters.java.parser._read_source", return_value="class Foo {}"):
            mock_jar.exists.return_value = True
            parser = JavaParser()
            graph = parser.parse("/repo")

        assert "com.example.Foo" in graph.nodes
        assert graph.nodes["com.example.Foo"].kind == "class"
        assert "com.example.Foo#bar(String)" in graph.nodes
        assert graph.nodes["com.example.Foo#bar(String)"].kind == "method"
        assert len(graph.call_edges) == 1
        assert graph.call_edges[0].resolved is True

    def test_finalize_sets_caller_callee_counts(self):
        from adapters.java.parser import JavaParser

        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = json.dumps(_SAMPLE_JAR_OUTPUT)

        with patch("adapters.java.parser._find_java", return_value="/usr/bin/java"), \
             patch("adapters.java.parser._JAR_PATH") as mock_jar, \
             patch("subprocess.run", return_value=mock_result), \
             patch("adapters.java.parser._read_source", return_value=""):
            mock_jar.exists.return_value = True
            parser = JavaParser()
            graph = parser.parse("/repo")

        # bar() calls println, so bar's callee_count == 1
        assert graph.nodes["com.example.Foo#bar(String)"].callee_count == 1

    def test_raises_on_nonzero_exit_code(self):
        from adapters.java.parser import JavaParser

        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stderr = "Error: something went wrong"

        with patch("adapters.java.parser._find_java", return_value="/usr/bin/java"), \
             patch("adapters.java.parser._JAR_PATH") as mock_jar, \
             patch("subprocess.run", return_value=mock_result):
            mock_jar.exists.return_value = True
            parser = JavaParser()
            with pytest.raises(RuntimeError, match="Java helper failed"):
                parser.parse("/repo")

    def test_raises_on_invalid_json(self):
        from adapters.java.parser import JavaParser

        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "not valid json {"

        with patch("adapters.java.parser._find_java", return_value="/usr/bin/java"), \
             patch("adapters.java.parser._JAR_PATH") as mock_jar, \
             patch("subprocess.run", return_value=mock_result):
            mock_jar.exists.return_value = True
            parser = JavaParser()
            with pytest.raises(RuntimeError, match="not valid JSON"):
                parser.parse("/repo")
