import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;

/** Disposable smoke entry point loaded outside the Auth JAR. */
public class AdministrationBootstrap {
    public static void main(String[] args) throws Exception {
        var input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        var bootstrap = Class.forName("ma.civicsignal.authservice.BootstrapAdminCommand");
        var start = bootstrap.getDeclaredMethod("start", String[].class);
        start.setAccessible(true);
        var context = start.invoke(null, (Object) new String[0]);
        try (var closeable = (AutoCloseable) context) {
            var beans = Class.forName("org.springframework.beans.factory.BeanFactory");
            var service = Class.forName("ma.civicsignal.authservice.service.AdminBootstrap");
            var register = Class.forName("ma.civicsignal.authservice.dto.RegisterRequest");
            var provisioner = beans.getMethod("getBean", Class.class).invoke(context, service);
            var registration = register.getConstructor(String.class, String.class, String.class, String.class, String.class)
                    .newInstance(input.readLine(), input.readLine(), "Admin", "Fixture", null);
            service.getMethod("provision", register).invoke(provisioner, registration);
        }
    }
}
