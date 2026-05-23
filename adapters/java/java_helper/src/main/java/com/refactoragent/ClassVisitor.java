package com.refactoragent;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.github.javaparser.ast.body.ClassOrInterfaceDeclaration;
import com.github.javaparser.ast.body.ConstructorDeclaration;
import com.github.javaparser.ast.body.MethodDeclaration;
import com.github.javaparser.ast.visitor.VoidVisitorAdapter;

public class ClassVisitor extends VoidVisitorAdapter<Void> {

    private final ObjectMapper mapper;
    private final ArrayNode classes;
    private final ArrayNode methods;
    private final ArrayNode callEdges;
    private final ArrayNode inheritanceEdges;
    private final String filePath;

    public ClassVisitor(
            ObjectMapper mapper,
            ArrayNode classes,
            ArrayNode methods,
            ArrayNode callEdges,
            ArrayNode inheritanceEdges,
            String filePath) {
        this.mapper = mapper;
        this.classes = classes;
        this.methods = methods;
        this.callEdges = callEdges;
        this.inheritanceEdges = inheritanceEdges;
        this.filePath = filePath;
    }

    @Override
    public void visit(ClassOrInterfaceDeclaration cls, Void arg) {
        // Resolve fully qualified name
        String qualifiedName;
        try {
            qualifiedName = cls.getFullyQualifiedName().orElse(cls.getNameAsString());
        } catch (Exception e) {
            qualifiedName = cls.getNameAsString();
        }

        int startLine = cls.getRange().map(r -> r.begin.line).orElse(0);
        int endLine = cls.getRange().map(r -> r.end.line).orElse(0);

        // Count methods (not constructors)
        long methodCount = cls.getMethods().size();
        long fieldCount = cls.getFields().size();

        ObjectNode classNode = mapper.createObjectNode();
        classNode.put("id", qualifiedName);
        classNode.put("qualified_name", qualifiedName);
        classNode.put("simple_name", cls.getNameAsString());
        classNode.put("file_path", filePath);
        classNode.put("start_line", startLine);
        classNode.put("end_line", endLine);
        classNode.put("is_public", cls.isPublic());
        classNode.put("is_abstract", cls.isAbstract());
        classNode.put("is_interface", cls.isInterface());
        classNode.put("method_count", methodCount);
        classNode.put("field_count", fieldCount);

        // Superclass
        String superclass = cls.getExtendedTypes().isEmpty()
                ? "java.lang.Object"
                : cls.getExtendedTypes().get(0).getNameAsString();
        classNode.put("superclass", superclass);

        // Interfaces
        ArrayNode ifaces = mapper.createArrayNode();
        cls.getImplementedTypes().forEach(t -> ifaces.add(t.getNameAsString()));
        classNode.set("interfaces", ifaces);

        classes.add(classNode);

        // Collect inheritance edges
        if (!cls.getExtendedTypes().isEmpty()) {
            String parentName = cls.getExtendedTypes().get(0).getNameAsString();
            ObjectNode edge = mapper.createObjectNode();
            edge.put("child_id", qualifiedName);
            edge.put("parent_id", parentName);
            edge.put("kind", "extends");
            inheritanceEdges.add(edge);
        }
        for (var iface : cls.getImplementedTypes()) {
            ObjectNode edge = mapper.createObjectNode();
            edge.put("child_id", qualifiedName);
            edge.put("parent_id", iface.getNameAsString());
            edge.put("kind", "implements");
            inheritanceEdges.add(edge);
        }

        // Visit methods
        MethodVisitor methodVisitor = new MethodVisitor(
                mapper, methods, callEdges, filePath, qualifiedName
        );
        for (MethodDeclaration method : cls.getMethods()) {
            methodVisitor.visit(method, null);
        }
        for (ConstructorDeclaration ctor : cls.getConstructors()) {
            methodVisitor.visitConstructor(ctor);
        }

        // Visit nested classes
        super.visit(cls, arg);
    }
}
