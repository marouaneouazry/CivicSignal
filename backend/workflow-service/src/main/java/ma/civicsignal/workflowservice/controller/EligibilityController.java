package ma.civicsignal.workflowservice.controller;

import java.util.UUID;
import ma.civicsignal.workflowservice.service.EligibilityReservations;
import ma.civicsignal.workflowservice.service.EligibilityReservations.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/internal/auth/eligibility")
@ConditionalOnProperty(name = "civicsignal.eligibility.enabled", havingValue = "true")
public class EligibilityController {
    private final EligibilityReservations reservations;

    public EligibilityController(EligibilityReservations reservations) {
        this.reservations = reservations;
    }

    @PutMapping("/{id}")
    public ResponseEntity<Result> reserve(@PathVariable UUID id, @RequestBody Change change) {
        return response(reservations.reserve(id, change));
    }

    @PutMapping("/{id}/outcome")
    public ResponseEntity<Result> complete(@PathVariable UUID id, @RequestBody Completion completion) {
        return response(reservations.finish(id, completion));
    }

    @GetMapping("/{id}")
    public ResponseEntity<Result> inspect(@PathVariable UUID id) {
        return response(reservations.inspect(id));
    }

    private static ResponseEntity<Result> response(Result state) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(state);
    }
}
