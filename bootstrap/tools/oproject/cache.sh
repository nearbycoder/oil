# Sourced by oproject only after opack has checked the project. This is
# a private local cache. Its checksum only protects against accidental damage.
stage=cache
cache_dir=$cache_dir/oproject-v1
if [[ $cmd == build ]]; then
    if [[ ! -d ${output%/*}/ || -d $output ]]; then
        stage=build
        finish 2 'expected a new output file in an existing directory'
    fi
    # Do not let mkdir -p create the requested output as a directory.
    parent=$cache_dir
    while [[ -n $parent && ! -d $parent ]]; do
        if [[ ${parent##*/} == "${output##*/}" && ${parent%/*}/ -ef ${output%/*}/ ]]; then
            finish 2 'output conflicts with cache directory'
        fi
        parent=${parent%/*}
    done
fi
if [[ ! -d $cache_dir ]]; then
    (umask 077 && mkdir -p -- "$cache_dir") || finish 2 'cannot create cache directory'
fi
if [[ $host == macos-arm64 ]]; then
    sha=(shasum -a 256)
    permissions=$(stat -f %Lp "$cache_dir")
else
    sha=(sha256sum)
    permissions=$(stat -c %a "$cache_dir")
fi
[[ ! -L $cache_dir && -O $cache_dir && $permissions == 700 ]] || finish 2 'expected a private cache directory'
if [[ $cmd == build && ${output%/*}/ -ef $cache_dir ]]; then
    finish 2 'cannot build into cache storage'
fi

# Pin the seed for hashing, suite generation and compilation. The packager
# has already run and contributes its own executable bytes to the key.
cp "$seed" "$tmp/seed" || finish 2 'cannot copy compiler'
seed=$tmp/seed

# Each entry contains a SHA-256 line, the seed's single-line check report
# and (except for check) the exact image bytes. Bind the body to its key so
# even a complete entry copied to another key is a miss.
cache_digest() {
    { printf '%s\n' "$cache_key"; cat "$@"; } | "${sha[@]}"
}

cache_lookup() {
    stage=cache
    local hashes expected actual report
    # Use fixed relative names for all temporary files. Hash each input
    # separately to preserve boundaries, including those of generated files.
    hashes=$(cd -- "$tmp" && "${sha[@]}" "$tools/oproject"/{oproject,cache.sh} seed opack snapshot "$@") ||
        finish 2 'cannot hash compiler inputs'
    cache_key=$(printf '%s\n' oproject-v1 "$host" "$target" "$cmd" "$locked" "$hashes" | "${sha[@]}") ||
        finish 2 'cannot compute cache key'
    cache_key=${cache_key%% *}
    cache_file=$cache_dir/$cache_key
    cache_hit=false
    [[ ! -L $cache_file && ( ! -e $cache_file || -f $cache_file ) ]] || finish 2 'expected a regular cache entry'
    if [[ ! -f $cache_file ]]; then return; fi
    # Open once. Concurrent writers replace whole files. Only the private
    # copy whose digest we checked may supply JSON or executable bytes.
    {
        IFS= read -r -n 65 expected || return 0
        if [[ ${#expected} != 64 ]]; then return; fi
        cat > "$tmp/body" || finish 2 'cannot read cache entry'
    } < "$cache_file" || finish 2 'cannot read cache entry'
    actual=$(cache_digest "$tmp/body") || finish 2 'cannot hash cache entry'
    if [[ $expected != "${actual%% *}" ]]; then return; fi
    IFS= read -r report < "$tmp/body" || return 0
    printf '%s\n' "$report" > "$tmp/check" || finish 2 'cannot restore check report'
    cache_hit=true
}

cache_store() {
    local previous=$stage digest
    stage=cache
    digest=$(cache_digest "$tmp/check" "$@") || finish 2 'cannot hash compilation'
    pending=$(mktemp "$cache_dir/.pending.XXXXXXXX") || finish 2 'cannot stage cache entry'
    { printf '%s\n' "${digest%% *}" && cat "$tmp/check" "$@"; } > "$pending" || finish 2 'cannot write cache entry'
    mv -f -- "$pending" "$cache_file" || finish 2 'cannot publish cache entry'
    pending=
    stage=$previous
}

cache_image() {
    # Create a new inode subject to the caller's umask, as the seed does.
    tail -n +2 "$tmp/body" > "$1" && chmod +x,go-w "$1" || finish 2 'cannot restore cached image'
}
