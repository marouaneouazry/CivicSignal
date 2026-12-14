package ma.civicsignal.authservice.dto;

import java.nio.charset.StandardCharsets;
import java.util.Locale;

final class AuthInput {
    private AuthInput() {
    }

    static String normalizeEmail(String email) {
        return email == null ? null : email.strip().toLowerCase(Locale.ROOT);
    }

    static boolean validPasswordBytes(String password) {
        return password == null || password.length() <= 72
                && password.getBytes(StandardCharsets.UTF_8).length <= 72
                && password.indexOf('\0') == -1;
    }
}
