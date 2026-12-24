package fixture;

import com.google.gson.Gson;
import com.google.inject.Guice;
import java.io.File;
import java.io.IOException;
import java.lang.reflect.Array;
import java.lang.reflect.Field;
import java.lang.reflect.Modifier;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.function.Consumer;
import java.util.stream.Collectors;
import java.util.stream.Stream;
import javax.inject.Inject;
import org.apache.maven.model.Model;
import org.apache.maven.repository.internal.ArtifactDescriptorReaderDelegate;
import org.apache.maven.repository.internal.MavenRepositorySystemUtils;
import org.eclipse.aether.ConfigurationProperties;
import org.eclipse.aether.DefaultRepositoryCache;
import org.eclipse.aether.DefaultRepositorySystemSession;
import org.eclipse.aether.RepositorySystem;
import org.eclipse.aether.RepositorySystemSession;
import org.eclipse.aether.artifact.Artifact;
import org.eclipse.aether.artifact.ArtifactProperties;
import org.eclipse.aether.artifact.ArtifactType;
import org.eclipse.aether.artifact.DefaultArtifact;
import org.eclipse.aether.artifact.DefaultArtifactType;
import org.eclipse.aether.collection.CollectRequest;
import org.eclipse.aether.collection.DependencyCollectionException;
import org.eclipse.aether.graph.Dependency;
import org.eclipse.aether.graph.DependencyNode;
import org.eclipse.aether.graph.Exclusion;
import org.eclipse.aether.repository.LocalRepository;
import org.eclipse.aether.repository.RemoteRepository;
import org.eclipse.aether.repository.RepositoryPolicy;
import org.eclipse.aether.resolution.ArtifactDescriptorException;
import org.eclipse.aether.resolution.ArtifactDescriptorRequest;
import org.eclipse.aether.resolution.ArtifactDescriptorResult;
import org.eclipse.aether.resolution.ArtifactResult;
import org.eclipse.aether.resolution.DependencyRequest;
import org.eclipse.aether.resolution.DependencyResolutionException;
import org.eclipse.aether.resolution.ResolutionErrorPolicy;
import org.eclipse.aether.util.graph.manager.TransitiveDependencyManager;
import org.eclipse.aether.util.repository.SimpleResolutionErrorPolicy;
import org.eclipse.sisu.space.BeanScanning;
import org.eclipse.sisu.space.SpaceModule;
import org.eclipse.sisu.space.URLClassSpace;
import org.eclipse.sisu.wire.WireModule;

/**
 * Runs the Resolver of a Maven distribution without Maven. corpus.py starts it with the Resolver, model builder and
 * injection jars of the distribution, but without maven-core. It reads the effective dependencies of each world from a
 * JSON file, takes the descriptors from the same repository as Maven, and prints what Observe prints. The static
 * methods up to run are shared with Observe, so that both report in the same way.
 */
public final class Harness {
    private Harness() {}

    private static String text(String value) {
        return value == null ? "" : value;
    }

    /** What the model builder hands over, with groups of one world shortened to its own names, unless own is null. */
    static void model(String tag, String own, List<org.apache.maven.model.Dependency> dependencies, Consumer<String> out) {
        for (org.apache.maven.model.Dependency d : dependencies) {
            String excluded = d.getExclusions().stream()
                    .map(e -> (own == null ? e.getGroupId() : e.getGroupId().equals(own) ? "g" : e.getGroupId().replace(own + ".", ""))
                            + ":" + e.getArtifactId())
                    .sorted().collect(Collectors.joining(","));
            out.accept(tag + " " + String.join("|", d.getGroupId(), d.getArtifactId(), d.getType(),
                    text(d.getClassifier()), text(d.getVersion()), text(d.getScope()),
                    d.getSystemPath() == null ? "" : new File(d.getSystemPath()).getName(), excluded,
                    String.valueOf(d.isOptional())));
        }
    }

    /**
     * What the descriptor reader finds for every POM that the repository has for this world, reached or not. The
     * delegate is the extension point where DefaultArtifactDescriptorReader hands over the effective model. It is not
     * called for a POM that the reader ignores as invalid. A relocated POM is reported by its first target only. Without
     * a group the whole repository belongs to the world.
     */
    static void descriptors(RepositorySystem system, RepositorySystemSession session, List<RemoteRepository> repositories,
            String group, Consumer<String> out) throws IOException {
        Model[] read = new Model[1];
        DefaultRepositorySystemSession recording = new DefaultRepositorySystemSession(session);
        recording.setConfigProperty(ArtifactDescriptorReaderDelegate.class.getName(), new ArtifactDescriptorReaderDelegate() {
            @Override
            public void populateResult(RepositorySystemSession s, ArtifactDescriptorResult result, Model model) {
                super.populateResult(s, result, model);
                read[0] = model;
            }
        });
        Path base = session.getLocalRepository().getBasedir().toPath();
        List<Path> poms;
        try (Stream<Path> files = Files.walk(group == null ? base : base.resolve(group.replace('.', '/')))) {
            poms = files.filter(f -> f.toString().endsWith(".pom")).sorted().collect(Collectors.toList());
        }
        for (Path pom : poms) {
            Path version = base.relativize(pom.getParent());
            Path name = version.getParent();
            Artifact artifact = new DefaultArtifact(
                    name.getParent().toString().replace(File.separatorChar, '.'), name.getFileName().toString(), "jar",
                    version.getFileName().toString());
            read[0] = null;
            ArtifactDescriptorResult result;
            String status = "invalid";
            try {
                result = system.readArtifactDescriptor(recording,
                        new ArtifactDescriptorRequest(artifact, repositories, "project"));
            } catch (ArtifactDescriptorException e) {
                result = e.getResult();
                status = "broken";
            }
            List<Artifact> passed = result.getRelocations();
            String own = artifact.getGroupId() + ":" + artifact.getArtifactId() + ":" + artifact.getVersion();
            if (!passed.isEmpty()) {
                Artifact to = passed.size() > 1 ? passed.get(1) : result.getArtifact();
                out.accept("DESCRIPTOR " + own + " moved " + to.getGroupId() + ":" + to.getArtifactId() + ":"
                        + to.getVersion());
            } else if (read[0] == null) {
                out.accept("DESCRIPTOR " + own + " " + status);
            } else {
                out.accept("DESCRIPTOR " + own + " ok");
                model("DECLARED", group, read[0].getDependencies(), out);
                if (read[0].getDependencyManagement() != null) {
                    model("MANAGED", group, read[0].getDependencyManagement().getDependencies(), out);
                }
            }
        }
    }

    /**
     * The collected graph before any transformer runs, in preorder, cut where a child list repeats. Each node has its
     * scope, whether that is managed, and the file name of a system dependency.
     */
    static void dirty(RepositorySystem system, RepositorySystemSession session, CollectRequest request, Consumer<String> out)
            throws DependencyCollectionException {
        DefaultRepositorySystemSession plain = new DefaultRepositorySystemSession(session);
        plain.setDependencyGraphTransformer(null);
        dirty(system.collectDependencies(plain, request).getRoot(), new ArrayList<>(),
                Collections.newSetFromMap(new IdentityHashMap<>()), out);
    }

    private static void dirty(DependencyNode node, List<String> path, Set<List<DependencyNode>> lists, Consumer<String> out) {
        lists.add(node.getChildren());
        for (DependencyNode child : node.getChildren()) {
            boolean loop = !child.getChildren().isEmpty() && lists.contains(child.getChildren());
            List<String> below = new ArrayList<>(path);
            below.add(child.getArtifact().getArtifactId() + ":" + child.getArtifact().getVersion());
            boolean fixed = (child.getManagedBits() & DependencyNode.MANAGED_SCOPE) != 0;
            String file = child.getArtifact().getProperty(ArtifactProperties.LOCAL_PATH, null);
            out.accept("DIRTY " + String.join(">", below) + " " + child.getDependency().getScope() + " " + loop + " " + fixed
                    + " " + (file == null ? "-" : new File(file).getName()));
            if (!loop) {
                dirty(child, below, lists, out);
            }
        }
        lists.remove(node.getChildren());
    }

    /**
     * The settings of a session that can change a resolution. Policy objects, selectors, managers and transformers are
     * described by class and fields. The workspace reader is left out, since only Maven has a reactor.
     */
    static void session(RepositorySystemSession session, Consumer<String> out) {
        Map<String, Object> values = new TreeMap<>();
        values.put("manager", session.getDependencyManager());
        values.put("selector", session.getDependencySelector());
        values.put("traverser", session.getDependencyTraverser());
        values.put("transformer", session.getDependencyGraphTransformer());
        values.put("versionFilter", session.getVersionFilter());
        values.put("descriptorPolicy", session.getArtifactDescriptorPolicy());
        values.put("errorPolicy", session.getResolutionErrorPolicy());
        values.put("offline", session.isOffline());
        values.put("ignoreRepositories", session.isIgnoreArtifactDescriptorRepositories());
        values.put("updatePolicy", session.getUpdatePolicy());
        values.put("checksumPolicy", session.getChecksumPolicy());
        values.put("cache", session.getCache() == null ? null : session.getCache().getClass().getSimpleName());
        values.put("localRepositoryManager", session.getLocalRepositoryManager().getClass().getSimpleName());
        session.getConfigProperties().forEach((key, value) -> {
            // The user agent matters to servers only, and these runs are offline.
            if (key.startsWith("aether.") && !key.endsWith(".userAgent")) {
                values.put(key, value);
            }
        });
        for (String id : new String[] {"jar", "pom", "war", "ear", "rar", "ejb", "ejb-client", "test-jar", "javadoc",
            "java-source", "maven-plugin"}) {
            ArtifactType type = session.getArtifactTypeRegistry().get(id);
            values.put("type." + id, type == null ? null : type.getExtension() + "|" + type.getClassifier() + "|"
                    + type.getProperties().get(ArtifactProperties.CONSTITUTES_BUILD_PATH) + "|"
                    + type.getProperties().get(ArtifactProperties.INCLUDES_DEPENDENCIES));
        }
        values.forEach((key, value) -> out.accept("SESSION " + key + " " + describe(value, 0)));
    }

    private static String describe(Object value, int depth) {
        if (value == null || value instanceof String || value instanceof Number || value instanceof Boolean
                || value instanceof Enum) {
            return String.valueOf(value);
        }
        List<String> parts = new ArrayList<>();
        if (value.getClass().isArray()) {
            for (int i = 0; i < Array.getLength(value); i++) {
                parts.add(describe(Array.get(value, i), depth + 1));
            }
            return parts.toString();
        }
        if (value instanceof Collection) {
            ((Collection<?>) value).forEach(v -> parts.add(describe(v, depth + 1)));
            Collections.sort(parts);
            return parts.toString();
        }
        String name = value.getClass().getName();
        if (depth > 6 || !(name.startsWith("org.eclipse.aether.") || name.startsWith("org.apache.maven."))) {
            return name;
        }
        for (Class<?> c = value.getClass(); c != Object.class; c = c.getSuperclass()) {
            for (Field field : c.getDeclaredFields()) {
                int m = field.getModifiers();
                if (Modifier.isStatic(m) || Modifier.isTransient(m) || field.getName().equals("hashCode")) {
                    continue;
                }
                try {
                    field.setAccessible(true);
                    parts.add(field.getName() + "=" + describe(field.get(value), depth + 1));
                } catch (ReflectiveOperationException e) {
                    throw new IllegalStateException(e);
                }
            }
        }
        Collections.sort(parts);
        return name.substring(name.lastIndexOf('.') + 1) + parts;
    }

    // -- without Maven ------------------------------------------------------------

    static final class Row {
        String g;
        String a;
        String type;
        String cls;
        String ver;
        String scope;
        String path;
        boolean optional;
        List<Map<String, String>> excl;
    }

    static final class World {
        int number;
        String group;
        /** The coordinates of a real project, or null. */
        String project;
        Map<String, String> user;
        List<Row> direct;
        List<Row> managed;
    }

    static final class Input {
        String repository;
        String mode;
        String collector;
        String skipper;
        boolean transitive;
        List<World> worlds;
    }

    /** Finds the components of the jars by their index, as Maven does. A class of its own, because plugins do not see Sisu. */
    private static final class Wiring {
        /** WireModule binds what the injection points of the listed modules need. */
        static final class Needed {
            @Inject
            RepositorySystem system;
        }

        static RepositorySystem system() {
            URLClassSpace space = new URLClassSpace(Harness.class.getClassLoader());
            return Guice.createInjector(new WireModule(
                            new SpaceModule(space, BeanScanning.GLOBAL_INDEX), binder -> binder.bind(Needed.class)))
                    .getInstance(Needed.class).system;
        }
    }

    /** The session that Maven starts from: SessionBuilderSupplier in 3.10.3, MavenRepositorySystemUtils in 3.9.16. */
    private static DefaultRepositorySystemSession newSession(RepositorySystem system, Path repository) throws Exception {
        DefaultRepositorySystemSession session;
        try {
            Class<?> supplier = Class.forName("org.apache.maven.repository.supplier.SessionBuilderSupplier");
            Object builder = supplier.getMethod("get")
                    .invoke(supplier.getConstructor(RepositorySystem.class).newInstance(system));
            Class<?> type = Class.forName("org.eclipse.aether.RepositorySystemSession$SessionBuilder");
            type.getMethod("withLocalRepositoryBaseDirectories", Path[].class)
                    .invoke(builder, (Object) new Path[] {repository});
            session = new DefaultRepositorySystemSession(
                    (RepositorySystemSession) type.getMethod("build").invoke(builder));
        } catch (ClassNotFoundException e) {
            session = (DefaultRepositorySystemSession)
                    MavenRepositorySystemUtils.class.getMethod("newSession").invoke(null);
        }
        session.setLocalRepositoryManager(
                system.newLocalRepositoryManager(session, new LocalRepository(repository.toFile())));
        return session;
    }

    /** What newRepositorySession of DefaultRepositorySystemSessionFactory sets for "mvn -o" with these options. */
    private static DefaultRepositorySystemSession configure(RepositorySystem system, Input input, World world) throws Exception {
        DefaultRepositorySystemSession session = newSession(system, Paths.get(input.repository));
        session.setCache(new DefaultRepositoryCache());
        session.setOffline(true);
        session.setResolutionErrorPolicy(new SimpleResolutionErrorPolicy(
                ResolutionErrorPolicy.CACHE_NOT_FOUND, ResolutionErrorPolicy.CACHE_NOT_FOUND));
        session.setUserProperties(world.user);
        session.setSystemProperties(System.getProperties());
        Map<String, Object> config = new HashMap<>(world.user);
        config.put(ConfigurationProperties.INTERACTIVE, false);
        config.put("aether.dependencyCollector.impl", input.collector);
        config.put("aether.dependencyCollector.bf.skipper", input.skipper);
        session.setConfigProperties(config);
        if (input.transitive) {
            session.setDependencyManager(new TransitiveDependencyManager());
        }
        return session;
    }

    /** RepositoryUtils.toDependency of maven-core. */
    private static Dependency dependency(Row row, RepositorySystemSession session) {
        String id = row.type.isEmpty() ? "jar" : row.type;
        ArtifactType type = session.getArtifactTypeRegistry().get(id);
        Map<String, String> properties =
                row.path.isEmpty() ? null : Collections.singletonMap(ArtifactProperties.LOCAL_PATH, row.path);
        Artifact artifact = new DefaultArtifact(row.g, row.a, row.cls.isEmpty() ? null : row.cls, null, row.ver,
                properties, type == null ? new DefaultArtifactType(id) : type);
        return new Dependency(artifact, row.scope, row.optional ? Boolean.TRUE : null, row.excl.stream()
                .map(e -> new Exclusion(e.get("g"), e.get("a"), "*", "*")).collect(Collectors.toList()));
    }

    /** RepositoryUtils.toArtifacts and MavenProject.get*ClasspathElements. */
    private static void artifacts(List<DependencyNode> nodes, String trail, Set<String> seen, List<String[]> found) {
        for (DependencyNode node : nodes) {
            Artifact a = node.getArtifact();
            String type = a.getProperty(ArtifactProperties.TYPE, a.getExtension());
            String path = trail + " " + a.getGroupId() + ":" + a.getArtifactId() + ":" + type + ":" + a.getVersion();
            if (seen.add(String.join("|", a.getGroupId(), a.getArtifactId(), a.getVersion(), type, a.getClassifier()))) {
                boolean onPath = Boolean.parseBoolean(a.getProperty(ArtifactProperties.CONSTITUTES_BUILD_PATH, ""));
                found.add(new String[] {String.join("|", a.getGroupId(), a.getArtifactId(), a.getVersion(),
                        a.getExtension(), a.getClassifier(), node.getDependency().getScope(), path),
                        onPath && a.getFile() != null ? a.getFile().getName() : "", node.getDependency().getScope()});
            }
            artifacts(node.getChildren(), path, seen, found);
        }
    }

    private static void classpath(String kind, String scopes, List<String[]> found, Consumer<String> out) {
        found.stream().filter(a -> !a[1].isEmpty() && scopes.contains(a[2]))
                .forEach(a -> out.accept("CP " + kind + " " + a[1]));
    }

    /** Failures are listed like the message of Maven's DependencyResolutionException. */
    private static void failed(World world, List<String> lines, Consumer<String> out) {
        out.accept("Failed to execute goal on project app: Could not resolve " + world.group + ":app:jar:1");
        lines.forEach(out);
        out.accept("-> [Help 1]");
    }

    private static void run(RepositorySystem system, Input input, World world, Consumer<String> out) throws Exception {
        RepositorySystemSession session = configure(system, input, world);
        List<RemoteRepository> repositories = Collections.singletonList(
                new RemoteRepository.Builder("central", "default", "https://repo.maven.apache.org/maven2")
                        .setSnapshotPolicy(new RepositoryPolicy(false, null, null)).build());
        CollectRequest request = new CollectRequest();
        request.setRootArtifact(new DefaultArtifact(world.project == null ? world.group + ":app:1" : world.project));
        request.setRequestContext("project");
        request.setRepositories(repositories);
        world.direct.forEach(row -> request.addDependency(dependency(row, session)));
        world.managed.forEach(row -> request.addManagedDependency(dependency(row, session)));
        try {
            DependencyNode root = system.collectDependencies(session, request).getRoot();
            DependencyRequest resolution = new DependencyRequest(request, null);
            resolution.setRoot(root);
            system.resolveDependencies(session, resolution);
            out.accept("BEGIN " + world.group + ":app");
            session(session, out);
            List<String[]> found = new ArrayList<>();
            artifacts(root.getChildren(), world.group + ":app:jar:1", new HashSet<>(), found);
            classpath("compile", "compile provided system", found, out);
            classpath("runtime", "compile runtime", found, out);
            classpath("test", "compile provided system runtime test", found, out);
            dirty(system, session, request, out);
            found.forEach(a -> out.accept("ARTIFACT " + a[0]));
            out.accept("END " + world.group);
        } catch (DependencyCollectionException e) {
            List<String> lines = new ArrayList<>();
            for (Exception cause : e.getResult().getExceptions()) {
                lines.add(cause.getMessage());
            }
            failed(world, lines, out);
        } catch (DependencyResolutionException e) {
            List<String> lines = new ArrayList<>();
            for (ArtifactResult result : e.getResult().getArtifactResults()) {
                if (!result.isResolved()) {
                    lines.add("dependency: " + result.getRequest().getDependencyNode().getDependency());
                    result.getExceptions().forEach(cause -> lines.add("\t" + cause.getMessage()));
                }
            }
            failed(world, lines, out);
        } catch (StackOverflowError e) {
            out.accept("BEGIN " + world.group + ":app");
            out.accept("ENDLESS " + world.group);
        }
        out.accept("DESCRIPTORS " + world.group + ":app");
        descriptors(system, session, repositories, world.project == null ? world.group : null, out);
        out.accept("DESCRIPTORS_END " + world.group);
    }

    public static void main(String[] args) throws Exception {
        Input[] inputs = new Gson().fromJson(Files.readString(Paths.get(args[0])), Input[].class);
        RepositorySystem system = Wiring.system();
        for (Input input : inputs) {
            System.out.println("HARNESS " + input.mode);
            for (World world : input.worlds) {
                run(system, input, world, System.out::println);
            }
        }
        // Resolver threads may be alive.
        System.out.flush();
        System.exit(0);
    }
}
