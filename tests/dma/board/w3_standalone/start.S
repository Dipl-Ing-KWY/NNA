/* RAM CPU0 entry only. FSBL tail must already have cleared M/C/I and V. */
.file "start.S"
.syntax unified
.arm
.section .vectors,"ax",%progbits
.balign 32
.global _start
.type _start,%function
_start:
    b entry
    b undef_entry
    b svc_entry
    b prefetch_entry
    b data_entry
    b reserved_entry
    b irq_entry
    b fiq_entry

.section .text.start,"ax",%progbits
entry:
    /* Only the reviewed SYS/ARM, little-endian, masked CPU0 handoff. */
    mrs r0, cpsr
    ldr r1, =0x400001df
    cmp r0, r1
    bne early_stop
    mrc p15, 0, r1, c0, c0, 5
    tst r1, #0xff
    bne early_stop
    mrc p15, 0, r1, c1, c0, 0
    ldr r2, =0x02003005
    tst r1, r2
    bne early_stop
    ldr r2, =__report
    ldr r3, [r2]
    cmp r3, #0
    bne early_stop
    ldr r3, =0x57335231
    str r3, [r2]
    mov r3, #1
    str r3, [r2, #4]
    dsb sy
    ldr r3, =_start
    mcr p15, 0, r3, c12, c0, 0
    isb
    cps #0x1b
    ldr sp, =__und_top
    cps #0x17
    ldr sp, =__abt_top
    cps #0x11
    ldr sp, =__fiq_top
    cps #0x12
    ldr sp, =__irq_top
    cps #0x13
    ldr sp, =__svc_top
    cps #0x1f
    ldr sp, =__stack_top
    ldr r1, =__bss_start
    ldr r2, =__bss_end
    mov r3, #0
1:  cmp r1, r2
    strlo r3, [r1], #4
    blo 1b
    bl w3_ps_main
    dsb sy
.global w3_stopped
w3_stopped:
    b w3_stopped

/* No stack, IO, EOI, retransmission, return or exception recovery. */
undef_entry:    mov r0, #1
                b trap
svc_entry:      mov r0, #2
                b trap
prefetch_entry: mov r0, #3
                b trap
data_entry:     mov r0, #4
                b trap
reserved_entry: mov r0, #5
                b trap
irq_entry:      mov r0, #6
                b trap
fiq_entry:      mov r0, #7
trap:
    cpsid aif
    ldr r1, =__report
    ldr r2, [r1, #8]
    cmp r2, #0
    bne early_stop
    str r0, [r1, #8]
    str lr, [r1, #12]
    mrs r2, spsr
    str r2, [r1, #16]
    mov r2, #3
    str r2, [r1, #4]
    dsb sy
.global early_stop
early_stop:
    b early_stop
