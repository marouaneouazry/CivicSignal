package ma.civicsignal.reportservice;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;

import java.lang.reflect.Field;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.reportservice.entity.Attachment;
import ma.civicsignal.reportservice.entity.Category;
import ma.civicsignal.reportservice.entity.Report;
import ma.civicsignal.reportservice.messaging.ReportOutbox;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.databind.json.JsonMapper;

class CitizenCategoryPreservationTest {
    @Test
    void preservesCitizenSelectedCategoryAndEmitsInReportCreatedOutbox() throws Exception {
        var category = new Category("POTHOLE", "Nid-de-poule", true);
        var report = new Report(UUID.randomUUID(), "Nid-de-poule profond", category, 33.5731, -7.5898);
        setField(report, "id", UUID.randomUUID());
        setField(report, "createdAt", Instant.parse("2026-12-22T15:00:00Z"));

        assertEquals("POTHOLE", report.getCitizenCategoryCode());
        assertEquals(Report.CitizenCategoryProvenance.CITIZEN_SUBMITTED, report.getCitizenCategoryProvenance());

        var db = mock(JdbcTemplate.class);
        var mapper = JsonMapper.builder().build();
        var outbox = new ReportOutbox(db, mapper);
        var photo = new Attachment(report, "reports/" + report.getId() + "/" + UUID.randomUUID() + ".jpg",
                "photo.jpg", "image/jpeg", 1024L);

        outbox.recordCreated(report, List.of(photo));

        var bodyCaptor = ArgumentCaptor.forClass(String.class);
        verify(db).update(anyString(), any(UUID.class), any(UUID.class), anyString(), bodyCaptor.capture());
        var root = mapper.readTree(bodyCaptor.getValue());
        assertEquals("ReportCreated", root.path("eventType").asText());
        assertEquals("POTHOLE", root.path("data").path("citizenCategoryCode").asText());
    }

    @Test
    void omitsCitizenCategoryCodeWhenCitizenLeftCategoryUnselected() throws Exception {
        var report = new Report(UUID.randomUUID(), "Problème de voirie", null, 33.5731, -7.5898);
        setField(report, "id", UUID.randomUUID());
        setField(report, "createdAt", Instant.parse("2026-12-22T15:00:00Z"));

        assertNull(report.getCitizenCategoryCode());
        assertEquals(Report.CitizenCategoryProvenance.CITIZEN_UNSELECTED, report.getCitizenCategoryProvenance());

        var db = mock(JdbcTemplate.class);
        var mapper = JsonMapper.builder().build();
        var outbox = new ReportOutbox(db, mapper);
        var photo = new Attachment(report, "reports/" + report.getId() + "/" + UUID.randomUUID() + ".jpg",
                "photo.jpg", "image/jpeg", 1024L);

        outbox.recordCreated(report, List.of(photo));

        var bodyCaptor = ArgumentCaptor.forClass(String.class);
        verify(db).update(anyString(), any(UUID.class), any(UUID.class), anyString(), bodyCaptor.capture());
        var root = mapper.readTree(bodyCaptor.getValue());
        assertFalse(root.path("data").has("citizenCategoryCode"));
        assertFalse(root.path("data").has("externalProcessingApproved"));
    }

    @Test
    void emitsAcademicConsentFieldsInReportCreatedOutboxOnlyWhenConsented() throws Exception {
        var category = new Category("POTHOLE", "Nid-de-poule", true);
        var report = new Report(UUID.randomUUID(), "Test académique non sensible", category, 33.5731, -7.5898,
                true, "ACADEMIC_TEST_PARTICIPANT_CONSENT");
        setField(report, "id", UUID.randomUUID());
        setField(report, "createdAt", Instant.parse("2026-12-23T15:00:00Z"));

        assertEquals(true, report.isExternalAiConsent());
        assertEquals("ACADEMIC_TEST_PARTICIPANT_CONSENT", report.getExternalAiConsentBasis());

        var db = mock(JdbcTemplate.class);
        var mapper = JsonMapper.builder().build();
        var outbox = new ReportOutbox(db, mapper);
        var photo = new Attachment(report, "reports/" + report.getId() + "/" + UUID.randomUUID() + ".jpg",
                "photo.jpg", "image/jpeg", 1024L);

        outbox.recordCreated(report, List.of(photo));

        var bodyCaptor = ArgumentCaptor.forClass(String.class);
        verify(db).update(anyString(), any(UUID.class), any(UUID.class), anyString(), bodyCaptor.capture());
        var root = mapper.readTree(bodyCaptor.getValue());
        assertEquals(true, root.path("data").path("externalProcessingApproved").asBoolean());
        assertEquals("ACADEMIC_TEST_PARTICIPANT_CONSENT", root.path("data").path("externalProcessingApprovalBasis").asText());
    }

    private static void setField(Object target, String name, Object value) throws Exception {
        Field f = target.getClass().getDeclaredField(name);
        f.setAccessible(true);
        f.set(target, value);
    }
}
