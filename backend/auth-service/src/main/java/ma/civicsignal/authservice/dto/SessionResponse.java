package ma.civicsignal.authservice.dto;

public record SessionResponse(String accessToken, String tokenType, long expiresIn) {
    @Override
    public String toString() {
        return "SessionResponse[redacted]";
    }
}
