package fixture;

import java.io.File;
import java.io.IOException;
import java.util.List;
import org.apache.maven.RepositoryUtils;
import org.apache.maven.artifact.Artifact;
import org.apache.maven.artifact.DependencyResolutionRequiredException;
import org.apache.maven.plugin.MojoExecutionException;
import org.apache.maven.plugin.AbstractMojo;
import org.apache.maven.project.MavenProject;
import org.eclipse.aether.RepositorySystem;
import org.eclipse.aether.RepositorySystemSession;
import org.eclipse.aether.artifact.ArtifactTypeRegistry;
import org.eclipse.aether.collection.CollectRequest;
import org.eclipse.aether.collection.DependencyCollectionException;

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

    private CollectRequest request() {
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
        return request;
    }

    public void execute() throws MojoExecutionException {
        getLog().info("MODEL " + project.getGroupId() + ":" + project.getArtifactId());
        Harness.model("EFFECTIVE", project.getGroupId(), project.getDependencies(), getLog()::info);
        if (project.getDependencyManagement() != null) {
            Harness.model("MANAGEMENT", project.getGroupId(), project.getDependencyManagement().getDependencies(), getLog()::info);
        }
        if ("app".equals(project.getArtifactId())) {
            Harness.session(session, getLog()::info);
        }
        getLog().info("MODEL_END " + project.getGroupId());
        if (!declarations) {
            resolution();
        }
        // Last, so that nothing it leaves in a cache can change the observations above.
        if ("app".equals(project.getArtifactId())) {
            getLog().info("DESCRIPTORS " + project.getGroupId() + ":" + project.getArtifactId());
            try {
                Harness.descriptors(repoSystem, session, project.getRemoteProjectRepositories(), project.getGroupId(), getLog()::info);
            } catch (IOException e) {
                throw new MojoExecutionException("Cannot list the repository", e);
            }
            getLog().info("DESCRIPTORS_END " + project.getGroupId());
        }
    }

    private void resolution() throws MojoExecutionException {
        getLog().info("BEGIN " + project.getGroupId() + ":" + project.getArtifactId());
        try {
            report("compile", project.getCompileClasspathElements());
            report("runtime", project.getRuntimeClasspathElements());
            report("test", project.getTestClasspathElements());
            Harness.dirty(repoSystem, session, request(), getLog()::info);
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
