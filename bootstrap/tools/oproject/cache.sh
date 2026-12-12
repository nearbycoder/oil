# Private local cache. Checksums only protect against accidental damage.
cache_dir=$cache_dir/oproject-v1
cache_ready=false
cache_private() {
    local permissions
    if [[ $host == macos-arm64 ]]; then
        permissions=$(stat -f %Lp "$cache_dir")
    else
        permissions=$(stat -c %a "$cache_dir")
    fi
    [[ ! -L $cache_dir && -O $cache_dir && $permissions == 700 ]]
}

cache_setup() {
    local parent
    stage=cache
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
    cache_private || finish 2 'expected a private cache directory'
    if [[ $cmd == build && ${output%/*}/ -ef $cache_dir ]]; then
        finish 2 'cannot build into cache storage'
    fi
    cache_ready=true
}

# Builds need only opack. Tests verify the pair together, using their own
# stamp. A build does not depend on the suite tool or its sources.
helper_names=(opack)
helper_stamp=pack-hashes
if [[ $cmd == test ]]; then
    helper_names+=(suite)
    helper_stamp=helpers
fi

# Bind the private copies to the host, pinned seed, drivers and every
# input to the helper builds. Reuse these hashes in the project key.
cache_helper_hashes() {
    local hashes pack=$tools/opack
    local -a sources
    # Follow the same relative paths as build.sh, including when opack
    # itself is a symlink into a separate toolchain.
    sources=("$pack/build.sh" "$pack/../../lib/ascii.oil" "$pack/../../targets/macos/sha256.oil"
             "$pack"/{manifest,order,imports,main}.oil)
    if [[ ! $pack/../../seeds/oil-$host -ef $tools/../seeds/oil-$host ]]; then
        sources+=("$pack/../../seeds/oil-$host")
    fi
    if [[ $cmd == test ]]; then sources+=("${suite_sources[@]}"); fi
    hashes=$(cd -- "$tmp" && "${sha[@]}" "oil-$host" "${helper_names[@]}" "$tools/oproject"/{oproject,cache.sh} \
        "${sources[@]}") || finish 2 'cannot hash project helpers'
    helper_hashes=$host$'\n'$hashes
}

cache_select_helpers() {
    local part
    local -a copies
    stage=cache
    for part in "${helper_names[@]}" "$helper_stamp"; do
        [[ ! -L $cache_dir/$part && ( ! -e $cache_dir/$part || -f $cache_dir/$part ) ]] ||
            finish 2 'expected a regular helper entry'
    done
    [[ -f $cache_dir/$helper_stamp ]] || return 0
    for part in "${helper_names[@]}"; do
        [[ -f $cache_dir/$part ]] || return 0
        copies+=("$cache_dir/$part")
    done
    tools_to_copy+=("${copies[@]}")
}

cache_verify_helpers() {
    cache_helper_hashes
    if [[ -x $tmp/opack && ( $cmd != test || -x $tmp/suite ) && $helper_hashes == "$(<"$cache_dir/$helper_stamp")" ]]; then
        helpers_hit=true
    else
        rm -f -- "$tmp"/{opack,suite} || finish 2 'cannot discard damaged project helpers'
    fi
}

# One private staging directory for all atomic renames in this invocation.
cache_stage() {
    if [[ -z $staging ]]; then
        staging=$(mktemp -d "$cache_dir/.pending.XXXXXXXX") || finish 2 'cannot stage cache entry'
    fi
}

cache_store_helpers() {
    local companion part previous=$stage
    local -a files staged
    # An emulator launcher may need a sibling image. Only persist builds
    # that produced standalone helpers.
    for companion in "$tmp"/{opack,suite}.*; do
        if [[ -e $companion ]]; then return 0; fi
    done
    stage=cache
    # Publish each complete file by rename. A reader that saw files from
    # two different builds will get a mismatch and build fresh helpers.
    cache_stage
    for part in "${helper_names[@]}"; do
        files+=("$tmp/$part")
        staged+=("$staging/$part")
    done
    cp "${files[@]}" "$staging/" || finish 2 'cannot stage project helpers'
    printf '%s\n' "$helper_hashes" > "$staging/$helper_stamp" || finish 2 'cannot write project helper hashes'
    mv -f -- "${staged[@]}" "$staging/$helper_stamp" "$cache_dir/" || finish 2 'cannot publish project helpers'
    stage=$previous
}

# The same compiler options must partition both checks and standalone
# runners. They can produce identical image bytes under different policies.
cache_context=("$host" "$target" "$locked" "${build[@]:1}")

# Bind every body to its key, including the separate runner images.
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
    cache_stage
    local pending=$staging/$key
    # Stage exactly the bytes covered by the digest. Both the key and its
    # replacement are 64 hex digits. Overwrite just that field, without
    # truncating the file or copying the binary image a second time.
    (
        umask 077
        if [[ $# == 1 && $1 == "$tmp/check" ]]; then
            printf '%s\n' "$key" "$(<"$tmp/check")" > "$pending"
        else
            { printf '%s\n' "$key" && exec cat "$@"; } > "$pending"
        fi
    ) || finish 2 'cannot write cache entry'
    if [[ $cmd == build ]]; then
        # Hash the exact output inode too. Only fixed-format names appear
        # in the result, even if a caller path contains newlines.
        digest=$(cd -P -- "$staging" && exec "${sha[@]}" - "$key" < "$publish/image") ||
            finish 2 'cannot hash compilation'
        artifact_sha=${digest%% *}
        [[ $artifact_sha =~ ^[0-9a-f]{64}$ && $digest == *$'\n'* ]] || finish 2 'cannot hash build output'
        digest=${digest#*$'\n'}
    else
        digest=$("${sha[@]}" < "$pending") || finish 2 'cannot hash compilation'
    fi
    digest=${digest%% *}
    [[ $digest =~ ^[0-9a-f]{64}$ ]] && printf '%s' "$digest" 1<> "$pending" ||
        finish 2 'cannot seal cache entry'
    mv -f -- "$pending" "$cache_dir/$key" || finish 2 'cannot publish cache entry'
    stage=$previous
}

cache_build_key() {
    if [[ $helpers_hit == false ]]; then cache_helper_hashes; fi
    # opack ends the private snapshot with an empty path. Unpacking stops
    # there. This text suffix cannot supply a missing NUL, even for an
    # empty final source. Hash the snapshot and its context in one pass.
    printf '%s\n' oproject-v1 "${cache_context[@]}" "$cmd" "$helper_hashes" >> "$tmp/snapshot" ||
        finish 2 'cannot append build cache inputs'
    # Replace the command-substitution shell. With redirected input Bash
    # can otherwise fork another process just to wait for the hash.
    cache_key=$(exec "${sha[@]}" < "$tmp/snapshot") || finish 2 'cannot compute cache key'
}

cache_check_key() {
    local hashes context focused=
    local -a inputs
    # Use fixed relative names for all temporary files. Hash each input
    # separately to preserve boundaries, including those of generated files.
    # Put the two whole-project inputs first. Their names are fixed and
    # contain no newlines, so the runner can use the rest of the same list.
    if [[ $cmd == test ]]; then
        inputs=(snapshot project/.suite.oil entry selection)
        if [[ -f .focused.files ]]; then focused=.focused.files
        elif [[ -f .focused.oil ]]; then focused=.focused.oil
        fi
        if [[ -n $focused ]]; then inputs+=("project/$focused"); fi
    else
        inputs=("$tools/oproject"/{oproject,cache.sh} "oil-$host" opack snapshot)
    fi
    hashes=$(cd -- "$tmp" && "${sha[@]}" "${inputs[@]}") ||
        finish 2 'cannot hash compiler inputs'
    if [[ $cmd == test ]]; then hashes=$hashes$'\n'$helper_hashes; fi
    if [[ -n $focused ]]; then
        runner_hashes=${hashes#*$'\n'}
        runner_hashes=${runner_hashes#*$'\n'}
    fi
    printf -v context '%s\n' oproject-v1 "${cache_context[@]}" "$cmd"
    cache_key=$("${sha[@]}" <<< "$context$hashes") ||
        finish 2 'cannot compute cache key'
}

# Snapshot entries contain the seed's single-line check report and, for
# builds and whole-project test runners, the exact image bytes.
cache_lookup() {
    stage=cache
    local report
    if [[ $cmd == build ]]; then cache_build_key; else cache_check_key; fi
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
    # The runner hashes cover either a single source or NUL-delimited
    # file contents. Pair the latter with the exact ordered paths.
    runner_key=$(printf '%s\n' oproject-runner-v1 "${cache_context[@]}" "$runner_hashes" "$manifest_digest" "${sources[@]}" | "${sha[@]}") ||
        finish 2 'cannot compute test runner key'
    runner_key=${runner_key%% *}
    runner_hit=false
    if cache_read "$runner_key" "$tmp/tests"; then
        chmod +x,go-w "$tmp/tests" || finish 2 'cannot restore test runner'
        runner_hit=true
    fi
    stage=test-build
}

cache_image() {
    # Create a new inode subject to the caller's umask, as the seed does.
    tail -n +2 "$tmp/body" > "$1" && chmod +x,go-w "$1" || finish 2 'cannot restore cached image'
}
