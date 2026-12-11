// Absolute timestamps retain filesystem nanoseconds. A floating point UNIX
// time cannot reliably distinguish adjacent values far from the epoch.
static int ofd_time_compare(struct timespec a, struct timespec b) {
    if (a.tv_sec != b.tv_sec)
        return a.tv_sec > b.tv_sec ? 1 : -1;
    return (a.tv_nsec > b.tv_nsec) - (a.tv_nsec < b.tv_nsec);
}

static o_bool ofd_digit(char c) {
    return c >= '0' && c <= '9';
}

static int ofd_pair(const char **p) {
    const char *s = *p;
    if (!ofd_digit(s[0]) || !ofd_digit(s[1]))
        return -1;
    *p = s + 2;
    return (s[0] - '0') * 10 + (s[1] - '0');
}

static int ofd_fraction(const char **p) {
    const char *s = *p;
    if (*s != '.' && *s != ',')
        return 0;
    if (!ofd_digit(*++s))
        return -1;
    int fraction = 0;
    for (int scale = 100000000; scale; scale /= 10)
        if (ofd_digit(*s))
            fraction += (*s++ - '0') * scale;
    if (ofd_digit(*s))
        return -1;
    *p = s;
    return fraction;
}

// The basic (HHMMSS) and extended (HH:MM:SS) forms permit omitted
// trailing components. Zone offsets use the same grammar after their sign.
static o_bool ofd_clock(const char **p, o_bool zone, int *h, int *m, int *s, int *ns) {
    *h = ofd_pair(p);
    *m = *s = *ns = 0;
    if (*h < 0 || *h > (zone ? 25 : 23))
        return 0;
    o_bool colon = **p == ':';
    if (!colon && !ofd_digit(**p))
        return 1;
    *p += colon;
    *m = ofd_pair(p);
    if (*m < 0 || *m > 59)
        return 0;
    if (colon ? **p != ':' : !ofd_digit(**p))
        return 1;
    *p += colon;
    *s = ofd_pair(p);
    if (*s < 0 || *s > (zone ? 59 : 60))
        return 0;
    if (*s == 60)
        *s = 59;
    *ns = ofd_fraction(p);
    return *ns >= 0;
}

static o_bool ofd_calendar(const char *p, struct timespec *cutoff) {
    int century = ofd_pair(&p), year = ofd_pair(&p);
    if (century < 0 || year < 0)
        return 0;
    o_bool dash = *p == '-';
    p += dash;
    int month = ofd_pair(&p);
    if (month < 1 || month > 12 || (dash && *p != '-'))
        return 0;
    p += dash;
    int day = ofd_pair(&p);
    if (day < 1 || day > 31)
        return 0;
    struct tm date = {.tm_year = 100 * century + year - 1900, .tm_mon = month - 1,
                      .tm_mday = day, .tm_isdst = -1};
    int nanos = 0, offset = 0;
    o_bool utc = 0;
    if (*p == 'T' || *p == 't' || *p == ' ') {
        p++;
        if (!ofd_clock(&p, 0, &date.tm_hour, &date.tm_min, &date.tm_sec, &nanos))
            return 0;
        if (*p == 'Z' || *p == 'z') {
            utc = 1;
            p++;
        } else if (*p == '+' || *p == '-') {
            int sign = *p++ == '+' ? 1 : -1;
            int h, m, s, ns;
            if (!ofd_clock(&p, 1, &h, &m, &s, &ns))
                return 0;
            utc = 1;
            // Zone precision is whole seconds, unlike file timestamps.
            offset = sign * (h * 3600 + m * 60 + s + (ns >= 500000000));
            if (offset <= -26 * 3600 || offset >= 26 * 3600)
                return 0;
        }
    }
    // fd accepts a bracketed zone annotation. Its explicit numeric offset
    // (or the current local zone in its absence) determines the instant.
    if (*p == '[') {
        const char *end = strchr(++p, ']');
        if (!end || end == p || (*p == '!' && end == p + 1))
            return 0;
        p = end + 1;
    }
    if (*p)
        return 0;
    // Validate the day before local timezone conversion can normalize a
    // daylight-saving gap, or mktime can silently roll February 30 forward.
    struct tm civil = date;
    time_t seconds = timegm(&civil);
    if (civil.tm_mday != date.tm_mday || civil.tm_mon != date.tm_mon)
        return 0;
    if (!utc)
        seconds = mktime(&date);
    // Leave room for the largest zone offset at the end of year 9999.
    if (seconds - offset > 253402207200LL)
        return 0;
    *cutoff = (struct timespec){seconds - offset, nanos};
    return 1;
}
