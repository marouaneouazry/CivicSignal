package ma.civicsignal.reportservice.service;

import static ma.civicsignal.reportservice.exception.ReportFailure.Reason.*;

import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.reportservice.entity.Report;
import ma.civicsignal.reportservice.exception.ReportFailure;
import ma.civicsignal.reportservice.repository.ReportRepository;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.stereotype.Service;

@Service
public class StaffReportMap {
    private static final int MAX_CANDIDATES = 1000;
    public static final int MAX_POINTS = 200;
    private final ReportRepository reports;
    private final WorkflowReportAccess workflow;

    public StaffReportMap(ReportRepository reports, WorkflowReportAccess workflow) {
        this.reports = reports;
        this.workflow = workflow;
    }

    public record Query(double west, double south, double east, double north, String categoryCode,
                        Report.Status status, Report.Priority priority, UUID departmentId, LocalDate from, LocalDate to) {}

    public record MapPoint(UUID reportId, double latitude, double longitude, Report.Status status,
                           String categoryCode, Report.Priority priority) {}

    public List<MapPoint> points(JwtAuthenticationToken caller, Query query) {
        if (!WorkflowReportAccess.isStaff(caller)) throw new ReportFailure(FORBIDDEN);
        validate(query);
        var positions = reports.findMapPositions(query.west(), query.south(), query.east(), query.north(),
                query.from() == null ? null : query.from().atStartOfDay().toInstant(ZoneOffset.UTC),
                query.to() == null ? null : query.to().plusDays(1).atStartOfDay().toInstant(ZoneOffset.UTC), MAX_CANDIDATES + 1);
        var grants = workflow.authorizeMap(caller, positions.stream().limit(MAX_CANDIDATES)
                .map(ReportRepository.MapPosition::getReportId).toList(), query.departmentId());
        if (positions.size() > MAX_CANDIDATES) throw new ReportFailure(MAP_VIEW_TOO_WIDE);
        var result = new ArrayList<MapPoint>();
        for (var position : positions) {
            var grant = grants.get(position.getReportId());
            if (grant == null) continue;
            String category = grant.categoryCode() == null ? position.getCategoryCode() : grant.categoryCode();
            if ((query.categoryCode() != null && !query.categoryCode().equals(category))
                    || (query.status() != null && query.status() != grant.status())
                    || (query.priority() != null && query.priority() != grant.priority())) continue;
            result.add(new MapPoint(position.getReportId(), position.getLatitude(), position.getLongitude(),
                    grant.status(), category, grant.priority()));
            if (result.size() == MAX_POINTS) break;
        }
        return result;
    }

    private static void validate(Query q) {
        if (!valid(q.west(), 180) || !valid(q.east(), 180) || !valid(q.south(), 90) || !valid(q.north(), 90)
                || q.west() >= q.east() || q.south() >= q.north()
                || (q.categoryCode() != null && !q.categoryCode().matches("[A-Z][A-Z0-9_]{0,63}"))
                || (q.from() != null && (q.from().getYear() < 1900 || q.from().getYear() > 9999))
                || (q.to() != null && (q.to().getYear() < 1900 || q.to().getYear() > 9999))
                || (q.from() != null && q.to() != null && q.from().isAfter(q.to()))) {
            throw new ReportFailure(INVALID_MAP_QUERY);
        }
        if (q.east() - q.west() > 30 || q.north() - q.south() > 30) throw new ReportFailure(MAP_VIEW_TOO_WIDE);
    }

    private static boolean valid(double value, int bound) {
        return Double.isFinite(value) && Math.abs(value) <= bound;
    }
}
