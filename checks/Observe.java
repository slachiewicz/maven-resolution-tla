package fixture;

import java.io.File;
import java.util.List;
import org.apache.maven.artifact.Artifact;
import org.apache.maven.artifact.DependencyResolutionRequiredException;
import org.apache.maven.plugin.MojoExecutionException;
import org.apache.maven.plugin.AbstractMojo;
import org.apache.maven.project.MavenProject;

public final class Observe extends AbstractMojo {
    private MavenProject project;

    private void report(String kind, List<String> entries) {
        for (String entry : entries) {
            if (entry.endsWith(".jar")) {
                getLog().info("CP " + kind + " " + new File(entry).getName());
            }
        }
        getLog().info("CP_END " + kind);
    }

    public void execute() throws MojoExecutionException {
        try {
            report("compile", project.getCompileClasspathElements());
            report("runtime", project.getRuntimeClasspathElements());
            report("test", project.getTestClasspathElements());
        } catch (DependencyResolutionRequiredException e) {
            throw new MojoExecutionException("Cannot observe classpath", e);
        }
        for (Artifact a : project.getArtifacts()) {
            if ("system".equals(a.getScope())) {
                getLog().info("SYSTEM_FILE " + a.getFile().getAbsolutePath());
            }
            getLog().info("TRAIL " + String.join(" ", a.getDependencyTrail()));
            getLog().info("OBSERVED " + a.getGroupId() + ":" + a.getArtifactId()
                    + ":" + a.getVersion() + ":" + a.getScope());
        }
    }
}
