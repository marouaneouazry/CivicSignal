package ma.civicsignal.testing;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.URI;
import java.util.LinkedHashMap;
import java.util.Map;
import org.springframework.boot.EnvironmentPostProcessor;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.env.YamlPropertySourceLoader;
import org.springframework.core.Ordered;
import org.springframework.core.env.CommandLinePropertySource;
import org.springframework.core.env.ConfigurableEnvironment;
import org.springframework.core.env.EnumerablePropertySource;
import org.springframework.core.env.MapPropertySource;
import org.springframework.core.env.StandardEnvironment;
import org.springframework.core.io.ClassPathResource;

/** Installed on test classpaths only, before Spring Boot resolves ConfigData imports. */
public final class IsolatedIntegrationEnvironment implements EnvironmentPostProcessor, Ordered {
    @Override
    public int getOrder() {
        return Ordered.HIGHEST_PRECEDENCE;
    }

    @Override
    public void postProcessEnvironment(ConfigurableEnvironment environment, SpringApplication application) {
        var sources = environment.getPropertySources();
        sources.remove(StandardEnvironment.SYSTEM_ENVIRONMENT_PROPERTY_SOURCE_NAME);
        sources.remove(StandardEnvironment.SYSTEM_PROPERTIES_PROPERTY_SOURCE_NAME);
        environment.setActiveProfiles("integration-test");
        if (sources.get(CommandLinePropertySource.COMMAND_LINE_PROPERTY_SOURCE_NAME)
                instanceof EnumerablePropertySource<?> arguments) {
            for (String name : arguments.getPropertyNames()) {
                if (configurationDirective(name)) {
                    throw new IllegalStateException("Spring integration tests manage their own configuration imports");
                }
            }
        }

        var jdbc = environment.getProperty("spring.datasource.url");
        if (jdbc != null) {
            if (!jdbc.startsWith("jdbc:postgresql://")) {
                throw new IllegalStateException("Spring integration tests require a disposable PostgreSQL JDBC endpoint");
            }
            requireMappedPort("PostgreSQL", URI.create(jdbc.substring(5)).getPort(), 5432);
        }
        var brokerPort = environment.getProperty("RABBITMQ_PORT", Integer.class);
        if (brokerPort != null) requireMappedPort("RabbitMQ", brokerPort, 5672);
        var photoEndpoint = environment.getProperty("REPORT_PHOTO_ENDPOINT");
        if (photoEndpoint != null) requireMappedPort("MinIO", URI.create(photoEndpoint).getPort(), 9000);

        sources.addFirst(new MapPropertySource("integrationConfigBoundary", Map.of(
                "spring.config.location", "optional:classpath:/civicsignal-test-no-config.yml",
                "spring.config.additional-location", "",
                "spring.config.import", "",
                "spring.application.json", "{}",
                "spring.cloud.discovery.enabled", false,
                "eureka.client.enabled", false,
                "server.address", "127.0.0.1",
                "server.port", 0)));
        sources.addLast(new MapPropertySource("unconfiguredIntegrationEndpoints", Map.of(
                "spring.datasource.url", "jdbc:integration-fixture-required",
                "RABBITMQ_HOST", "127.0.0.1",
                "RABBITMQ_PORT", 1,
                "RABBITMQ_ENABLED", false,
                "REPORT_PHOTO_ENDPOINT", "http://127.0.0.1:1",
                "REPORT_PHOTO_ENABLED", false,
                "NOTIFICATION_EMAIL_ENABLED", false)));
        sources.addLast(new MapPropertySource("applicationDefaultsWithoutImports", applicationDefaults()));
    }

    private static void requireMappedPort(String service, int port, int developmentPort) {
        if (port < 1024 || port == developmentPort) {
            throw new IllegalStateException(service + " tests require a mapped fixture port, separate from local development");
        }
    }

    private static Map<String, Object> applicationDefaults() {
        var defaults = new LinkedHashMap<String, Object>();
        try {
            for (var source : new YamlPropertySourceLoader().load("application", new ClassPathResource("application.yml"))) {
                if (source instanceof EnumerablePropertySource<?> properties) {
                    for (String name : properties.getPropertyNames()) {
                        if (!configurationDirective(name)) {
                            defaults.put(name, properties.getProperty(name));
                        }
                    }
                }
            }
        } catch (IOException ex) {
            throw new UncheckedIOException("Unable to load packaged application defaults for integration tests", ex);
        }
        return defaults;
    }

    private static boolean configurationDirective(String name) {
        return name.startsWith("spring.config.") || name.startsWith("spring.profiles.")
                || name.equals("spring.application.json");
    }
}
