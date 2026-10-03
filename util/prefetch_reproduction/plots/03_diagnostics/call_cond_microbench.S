.global _start, first_taken_main, first_taken_c, first_taken_target, no_taken, no_cond, nested_parent, nested_child, parent_taken, child_taken
.text
_start:
    mov $2000, %r12d
.Lloop:
    call first_taken_main
    call no_taken
    call no_cond
    call nested_parent
    call thrash
    dec %r12d
    jne .Lloop
    mov $60, %eax
    xor %edi, %edi
    syscall
.p2align 6
first_taken_main:
    xor %eax, %eax
    test %eax, %eax
    jne .Lunexpected
    test %eax, %eax
    jne .Lunexpected
    test %eax, %eax
first_taken_c:
    je first_taken_target
.Lunexpected:
    ud2
.p2align 6
first_taken_target:
    .rept 100
    add $1, %eax
    .endr
    ret
.p2align 6
no_taken:
    xor %eax, %eax
    test %eax, %eax
    jne .Lunexpected
    test %eax, %eax
    jne .Lunexpected
    ret
.p2align 6
no_cond:
    .rept 50
    nop
    .endr
    ret
.p2align 6
nested_parent:
    call nested_child
    xor %eax, %eax
    test %eax, %eax
    je parent_taken
    ud2
.p2align 6
parent_taken:
    .rept 80
    nop
    .endr
    ret
.p2align 6
nested_child:
    xor %eax, %eax
    test %eax, %eax
    je child_taken
    ud2
.p2align 6
child_taken:
    .rept 80
    nop
    .endr
    ret
.p2align 6
thrash:
    .rept 6000
    nop
    .endr
    ret
