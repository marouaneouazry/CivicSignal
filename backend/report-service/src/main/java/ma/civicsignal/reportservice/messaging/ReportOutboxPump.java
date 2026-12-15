package ma.civicsignal.reportservice.messaging;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;

@Configuration(proxyBeanMethods = false)
@EnableScheduling
@ConditionalOnProperty(name = "civicsignal.messaging.enabled", havingValue = "true")
class ReportOutboxPump {
    private static final Logger LOG = LoggerFactory.getLogger(ReportOutboxPump.class);
    private final ReportOutboxDispatcher dispatcher;

    ReportOutboxPump(ReportOutboxDispatcher dispatcher) { this.dispatcher = dispatcher; }

    @Scheduled(fixedDelayString = "${civicsignal.messaging.poll-ms:2000}")
    void poll() {
        try {
            for (int n = 0; n < 20 && dispatcher.dispatchOne(); n++) { }
        } catch (Exception failure) {
            LOG.warn("Report event publishing unavailable; pending rows retained");
        }
    }
}
