// fd -l uses an external long listing command. Format the same columns
// directly, keeping sorting, metadata and allocation off the plain path.
#include <sys/sysmacros.h>

struct ofd_detail {
    char *name, *target, *user, *group;
    const char *name_style, *target_style;
    char size[32];
    struct stat st;
};

static int ofd_detail_compare(const void *a, const void *b) {
    return strcmp(((const ofd_detail *)a)->name, ((const ofd_detail *)b)->name);
}

static void ofd_mode(mode_t mode, char text[11]) {
    text[0] = S_ISDIR(mode) ? 'd' : S_ISLNK(mode) ? 'l' : S_ISFIFO(mode) ? 'p' :
              S_ISSOCK(mode) ? 's' : S_ISBLK(mode) ? 'b' : S_ISCHR(mode) ? 'c' : '-';
    for (int i = 0; i < 9; i++)
        text[i + 1] = mode & (0400 >> i) ? "rwx"[i % 3] : '-';
    if (mode & S_ISUID)
        text[3] = mode & S_IXUSR ? 's' : 'S';
    if (mode & S_ISGID)
        text[6] = mode & S_IXGRP ? 's' : 'S';
    if (mode & S_ISVTX)
        text[9] = mode & S_IXOTH ? 't' : 'T';
    text[10] = 0;
}

// Round up, using one decimal below 10 units. Scaling just the remainder
// avoids overflow and preserves exact boundaries for very large files.
static void ofd_detail_size(ofd_detail *row) {
    const struct stat *st = &row->st;
    if (S_ISBLK(st->st_mode) || S_ISCHR(st->st_mode)) {
        snprintf(row->size, sizeof row->size, "%u, %u", major(st->st_rdev), minor(st->st_rdev));
        return;
    }
    o_num n = st->st_size, unit = 1;
    unsigned power = 0;
    while (n / unit >= 1024) {
        power++;
        unit *= 1024;
    }
    const char *suffix = " KMGTPE";
    o_num whole = n / unit + (n % unit != 0);
    if (!power)
        snprintf(row->size, sizeof row->size, "%llu", n);
    else if (whole == 1024)
        snprintf(row->size, sizeof row->size, "1.0%c", suffix[power + 1]);
    else {
        o_num fraction = (n % unit) * 10;
        o_num tenth = fraction / unit + (fraction % unit != 0);
        if (n / unit < 10 && (n / unit < 9 || tenth < 10))
            snprintf(row->size, sizeof row->size, "%llu.%llu%c", n / unit + tenth / 10,
                     tenth % 10, suffix[power]);
        else
            snprintf(row->size, sizeof row->size, "%llu%c", whole, suffix[power]);
    }
}

static char *ofd_detail_identity(unsigned id, o_bool user) {
    if (user) {
        struct passwd *pw = getpwuid(id);
        if (pw)
            return ofd_join("", pw->pw_name);
    } else {
        struct group *gr = getgrgid(id);
        if (gr)
            return ofd_join("", gr->gr_name);
    }
    char number[32];
    snprintf(number, sizeof number, "%u", id);
    return ofd_join("", number);
}

static char *ofd_readlink(const char *path) {
    // A link can be replaced after lstat, and some filesystems report
    // st_size == 0 even for nonempty targets.
    for (size_t cap = 128; cap <= PTRDIFF_MAX / 2; cap *= 2) {
        char *target = o_resize(NULL, cap + 1);
        ssize_t bytes = readlink(path, target, cap);
        if (bytes >= 0 && (size_t)bytes < cap) {
            target[bytes] = 0;
            return target;
        }
        free(target);
        if (bytes < 0)
            break;
    }
    return NULL;
}

static o_bool ofd_detail_date(struct timespec modified, time_t now, char date[256]) {
    struct tm local;
    if (!localtime_r(&modified.tv_sec, &local))
        return 0;
    const char *style = getenv("TIME_STYLE");
    double age = difftime(now, modified.tv_sec);
    o_bool recent = age >= 0 && age < 31556952.0 / 2;
    const char *fmt;
    if (!style || !strcmp(style, "locale") || !strncmp(style, "posix-", 6))
        fmt = recent ? "%b %e %H:%M" : "%b %e  %Y";
    else if (!strcmp(style, "long-iso"))
        fmt = "%F %R";
    else if (!strcmp(style, "full-iso"))
        fmt = "%F %T.%N %z";
    else if (!strcmp(style, "iso"))
        fmt = recent ? "%m-%d %R" : "%F ";
    else if (*style == '+')
        fmt = style + 1;
    else
        return 0;
    // strftime lacks nanoseconds. Preserve escaped percent signs.
    char format[256];
    size_t used = 0;
    while (*fmt) {
        if (used + 10 >= sizeof format)
            return 0;
        if (fmt[0] == '%' && fmt[1] == 'N') {
            used += snprintf(format + used, 11, "%09ld", modified.tv_nsec);
            fmt += 2;
        } else {
            if (*fmt == '%' && fmt[1] == '%')
                format[used++] = *fmt++;
            format[used++] = *fmt++;
        }
    }
    format[used] = 0;
    *date = 0;
    return !used || strftime(date, 256, format, &local) != 0;
}

static void ofd_detail_color(const char *style, o_bool *first) {
    if (*first) {
        fputs("\033[0m", stdout);
        *first = 0;
    }
    printf("\033[%sm", style);
}

// Keep one row per result, including a link to a name containing a newline.
// Do this after sorting so the byte order still follows the original names.
static void ofd_detail_name(char *name, const char *style, o_bool *first,
                            size_t start, size_t columns) {
    for (char *p = name; *p; p++)
        if (*p == '\n')
            *p = '?';
    o_bool normal = ofd.palette && ofd_styled(INK_NORMAL);
    if (style) {
        if (normal)
            fputs("\033[m", stdout);
        ofd_detail_color(style, first);
    }
    fputs(name, stdout);
    if (normal || style)
        fputs("\033[0m", stdout);
    // Clear the rest of the terminal row after wrapping a colored name.
    if ((normal || style) && *name && start / columns != (start + strlen(name) - 1) / columns)
        fputs("\033[K", stdout);
}

// A link and the text after its arrow may use different colors. Resolve
// metadata relative to the selected link, never to the current directory.
static void ofd_detail_styles(ofd_detail *row, const char *path) {
    ofd_palette *p = ofd.palette;
    struct stat target;
    o_bool inspect = row->target && ((p->link_target && ofd_styled(INK_EXEC)) ||
                                    ofd_styled(INK_ORPHAN) || ofd_styled(INK_MISSING));
    o_bool broken = inspect && stat(path, &target);
    const struct stat *info = inspect && !broken && p->link_target ? &target : &row->st;
    row->name_style = ofd_name_style(row->name, info, broken);
    if (row->target) {
        if (inspect && !broken)
            row->target_style = ofd_name_style(row->target, &target, 0);
        else
            row->target_style = ofd_ink(ofd_styled(INK_MISSING) ? INK_MISSING : INK_ORPHAN);
    }
}

static void ofd_flush_details(void) {
    if (!ofd.count)
        return;
    qsort(ofd.rows, ofd.count, sizeof(*ofd.rows), ofd_detail_compare);
    int links = 0, user = 0, group = 0, size = 0;
    for (size_t i = 0; i < ofd.count; i++) {
        ofd_detail *row = &ofd.rows[i];
        int digits = snprintf(NULL, 0, "%llu", (o_num)row->st.st_nlink);
        if (digits > links)
            links = digits;
        if (strlen(row->user) > (size_t)user)
            user = strlen(row->user);
        if (strlen(row->group) > (size_t)group)
            group = strlen(row->group);
        if (strlen(row->size) > (size_t)size)
            size = strlen(row->size);
    }
    size_t columns = 80;
    const char *width = getenv("COLUMNS");
    if (ofd.palette && width && *width) {
        o_num n = o_decimal_or((o_bytes){(const unsigned char *)width, strlen(width)}, 0);
        if (n && n <= SIZE_MAX)
            columns = n;
    }
    o_bool first = 1;
    time_t now = time(NULL);
    for (size_t i = 0; i < ofd.count; i++) {
        ofd_detail *row = &ofd.rows[i];
        char mode[11], date[256];
        ofd_mode(row->st.st_mode, mode);
        if (!ofd.status && !ofd_detail_date(row->st.st_mtim, now, date))
            ofd_error(1, "invalid time style or modification date");
        if (!ofd.status) {
            if (ofd.palette && ofd_styled(INK_NORMAL))
                ofd_detail_color(ofd.palette->colors[INK_NORMAL], &first);
            printf("%s %*llu %-*s %-*s %*s %s ", mode, links, (o_num)row->st.st_nlink,
                   user, row->user, group, row->group, size, row->size, date);
            size_t start = size + strlen(date) + 2;
            ofd_detail_name(row->name, row->name_style, &first, start, columns);
            if (row->target) {
                fputs(" -> ", stdout);
                start += strlen(row->name) + 4;
                ofd_detail_name(row->target, row->target_style, &first, start, columns);
            }
            putchar('\n');
            if (ferror(stdout))
                ofd_error(1, "stdout write failed");
        }
        free(row->name);
        free(row->target);
        free(row->user);
        free(row->group);
    }
    ofd.count = ofd.used = 0;
}

static void ofd_add_detail(const ofd_scan *scan) {
    const char *path = scan->path.data;
    char *name = ofd_join(scan->display, path + scan->relative);
    if (*name == '-') {
        if (!ofd.implicit) {
            // An explicit option-shaped root is rejected by the native
            // long listing command. Never interpret a pathname as a flag.
            ofd.detail_failed = 1;
            free(name);
            return;
        }
        char *safe = ofd_join(".", name);
        free(name);
        name = safe;
    }
    // Keep metadata tied to the selected file, even if a custom separator
    // would turn its spelling into the path of a different file.
    if (ofd.separator && strcmp(ofd.separator, "/") && strchr(name, '/')) {
        ofd.detail_failed = 1;
        free(name);
        return;
    }
    ofd_detail row = {.name = name};
    if (lstat(path, &row.st) || (S_ISLNK(row.st.st_mode) && !(row.target = ofd_readlink(path)))) {
        ofd_io_error(path);
        ofd.detail_failed = 1;
        free(name);
        return;
    }
    if (ofd.palette)
        ofd_detail_styles(&row, path);
    ofd_detail_size(&row);
    const ofd_detail *prev = ofd.count ? &ofd.rows[ofd.count - 1] : NULL;
    row.user = prev && prev->st.st_uid == row.st.st_uid ? ofd_join("", prev->user)
                                                        : ofd_detail_identity(row.st.st_uid, 1);
    row.group = prev && prev->st.st_gid == row.st.st_gid ? ofd_join("", prev->group)
                                                         : ofd_detail_identity(row.st.st_gid, 0);
    if (ofd.count == ofd.row_cap) {
        if (ofd.row_cap >= PTRDIFF_MAX / sizeof(*ofd.rows) / 2)
            o_fail("too many detail rows");
        ofd.row_cap = ofd.row_cap ? ofd.row_cap * 2 : 32;
        ofd.rows = o_resize(ofd.rows, ofd.row_cap * sizeof(*ofd.rows));
    }
    ofd.rows[ofd.count++] = row;
    // Bound memory for large walks even with no explicit batch size.
    ofd.used += strlen(name) + 1 + sizeof(char *);
    if (ofd.used >= 2 * 1024 * 1024 || ofd.count == ofd.batch_size)
        ofd_flush_details();
}
