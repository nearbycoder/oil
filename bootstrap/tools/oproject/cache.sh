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
    permissions=$(stat -f %Lp "$cache_dir")
else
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

# Bind every body to its key, including the separate focused images.
# Even a complete entry copied to another key is a miss.
cache_digest() {
    local key=$1
    shift
    { printf '%s\n' "$key"; cat "$@"; } | "${sha[@]}"
}

cache_read() {
    local cache_file=$cache_dir/$1 body=$2 expected actual
    [[ ! -L $cache_file && ( ! -e $cache_file || -f $cache_file ) ]] || finish 2 'expected a regular cache entry'
    [[ -f $cache_file ]] || return 1
    # Open once. Concurrent writers replace whole files. Only the private
    # copy whose digest we checked may supply JSON or executable bytes.
    {
        IFS= read -r -n 65 expected || return 1
        [[ ${#expected} == 64 ]] || return 1
        cat > "$body" || finish 2 'cannot read cache entry'
    } < "$cache_file" || finish 2 'cannot read cache entry'
    actual=$(cache_digest "$1" "$body") || finish 2 'cannot hash cache entry'
    if [[ $expected != "${actual%% *}" ]]; then
        rm -f -- "$body" || finish 2 'cannot discard damaged entry'
        return 1
    fi
}

cache_publish() {
    local previous=$stage key=$1 digest
    shift
    stage=cache
    digest=$(cache_digest "$key" "$@") || finish 2 'cannot hash compilation'
    pending=$(mktemp "$cache_dir/.pending.XXXXXXXX") || finish 2 'cannot stage cache entry'
    { printf '%s\n' "${digest%% *}" && cat "$@"; } > "$pending" || finish 2 'cannot write cache entry'
    mv -f -- "$pending" "$cache_dir/$key" || finish 2 'cannot publish cache entry'
    pending=
    stage=$previous
}

# Snapshot entries contain the seed's single-line check report and, for
# builds and whole-project test runners, the exact image bytes.
cache_lookup() {
    stage=cache
    # Bash 3.2 on macOS re-parses "$@" inside a local array initializer.
    # Declare separately to preserve each input as one array element.
    local hashes report
    local -a inputs
    inputs=("$tools/oproject"/{oproject,cache.sh} seed opack "$@")
    # Use fixed relative names for all temporary files. Hash each input
    # separately to preserve boundaries, including those of generated files.
    # Share one set of toolchain hashes between the two focused keys.
    if [[ ${suite_args[0]} == focus && -f .focused.oil ]]; then
        runner_hashes=$(cd -- "$tmp" && "${sha[@]}" "${inputs[@]}" project/.focused.oil) ||
            finish 2 'cannot hash focused runner inputs'
        inputs=()
    fi
    inputs+=(snapshot)
    if [[ $cmd == test ]]; then inputs+=(project/.suite.oil); fi
    hashes=$(cd -- "$tmp" && "${sha[@]}" "${inputs[@]}") ||
        finish 2 'cannot hash compiler inputs'
    cache_key=$(printf '%s\n' oproject-v1 "$host" "$target" "$cmd" "$locked" "$runner_hashes" "$hashes" | "${sha[@]}") ||
        finish 2 'cannot compute cache key'
    cache_key=${cache_key%% *}
    cache_hit=false
    if cache_read "$cache_key" "$tmp/body"; then
        IFS= read -r report < "$tmp/body" || return 0
        printf '%s\n' "$report" > "$tmp/check" || finish 2 'cannot restore check report'
        cache_hit=true
    fi
}

cache_store() {
    cache_publish "$cache_key" "$tmp/check" "$@"
}

cache_lookup_runner() {
    stage=cache
    # No project check can come from this key. The sole compiler input
    # for the image is the standalone source produced by the suite helper.
    runner_key=$(printf '%s\n' oproject-focus-v1 "$host" "$target" "$locked" "$runner_hashes" "$manifest_digest" "${sources[@]}" | "${sha[@]}") ||
        finish 2 'cannot compute focused runner key'
    runner_key=${runner_key%% *}
    runner_hit=false
    if cache_read "$runner_key" "$tmp/tests"; then
        chmod +x,go-w "$tmp/tests" || finish 2 'cannot restore focused runner'
        runner_hit=true
    fi
    stage=test-build
}

cache_image() {
    # Create a new inode subject to the caller's umask, as the seed does.
    tail -n +2 "$tmp/body" > "$1" && chmod +x,go-w "$1" || finish 2 'cannot restore cached image'
}
