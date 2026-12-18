package ma.civicsignal.authservice.config;

import ma.civicsignal.authservice.service.StaffEligibilityOperations;
import org.springframework.boot.autoconfigure.condition.ConditionalOnWebApplication;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;

@Configuration(proxyBeanMethods = false)
@ConditionalOnWebApplication(type = ConditionalOnWebApplication.Type.SERVLET)
@EnableScheduling
public class StaffEligibilityRecovery {
    private final StaffEligibilityOperations operations;

    public StaffEligibilityRecovery(StaffEligibilityOperations operations) {
        this.operations = operations;
    }

    @Scheduled(fixedDelay = 5000, initialDelay = 5000)
    void recover() {
        operations.recover();
    }
}
