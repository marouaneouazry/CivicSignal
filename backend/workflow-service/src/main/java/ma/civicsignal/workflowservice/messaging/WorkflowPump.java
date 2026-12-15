package ma.civicsignal.workflowservice.messaging;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;

@Configuration(proxyBeanMethods = false)
@EnableScheduling
@ConditionalOnProperty(name = "civicsignal.messaging.enabled", havingValue = "true")
class WorkflowPump {
    private static final Logger LOG = LoggerFactory.getLogger(WorkflowPump.class);
    private final WorkflowConsumer consumer;
    private final WorkflowOutboxDispatcher dispatcher;
    WorkflowPump(WorkflowConsumer consumer, WorkflowOutboxDispatcher dispatcher) { this.consumer = consumer; this.dispatcher = dispatcher; }

    @Scheduled(fixedDelayString = "${civicsignal.messaging.poll-ms:2000}")
    void poll() {
        try { for (int n = 0; n < 20 && consumer.pollOne(); n++) {} }
        catch (RuntimeException failure) { LOG.warn("Workflow consumer unavailable; delivery retained"); }
        try { for (int n = 0; n < 20 && dispatcher.dispatchOne(); n++) {} }
        catch (Exception failure) { LOG.warn("Workflow event publishing unavailable; pending rows retained"); }
    }
}
