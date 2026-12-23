package ma.civicsignal.workflowservice.messaging;

import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.Trigger.ANALYSIS_COMPLETED;
import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.Trigger.REPORT_CREATED;
import static ma.civicsignal.workflowservice.service.WorkflowLifecycle.EventResult.APPLIED;
import java.nio.charset.StandardCharsets;
import ma.civicsignal.workflowservice.service.WorkflowDuplicateService;
import ma.civicsignal.workflowservice.service.WorkflowExternalAiService;
import ma.civicsignal.workflowservice.service.WorkflowLifecycle;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
class WorkflowEventEffect {
    private final WorkflowLifecycle lifecycle;
    private final WorkflowDuplicateService duplicates;
    private final WorkflowExternalAiService externalAi;
    private final JdbcTemplate db;

    WorkflowEventEffect(WorkflowLifecycle lifecycle, WorkflowDuplicateService duplicates,
                        WorkflowExternalAiService externalAi, JdbcTemplate db) {
        this.lifecycle = lifecycle;
        this.duplicates = duplicates;
        this.externalAi = externalAi;
        this.db = db;
    }

    @Transactional
    public void apply(WorkflowEvent event) {
        String body = new String(event.body(), StandardCharsets.UTF_8);
        if (event.trigger() == ANALYSIS_COMPLETED
                && externalAi.applyReassessmentCompleted(event.id(), event.reportId(), body)) {
            return;
        }
        var result = lifecycle.applyEvent(event.id(), event.reportId(), event.trigger(), event.correlationId());
        if (result == APPLIED) {
            if (event.trigger() == REPORT_CREATED) {
                externalAi.recordReportSnapshot(event.reportId(), body);
            } else {
                db.update("""
                        INSERT INTO workflow.analysis_inbox(event_id, report_id, body) VALUES (?, ?, ?)
                        ON CONFLICT DO NOTHING
                        """, event.id(), event.reportId(), body);
                if (event.trigger() == ANALYSIS_COMPLETED) {
                    duplicates.recordCandidatesFromAnalysis(event.reportId(), body);
                }
            }
        }
    }
}
