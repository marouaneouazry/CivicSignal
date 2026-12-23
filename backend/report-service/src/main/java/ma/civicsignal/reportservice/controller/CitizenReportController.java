package ma.civicsignal.reportservice.controller;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.Part;
import jakarta.validation.Valid;
import java.io.IOException;
import java.net.URI;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import ma.civicsignal.reportservice.dto.CitizenReportResponses.Detail;
import ma.civicsignal.reportservice.dto.CitizenReportResponses.ReportPage;
import ma.civicsignal.reportservice.dto.SubmitReport;
import ma.civicsignal.reportservice.entity.Report;
import ma.civicsignal.reportservice.exception.ReportFailure;
import ma.civicsignal.reportservice.service.CitizenReportService;
import org.springframework.http.CacheControl;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RequestPart;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

@RestController
@RequestMapping("/reports")
public class CitizenReportController {
    private final CitizenReportService reports;

    public CitizenReportController(CitizenReportService reports) {
        this.reports = reports;
    }

    @Operation(summary = "Submit a citizen report with one to five photos")
    @PostMapping(consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    ResponseEntity<Detail> submit(@Parameter(hidden = true) JwtAuthenticationToken citizen,
                                  @Valid @RequestPart("report") SubmitReport report,
                                  @RequestPart("photos") List<MultipartFile> photos, HttpServletRequest request)
            throws ServletException, IOException {
        var parts = request.getParts().stream().map(Part::getName).toList();
        if (parts.size() != photos.size() + 1 || parts.stream().filter("report"::equals).count() != 1
                || parts.stream().filter("photos"::equals).count() != photos.size()) {
            throw new ReportFailure(ReportFailure.Reason.INVALID_MULTIPART);
        }
        var result = reports.submit(citizen, report, photos);
        return ResponseEntity.created(URI.create("/api/reports/" + result.id())).cacheControl(CacheControl.noStore())
                .body(result);
    }

    @Operation(summary = "List reports belonging to the authenticated citizen")
    @GetMapping("/my")
    ResponseEntity<ReportPage> list(@Parameter(hidden = true) JwtAuthenticationToken citizen,
                                    @RequestParam(defaultValue = "0") int page,
                                    @RequestParam(defaultValue = "20") int size,
                                    @Parameter(description = "createdAt or updatedAt followed by asc or desc")
                                    @RequestParam(defaultValue = "createdAt,desc") String sort,
                                    @RequestParam(required = false) Report.Status status) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(reports.list(citizen, page, size, sort, status));
    }

    @Operation(summary = "Read the active external AI processing policy mode for submission notices")
    @GetMapping("/ai-processing-policy")
    ResponseEntity<Map<String, Object>> aiProcessingPolicy() {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(reports.aiProcessingPolicy());
    }

    @Operation(summary = "Read an owned report or a report within the authenticated staff member's scope")
    @GetMapping("/{id:[0-9a-fA-F-]{36}}")
    ResponseEntity<Detail> get(@Parameter(hidden = true) JwtAuthenticationToken citizen, @PathVariable UUID id) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(reports.get(citizen, id));
    }
}
