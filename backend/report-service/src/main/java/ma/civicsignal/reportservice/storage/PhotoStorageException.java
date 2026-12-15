package ma.civicsignal.reportservice.storage;

/** Safe storage failure for future API error mapping. */
public final class PhotoStorageException extends RuntimeException {
    public enum Reason {
        INVALID_PHOTO_COUNT, UNSUPPORTED_IMAGE, INVALID_IMAGE, IMAGE_TOO_LARGE, INVALID_FILENAME,
        AUTHENTICATION_REQUIRED, FORBIDDEN, ATTACHMENT_NOT_FOUND, STORAGE_UNAVAILABLE
    }

    private final Reason reason;

    PhotoStorageException(Reason reason, String message) {
        super(message);
        this.reason = reason;
    }

    public Reason getReason() {
        return reason;
    }
}
