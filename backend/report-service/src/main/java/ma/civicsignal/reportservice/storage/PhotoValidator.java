package ma.civicsignal.reportservice.storage;

import static ma.civicsignal.reportservice.storage.PhotoStorageException.Reason.*;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.util.Locale;
import java.util.Map;
import javax.imageio.ImageIO;
import javax.imageio.stream.MemoryCacheImageInputStream;
import org.springframework.web.multipart.MultipartFile;

final class PhotoValidator {
    static final int MAX_IMAGE_BYTES = 5 * 1024 * 1024;
    private static final long MAX_PIXELS = 25_000_000;
    private static final Map<String, String> EXTENSIONS = Map.of(
            "image/jpeg", "jpg", "image/png", "png", "image/webp", "webp");

    private PhotoValidator() {
    }

    static ValidatedPhoto validate(MultipartFile photo) {
        if (photo == null || photo.isEmpty()) {
            throw new PhotoStorageException(INVALID_IMAGE, "An image is empty");
        }
        if (photo.getSize() > MAX_IMAGE_BYTES) {
            throw tooLarge();
        }
        String declaredType = photo.getContentType();
        String contentType = declaredType == null ? null : declaredType.strip().toLowerCase(Locale.ROOT);
        String extension = contentType == null ? null : EXTENSIONS.get(contentType);
        if (extension == null) {
            throw new PhotoStorageException(UNSUPPORTED_IMAGE, "Allowed image types are JPEG, PNG and WebP");
        }
        String displayName = displayName(photo.getOriginalFilename(), extension);
        byte[] bytes;
        try (var input = photo.getInputStream()) {
            bytes = input.readNBytes(MAX_IMAGE_BYTES + 1);
        } catch (IOException failure) {
            throw invalidImage();
        }
        if (bytes.length > MAX_IMAGE_BYTES) {
            throw tooLarge();
        }
        requireDecodable(bytes, extension);
        return new ValidatedPhoto(displayName, contentType, extension, bytes);
    }

    private static void requireDecodable(byte[] bytes, String extension) {
        try (var input = new MemoryCacheImageInputStream(new ByteArrayInputStream(bytes))) {
            var readers = ImageIO.getImageReaders(input);
            if (!readers.hasNext()) {
                throw invalidImage();
            }
            var reader = readers.next();
            try {
                String format = reader.getFormatName().toLowerCase(Locale.ROOT);
                if (!format.equals(extension.equals("jpg") ? "jpeg" : extension)) {
                    throw new PhotoStorageException(UNSUPPORTED_IMAGE, "Image data does not match its declared type");
                }
                reader.setInput(input, false, true);
                int width = reader.getWidth(0);
                int height = reader.getHeight(0);
                if (width < 1 || height < 1 || (long) width * height > MAX_PIXELS) {
                    throw invalidImage();
                }
                if (reader.getNumImages(true) != 1) {
                    throw invalidImage();
                }
                reader.addIIOReadWarningListener((source, warning) -> { throw invalidImage(); });
                reader.read(0).flush();
            } finally {
                reader.dispose();
            }
        } catch (PhotoStorageException failure) {
            throw failure;
        } catch (IOException | RuntimeException failure) {
            throw invalidImage();
        }
    }

    private static String displayName(String originalName, String extension) {
        if (originalName == null || originalName.isBlank()) {
            return "photo." + extension;
        }
        String path = originalName.replace('\\', '/');
        String name = path.substring(path.lastIndexOf('/') + 1).strip();
        if (name.isBlank() || name.equals(".") || name.equals("..") || name.length() > 255
                || name.codePoints().anyMatch(Character::isISOControl)) {
            throw new PhotoStorageException(INVALID_FILENAME, "The image filename is invalid");
        }
        return name;
    }

    private static PhotoStorageException invalidImage() {
        return new PhotoStorageException(INVALID_IMAGE, "The image is damaged or unsupported");
    }

    private static PhotoStorageException tooLarge() {
        return new PhotoStorageException(IMAGE_TOO_LARGE, "An image exceeds 5 MiB");
    }

    record ValidatedPhoto(String fileName, String contentType, String extension, byte[] bytes) {
    }
}
