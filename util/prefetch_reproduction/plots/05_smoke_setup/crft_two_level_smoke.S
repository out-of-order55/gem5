/* Nested calls with conflicting I-cache footprints and taken conditionals. */
.section .text
.global _start
_start:
    mov $300, %ebx
1:
    mov %ebx, %edi
    call trigger
    dec %ebx
    jnz 1b
    mov $60, %eax
    xor %edi, %edi
    syscall

.p2align 12
trigger:
    mov $96, %ecx
2:
    imul $3, %edi, %edi
    dec %ecx
    jnz 2b
    mov $function_f, %eax
    mov $function_g, %edx
    test $1, %ebx
    cmovz %edx, %eax
    call *%rax
    ret

.macro function name
.p2align 12
\name:
    xor %eax, %eax
    test %eax, %eax
    jz 4f
4:
    .rept 152
    nop
    .endr
    cmp $150, %ebx
    jb 5f
    xor %eax, %eax
    test %eax, %eax
    jz 3f
    .rept 512
    nop
    .endr
.p2align 6
3:
    .rept 256
    nop
    .endr
5:
    ret
.endm
function function_f
function function_g
.section .note.GNU-stack,"",@progbits
