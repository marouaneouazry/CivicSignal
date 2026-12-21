package ma.civicsignal.authservice;

import java.io.Console;
import java.util.Arrays;
import ma.civicsignal.authservice.dto.RegisterRequest;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.service.AdminBootstrap;
import org.springframework.boot.WebApplicationType;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;

final class BootstrapAdminCommand {
    private BootstrapAdminCommand() {
    }

    static ConfigurableApplicationContext start(String... settings) {
        var arguments = new java.util.ArrayList<>(java.util.List.of(settings));
        arguments.add("--spring.main.web-application-type=none");
        arguments.add("--eureka.client.enabled=false");
        arguments.add("--spring.cloud.discovery.enabled=false");
        return new SpringApplicationBuilder(AuthServiceApplication.class).web(WebApplicationType.NONE)
                .run(arguments.toArray(String[]::new));
    }

    static void run(Console console) {
        if (console == null) {
            throw new IllegalStateException("Administrator provisioning requires an interactive console.");
        }
        String email = console.readLine("Administrator email: ");
        String firstName = console.readLine("First name: ");
        String lastName = console.readLine("Last name: ");
        char[] password = console.readPassword("Password: ");
        char[] confirmation = null;
        try {
            confirmation = console.readPassword("Confirm password: ");
            if (password == null || !Arrays.equals(password, confirmation)) {
                throw new IllegalArgumentException("The passwords must match.");
            }
            try (var context = start()) {
                context.getBean(AdminBootstrap.class).provision(
                        new RegisterRequest(email, new String(password), firstName, lastName, null));
                console.printf("First administrator provisioned.%n");
            } catch (AuthFailure failure) {
                throw new IllegalStateException(failure.getMessage());
            }
        } finally {
            if (password != null) {
                Arrays.fill(password, '\0');
            }
            if (confirmation != null) {
                Arrays.fill(confirmation, '\0');
            }
        }
    }
}
