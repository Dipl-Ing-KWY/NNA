/* Instruction model only. There is deliberately no field image or debug loader. */
.syntax unified
.arm
.cpu cortex-a9
.section .vectors,"ax",%progbits
.global _start
_start:
    b entry
.irp v,1,2,3,4,5,6,7
    b vector\v
.endr

.section .text.start,"ax",%progbits
entry:
    cpsid aif, #0x1f
    mov r7, #0  /* unbanked, fixed by the compiler for this entire image */
    mrc p15, 0, r0, c0, c0, 5
    tst r0, #255
    bne silent
    mrc p15, 0, r0, c1, c0, 0
    movw r1, #0x3005
    movt r1, #0x4200
    tst r0, r1
    bne silent
    mrs r0, cpsr
    and r0, r0, #0x3c0
    cmp r0, #0x1c0
    bne silent
    mov r0, #0x20000
    mcr p15, 0, r0, c12, c0, 0
    isb
    mrc p15, 0, r1, c12, c0, 0
    cmp r1, r0
    bne silent
    ldr sp, =0x2fc00
    b chain
.irp v,1,2,3,4,5,6,7
vector\v:
    mov r0, #\v
    b trap
.endr
trap:
    cpsid aif
    /* The vector is installed after r7 was cleared. A valid-looking old
     * record must never arm it. Disarm before touching memory in the trap. */
    cmp r7, #0xa5
    bne silent
    mov r7, #0
    ldr r1, =0x2d000
    ldr r2, [r1]
    ldr r3, =0x57334331
    cmp r2, r3
    bne silent
    ldr r2, [r1, #12]
    cmp r2, #0
    bne silent
    ldr r2, [r1, #8]
    cmp r2, #1
    blo silent
    cmp r2, #6
    bhi silent
    orr r0, r0, #0x80
    orr r0, r0, r2, lsl #16
    str r0, [r1, #12]
    dsb sy
.global silent
silent:
    b silent

.global tail
tail:
    mcr p15, 0, r0, c7, c5, 0
    mcr p15, 0, r0, c7, c5, 6
    dsb sy
    isb
    mrc p15, 0, r0, c1, c0, 0
    bic r0, r0, #5
    bic r0, r0, #0x1000
    mcr p15, 0, r0, c1, c0, 0
    isb
    bx lr

.global enter_observer
enter_observer:
    mov r7, #0  /* no reporting rights in foreign startup code */
    dsb sy
    isb
    /* Preserve the checked system mode and A/I/F, set only the NZCVQ flags. */
    mov r0, #0x40000000
    msr cpsr_f, r0
    mov pc, #0x08000000
.ltorg
