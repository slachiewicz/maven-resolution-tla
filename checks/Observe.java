package fixture;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Set;
import java.util.stream.Collectors;
import java.util.stream.Stream;
import org.apache.maven.RepositoryUtils;
import org.apache.maven.artifact.Artifact;
import org.apache.maven.artifact.DependencyResolutionRequiredException;
import org.apache.maven.model.Dependency;
import org.apache.maven.model.Model;
import org.apache.maven.plugin.MojoExecutionException;
import org.apache.maven.plugin.AbstractMojo;
import org.apache.maven.project.MavenProject;
import org.apache.maven.repository.internal.ArtifactDescriptorReaderDelegate;
import org.eclipse.aether.DefaultRepositorySystemSession;
import org.eclipse.aether.RepositorySystem;
import org.eclipse.aether.RepositorySystemSession;
import org.eclipse.aether.artifact.ArtifactTypeRegistry;
import org.eclipse.aether.artifact.DefaultArtifact;
import org.eclipse.aether.collection.CollectRequest;
import org.eclipse.aether.collection.DependencyCollectionException;
import org.eclipse.aether.graph.DependencyNode;
import org.eclipse.aether.resolution.ArtifactDescriptorException;
import org.eclipse.aether.resolution.ArtifactDescriptorRequest;
import org.eclipse.aether.resolution.ArtifactDescriptorResult;

public final class Observe extends AbstractMojo {
    private MavenProject project;
    private RepositorySystemSession session;
    private RepositorySystem repoSystem;
    /** Set for the goal without resolution, which also reports projects that cannot be resolved. */
    private boolean declarations;

    private void report(String kind, List<String> entries) {
        for (String entry : entries) {
            if (!new File(entry).getParentFile().getName().equals("target")) {
                getLog().info("CP " + kind + " " + new File(entry).getName());
            }
        }
        getLog().info("CP_END " + kind);
    }

    private static String text(String value) {
        return value == null ? "" : value;
    }

    /** What the model builder hands over, with groups of one world shortened to its own names. */
    private void model(String tag, List<Dependency> dependencies) {
        String own = project.getGroupId();
        for (Dependency d : dependencies) {
            String excluded = d.getExclusions().stream()
                    .map(e -> (e.getGroupId().equals(own) ? "g" : e.getGroupId().replace(own + ".", ""))
                            + ":" + e.getArtifactId())
                    .sorted().collect(Collectors.joining(","));
            getLog().info(tag + " " + String.join("|", d.getGroupId(), d.getArtifactId(), d.getType(),
                    text(d.getClassifier()), text(d.getVersion()), text(d.getScope()),
                    d.getSystemPath() == null ? "" : new File(d.getSystemPath()).getName(), excluded,
                    String.valueOf(d.isOptional())));
        }
    }

    /**
     * What the descriptor reader finds for every POM that the repository has for this world, reached or not. The
     * delegate is the extension point where DefaultArtifactDescriptorReader hands over the effective model. It is not
     * called for a POM that the reader ignores as invalid. A relocated POM is reported by its first target only.
     */
    private void descriptors() throws MojoExecutionException {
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
        try (Stream<Path> files = Files.walk(base.resolve(project.getGroupId().replace('.', '/')))) {
            poms = files.filter(f -> f.toString().endsWith(".pom")).sorted().collect(Collectors.toList());
        } catch (IOException e) {
            throw new MojoExecutionException("Cannot list the repository", e);
        }
        for (Path pom : poms) {
            Path version = base.relativize(pom.getParent());
            Path name = version.getParent();
            org.eclipse.aether.artifact.Artifact artifact = new DefaultArtifact(
                    name.getParent().toString().replace(File.separatorChar, '.'), name.getFileName().toString(), "jar",
                    version.getFileName().toString());
            read[0] = null;
            ArtifactDescriptorResult result;
            String status = "invalid";
            try {
                result = repoSystem.readArtifactDescriptor(recording,
                        new ArtifactDescriptorRequest(artifact, project.getRemoteProjectRepositories(), "project"));
            } catch (ArtifactDescriptorException e) {
                result = e.getResult();
                status = "broken";
            }
            List<org.eclipse.aether.artifact.Artifact> passed = result.getRelocations();
            String own = artifact.getGroupId() + ":" + artifact.getArtifactId() + ":" + artifact.getVersion();
            if (!passed.isEmpty()) {
                org.eclipse.aether.artifact.Artifact to = passed.size() > 1 ? passed.get(1) : result.getArtifact();
                getLog().info("DESCRIPTOR " + own + " moved " + to.getGroupId() + ":" + to.getArtifactId() + ":"
                        + to.getVersion());
            } else if (read[0] == null) {
                getLog().info("DESCRIPTOR " + own + " " + status);
            } else {
                getLog().info("DESCRIPTOR " + own + " ok");
                model("DECLARED", read[0].getDependencies());
                if (read[0].getDependencyManagement() != null) {
                    model("MANAGED", read[0].getDependencyManagement().getDependencies());
                }
            }
        }
    }

    /** The collected graph before any transformer runs, in preorder, cut where a child list repeats. */
    private void dirty(DependencyNode node, List<String> path, Set<List<DependencyNode>> lists) {
        lists.add(node.getChildren());
        for (DependencyNode child : node.getChildren()) {
            boolean loop = !child.getChildren().isEmpty() && lists.contains(child.getChildren());
            List<String> below = new ArrayList<>(path);
            below.add(child.getArtifact().getArtifactId() + ":" + child.getArtifact().getVersion());
            getLog().info("DIRTY " + String.join(">", below) + " " + child.getDependency().getScope() + " " + loop);
            if (!loop) {
                dirty(child, below, lists);
            }
        }
        lists.remove(node.getChildren());
    }

    private DependencyNode collect() throws DependencyCollectionException {
        ArtifactTypeRegistry types = session.getArtifactTypeRegistry();
        CollectRequest request = new CollectRequest();
        request.setRootArtifact(RepositoryUtils.toArtifact(project.getArtifact()));
        request.setRequestContext("project");
        request.setRepositories(project.getRemoteProjectRepositories());
        project.getDependencies().forEach(d -> request.addDependency(RepositoryUtils.toDependency(d, types)));
        if (project.getDependencyManagement() != null) {
            project.getDependencyManagement().getDependencies()
                    .forEach(d -> request.addManagedDependency(RepositoryUtils.toDependency(d, types)));
        }
        DefaultRepositorySystemSession plain = new DefaultRepositorySystemSession(session);
        plain.setDependencyGraphTransformer(null);
        return repoSystem.collectDependencies(plain, request).getRoot();
    }

    public void execute() throws MojoExecutionException {
        getLog().info("MODEL " + project.getGroupId() + ":" + project.getArtifactId());
        model("EFFECTIVE", project.getDependencies());
        if (project.getDependencyManagement() != null) {
            model("MANAGEMENT", project.getDependencyManagement().getDependencies());
        }
        getLog().info("MODEL_END " + project.getGroupId());
        if (!declarations) {
            resolution();
        }
        // Last, so that nothing it leaves in a cache can change the observations above.
        if ("app".equals(project.getArtifactId())) {
            getLog().info("DESCRIPTORS " + project.getGroupId() + ":" + project.getArtifactId());
            descriptors();
            getLog().info("DESCRIPTORS_END " + project.getGroupId());
        }
    }

    private void resolution() throws MojoExecutionException {
        getLog().info("BEGIN " + project.getGroupId() + ":" + project.getArtifactId());
        try {
            report("compile", project.getCompileClasspathElements());
            report("runtime", project.getRuntimeClasspathElements());
            report("test", project.getTestClasspathElements());
            dirty(collect(), new ArrayList<>(), Collections.newSetFromMap(new IdentityHashMap<>()));
        } catch (DependencyResolutionRequiredException | DependencyCollectionException e) {
            throw new MojoExecutionException("Cannot observe resolution", e);
        }
        for (Artifact a : project.getArtifacts()) {
            if ("system".equals(a.getScope())) {
                getLog().info("SYSTEM_FILE " + a.getFile().getAbsolutePath());
            }
            getLog().info("TRAIL " + String.join(" ", a.getDependencyTrail()));
            getLog().info("OBSERVED " + a.getGroupId() + ":" + a.getArtifactId()
                    + ":" + a.getVersion() + ":" + a.getScope());
            getLog().info("ARTIFACT " + String.join("|", a.getGroupId(), a.getArtifactId(), a.getVersion(),
                    a.getArtifactHandler().getExtension(), a.getClassifier() == null ? "" : a.getClassifier(),
                    a.getScope(), String.join(" ", a.getDependencyTrail())));
        }
        getLog().info("END " + project.getGroupId());
    }
}
