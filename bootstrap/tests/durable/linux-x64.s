# file_replace_sync_at(name, start, count). The compiler emits the three
# argument loads and final ret. rbx holds the runtime page, +408 the lock.
.intel_syntax noprefix
.text
    sub rsp, 448
    test rbx, rbx
    jz .Lunlocked
    cmp qword ptr [rbx+408], 0
    je .Lunlocked
    mov r8d, 4194304
    sub r8, rdx
    jb .Linvalid
    cmp rcx, r8
    ja .Linvalid
    lea r9, [rcx*8+0x10000000]
    mov [rsp+432], r9
    mov [rsp+440], rdx
    cmp rax, 4194304
    jae .Linvalid
    lea rdi, [rax*8+0x10000000]
    xor esi, esi
.Lname:
    cmp rdi, 0x12000000
    jae .Linvalid
    mov r8, [rdi]
    cmp r8, 255
    ja .Linvalid
    cmp r8d, 47
    je .Linvalid
    mov [rsp+rsi], r8b
    test r8d, r8d
    jz .Lcomponent
    add rdi, 8
    inc esi
    cmp esi, 256
    jb .Lname
    mov rax, -36
    jmp .Lresult
.Lcomponent:
    test esi, esi
    jz .Linvalid
    cmp byte ptr [rsp], 46
    jne .Lstat
    cmp esi, 1
    je .Linvalid
    cmp esi, 2
    jne .Lstat
    cmp byte ptr [rsp+1], 46
    je .Linvalid
.Lstat:
    mov rdi, [rbx+408]
    mov rsi, rsp
    lea rdx, [rsp+272]
    mov r10d, 256               # AT_SYMLINK_NOFOLLOW
.Lstat_retry:
    mov eax, 262                # newfstatat
    syscall
    cmp rax, -4
    je .Lstat_retry
    test rax, rax
    js .Lresult
    mov eax, [rsp+296]
    and eax, 0xf000
    cmp eax, 0x8000
    jne .Linvalid
    movabs rax, 0x706d742e6c696f2e      # .oil.tmp
    mov [rsp+256], rax
    mov byte ptr [rsp+264], 0
    cmp qword ptr [rsp], rax
    jne .Lcreate
    cmp byte ptr [rsp+8], 0
    jne .Lcreate
    mov byte ptr [rsp+263], 50          # .oil.tm2
.Lcreate:
    lea rsi, [rsp+256]
    mov edx, 0x800c1            # CLOEXEC | EXCL | CREAT | WRONLY
    mov r10d, 384
.Lopen:
    mov eax, 257                # openat
    syscall
    cmp rax, -4
    je .Lopen
    test rax, rax
    js .Lresult
    mov rdi, rax
    mov r9, [rsp+432]
    mov r8, [rsp+440]
    sub rsp, 4096
.Lpage:
    test r8, r8
    jz .Lsync_file
    mov edx, 4096
    cmp r8, rdx
    cmovb rdx, r8
    sub r8, rdx
    xor ecx, ecx
.Lpack:
    mov al, byte ptr [r9]
    mov [rsp+rcx], al
    add r9, 8
    inc rcx
    cmp rcx, rdx
    jb .Lpack
    mov rsi, rsp
.Lwrite:
    mov eax, 1
    syscall
    cmp rax, -4
    je .Lwrite
    test rax, rax
    js .Lclose
    jz .Leio
    add rsi, rax
    sub rdx, rax
    jnz .Lwrite
    jmp .Lpage
.Leio:
    mov rax, -5
    jmp .Lclose
.Lsync_file:
    mov eax, 74                 # fsync on the descriptor that wrote
    syscall
    cmp rax, -4
    je .Lsync_file
.Lclose:
    mov r8, rax
    add rsp, 4096
    mov eax, 3                  # close once, preserve the first error
    syscall
    test r8, r8
    js .Lunlink
    test rax, rax
    js .Lfailed
    mov rdi, [rbx+408]
    lea rsi, [rsp+256]
    mov rdx, rdi
    mov r10, rsp
.Lrename:
    mov eax, 264                # renameat in the locked directory
    syscall
    cmp rax, -4
    je .Lrename
    test rax, rax
    js .Lfailed
.Lsync_dir:
    mov eax, 74
    syscall
    cmp rax, -4
    je .Lsync_dir
    neg rax                     # published, return ok(0) or ok(errno)
    jmp .Lresult
.Lfailed:
    mov r8, rax
.Lunlink:
    mov rdi, [rbx+408]
    lea rsi, [rsp+256]
    xor edx, edx
.Lunlink_retry:
    mov eax, 263                # unlinkat only after exclusive creation
    syscall
    cmp rax, -4
    je .Lunlink_retry
    mov rax, r8
    jmp .Lresult
.Lunlocked:
    mov rax, -9
    jmp .Lresult
.Linvalid:
    mov rax, -22
.Lresult:
    add rsp, 448
    test rax, rax
    jns .Lok
    neg rax
    lea rax, [rax*2+1]
    ret
.Lok:
    add rax, rax
