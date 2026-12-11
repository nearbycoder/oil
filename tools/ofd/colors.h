// Keep all palette parsing, suffix checks and metadata reads out of plain
// listings. Only numeric ANSI SGR attributes from LS_COLORS reach stdout.
enum ofd_ink {
    INK_NORMAL, INK_FILE, INK_DIR, INK_LINK, INK_ORPHAN, INK_PIPE, INK_SOCKET,
    INK_BLOCK, INK_CHAR, INK_EXEC, INK_UID, INK_GID, INK_MULTI, INK_STICKY,
    INK_WRITABLE, INK_BOTH, INK_MISSING, INK_COUNT
};

typedef struct {
    const char *suffix;
    size_t length;
    char style[64];
} ofd_suffix_color;

struct ofd_palette {
    char colors[INK_COUNT][64];
    char *storage;
    ofd_suffix_color *suffixes;
    size_t count, capacity;
    o_bool built_in, link_target, declared[INK_COUNT];
};

static o_bool ofd_sgr_number(const char **pos, unsigned *value) {
    const char *p = *pos;
    *value = 0;
    if (!ofd_digit(*p))
        return 0;
    while (ofd_digit(*p)) {
        *value = *value * 10 + (*p++ - '0');
        if (*value > 255)
            return 0;
    }
    if (*p && (*p++ != ';' || !*p))
        return 0;
    *pos = p;
    return 1;
}

// The terminal renderer emits attributes in numeric order, followed by
// background then foreground. Bright ANSI colors use palette entries 8–15.
static void ofd_parse_style(const char *p, char style[64]) {
    *style = 0;
    // The long listing preserves numeric field spelling and order.
    if (ofd.details) {
        size_t n = strspn(p, "0123456789;");
        if (n < 64 && !p[n])
            memcpy(style, p, n + 1);
        return;
    }
    char colors[2][20] = {{0}};
    unsigned attributes = 0;
    while (*p) {
        unsigned n;
        if (!ofd_sgr_number(&p, &n))
            return;
        if (n == 0)
            attributes = 0;
        else if (n <= 9)
            attributes |= 1u << (n == 6 ? 5 : n);
        else if (n == 22)
            attributes &= ~6u;
        else if (n >= 23 && n <= 29)
            attributes &= ~(1u << (n - 20));
        else if (n == 38 || n == 48) {
            unsigned kind, a, b, c;
            char *dst = colors[n == 38];
            if (!ofd_sgr_number(&p, &kind) || !ofd_sgr_number(&p, &a))
                break;
            if (kind == 5)
                snprintf(dst, 20, "%u;5;%u;", n, a);
            else if (kind == 2 && ofd_sgr_number(&p, &b) && ofd_sgr_number(&p, &c))
                snprintf(dst, 20, "%u;2;%u;%u;%u;", n, a, b, c);
            else
                break;
        } else if (n == 39 || n == 49)
            colors[n == 39][0] = 0;
        else if ((n >= 30 && n <= 37) || (n >= 40 && n <= 47))
            snprintf(colors[n < 40], 20, "%u;", n);
        else if ((n >= 90 && n <= 97) || (n >= 100 && n <= 107))
            snprintf(colors[n < 100], 20, "%u;5;%u;", n < 100 ? 38 : 48, n % 10 + 8);
    }
    char *out = style;
    for (unsigned i = 1; i <= 9; i++)
        if (attributes & (1u << i)) {
            *out++ = '0' + i;
            *out++ = ';';
        }
    out = stpcpy(out, colors[0]);
    out = stpcpy(out, colors[1]);
    if (out > style)
        out[-1] = 0;
}

static void ofd_color_setup(void) {
    const char *disabled = getenv("NO_COLOR");
    o_bool active = ofd.color == OFD_ALWAYS ||
                    (ofd.color == OFD_AUTO && (!disabled || !*disabled) && isatty(STDOUT_FILENO));
    if (ofd.hyperlink_set && ofd.hyperlink == OFD_AUTO && active)
        ofd.hyperlink = OFD_ALWAYS;
    if (!active || ofd.format || ofd.quiet)
        return;
    const char *env = getenv("LS_COLORS");
    if (ofd.details && (!env || !*env)) {
        const char *term = getenv("TERM");
        if (!term || !*term || !strcmp(term, "dumb"))
            return;
        env = "";
    }
    ofd_palette *p = ofd.palette = o_resize(NULL, sizeof(*p));
    *p = (ofd_palette){
        .built_in = !env,
        .colors = {
            [INK_DIR] = "1;34", [INK_LINK] = "1;36", [INK_PIPE] = "33", [INK_SOCKET] = "1;35",
            [INK_BLOCK] = "1;33", [INK_CHAR] = "1;33", [INK_EXEC] = "1;32",
            [INK_UID] = "41;37", [INK_GID] = "43;30", [INK_STICKY] = "44;37",
            [INK_WRITABLE] = "42;34", [INK_BOTH] = "42;30",
        },
    };
    if (ofd.details) {
        *p = (ofd_palette){.colors = {
            [INK_DIR] = "01;34", [INK_LINK] = "01;36", [INK_PIPE] = "33",
            [INK_SOCKET] = "01;35", [INK_BLOCK] = "01;33", [INK_CHAR] = "01;33",
            [INK_EXEC] = "01;32", [INK_UID] = "37;41", [INK_GID] = "30;43",
            [INK_STICKY] = "37;44", [INK_WRITABLE] = "34;42", [INK_BOTH] = "30;42",
        }};
    }
    if (!env)
        env = "di=38;5;81:ln=38;5;203:or=48;5;203;38;5;16:so=48;5;203;38;5;16:"
              "pi=48;5;81;38;5;16:ex=1;38;5;203:st=0:tw=0";
    static const char *const keys[] = {
        "no", "fi", "di", "ln", "or", "pi", "so", "bd", "cd",
        "ex", "su", "sg", "mh", "st", "ow", "tw", "mi",
    };
    char *rest = p->storage = ofd_join("", env);
    while (rest) {
        char *key = strsep(&rest, ":");
        char *value = strchr(key, '=');
        if (!value)
            continue;
        *value++ = 0;
        if (*key == '*') {
            if (p->count == p->capacity) {
                if (p->capacity >= PTRDIFF_MAX / 2 / sizeof(*p->suffixes))
                    o_fail("too many color rules");
                p->capacity = p->capacity ? 2 * p->capacity : 16;
                p->suffixes = o_resize(p->suffixes, p->capacity * sizeof(*p->suffixes));
            }
            ofd_suffix_color *entry = &p->suffixes[p->count++];
            entry->suffix = key + 1;
            entry->length = strlen(key + 1);
            ofd_parse_style(value, entry->style);
        } else {
            for (int i = 0; i < INK_COUNT; i++)
                if (!strcmp(keys[i], key)) {
                    ofd_parse_style(value, p->colors[i]);
                    p->declared[i] = 1;
                    if (i == INK_LINK) {
                        p->link_target = !strcmp(value, "target");
                        p->declared[i] = !p->link_target;
                    }
                    break;
                }
        }
    }
}

static void ofd_color_free(void) {
    if (ofd.palette) {
        free(ofd.palette->storage);
        free(ofd.palette->suffixes);
        free(ofd.palette);
    }
}

static const char *ofd_builtin_suffix(const char *name, size_t n) {
    // Common source, document and archive suffixes in the default palette.
    static const struct { const char *style, *suffixes; } groups[] = {
        {"48;5;186;38;5;16", "readme readme.md readme.txt"},
        {"38;5;249", "license copying"},
        {"38;5;149", "makefile dockerfile .cfg .conf .gitignore .gitconfig .gitmodules .fdignore "
                     ".ignore .ini .json .nix .toml .yaml .yml"},
        {"38;5;243", "~ .bak .class .lock .log .o .pyc .swp .tmp"},
        {"4;38;5;203", ".7z .bz2 .gz .rar .tar .tgz .xz .zip"},
        {"1;38;5;203", ".a .bat .exe .so"},
        {"38;5;208", ".avi .bmp .flac .gif .ico .jpeg .jpg .m4a .mkv .mov .mp3 .mp4 "
                     ".ogg .png .psd .svg .tif .tiff .wav"},
        {"38;5;48", ".bash .c .cc .cpp .css .cxx .dart .diff .ex .fish .fs .go .h .hpp .hs "
                    ".java .js .kt .less .lua .m .patch .php .pl .py .rb .rs .scss .sh .sql "
                    ".swift .t .ts .tsx .vim .zsh"},
        {"38;5;185", ".csv .htm .html .markdown .md .rst .txt"},
        {"38;5;186", ".doc .docx .odt .pdf .ppt .pptx .ps .xls .xlsx"},
    };
    for (size_t i = 0; i < sizeof groups / sizeof *groups; i++) {
        const char *s = groups[i].suffixes;
        while (*s) {
            size_t len = strcspn(s, " ");
            if (n >= len && !strncasecmp(name + n - len, s, len))
                return groups[i].style;
            s += len + (s[len] != 0);
        }
    }
    return "";
}

static o_bool ofd_styled(enum ofd_ink ink) {
    const char *style = ofd.palette->colors[ink];
    return *style && strcmp(style, "0") && strcmp(style, "00");
}

static const char *ofd_ink(enum ofd_ink ink) {
    ofd_palette *p = ofd.palette;
    if (ofd.details)
        return *p->colors[ink] || p->declared[ink] ? p->colors[ink] : NULL;
    if (*p->colors[ink] || (ink == INK_FILE && p->declared[ink]))
        return p->colors[ink];
    return p->colors[INK_NORMAL];
}

static const char *ofd_suffix_style(const char *name) {
    size_t n = strlen(name);
    for (size_t i = 0; !ofd.details && i < n;) {
        unsigned char c = name[i++];
        if (c >= 0x80 && !ofd_multibyte(c, name, n, &i))
            return "";
    }
    ofd_palette *p = ofd.palette;
    if (p->built_in)
        return ofd_builtin_suffix(name, n);
    const ofd_suffix_color *chosen = NULL;
    for (size_t i = p->count; i; i--) {
        const ofd_suffix_color *rule = &p->suffixes[i - 1];
        if (n < rule->length || strcasecmp(name + n - rule->length, rule->suffix))
            continue;
        // Suffixes are caseless unless separately styled case variants
        // appear. Rules with the same spelling use the last declaration.
        if (!chosen) {
            chosen = rule;
            if (!strcmp(name + n - rule->length, rule->suffix))
                break;
        } else if (chosen->length == rule->length && strcmp(chosen->suffix, rule->suffix) &&
                   strcmp(chosen->style, rule->style)) {
            chosen = strcmp(name + n - rule->length, rule->suffix) ? NULL : rule;
            break;
        }
    }
    return chosen && (ofd.details || *chosen->style) ? chosen->style : ofd_ink(INK_FILE);
}

static const char *ofd_name_style(const char *name, const struct stat *st, o_bool broken) {
    const ofd_palette *p = ofd.palette;
    mode_t mode = st->st_mode;
    if (S_ISDIR(mode)) {
        o_bool sticky = mode & S_ISVTX, writable = mode & S_IWOTH;
        if (sticky && writable && ofd_styled(INK_BOTH))
            return p->colors[INK_BOTH];
        if (writable && ofd_styled(INK_WRITABLE))
            return p->colors[INK_WRITABLE];
        if (sticky && ofd_styled(INK_STICKY))
            return p->colors[INK_STICKY];
        return ofd_ink(INK_DIR);
    }
    if (S_ISLNK(mode))
        return ofd_ink(broken && ofd_styled(INK_ORPHAN) ? INK_ORPHAN : INK_LINK);
    if (S_ISFIFO(mode))
        return ofd_ink(INK_PIPE);
    if (S_ISSOCK(mode))
        return ofd_ink(INK_SOCKET);
    if (S_ISBLK(mode))
        return ofd_ink(INK_BLOCK);
    if (S_ISCHR(mode))
        return ofd_ink(INK_CHAR);
    if ((mode & S_ISUID) && ofd_styled(INK_UID))
        return p->colors[INK_UID];
    if ((mode & S_ISGID) && ofd_styled(INK_GID))
        return p->colors[INK_GID];
    if ((mode & 0111) && ofd_styled(INK_EXEC))
        return p->colors[INK_EXEC];
    if (st->st_nlink > 1 && ofd_styled(INK_MULTI))
        return p->colors[INK_MULTI];
    return ofd_suffix_style(name);
}

static void ofd_paint(const char *text, size_t length, const char *style) {
    if (*style)
        printf("\033[%sm", style);
    ofd_write_path(text, length);
    if (*style)
        fputs("\033[0m", stdout);
}

static void ofd_color_path(const char *path, const char *physical, o_bool directory) {
    const char *slash = strrchr(path, '/');
    const char *name = slash ? slash + 1 : path;
    if (slash)
        ofd_paint(path, name - path, ofd_ink(INK_DIR));
    struct stat st = {0}, target;
    o_bool broken = 0;
    if (!lstat(physical, &st) && S_ISLNK(st.st_mode)) {
        broken = stat(physical, &target) != 0;
        if (ofd.follow && !broken)
            st = target;
    }
    ofd_paint(name, strlen(name), ofd_name_style(name, &st, broken));
    if (directory)
        ofd_paint("/", 1, ofd_ink(INK_DIR));
}
