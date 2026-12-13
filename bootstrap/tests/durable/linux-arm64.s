// file_replace_sync_at(name, start, count). The compiler emits the three
// argument loads and final ret. x24 holds the runtime page, +408 the lock.
.text
    sub sp, sp, #448
    cbz x24, .Lunlocked
    ldr x13, [x24, #408]
    cbz x13, .Lunlocked
    mov x3, #4194304
    subs x3, x3, x2
    b.lo .Linvalid
    cmp x1, x3
    b.hi .Linvalid
    mov x4, #0x10000000
    add x4, x4, x1, lsl #3
    stp x4, x2, [sp, #432]
    mov x3, #4194304
    cmp x0, x3
    b.hs .Linvalid
    sub x3, x3, x0
    mov x4, #0x10000000
    add x4, x4, x0, lsl #3
    mov x5, #0
.Lname:
    cmp x5, x3
    b.hs .Linvalid
    ldr x6, [x4, x5, lsl #3]
    cmp x6, #255
    b.hi .Linvalid
    cmp x6, #47
    b.eq .Linvalid
    strb w6, [sp, x5]
    cbz x6, .Lcomponent
    add x5, x5, #1
    cmp x5, #256
    b.lo .Lname
    mov x0, #-36
    b .Lresult
.Lcomponent:
    cbz x5, .Linvalid
    ldrb w6, [sp]
    cmp w6, #46
    b.ne .Lstat
    cmp x5, #1
    b.eq .Linvalid
    cmp x5, #2
    b.ne .Lstat
    ldrb w6, [sp, #1]
    cmp w6, #46
    b.eq .Linvalid
.Lstat:
    mov x1, sp
    add x2, sp, #272
    mov x3, #256                    // AT_SYMLINK_NOFOLLOW
    mov x8, #79                     // newfstatat
.Lstat_retry:
    mov x0, x13
    svc #0
    cmn x0, #4
    b.eq .Lstat_retry
    cmp x0, #0
    b.lt .Lresult
    ldr w4, [sp, #288]
    and w4, w4, #0xf000
    mov w3, #0x8000
    cmp w4, w3
    b.ne .Linvalid
    mov x4, #0x6f2e                 // .oil.tmp
    movk x4, #0x6c69, lsl #16
    movk x4, #0x742e, lsl #32
    movk x4, #0x706d, lsl #48
    str x4, [sp, #256]
    strb wzr, [sp, #264]
    ldr x5, [sp]
    cmp x5, x4
    b.ne .Lcreate
    ldrb w6, [sp, #8]
    cbnz w6, .Lcreate
    mov w7, #50                     // .oil.tm2
    strb w7, [sp, #263]
.Lcreate:
    add x1, sp, #256
    mov x2, #0xc1                   // CLOEXEC | EXCL | CREAT | WRONLY
    movk x2, #8, lsl #16
    mov x3, #384
    mov x8, #56                     // openat
.Lopen:
    mov x0, x13
    svc #0
    cmn x0, #4
    b.eq .Lopen
    cmp x0, #0
    b.lt .Lresult
    ldp x9, x10, [sp, #432]
    mov x12, x0
    sub sp, sp, #4096
.Lpage:
    cbz x10, .Lsync_file
    mov x2, #4096
    cmp x10, x2
    csel x2, x10, x2, lo
    sub x10, x10, x2
    mov x3, #0
.Lpack:
    ldrb w4, [x9], #8
    strb w4, [sp, x3]
    add x3, x3, #1
    cmp x3, x2
    b.lo .Lpack
    mov x1, sp
    mov x8, #64
.Lwrite:
    mov x0, x12
    svc #0
    cmn x0, #4
    b.eq .Lwrite
    cmp x0, #0
    b.lt .Lclose
    b.eq .Leio
    add x1, x1, x0
    subs x2, x2, x0
    b.ne .Lwrite
    b .Lpage
.Leio:
    mov x0, #-5
    b .Lclose
.Lsync_file:
    mov x0, x12
    mov x8, #82                     // fsync on the descriptor that wrote
    svc #0
    cmn x0, #4
    b.eq .Lsync_file
.Lclose:
    mov x9, x0
    add sp, sp, #4096
    mov x0, x12
    mov x8, #57                     // close once, preserve the first error
    svc #0
    cmp x9, #0
    b.lt .Lunlink
    cmp x0, #0
    b.lt .Lfailed
    add x1, sp, #256
    mov x2, x13
    mov x3, sp
    mov x8, #38                     // renameat in the locked directory
.Lrename:
    mov x0, x13
    svc #0
    cmn x0, #4
    b.eq .Lrename
    cmp x0, #0
    b.lt .Lfailed
.Lsync_dir:
    mov x0, x13
    mov x8, #82
    svc #0
    cmn x0, #4
    b.eq .Lsync_dir
    neg x0, x0                      // published, return ok(0) or ok(errno)
    b .Lresult
.Lfailed:
    mov x9, x0
.Lunlink:
    add x1, sp, #256
    mov x2, #0
    mov x8, #35                     // unlinkat only after exclusive creation
.Lunlink_retry:
    mov x0, x13
    svc #0
    cmn x0, #4
    b.eq .Lunlink_retry
    mov x0, x9
    b .Lresult
.Lunlocked:
    mov x0, #-9
    b .Lresult
.Linvalid:
    mov x0, #-22
.Lresult:
    add sp, sp, #448
    cmp x0, #0
    cneg x0, x0, lt
    cset x1, lt
    add x0, x1, x0, lsl #1
