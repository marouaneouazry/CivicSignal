package ma.civicsignal.authservice.service;

import jakarta.mail.MessagingException;
import java.nio.charset.StandardCharsets;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.mail.MailSendException;
import org.springframework.mail.javamail.JavaMailSenderImpl;
import org.springframework.mail.javamail.MimeMessageHelper;
import org.springframework.stereotype.Component;
import org.springframework.web.util.HtmlUtils;

@Component
public class SmtpPasswordResetEmailSender implements PasswordResetEmailSender {
    private static final Logger LOG = LoggerFactory.getLogger(SmtpPasswordResetEmailSender.class);

    private final boolean enabled;
    private final String from;
    private final JavaMailSenderImpl mail;

    public SmtpPasswordResetEmailSender(
            @Value("${civicsignal.email.enabled:false}") boolean enabled,
            @Value("${SMTP_HOST:127.0.0.1}") String host,
            @Value("${SMTP_PORT:1025}") int port,
            @Value("${SMTP_FROM:no-reply@civicsignal.local}") String from,
            @Value("${SMTP_USERNAME:}") String username,
            @Value("${SMTP_PASSWORD:}") String password,
            @Value("${SMTP_STARTTLS_REQUIRED:false}") boolean startTlsRequired) {
        this.enabled = enabled;
        this.from = from;
        this.mail = new JavaMailSenderImpl();
        this.mail.setHost(host);
        this.mail.setPort(port);
        this.mail.setDefaultEncoding(StandardCharsets.UTF_8.name());
        var props = this.mail.getJavaMailProperties();
        if (username != null && !username.isBlank()) {
            this.mail.setUsername(username);
            this.mail.setPassword(password);
            props.put("mail.smtp.auth", "true");
        }
        props.put("mail.smtp.starttls.enable", String.valueOf(startTlsRequired));
        props.put("mail.smtp.starttls.required", String.valueOf(startTlsRequired));
        props.put("mail.smtp.connectiontimeout", "5000");
        props.put("mail.smtp.timeout", "5000");
        props.put("mail.smtp.writetimeout", "5000");
    }

    @Override
    public void sendPasswordReset(String recipientEmail, String firstName, String resetUrl,
                                  int expiryMinutes, boolean staffAccount) {
        if (!enabled) {
            LOG.info("Password reset email delivery is disabled (AUTH_EMAIL_ENABLED=false); skipping SMTP send.");
            return;
        }
        String spaceLabel = staffAccount ? "Espace municipal" : "Espace citoyen";
        String subject = "CivicSignal — Réinitialisation de votre mot de passe";
        String safeName = (firstName == null || firstName.isBlank()) ? "" : " " + firstName.strip();

        String plainText = """
                Bonjour%s,

                Nous avons reçu une demande de réinitialisation du mot de passe pour votre compte CivicSignal (%s).

                Pour choisir un nouveau mot de passe, ouvrez le lien suivant :
                %s

                Ce lien est à usage unique et expire dans %d minutes.

                Si vous n'êtes pas à l'origine de cette demande, vous pouvez ignorer cet e-mail en toute sécurité : votre mot de passe actuel reste inchangé.

                Cordialement,
                L'équipe CivicSignal — Casablanca
                """.formatted(safeName, spaceLabel, resetUrl, expiryMinutes);

        String escapedName = HtmlUtils.htmlEscape(safeName);
        String escapedSpace = HtmlUtils.htmlEscape(spaceLabel);
        String escapedUrl = HtmlUtils.htmlEscape(resetUrl);
        String html = """
                <!DOCTYPE html>
                <html lang="fr">
                <head><meta charset="UTF-8"><title>Réinitialisation de mot de passe — CivicSignal</title></head>
                <body style="margin:0;padding:24px;background-color:#f4f7f8;font-family:Inter,'Segoe UI',Arial,sans-serif;color:#172d3f;">
                  <table role="presentation" width="100%%" cellspacing="0" cellpadding="0" style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #dce6ea;border-radius:12px;">
                    <tr>
                      <td style="padding:20px 28px;background-color:#122a3e;border-radius:12px 12px 0 0;color:#ffffff;">
                        <strong style="font-size:18px;letter-spacing:-0.02em;">CivicSignal</strong>
                        <span style="display:block;font-size:12px;color:#b0c7d5;margin-top:4px;">%s · Casablanca</span>
                      </td>
                    </tr>
                    <tr>
                      <td style="padding:28px;line-height:1.6;font-size:15px;">
                        <p style="margin:0 0 16px;">Bonjour%s,</p>
                        <p style="margin:0 0 16px;">Nous avons reçu une demande de réinitialisation du mot de passe associée à votre compte CivicSignal.</p>
                        <p style="margin:24px 0;">
                          <a href="%s" style="display:inline-block;padding:12px 22px;background-color:#087d73;color:#ffffff;text-decoration:none;font-weight:600;border-radius:8px;">Réinitialiser mon mot de passe</a>
                        </p>
                        <p style="margin:0 0 12px;font-size:13px;color:#526777;">Ce lien est à usage unique et expire dans <strong>%d minutes</strong>.</p>
                        <p style="margin:0 0 16px;font-size:13px;color:#526777;">Si le bouton ne fonctionne pas, copiez et collez ce lien dans votre navigateur :<br>
                          <a href="%s" style="color:#087d73;word-break:break-all;">%s</a>
                        </p>
                        <hr style="border:none;border-top:1px solid #dce6ea;margin:20px 0;">
                        <p style="margin:0;font-size:13px;color:#526777;">Si vous n'avez pas demandé cette réinitialisation, vous pouvez ignorer cet e-mail. Votre mot de passe actuel ne sera pas modifié.</p>
                      </td>
                    </tr>
                  </table>
                </body>
                </html>
                """.formatted(escapedSpace, escapedName, escapedUrl, expiryMinutes, escapedUrl, escapedUrl);

        try {
            var message = mail.createMimeMessage();
            var helper = new MimeMessageHelper(message, true, StandardCharsets.UTF_8.name());
            helper.setFrom(from);
            helper.setTo(recipientEmail);
            helper.setSubject(subject);
            helper.setText(plainText, html);
            mail.send(message);
        } catch (MessagingException error) {
            throw new MailSendException("Failed to compose password reset email", error);
        }
    }
}
