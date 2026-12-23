package ma.civicsignal.authservice.config;

import java.time.Clock;
import java.util.HashMap;
import java.util.Map;
import ma.civicsignal.authservice.exception.AuthFailure;
import org.springframework.stereotype.Component;

@Component
public class AuthRequestGuard {
    public enum Operation {
        REGISTER(5), LOGIN(10), ACCEPT_INVITATION(10),
        PASSWORD_RESET_REQUEST(10), PASSWORD_RESET_EMAIL(5), PASSWORD_RESET_VALIDATE(15), PASSWORD_RESET_CONFIRM(10), PASSWORD_CHANGE(10);

        private final int limit;

        Operation(int limit) {
            this.limit = limit;
        }
    }

    private static final int MAX_BUCKETS = 10_000;

    private final AuthProperties properties;
    private final Clock clock;
    private final Map<RequestBucket, Integer> attempts = new HashMap<>();
    private long window = Long.MIN_VALUE;

    public AuthRequestGuard(AuthProperties properties, Clock clock) {
        this.properties = properties;
        this.clock = clock;
    }

    public synchronized void check(Operation operation, String address, String origin) {
        checkOrigin(origin, false);
        checkKey(operation, address);
    }

    public synchronized void checkKey(Operation operation, String key) {
        long currentWindow = clock.instant().getEpochSecond() / 60;
        if (window != currentWindow) {
            attempts.clear();
            window = currentWindow;
        }

        var bucket = new RequestBucket(operation, key == null ? "" : key);
        Integer count = attempts.get(bucket);
        if ((count == null && attempts.size() >= MAX_BUCKETS) || (count != null && count >= operation.limit)) {
            throw new AuthFailure(AuthFailure.Reason.RATE_LIMITED);
        }
        attempts.put(bucket, count == null ? 1 : count + 1);
    }

    public void checkOrigin(String origin, boolean required) {
        if (origin == null ? required : !properties.allowedOrigins().contains(origin)) {
            throw new AuthFailure(AuthFailure.Reason.ORIGIN_FORBIDDEN);
        }
    }

    private record RequestBucket(Operation operation, String address) {
    }
}
