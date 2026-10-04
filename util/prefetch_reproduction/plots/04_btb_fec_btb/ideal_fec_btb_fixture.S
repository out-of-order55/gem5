.global _start
.section .text
.balign 64
_start:
    .byte 0x74, 0x0e                 # jz +16
    .byte 0xe8, 0x39, 0, 0, 0       # call +64
    .byte 0xeb, 0x17                 # jmp +32
    .fill 7,1,0x90
    .byte 0x74, 0x0e                 # jz +32
    .fill 14,1,0x90
    .byte 0xc3                       # return: no invented target
    .fill 29,1,0x90
    .byte 0xe9, 0x3d, 0, 0, 0       # five-byte jump straddling +64
    .fill 13,1,0x90
    .byte 0x74, 0x0e                 # mask-line jz +96
    .fill 14,1,0x90
    .byte 0xc3
    .fill 31,1,0x90
    .byte 0xc3                       # unseeded selected line
    .fill 80,1,0x90
