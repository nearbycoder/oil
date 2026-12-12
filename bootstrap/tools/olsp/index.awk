# Adapt the two oindex modules to a recoverable, in-memory parser.
# Omit the CLI path/diagnostic/file routines. error and syntax now latch a
# flag. Each fallible unit function gets a single pass so a failed statement
# can leave it with break. The parser uses one statement per line, ending
# non-final statements (including whole nested blocks) with ';'. Stop at
# those boundaries and on loop back edges. ident and signature_type return
# their token even on failure, which the calling statement then discards.
/^fn / {
    omit = $2 ~ /^(json_emit|json_string|path[_a-z]*|file|fail|input_error|read_input|inputs|error|syntax)\(/
    guarded = !omit && / -> unit needs .*stdout/
    sub(/native, (stdout, args|args, stdout)/, "native")
    print_header = guarded
}
omit { next }
print_header {
    print
    print "    for index_pass in range(1) {"
    print_header = 0
    next
}
guarded && /^}/ {
    print "    }"
    guarded = 0
}
guarded {
    if (/^[ ]*while /) {
        sub(/while /, "while !index_failed() \\&\\& (")
        sub(/ \{/, ") {")
    }
    if (/;$/ && !/^[ ]*\/\//) $0 = $0 " if index_failed() { break };"
    if (sub(/cell\(1\) == 524288/, "cell(1) == TOKEN_LIMIT")) bounded++
}
{ print }
END { if (bounded != 1 || guarded) exit 1 }
