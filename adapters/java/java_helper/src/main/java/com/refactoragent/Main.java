package com.refactoragent;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;

import java.io.File;
import java.nio.file.Path;
import java.nio.file.Paths;

public class Main {

    public static void main(String[] args) {
        if (args.length < 1) {
            System.err.println("Usage: java-helper <repo_path> [--classpath <cp>]");
            System.exit(1);
        }

        String repoPath = args[0];
        String extraClasspath = null;
        for (int i = 1; i < args.length - 1; i++) {
            if ("--classpath".equals(args[i])) {
                extraClasspath = args[i + 1];
            }
        }

        File repoDir = new File(repoPath);
        if (!repoDir.exists() || !repoDir.isDirectory()) {
            System.err.println("Error: repo_path does not exist or is not a directory: " + repoPath);
            System.exit(1);
        }

        ObjectMapper mapper = new ObjectMapper();
        ObjectNode result = mapper.createObjectNode();
        ArrayNode classes = mapper.createArrayNode();
        ArrayNode methods = mapper.createArrayNode();
        ArrayNode callEdges = mapper.createArrayNode();
        ArrayNode inheritanceEdges = mapper.createArrayNode();
        ArrayNode parseErrors = mapper.createArrayNode();

        result.put("schema_version", "1.0");
        result.put("repo_path", repoDir.getAbsolutePath());
        result.set("classes", classes);
        result.set("methods", methods);
        result.set("call_edges", callEdges);
        result.set("inheritance_edges", inheritanceEdges);
        result.set("parse_errors", parseErrors);

        Path srcRoot = Paths.get(repoPath, "src", "main", "java");
        if (!srcRoot.toFile().exists()) {
            // Fall back to repo root itself for single-file fixtures
            srcRoot = Paths.get(repoPath);
        }

        RepoWalker walker = new RepoWalker(
                mapper, classes, methods, callEdges, inheritanceEdges, parseErrors,
                srcRoot.toFile(), extraClasspath
        );
        walker.walk();

        try {
            System.out.println(mapper.writeValueAsString(result));
        } catch (Exception e) {
            System.err.println("Failed to serialize output: " + e.getMessage());
            System.exit(1);
        }
    }
}
