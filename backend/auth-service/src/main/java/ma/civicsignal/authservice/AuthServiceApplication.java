package ma.civicsignal.authservice;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class AuthServiceApplication {
    public static void main(String[] args) {
        if (args.length > 0 && "bootstrap-admin".equals(args[0])) {
            if (args.length != 1) {
                throw new IllegalArgumentException("Use the interactive bootstrap-admin command without arguments.");
            }
            BootstrapAdminCommand.run(System.console());
            return;
        }
        SpringApplication.run(AuthServiceApplication.class, args);
    }
}
