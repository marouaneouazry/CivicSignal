package ma.civicsignal.workflowservice;

import static org.junit.jupiter.api.Assertions.*;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.WebApplicationType;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.context.config.ConfigDataEnvironmentPostProcessor;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.env.MapPropertySource;
import org.springframework.core.env.SimpleCommandLinePropertySource;
import org.springframework.core.env.StandardEnvironment;
import ma.civicsignal.testing.IsolatedIntegrationEnvironment;

class IntegrationIsolationTest {
    @Test
    void emptyCommandLineImportDoesNotCancelAnImportDeclaredByTheYaml(@TempDir Path directory) throws IOException {
        var dotenv = Files.writeString(directory.resolve(".env"), "incident.canary=would-read-dotenv\n");
        var main = Files.writeString(directory.resolve("application.yml"),
                "spring.config.import: '" + dotenv.toUri() + "[.properties]'\n");
        var environment = new StandardEnvironment();
        environment.getPropertySources().remove(StandardEnvironment.SYSTEM_ENVIRONMENT_PROPERTY_SOURCE_NAME);
        environment.getPropertySources().remove(StandardEnvironment.SYSTEM_PROPERTIES_PROPERTY_SOURCE_NAME);
        environment.getPropertySources().addFirst(new SimpleCommandLinePropertySource(
                "--spring.config.location=" + main.toUri(), "--spring.config.import="));

        ConfigDataEnvironmentPostProcessor.applyTo(environment);

        assertEquals("would-read-dotenv", environment.getProperty("incident.canary"));
    }

    @Test
    void bootstrapRetainsPackagedDefaultsAndIgnoresAmbientTargets(@TempDir Path directory) throws IOException {
        var dotenv = Files.writeString(directory.resolve(".env"), "incident.canary=unsafe\n");
        var environment = new StandardEnvironment();
        environment.getPropertySources().replace(StandardEnvironment.SYSTEM_ENVIRONMENT_PROPERTY_SOURCE_NAME,
                new MapPropertySource("systemEnvironment", Map.of(
                        "RABBITMQ_PORT", 5672,
                        "RABBITMQ_ENABLED", true,
                        "spring.config.import", dotenv.toUri() + "[.properties]")));
        environment.getPropertySources().replace(StandardEnvironment.SYSTEM_PROPERTIES_PROPERTY_SOURCE_NAME,
                new MapPropertySource("systemProperties", Map.of(
                        "spring.datasource.url", "jdbc:postgresql://127.0.0.1:5432/workflow_db",
                        "spring.profiles.active", "local")));

        try (var app = new SpringApplicationBuilder(NoConnections.class).environment(environment)
                .web(WebApplicationType.NONE).run("--RABBITMQ_PORT=45672")) {
            var isolated = app.getEnvironment();
            assertEquals("workflow-service", isolated.getProperty("spring.application.name"));
            assertEquals("integration-test", isolated.getActiveProfiles()[0]);
            assertEquals("jdbc:integration-fixture-required", isolated.getProperty("spring.datasource.url"));
            assertEquals("45672", isolated.getProperty("RABBITMQ_PORT"));
            assertEquals("false", isolated.getProperty("civicsignal.messaging.enabled"));
            assertNull(isolated.getProperty("incident.canary"));
        }
    }

    @Test
    void rejectsPersistentPortsAndExplicitConfigurationImportsBeforeStartup() {
        var application = new SpringApplication(NoConnections.class);
        for (var argument : new String[]{
                "--spring.datasource.url=jdbc:postgresql://127.0.0.1:5432/workflow_db",
                "--RABBITMQ_PORT=5672",
                "--REPORT_PHOTO_ENDPOINT=http://127.0.0.1:9000",
                "--spring.config.import=optional:file:../../.env[.properties]"}) {
            var environment = new StandardEnvironment();
            environment.getPropertySources().addFirst(new SimpleCommandLinePropertySource(argument));
            assertThrows(IllegalStateException.class, () ->
                    new IsolatedIntegrationEnvironment().postProcessEnvironment(environment, application));
        }
    }

    @Configuration(proxyBeanMethods = false)
    static class NoConnections {}
}
