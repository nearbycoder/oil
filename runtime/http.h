// Oil's local HTTP transport. One request per connection, with fixed limits on
// both memory and time. Each peer owns its buffers until the last send.
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <strings.h>
#include <sys/socket.h>
#include <time.h>

enum { O_HTTP_CLIENTS = 64, O_HTTP_HEADERS = 8192, O_HTTP_BODY = 65536 };
typedef struct {
    o_http_response_t (*call)(o_http_request_t);
    o_bool snapshot;
} o_http_handler;

typedef struct {
    unsigned char data[O_HTTP_HEADERS + O_HTTP_BODY];
    size_t used, head, length;
    o_http_request_t req;
    char header[256];
    o_bytes output[2];
    time_t deadline;
} o_http_peer;

static o_bool o_http_token(unsigned char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
           (c && strchr("!#$%&'*+-.^_\x60|~", c));
}

static o_bool o_http_name(o_bytes key, const char *name) {
    return key.n == strlen(name) && !strncasecmp((const char *)key.p, name, key.n);
}

// Take a single CRLF-terminated line. The header scan has already found the
// final CRLF, but reject bare LF and embedded control characters separately.
static o_bool o_http_line(o_bytes *rest, o_bytes *line) {
    const unsigned char *lf = memchr(rest->p, '\n', rest->n);
    if (!lf || lf == rest->p || lf[-1] != '\r')
        return 0;
    *line = (o_bytes){rest->p, lf - rest->p - 1};
    *rest = o_skip(*rest, line->n + 2);
    for (size_t i = 0; i < line->n; ++i) {
        unsigned char c = line->p[i];
        if ((c < 32 && c != '\t') || c == 127)
            return 0;
    }
    return 1;
}

static unsigned o_http_parse(o_http_peer *p) {
    o_bytes rest = {p->data, p->head}, line;
    if (!o_http_line(&rest, &line))
        return 400;
    o_bytes method = o_field(line, O_BYTES(" "), 0);
    o_bytes target = o_field(line, O_BYTES(" "), 1);
    o_bytes version = o_skip(line, method.n + target.n + 2);
    if (!method.n || !o_starts_with(target, O_BYTES("/")))
        return 400;
    for (size_t i = 0; i < method.n; ++i)
        if (!o_http_token(method.p[i]))
            return 400;
    for (size_t i = 0; i < target.n; ++i)
        if (target.p[i] <= ' ' || target.p[i] >= 127 || target.p[i] == '#')
            return 400;
    p->req = o_http_request(method, target, O_BYTES(""));
    o_bool http11 = o_equal(version, O_BYTES("HTTP/1.1"));
    if (!http11 && !o_equal(version, O_BYTES("HTTP/1.0")))
        return 400;

    o_bool host = 0, length = 0;
    while (rest.n) {
        if (!o_http_line(&rest, &line))
            return 400;
        if (!line.n)
            return (rest.n || (http11 && !host)) ? 400 : 0;
        const unsigned char *colon = memchr(line.p, ':', line.n);
        if (!colon || colon == line.p)
            return 400;
        o_bytes key = {line.p, colon - line.p};
        for (size_t i = 0; i < key.n; ++i)
            if (!o_http_token(key.p[i]))
                return 400;
        o_bytes value = o_skip(line, key.n + 1);
        while (value.n && (*value.p == ' ' || *value.p == '\t'))
            value = o_skip(value, 1);
        while (value.n && (value.p[value.n - 1] == ' ' || value.p[value.n - 1] == '\t'))
            --value.n;
        if (o_http_name(key, "Host")) {
            if (host || !value.n)
                return 400;
            for (size_t i = 0; i < value.n; ++i)
                if (value.p[i] <= ' ' || value.p[i] >= 127 || strchr("/\\@,?#", value.p[i]))
                    return 400;
            host = 1;
        } else if (o_http_name(key, "Content-Length")) {
            o_result count = o_parse_u64(value);
            if (length || !count.ok)
                return 400;
            if (count.value > O_HTTP_BODY)
                return 413;
            length = 1;
            p->length = count.value;
        } else if (o_http_name(key, "Transfer-Encoding")) {
            return 400;
        } else if (o_http_name(key, "Expect")) {
            return 417;
        }
    }
    return 400;
}

static const char *o_http_reason(o_num status) {
    switch (status) {
    case 200:
        return "OK";
    case 201:
        return "Created";
    case 202:
        return "Accepted";
    case 204:
        return "No Content";
    case 304:
        return "Not Modified";
    case 400:
        return "Bad Request";
    case 403:
        return "Forbidden";
    case 404:
        return "Not Found";
    case 405:
        return "Method Not Allowed";
    case 409:
        return "Conflict";
    case 413:
        return "Content Too Large";
    case 417:
        return "Expectation Failed";
    case 422:
        return "Unprocessable Content";
    case 431:
        return "Request Header Fields Too Large";
    case 500:
        return "Internal Server Error";
    case 503:
        return "Service Unavailable";
    default:
        return "";
    }
}

static o_bool o_http_reply(o_http_peer *p, o_http_response_t reply, o_bool snapshot) {
    o_bool head = o_equal(p->req.method, O_BYTES("HEAD"));
    o_bool omit = reply.status == 204 || reply.status == 304;
    if (omit || reply.status == 205)
        reply.body.n = 0;
    // Effectful handlers can return a host buffer that the next callback
    // will reuse. Recycle the completed request's body storage before
    // polling another peer. A request slice may overlap the destination.
    if (snapshot && !head && reply.body.n) {
        if (reply.body.n > O_HTTP_BODY) {
            reply = o_http_text(500, O_BYTES("Internal Server Error"));
        } else {
            unsigned char *body = p->data + O_HTTP_HEADERS;
            memmove(body, reply.body.p, reply.body.n);
            reply.body.p = body;
        }
    }
    char length[48] = "";
    if (!omit)
        snprintf(length, sizeof length, "Content-Length: %llu\r\n", reply.body.n);
    int size = snprintf(p->header, sizeof p->header,
                        "HTTP/1.1 %llu %s\r\nConnection: close\r\n"
                        "Content-Type: %s\r\n%s\r\n",
                        reply.status, o_http_reason(reply.status),
                        reply.json ? "application/json" : "text/plain; charset=utf-8", length);
    if (size < 0 || (size_t)size >= sizeof p->header)
        return 0;
    p->output[0] = (o_bytes){(const unsigned char *)p->header, (size_t)size};
    p->output[1] = head ? O_BYTES("") : reply.body;
    return 1;
}

// Read at most one chunk per ready socket. Search only new bytes and the
// three-byte overlap with the previous chunk for the header delimiter.
static o_bool o_http_read(int fd, o_http_peer *p, o_http_handler handle) {
    size_t old = p->used;
    size_t end = p->head ? p->head + p->length : O_HTTP_HEADERS;
    ssize_t n = recv(fd, p->data + old, end - old, 0);
    if (n < 0)
        return errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK;
    if (!n)
        return 0;
    p->used += n;
    if (!p->head) {
        for (size_t i = old > 3 ? old - 3 : 0; i + 4 <= p->used; ++i) {
            if (!memcmp(p->data + i, "\r\n\r\n", 4)) {
                p->head = i + 4;
                break;
            }
        }
        if (!p->head && p->used < O_HTTP_HEADERS)
            return 1;
        unsigned error = p->head ? o_http_parse(p) : 431;
        if (error) {
            const char *message = o_http_reason(error);
            return o_http_reply(
                p, o_http_text(error, (o_bytes){(const unsigned char *)message, strlen(message)}), 0);
        }
    }
    if (p->used < p->head + p->length)
        return 1;
    p->req.body = (o_bytes){p->data + p->head, p->length};
    return o_http_reply(p, handle.call(p->req), handle.snapshot);
}

// Return 1 on completion, 0 while waiting for space, -1 on disconnect.
static int o_http_flush(int fd, o_http_peer *p) {
    for (unsigned i = 0; i < 2; ++i) {
        o_bytes *part = &p->output[i];
        if (!part->n)
            continue;
        ssize_t n = send(fd, part->p, part->n, MSG_NOSIGNAL);
        if (n < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK))
            return 0;
        if (n <= 0)
            return -1;
        *part = o_skip(*part, n);
        if (part->n)
            return 0;
    }
    return 1;
}

static o_bool o_http_nonblocking(int fd) {
    int flags = fcntl(fd, F_GETFL);
    return flags >= 0 && fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0;
}

static volatile sig_atomic_t o_http_stop;
static void o_http_interrupt(int sig) {
    (void)sig;
    o_http_stop = 1;
}

static o_result o_http_loop(int listener, o_http_handler handle, o_http_peer *peers) {
    struct pollfd fds[1 + O_HTTP_CLIENTS];
    for (unsigned i = 0; i <= O_HTTP_CLIENTS; ++i)
        fds[i] = (struct pollfd){.fd = -1};
    fds[0] = (struct pollfd){.fd = listener, .events = POLLIN};
    o_result result = o_ok(0);
    while (!o_http_stop) {
        int ready = poll(fds, O_HTTP_CLIENTS + 1, 250);
        if (ready < 0 && errno == EINTR)
            continue;
        struct timespec now;
        if (ready < 0 || clock_gettime(CLOCK_MONOTONIC, &now) ||
            (fds[0].revents & (POLLERR | POLLHUP | POLLNVAL))) {
            result = o_err(10);
            break;
        }
        unsigned slot = 0;
        for (unsigned i = 1; i <= O_HTTP_CLIENTS; ++i) {
            struct pollfd *s = &fds[i];
            if (s->fd < 0) {
                slot = i;
                continue;
            }
            o_http_peer *p = &peers[i - 1];
            if (now.tv_sec < p->deadline && !(s->revents & (POLLERR | POLLNVAL))) {
                if (!s->revents)
                    continue;
                if (s->events == POLLIN && (s->revents & POLLIN)) {
                    if (o_http_read(s->fd, p, handle)) {
                        if (p->output[0].n)
                            s->events = POLLOUT;
                        continue;
                    }
                } else if (s->events == POLLOUT && (s->revents & POLLOUT)) {
                    int done = o_http_flush(s->fd, p);
                    if (!done)
                        continue;
                    if (done > 0)
                        result.value = o_sat_add(result.value, 1);
                }
            }
            close(s->fd);
            s->fd = -1;
            slot = i;
        }
        // Backpressure comes from the listen queue when all slots are busy.
        fds[0].events = slot ? POLLIN : 0;
        if (!slot || !(fds[0].revents & POLLIN))
            continue;
        int client = accept(listener, NULL, NULL);
        if (client < 0) {
            if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK || errno == ECONNABORTED)
                continue;
            result = o_err(10);
            break;
        }
        if (!o_http_nonblocking(client)) {
            close(client);
            continue;
        }
        fds[slot] = (struct pollfd){.fd = client, .events = POLLIN};
        o_http_peer *p = &peers[slot - 1];
        p->used = p->head = p->length = 0;
        p->req = o_http_request(O_BYTES(""), O_BYTES(""), O_BYTES(""));
        p->output[0] = p->output[1] = O_BYTES("");
        p->deadline = now.tv_sec + 10;
    }
    for (unsigned i = 1; i <= O_HTTP_CLIENTS; ++i)
        if (fds[i].fd >= 0)
            close(fds[i].fd);
    return result;
}

static o_result o_http_serve(o_num port, o_http_handler handle) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0)
        return o_err(8);
    struct sockaddr_in addr = {
        .sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    socklen_t len = sizeof addr;
    o_result result = o_err(9);
    int yes = 1;
    if (setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof yes) || !o_http_nonblocking(fd) ||
        bind(fd, (struct sockaddr *)&addr, len) || listen(fd, O_HTTP_CLIENTS) ||
        getsockname(fd, (struct sockaddr *)&addr, &len))
        goto end;
    o_http_peer *peers = calloc(O_HTTP_CLIENTS, sizeof(*peers));
    if (!peers) {
        result = o_err(7);
        goto end;
    }
    struct sigaction action = {.sa_handler = o_http_interrupt}, old_int, old_term;
    sigemptyset(&action.sa_mask);
    o_http_stop = 0;
    result = o_err(10);
    if (!sigaction(SIGINT, &action, &old_int)) {
        if (!sigaction(SIGTERM, &action, &old_term)) {
            fprintf(stderr, "Oil listening on http://127.0.0.1:%u\n",
                    (unsigned)ntohs(addr.sin_port));
            result = o_http_loop(fd, handle, peers);
            sigaction(SIGTERM, &old_term, NULL);
        }
        sigaction(SIGINT, &old_int, NULL);
    }
    free(peers);
end:
    close(fd);
    return result;
}
