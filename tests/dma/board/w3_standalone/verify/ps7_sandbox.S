/* Solely for the isolated interpreter experiment. */
.syntax unified
.arm
.cpu cortex-a9
.section .vectors,"ax",%progbits
.global _start
_start:
    b start
.irp n,1,2,3,4,5,6,7
    b exception\n
.endr

.section .text.boot,"ax",%progbits
start:
    cpsid aif
    mov r1, #0x20000
    mcr p15, 0, r1, c12, c0, 0
    isb
    ldr sp, =0x26f00
    ldr r4, =0x27000
    mov r2, #12
1:  ldr r1, [r4], #4
    cmp r1, #0
    bne sandbox_park
    subs r2, r2, #1
    bne 1b
    b sandbox_run

.irp n,1,2,3,4,5,6,7
exception\n:
    mov r2, #\n
    b exception
.endr
exception:
    cpsid aif
    ldr r4, =0x27000
    ldr r1, [r4, #8]
    ldr r3, [r4, #12]
    orrs r1, r1, r3
    bne sandbox_park
    mov r0, #3
    str r0, [r4, #8]
    str r2, [r4, #32]
    dsb sy
    ldr r0, =0x5041524b
    str r0, [r4, #12]
.global sandbox_park
sandbox_park:
    dsb sy
    isb
.global sandbox_stop
sandbox_stop:
    b sandbox_stop
.ltorg
