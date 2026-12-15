package ma.civicsignal.notificationservice.messaging;

import com.rabbitmq.client.AMQP;
import com.rabbitmq.client.Channel;
import com.rabbitmq.client.Connection;
import com.rabbitmq.client.ConnectionFactory;
import java.io.IOException;
import java.util.Map;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicBoolean;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/** One bounded connection per polling batch; no optimistic auto-ack or auto-retry. */
@Component
public class Broker {
    private final ConnectionFactory factory = new ConnectionFactory();

    public Broker(@Value("${RABBITMQ_HOST:127.0.0.1}") String host,
                  @Value("${RABBITMQ_PORT:5672}") int port,
                  @Value("${RABBITMQ_VHOST:/}") String vhost,
                  @Value("${RABBITMQ_USER:}") String username,
                  @Value("${RABBITMQ_PASSWORD:}") String password) {
        factory.setHost(host);
        factory.setPort(port);
        factory.setVirtualHost(vhost);
        factory.setUsername(username);
        factory.setPassword(password);
        factory.setConnectionTimeout(5000);
        factory.setHandshakeTimeout(5000);
        factory.setRequestedHeartbeat(10);
        factory.setAutomaticRecoveryEnabled(false);
    }

    public Connection connect() throws IOException, TimeoutException {
        return factory.newConnection();
    }

    /** A fresh publishing channel is used so a returned message cannot contaminate another send. */
    public void publish(Connection connection, String exchange, String routingKey, String eventId,
                        byte[] body, int attempt) throws Exception {
        try (Channel channel = connection.createChannel()) {
            var returned = new AtomicBoolean();
            channel.addReturnListener(message -> returned.set(true));
            channel.confirmSelect();
            var properties = new AMQP.BasicProperties.Builder().contentType("application/json")
                    .deliveryMode(2).messageId(eventId)
                    .headers(Map.of("civicsignal-attempt", attempt)).build();
            channel.basicPublish(exchange, routingKey, true, properties, body);
            channel.waitForConfirmsOrDie(5000);
            if (returned.get()) throw new IOException("Broker returned unroutable event");
        }
    }
}
