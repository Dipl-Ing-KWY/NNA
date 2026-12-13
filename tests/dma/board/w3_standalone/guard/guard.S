.syntax unified
.cpu cortex-a9
.arm
.section .vectors,"ax",%progbits
.balign 32
.global _start
_start:
    b entry
    b undef_entry
    b svc_entry
    b prefetch_entry
    b data_entry
    b reserved_entry
    b irq_entry
    b fiq_entry

.section .text.guard,"ax",%progbits
entry:
    cpsid aif
    /* No shared state, literal reads or VBAR change before checking this PE.
     * r3 is unbanked for all modes and arms the reporting interval only. */
    mov r3, #0
    mrc p15, 0, r0, c0, c0, 5
    tst r0, #3
    bne reject
    mrc p15, 0, r0, c1, c0, 0
    movw r1, #0x3005
    movt r1, #0x4200    /* TE and EE must both be clear */
    tst r0, r1
    bne reject
    mrs r0, cpsr
    tst r0, #0x200
    bne reject
    mov r0, #0x20000
    mcr p15, 0, r0, c12, c0, 0
    isb
    mrc p15, 0, r0, c12, c0, 0
    cmp r0, #0x20000
    bne reject
    ldr r4, =STATE
    mov r1, r4
    mov r2, #8
0:  ldr r0, [r1], #4
    cmp r0, #0
    bne reject
    subs r2, r2, #1
    bne 0b
    ldr r0, =MAGIC
    str r0, [r4]
    mov r0, #1
    str r0, [r4, #4]
    str r0, [r4, #8]
    mov r0, #0
    str r0, [r4, #12]
    str r0, [r4, #16]
    str r0, [r4, #20]
    dsb sy

    movw r3, #0x91ce
    bl check_cpu
    mov r6, #1
    bl wait_token
    mov r6, #2
    str r6, [r4, #8]
    mov r0, #0
    str r0, [r4, #20]
    dsb sy
    bl check_image
    bl wait_token
    mov r6, #3
    str r6, [r4, #8]
    mov r0, #0
    str r0, [r4, #20]
    dsb sy
    bl check_cpu
    bl wait_token
    bl check_cpu
    mov r0, #4
    b fail

fail_entry:
    mov r0, #5
    b fail

/* r6 is stage; previous token is stage-1 and target is stage. */
wait_token:
    mov r7, #0
    str r6, [r4, #8]
    str r7, [r4, #20]
    dsb sy
1:
    ldr r0, =MAILBOX
    ldr r5, [r0]
    add r7, r7, #1
    str r5, [r4, #16]
    str r7, [r4, #20]
    dsb sy
    cmp r5, r6
    beq 2f
    sub r0, r6, #1
    cmp r5, r0
    bne bad_token
    cmp r7, #4096
    blo 1b
    mov r0, #1
    b fail
2:  bx lr

bad_token:
    mov r0, #2
    b fail

check_image:
    ldr r0, =CHECKSUM
    ldr r8, [r0]
    ldr r9, =0x20000
    ldr r10, =2166136261
    ldr r11, =16777619
    mov r12, #4096
3:
    ldrb r0, [r9], #1
    eor r10, r10, r0
    mul r10, r10, r11
    subs r12, r12, #1
    bne 3b
    cmp r10, r8
    bne bad_image
    bx lr
bad_image:
    mov r0, #6
    b fail

check_cpu:
    mrc p15, 0, r0, c12, c0, 0
    ldr r1, =0x00020000
    cmp r0, r1
    bne fail_entry
    mrc p15, 0, r0, c0, c0, 5
    and r0, r0, #3
    cmp r0, #0
    bne fail_entry
    mrs r0, cpsr
    and r1, r0, #0x1c0
    cmp r1, #0x1c0
    bne fail_entry
    tst r0, #0x220
    bne fail_entry
    mrc p15, 0, r0, c1, c0, 0
    movw r1, #0x3005
    movt r1, #0x4200
    tst r0, r1
    bne fail_entry
    bx lr

fail:
    /* First failure only. Mask again even on a failed CPSR check. */
    cpsid aif
    mov r3, #0
    cmp r0, #3
    moveq r3, r1
    ldr r1, [r4, #28]
    cmp r1, #0
    bne reject
    ldr r1, [r4, #12]
    cmp r1, #0
    bne reject
    ldr r1, [r4, #8]
    mov r2, r1, lsl #16
    orr r2, r2, r0
    str r2, [r4, #12]
    str r3, [r4, #24]
    dsb sy
    b verify_mask
publish:
    str r1, [r4, #28]
    dsb sy
    isb
.global guard_parked
guard_parked:
    b guard_parked

/* This is deliberately a different PC. A stale record or a fault during
 * publication must not look like the new run's verified terminal state. */
reject:
    cpsid aif
    isb
.global guard_rejected
guard_rejected:
    b guard_rejected

undef_entry:    mov r1, #1
                b exception_entry
svc_entry:      mov r1, #2
                b exception_entry
prefetch_entry: mov r1, #3
                b exception_entry
data_entry:     mov r1, #4
                b exception_entry
reserved_entry: mov r1, #5
                b exception_entry
irq_entry:      mov r1, #6
                b exception_entry
fiq_entry:      mov r1, #7
exception_entry:
    cpsid aif
    movw r0, #0x91ce
    cmp r3, r0
    bne reject
    ldr r4, =STATE
    mov r0, #3
    b fail

/* A CPSID instruction does not prove that the current security state
 * permits all three masks to change. Preserve first and withhold commit
 * if readback is incomplete. Never infer a safe park from rejection. */
verify_mask:
    mrs r0, cpsr
    and r0, r0, #0x1c0
    cmp r0, #0x1c0
    bne reject
    ldr r1, =PARKED
    b publish

.section .checksum,"a",%progbits
.balign 4
.global image_checksum
image_checksum:
    .word 0

.section .state,"aw",%progbits
.balign 4
.global guard_state
guard_state:
    .word 0, 0, 0, 0, 0, 0, 0, 0

.section .mailbox,"aw",%progbits
.balign 4
.global guard_mailbox
guard_mailbox:
    .word 0

.equ STATE, 0x27000
.equ MAILBOX, 0x27100
.equ CHECKSUM, 0x21000
.equ MAGIC, 0x57334731
.equ PARKED, 0x5041524b
