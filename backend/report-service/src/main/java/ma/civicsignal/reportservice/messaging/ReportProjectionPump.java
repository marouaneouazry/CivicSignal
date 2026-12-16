package ma.civicsignal.reportservice.messaging;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;

@Configuration(proxyBeanMethods = false)
@EnableScheduling
@ConditionalOnProperty(name = "civicsignal.report-projection.enabled", havingValue = "true")
class ReportProjectionPump {
    private static final Logger LOG = LoggerFactory.getLogger(ReportProjectionPump.class);
    private final ReportProjectionConsumer consumer;

    ReportProjectionPump(ReportProjectionConsumer consumer) { this.consumer = consumer; }

    @Scheduled(fixedDelayString = "${civicsignal.report-projection.poll-ms:2000}")
    void poll() {
        try {
            for (int n = 0; n < 20 && consumer.pollOne(); n++) { }
        } catch (Exception failure) {
            LOG.warn("Report projection unavailable; deliveries retained");
        }
    }
}
