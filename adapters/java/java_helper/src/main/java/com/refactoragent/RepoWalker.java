package com.refactoragent;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.github.javaparser.ParserConfiguration;
import com.github.javaparser.StaticJavaParser;
import com.github.javaparser.ast.CompilationUnit;
import com.github.javaparser.symbolsolver.JavaSymbolSolver;
import com.github.javaparser.symbolsolver.resolution.typesolvers.CombinedTypeSolver;
import com.github.javaparser.symbolsolver.resolution.typesolvers.JavaParserTypeSolver;
import com.github.javaparser.symbolsolver.resolution.typesolvers.JarTypeSolver;
import com.github.javaparser.symbolsolver.resolution.typesolvers.ReflectionTypeSolver;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.stream.Collectors;
import java.util.stream.Stream;

public class RepoWalker {

    private final ObjectMapper mapper;
    private final ArrayNode classes;
    private final ArrayNode methods;
    private final ArrayNode callEdges;
    private final ArrayNode inheritanceEdges;
    private final ArrayNode parseErrors;
    private final File srcRoot;
    private final String extraClasspath;

    public RepoWalker(
            ObjectMapper mapper,
            ArrayNode classes,
            ArrayNode methods,
            ArrayNode callEdges,
            ArrayNode inheritanceEdges,
            ArrayNode parseErrors,
            File srcRoot,
            String extraClasspath) {
        this.mapper = mapper;
        this.classes = classes;
        this.methods = methods;
        this.callEdges = callEdges;
        this.inheritanceEdges = inheritanceEdges;
        this.parseErrors = parseErrors;
        this.srcRoot = srcRoot;
        this.extraClasspath = extraClasspath;
    }

    public void walk() {
        CombinedTypeSolver typeSolver = new CombinedTypeSolver();
        typeSolver.add(new ReflectionTypeSolver());
        if (srcRoot.exists()) {
            typeSolver.add(new JavaParserTypeSolver(srcRoot));
        }

        // Add any extra JAR classpaths for better symbol resolution
        if (extraClasspath != null && !extraClasspath.isEmpty()) {
            for (String jar : extraClasspath.split(File.pathSeparator)) {
                File jarFile = new File(jar.trim());
                if (jarFile.exists() && jar.endsWith(".jar")) {
                    try {
                        typeSolver.add(new JarTypeSolver(jarFile));
                    } catch (IOException e) {
                        System.err.println("Warning: could not load JAR for type solving: " + jar);
                    }
                }
            }
        }

        JavaSymbolSolver symbolSolver = new JavaSymbolSolver(typeSolver);
        ParserConfiguration config = new ParserConfiguration()
                .setSymbolResolver(symbolSolver)
                .setLanguageLevel(ParserConfiguration.LanguageLevel.JAVA_11);
        StaticJavaParser.setConfiguration(config);

        List<Path> javaFiles;
        try (Stream<Path> stream = Files.walk(srcRoot.toPath())) {
            javaFiles = stream
                    .filter(p -> p.toString().endsWith(".java"))
                    .collect(Collectors.toList());
        } catch (IOException e) {
            System.err.println("Error walking source root: " + e.getMessage());
            return;
        }

        for (Path javaFile : javaFiles) {
            try {
                CompilationUnit cu = StaticJavaParser.parse(javaFile);
                ClassVisitor visitor = new ClassVisitor(
                        mapper, classes, methods, callEdges, inheritanceEdges,
                        javaFile.toAbsolutePath().toString()
                );
                visitor.visit(cu, null);
            } catch (Exception e) {
                // One bad file must not abort the entire walk
                addParseError(javaFile.toString(), e.getMessage());
            }
        }
    }

    private void addParseError(String filePath, String message) {
        var err = mapper.createObjectNode();
        err.put("file_path", filePath);
        err.put("message", message != null ? message : "Unknown error");
        parseErrors.add(err);
        System.err.println("Parse error in " + filePath + ": " + message);
    }
}
