package ma.civicsignal.workflowservice.messaging;

import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.Trigger.REPORT_CREATED;
import static ma.civicsignal.workflowservice.service.WorkflowLifecycle.EventResult.APPLIED;
import java.nio.charset.StandardCharsets;
import ma.civicsignal.workflowservice.service.WorkflowLifecycle;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
class WorkflowEventEffect {
    private final WorkflowLifecycle lifecycle;
    private final JdbcTemplate db;
    WorkflowEventEffect(WorkflowLifecycle lifecycle, JdbcTemplate db) { this.lifecycle = lifecycle; this.db = db; }

    @Transactional
    public void apply(WorkflowEvent event) {
        var result = lifecycle.applyEvent(event.id(), event.reportId(), event.trigger(), event.correlationId());
        if (result == APPLIED && event.trigger() != REPORT_CREATED) {
            db.update("""
                    INSERT INTO workflow.analysis_inbox(event_id, report_id, body) VALUES (?, ?, ?)
                    ON CONFLICT DO NOTHING
                    """, event.id(), event.reportId(), new String(event.body(), StandardCharsets.UTF_8));
        }
    }
}
