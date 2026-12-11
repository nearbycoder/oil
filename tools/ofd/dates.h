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

// A relative date is a calendar displacement followed by a clock duration.
// Keep months and days distinct from seconds to preserve month ends and DST.
enum ofd_unit {
    OFD_YEAR, OFD_MONTH, OFD_WEEK, OFD_DAY, OFD_HOUR, OFD_MINUTE,
    OFD_SECOND, OFD_MILLISECOND, OFD_MICROSECOND, OFD_NANOSECOND, OFD_NO_UNIT
};

static int ofd_span_unit(const char **pos, o_bool iso, o_bool clock) {
    const char *p = *pos;
    if (iso) {
        const char *keys = clock ? "HMS" : "YMWD";
        const char *key = *p ? strchr(keys, *p >= 'a' && *p <= 'z' ? *p - 32 : *p) : NULL;
        if (!key)
            return OFD_NO_UNIT;
        *pos = p + 1;
        return (clock ? OFD_HOUR : OFD_YEAR) + (key - keys);
    }
    static const char *const aliases[] = {
        "y yr yrs year years", "mo mos month months", "w wk wks week weeks",
        "d day days", "h hr hrs hour hours", "m min mins minute minutes",
        "s sec secs second seconds", "ms msec msecs milli millis millisecond milliseconds",
        "us usec usecs µs µsec µsecs micro micros microsecond microseconds",
        "ns nsec nsecs nano nanos nanosecond nanoseconds",
    };
    p += strspn(p, " \t\n\r\f");
    size_t n = strcspn(p, " \t\n\r\f,0123456789");
    for (int i = OFD_YEAR; i < OFD_NO_UNIT; i++) {
        const char *name = aliases[i];
        while (*name) {
            size_t len = strcspn(name, " ");
            if (len == n && !memcmp(name, p, n)) {
                *pos = p + n;
                return i;
            }
            name += len + (name[len] != 0);
        }
    }
    return OFD_NO_UNIT;
}

static int64_t ofd_span_number(const char **pos) {
    const char *p = *pos;
    if (!ofd_digit(*p))
        return -1;
    int64_t amount = 0;
    while (ofd_digit(*p)) {
        int digit = *p++ - '0';
        if (amount > (INT64_MAX - digit) / 10)
            return -1;
        amount = amount * 10 + digit;
    }
    *pos = p;
    return amount;
}

static o_bool ofd_duration(const char *p, struct timespec *cutoff) {
    o_bool signed_span = *p == '-' || *p == '+';
    int direction = *p == '-' ? 1 : -1;
    p += signed_span;
    o_bool iso = *p == 'p' || *p == 'P', clock = 0;
    p += iso;
    int last = -1;
    int64_t amount[OFD_NO_UNIT] = {0};
    int fraction = 0;
    while (*p) {
        if (iso && !clock && (*p == 'T' || *p == 't')) {
            clock = 1;
            p++;
        }
        int64_t value = ofd_span_number(&p);
        if (value < 0)
            return 0;
        o_bool hhmmss = !iso && *p == ':';
        if (hhmmss) {
            if (last >= OFD_HOUR)
                return 0;
            amount[OFD_HOUR] = value;
            p++;
            amount[OFD_MINUTE] = ofd_span_number(&p);
            if (amount[OFD_MINUTE] < 0 || *p++ != ':')
                return 0;
            value = ofd_span_number(&p);
            if (value < 0)
                return 0;
        }
        o_bool decimal = *p == '.' || *p == ',';
        fraction = ofd_fraction(&p);
        int unit = hhmmss ? OFD_SECOND : ofd_span_unit(&p, iso, clock);
        if (unit <= last || unit == OFD_NO_UNIT || fraction < 0 ||
            (decimal && (unit < OFD_HOUR || unit == OFD_NANOSECOND)))
            return 0;
        last = unit;
        amount[unit] = value;
        if (!iso) {
            o_bool comma = *p == ',';
            p += comma;
            size_t spaces = strspn(p, " \t\n\r\f");
            p += spaces;
            if (comma && (!spaces || !ofd_digit(*p)))
                return 0;
            if (!signed_span && spaces && !strcmp(p, "ago")) {
                direction = 1;
                break;
            }
        }
        if ((decimal || hhmmss) && *p)
            return 0;
    }
    // Bound the calendar arithmetic to the representable civil year range
    // before narrowing to struct tm fields.
    if (last < 0 || amount[OFD_YEAR] > 19998 || amount[OFD_MONTH] > 240000 ||
        amount[OFD_WEEK] > 1050000 || amount[OFD_DAY] > 7400000)
        return 0;
    struct timespec now;
    if (clock_gettime(CLOCK_REALTIME, &now))
        return 0;
    int months = direction * (12 * amount[OFD_YEAR] + amount[OFD_MONTH]);
    int days = direction * (7 * amount[OFD_WEEK] + amount[OFD_DAY]);
    if (months || days) {
        struct tm civil;
        if (!localtime_r(&now.tv_sec, &civil))
            return 0;
        if (months) {
            // Normalize day zero of the following month to the last day
            // of the requested month, then clamp the original day to it.
            int day = civil.tm_mday;
            civil.tm_mon += months + 1;
            civil.tm_mday = 0;
            timegm(&civil);
            if (civil.tm_mday > day)
                civil.tm_mday = day;
        }
        civil.tm_mday += days;
        civil.tm_isdst = -1;
        now.tv_sec = mktime(&civil);
    }
    static const int64_t scales[OFD_NO_UNIT] = {
        [OFD_HOUR] = 3600000000000, [OFD_MINUTE] = 60000000000,
        [OFD_SECOND] = 1000000000, [OFD_MILLISECOND] = 1000000,
        [OFD_MICROSECOND] = 1000, [OFD_NANOSECOND] = 1,
    };
    // The full date range exceeds a signed 64-bit count of nanoseconds.
    __int128 nanos = (__int128)fraction * scales[last] / 1000000000;
    for (int i = OFD_HOUR; i < OFD_NO_UNIT; i++)
        nanos += (__int128)amount[i] * scales[i];
    nanos = now.tv_nsec + direction * nanos;
    __int128 seconds = now.tv_sec + nanos / 1000000000;
    long remainder = nanos % 1000000000;
    if (remainder < 0) {
        seconds--;
        remainder += 1000000000;
    }
    if (seconds < -377705023200LL || seconds > 253402207200LL)
        return 0;
    *cutoff = (struct timespec){seconds, remainder};
    return 1;
}
