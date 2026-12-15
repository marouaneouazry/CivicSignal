package ma.civicsignal.notificationservice.messaging;

import com.rabbitmq.client.Channel;
import com.rabbitmq.client.Connection;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.UUID;
import org.springframework.jdbc.core.ConnectionCallback;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.json.JsonMapper;

@Service
public class NotificationConsumer {
    private static final long LOCK = 719431018L; // Notification-db-local session advisory lock for the single poller.
    private final JdbcTemplate db;
    private final Broker broker;
    private final NotificationEffect effect;
    private final JsonMapper json;
    private record Attempt(int number, String state, String hash) {}

    NotificationConsumer(JdbcTemplate db, Broker broker, NotificationEffect effect, JsonMapper json) {
        this.db = db; this.broker = broker; this.effect = effect; this.json = json;
    }

    /** Serializes pollers across service replicas; a crashed session releases the advisory lock. */
    public boolean pollOne() {
        return Boolean.TRUE.equals(db.execute((ConnectionCallback<Boolean>) session -> {
            try (var statement = session.prepareStatement("SELECT pg_try_advisory_lock(?)")) {
                statement.setLong(1, LOCK);
                try (var rows = statement.executeQuery()) {
                    rows.next(); if (!rows.getBoolean(1)) return false;
                }
            }
            try (var connection = broker.connect(); var channel = connection.createChannel()) {
                var message = channel.basicGet("civicsignal.notification.events", false);
                if (message == null) return false;
                long tag = message.getEnvelope().getDeliveryTag();
                NotificationEvent event;
                try { event = NotificationEvent.parse(message, json); }
                catch (RuntimeException malformed) {
                    channel.basicReject(tag, false);
                    return true;
                }
                handle(connection, channel, tag, event);
                return true;
            } catch (Exception failure) {
                // Closing an unacknowledged channel preserves the delivery on transport/DB failure.
                // No business retry is performed here; the durable claim controls attempts.
                throw new IllegalStateException("Notification delivery handoff unavailable", failure);
            } finally {
                try (var statement = session.prepareStatement("SELECT pg_advisory_unlock(?)")) {
                    statement.setLong(1, LOCK); statement.execute();
                }
            }
        }));
    }

    private void handle(Connection connection, Channel channel, long tag, NotificationEvent event) throws Exception {
        String hash = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(event.body()));
        var records = db.query("""
                SELECT attempt, disposition, body_hash FROM notification.delivery_attempts WHERE event_id = ?
                """, (rs, n) -> new Attempt(rs.getInt(1), rs.getString(2), rs.getString(3)), event.id());
        Attempt prior = records.isEmpty() ? null : records.getFirst();
        if (prior != null && !prior.hash().equals(hash)) { channel.basicReject(tag, false); return; }
        if ((prior == null && event.attempt() != 1) ||
                (prior != null && event.attempt() > prior.number() + 1)) {
            channel.basicReject(tag, false); return;
        }
        if (processed(event.id())) {
            if (prior != null) state(event.id(), "DONE");
            channel.basicAck(tag, false); return;
        }
        if (prior != null) {
            if (event.attempt() < prior.number() || prior.state().equals("DONE")) {
                channel.basicAck(tag, false); return;
            }
            if (prior.state().equals("DEAD")) { channel.basicReject(tag, false); return; }
            if (event.attempt() == prior.number()) {
                // RUNNING after redelivery is an ambiguous/crashed attempt, not another invocation.
                retryOrDead(connection, channel, tag, event);
                return;
            }
            if (!prior.state().equals("RETRY")) { channel.basicReject(tag, false); return; }
        }
        // Commit the attempt claim BEFORE entering the business transaction.
        db.update("""
                INSERT INTO notification.delivery_attempts(event_id, body_hash, attempt, disposition)
                VALUES (?, ?, ?, 'RUNNING')
                ON CONFLICT (event_id) DO UPDATE SET attempt = EXCLUDED.attempt,
                    disposition = 'RUNNING', updated_at = now()
                """, event.id(), hash, event.attempt());
        try {
            effect.apply(event);
        } catch (ResponseStatusException rejected) {
            if (rejected.getStatusCode().value() == 409) {
                state(event.id(), "DEAD");
                channel.basicReject(tag, false);
            } else retryOrDead(connection, channel, tag, event);
            return;
        } catch (RuntimeException transientFailure) {
            retryOrDead(connection, channel, tag, event);
            return;
        }
        state(event.id(), "DONE");
        channel.basicAck(tag, false);
    }

    private void retryOrDead(Connection connection, Channel channel, long tag, NotificationEvent event) throws Exception {
        if (processed(event.id())) {
            state(event.id(), "DONE"); channel.basicAck(tag, false); return;
        }
        if (event.attempt() >= 3) {
            state(event.id(), "DEAD"); channel.basicReject(tag, false); return;
        }
        state(event.id(), "RETRY");
        broker.publish(connection, "civicsignal.retry", "notification." + (event.attempt() + 1),
                event.id().toString(), event.body(), event.attempt() + 1);
        channel.basicAck(tag, false);
    }

    private boolean processed(UUID id) {
        return Boolean.TRUE.equals(db.queryForObject("""
                SELECT EXISTS(SELECT 1 FROM notification.processed_events WHERE event_id = ?)
                """, Boolean.class, id));
    }

    private void state(UUID id, String state) {
        db.update("UPDATE notification.delivery_attempts SET disposition = ?, updated_at = now() WHERE event_id = ?", state, id);
    }
}
