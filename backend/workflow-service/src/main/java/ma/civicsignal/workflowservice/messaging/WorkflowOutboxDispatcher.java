package ma.civicsignal.workflowservice.messaging;

import java.nio.charset.StandardCharsets;
import java.util.UUID;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class WorkflowOutboxDispatcher {
    private final JdbcTemplate db;
    private final Broker broker;
    private record Pending(UUID id, String routingKey, String body) {}

    public WorkflowOutboxDispatcher(JdbcTemplate db, Broker broker) {
        this.db = db;
        this.broker = broker;
    }

    /** Commit the published marker only after a mandatory broker confirmation. */
    @Transactional(rollbackFor = Exception.class)
    public boolean dispatchOne() throws Exception {
        var pending = db.query("""
                SELECT event_id, routing_key, body FROM workflow.event_outbox
                WHERE published_at IS NULL ORDER BY created_at, event_id
                LIMIT 1 FOR UPDATE SKIP LOCKED
                """, (rs, n) -> new Pending(rs.getObject(1, UUID.class), rs.getString(2), rs.getString(3)));
        if (pending.isEmpty()) return false;
        var message = pending.getFirst();
        try (var connection = broker.connect()) {
            broker.publish(connection, "civicsignal.events", message.routingKey(), message.id().toString(),
                    message.body().getBytes(StandardCharsets.UTF_8), 1);
        }
        db.update("UPDATE workflow.event_outbox SET published_at = now() WHERE event_id = ?", message.id());
        return true;
    }
}
