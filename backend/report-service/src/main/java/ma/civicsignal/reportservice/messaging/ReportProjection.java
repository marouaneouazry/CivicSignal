package ma.civicsignal.reportservice.messaging;

import java.util.UUID;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class ReportProjection {
    static final class Rejected extends RuntimeException {
        Rejected(String message) { super(message); }
    }

    private final JdbcTemplate db;

    public ReportProjection(JdbcTemplate db) { this.db = db; }

    @Transactional
    public void apply(ReportProjectionEvent event) {
        var report = event.reportId();
        if (db.queryForList("SELECT id FROM report.reports WHERE id=? FOR UPDATE", UUID.class, report).isEmpty()) {
            throw new Rejected("Report does not exist");
        }
        int inserted = db.update("""
                INSERT INTO report.projection_events(event_id, report_id, facet, revision)
                VALUES (?, ?, ?, ?) ON CONFLICT(event_id) DO NOTHING
                """, event.id(), report, event.facet().name(), event.revision());
        if (inserted == 0) return;
        switch (event.facet()) {
            case STATUS -> {
                // Never discard a real earlier transition just because the current status is newer.
                db.update("""
                        INSERT INTO report.public_status_history
                           (report_id, revision, old_status, new_status, changed_at, public_comment)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """, report, event.revision(), event.oldStatus().name(), event.newStatus().name(),
                        event.occurredAt(), event.publicComment());
                db.update("""
                        UPDATE report.reports SET status=?, workflow_status_revision=?, updated_at=GREATEST(updated_at, ?)
                        WHERE id=? AND workflow_status_revision < ?
                        """, event.newStatus().name(), event.revision(), event.occurredAt(), report, event.revision());
            }
            case VALIDATION -> db.update("""
                    UPDATE report.reports SET category_code=?, severity=?, priority=?,
                        workflow_validation_revision=?, updated_at=GREATEST(updated_at, ?)
                    WHERE id=? AND workflow_validation_revision < ?
                    """, event.category(), event.severity().name(), event.priority().name(), event.revision(),
                    event.occurredAt(), report, event.revision());
            case ASSIGNMENT -> db.update("""
                    UPDATE report.reports SET workflow_department_id=?, workflow_agent_id=?, workflow_due_date=?,
                        workflow_assignment_revision=?, updated_at=GREATEST(updated_at, ?)
                    WHERE id=? AND workflow_assignment_revision < ?
                    """, event.department(), event.agent(), event.dueDate(), event.revision(),
                    event.occurredAt(), report, event.revision());
        }
    }
}
