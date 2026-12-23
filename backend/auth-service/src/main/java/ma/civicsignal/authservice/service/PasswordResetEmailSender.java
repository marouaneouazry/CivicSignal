package ma.civicsignal.authservice.service;

public interface PasswordResetEmailSender {
    void sendPasswordReset(String recipientEmail, String firstName, String resetUrl,
                           int expiryMinutes, boolean staffAccount);
}
