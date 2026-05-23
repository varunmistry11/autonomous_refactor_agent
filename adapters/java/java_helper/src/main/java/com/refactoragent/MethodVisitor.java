package com.refactoragent;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.github.javaparser.ast.body.ConstructorDeclaration;
import com.github.javaparser.ast.body.MethodDeclaration;
import com.github.javaparser.ast.expr.MethodCallExpr;
import com.github.javaparser.ast.expr.ObjectCreationExpr;
import com.github.javaparser.ast.visitor.VoidVisitorAdapter;
import com.github.javaparser.resolution.UnsolvedSymbolException;
import com.github.javaparser.resolution.declarations.ResolvedMethodDeclaration;

import java.util.stream.Collectors;

public class MethodVisitor extends VoidVisitorAdapter<Void> {

    private final ObjectMapper mapper;
    private final ArrayNode methods;
    private final ArrayNode callEdges;
    private final String filePath;
    private final String classId;

    // State for the current method being visited
    private String currentMethodId;

    public MethodVisitor(
            ObjectMapper mapper,
            ArrayNode methods,
            ArrayNode callEdges,
            String filePath,
            String classId) {
        this.mapper = mapper;
        this.methods = methods;
        this.callEdges = callEdges;
        this.filePath = filePath;
        this.classId = classId;
    }

    @Override
    public void visit(MethodDeclaration method, Void arg) {
        String paramTypes = method.getParameters().stream()
                .map(p -> p.getType().asString())
                .collect(Collectors.joining(", "));
        String signature = method.getNameAsString() + "(" + paramTypes + ")";
        String methodId = classId + "#" + signature;

        int startLine = method.getRange().map(r -> r.begin.line).orElse(0);
        int endLine = method.getRange().map(r -> r.end.line).orElse(0);

        ObjectNode methodNode = mapper.createObjectNode();
        methodNode.put("id", methodId);
        methodNode.put("class_id", classId);
        methodNode.put("name", method.getNameAsString());
        methodNode.put("signature", signature);
        methodNode.put("file_path", filePath);
        methodNode.put("start_line", startLine);
        methodNode.put("end_line", endLine);
        methodNode.put("is_public", method.isPublic());
        methodNode.put("is_static", method.isStatic());
        methodNode.put("parameter_count", method.getParameters().size());
        methodNode.put("return_type", method.getType().asString());

        ArrayNode paramTypesNode = mapper.createArrayNode();
        method.getParameters().forEach(p -> paramTypesNode.add(p.getType().asString()));
        methodNode.set("parameter_types", paramTypesNode);

        methods.add(methodNode);

        // Collect call edges from this method's body
        currentMethodId = methodId;
        method.findAll(MethodCallExpr.class).forEach(this::processCallExpr);
        method.findAll(ObjectCreationExpr.class).forEach(this::processCreationExpr);
    }

    public void visitConstructor(ConstructorDeclaration ctor) {
        String paramTypes = ctor.getParameters().stream()
                .map(p -> p.getType().asString())
                .collect(Collectors.joining(", "));
        String signature = "<init>(" + paramTypes + ")";
        String ctorId = classId + "#" + signature;

        int startLine = ctor.getRange().map(r -> r.begin.line).orElse(0);
        int endLine = ctor.getRange().map(r -> r.end.line).orElse(0);

        ObjectNode methodNode = mapper.createObjectNode();
        methodNode.put("id", ctorId);
        methodNode.put("class_id", classId);
        methodNode.put("name", "<init>");
        methodNode.put("signature", signature);
        methodNode.put("file_path", filePath);
        methodNode.put("start_line", startLine);
        methodNode.put("end_line", endLine);
        methodNode.put("is_public", ctor.isPublic());
        methodNode.put("is_static", false);
        methodNode.put("parameter_count", ctor.getParameters().size());
        methodNode.put("return_type", "void");

        ArrayNode paramTypesNode = mapper.createArrayNode();
        ctor.getParameters().forEach(p -> paramTypesNode.add(p.getType().asString()));
        methodNode.set("parameter_types", paramTypesNode);

        methods.add(methodNode);

        currentMethodId = ctorId;
        ctor.findAll(MethodCallExpr.class).forEach(this::processCallExpr);
        ctor.findAll(ObjectCreationExpr.class).forEach(this::processCreationExpr);
    }

    private void processCallExpr(MethodCallExpr callExpr) {
        int callLine = callExpr.getRange().map(r -> r.begin.line).orElse(0);
        String calleeId;
        boolean resolved = true;

        try {
            ResolvedMethodDeclaration resolvedMethod = callExpr.resolve();
            String qualifiedClass = resolvedMethod.declaringType().getQualifiedName();
            String paramTypes = resolvedMethod.getSignature();
            // paramTypes from getSignature() is like "methodName(Type1, Type2)"
            calleeId = qualifiedClass + "#" + paramTypes;
        } catch (Exception e) {
            // Symbol solver failed — best-effort callee ID
            String scope = callExpr.getScope().map(Object::toString).orElse("unknown");
            calleeId = scope + "#" + callExpr.getNameAsString();
            resolved = false;
        }

        ObjectNode edge = mapper.createObjectNode();
        edge.put("caller_id", currentMethodId);
        edge.put("callee_id", calleeId);
        edge.put("call_site_line", callLine);
        edge.put("resolved", resolved);
        callEdges.add(edge);
    }

    private void processCreationExpr(ObjectCreationExpr creationExpr) {
        int callLine = creationExpr.getRange().map(r -> r.begin.line).orElse(0);
        String calleeId;
        boolean resolved = true;

        try {
            String qualifiedType = creationExpr.getType().resolve().describe();
            String paramTypes = creationExpr.getArguments().stream()
                    .map(a -> {
                        try {
                            return a.calculateResolvedType().describe();
                        } catch (Exception e) {
                            return "?";
                        }
                    })
                    .collect(Collectors.joining(", "));
            calleeId = qualifiedType + "#<init>(" + paramTypes + ")";
        } catch (Exception e) {
            calleeId = creationExpr.getType().getNameAsString() + "#<init>";
            resolved = false;
        }

        ObjectNode edge = mapper.createObjectNode();
        edge.put("caller_id", currentMethodId);
        edge.put("callee_id", calleeId);
        edge.put("call_site_line", callLine);
        edge.put("resolved", resolved);
        callEdges.add(edge);
    }
}
