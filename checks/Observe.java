package fixture;

import org.apache.maven.artifact.Artifact;
import org.apache.maven.plugin.AbstractMojo;
import org.apache.maven.project.MavenProject;

public final class Observe extends AbstractMojo {
    private MavenProject project;

    public void execute() {
        for (Artifact a : project.getArtifacts()) {
            getLog().info("OBSERVED " + a.getGroupId() + ":" + a.getArtifactId()
                    + ":" + a.getVersion() + ":" + a.getScope());
        }
    }
}
