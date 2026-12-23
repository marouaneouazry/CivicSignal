package ma.civicsignal.reportservice.controller;

import java.time.LocalDate;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.reportservice.entity.Report;
import ma.civicsignal.reportservice.service.StaffReportMap;
import ma.civicsignal.reportservice.service.StaffReportMap.MapPoint;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class StaffReportMapController {
    private final StaffReportMap map;

    public StaffReportMapController(StaffReportMap map) { this.map = map; }

    @GetMapping("/reports/map")
    public ResponseEntity<List<MapPoint>> points(JwtAuthenticationToken caller,
            @RequestParam double west, @RequestParam double south, @RequestParam double east, @RequestParam double north,
            @RequestParam(required = false) String categoryCode, @RequestParam(required = false) Report.Status status,
            @RequestParam(required = false) Report.Priority priority, @RequestParam(required = false) UUID departmentId,
            @RequestParam(required = false) LocalDate from, @RequestParam(required = false) LocalDate to) {
        var query = new StaffReportMap.Query(west, south, east, north, categoryCode, status, priority, departmentId, from, to);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(map.points(caller, query));
    }
}
