// Borrowed request/response values are pure and available to freestanding code.
// Only the listener requires sockets. A handler's input outlives its response.
typedef struct {
    o_bytes method, target, body;
} o_http_request_t;
typedef struct {
    o_num status;
    o_bool json;
    o_bytes body;
} o_http_response_t;

static inline o_http_request_t o_http_request(o_bytes method, o_bytes target, o_bytes body) {
    return (o_http_request_t){method, target, body};
}
static inline o_bytes o_http_method(o_http_request_t req) { return req.method; }
static inline o_bytes o_http_path(o_http_request_t req) {
    return o_field(req.target, O_BYTES("?"), 0);
}
static inline o_bytes o_http_query(o_http_request_t req) {
    return o_skip(req.target, o_sat_add(o_http_path(req).n, 1));
}
static inline o_bytes o_http_body(o_http_request_t req) { return req.body; }
static inline o_http_response_t o_http_json(o_num status, o_bytes body) {
    return (o_http_response_t){status, 1, body};
}
static inline o_http_response_t o_http_text(o_num status, o_bytes body) {
    return (o_http_response_t){status, 0, body};
}
static inline o_num o_response_status(o_http_response_t reply) { return reply.status; }
static inline o_bytes o_response_body(o_http_response_t reply) { return reply.body; }
