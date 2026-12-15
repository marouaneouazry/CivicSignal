package ma.civicsignal.apigateway.config;

import java.util.Map;
import java.util.UUID;
import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.cloud.gateway.filter.GlobalFilter;
import org.springframework.core.Ordered;
import org.springframework.core.io.buffer.DataBuffer;
import org.springframework.core.io.buffer.DataBufferLimitException;
import org.springframework.core.io.buffer.DataBufferUtils;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.server.reactive.ServerHttpRequestDecorator;
import org.springframework.stereotype.Component;
import org.springframework.web.util.pattern.PathPattern;
import org.springframework.web.util.pattern.PathPatternParser;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;
import tools.jackson.databind.json.JsonMapper;

@Component
class ReportUploadSizeFilter implements GlobalFilter, Ordered {
    static final int MAX_BYTES = 26 * 1024 * 1024;
    private static final PathPattern REPORT_SUBMISSION = PathPatternParser.defaultInstance.parse("/api/reports");
    private final JsonMapper json;

    ReportUploadSizeFilter(JsonMapper json) {
        this.json = json;
    }

    @Override
    public int getOrder() {
        return -20;
    }

    @Override
    public Mono<Void> filter(ServerWebExchange exchange, GatewayFilterChain chain) {
        var request = exchange.getRequest();
        if (request.getMethod() != HttpMethod.POST || !REPORT_SUBMISSION.matches(request.getPath().pathWithinApplication())) {
            return chain.filter(exchange);
        }

        long length = request.getHeaders().getContentLength();
        if (length > MAX_BYTES) {
            return reject(exchange);
        }
        if (length >= 0) {
            return chain.filter(exchange);
        }

        // Unknown-length uploads must be measured before forwarding, since a downstream response may already be committed.
        return DataBufferUtils.join(request.getBody(), MAX_BYTES)
                .map(buffer -> {
                    try {
                        byte[] bytes = new byte[buffer.readableByteCount()];
                        buffer.read(bytes);
                        return bytes;
                    } finally {
                        DataBufferUtils.release(buffer);
                    }
                })
                .defaultIfEmpty(new byte[0])
                .onErrorResume(DataBufferLimitException.class, failure -> reject(exchange).then(Mono.empty()))
                .flatMap(bytes -> {
                    var bufferedRequest = new ServerHttpRequestDecorator(request) {
                        @Override
                        public HttpHeaders getHeaders() {
                            var headers = new HttpHeaders();
                            headers.addAll(super.getHeaders());
                            headers.remove(HttpHeaders.TRANSFER_ENCODING);
                            headers.setContentLength(bytes.length);
                            return HttpHeaders.readOnlyHttpHeaders(headers);
                        }

                        @Override
                        public Flux<DataBuffer> getBody() {
                            return Flux.defer(() -> Flux.just(exchange.getResponse().bufferFactory().wrap(bytes)));
                        }
                    };
                    return chain.filter(exchange.mutate().request(bufferedRequest).build());
                });
    }

    private Mono<Void> reject(ServerWebExchange exchange) {
        var response = exchange.getResponse();
        response.setStatusCode(HttpStatus.CONTENT_TOO_LARGE);
        response.getHeaders().setContentType(MediaType.APPLICATION_PROBLEM_JSON);
        response.getHeaders().setCacheControl("no-store");
        return response.writeWith(Mono.fromSupplier(() -> response.bufferFactory().wrap(json.writeValueAsBytes(Map.of(
                "type", "urn:civicsignal:problem:payload_too_large", "title", "Payload Too Large", "status", 413,
                "detail", "The multipart request must be at most 26 MiB", "instance", "/api/reports",
                "code", "PAYLOAD_TOO_LARGE", "traceId", UUID.randomUUID().toString())))));
    }
}
