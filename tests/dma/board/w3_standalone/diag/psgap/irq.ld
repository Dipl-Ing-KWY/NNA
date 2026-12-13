OUTPUT_ARCH(arm)
ENTRY(_start)
PHDRS { rx PT_LOAD FLAGS(5); rw PT_LOAD FLAGS(6); log PT_LOAD FLAGS(6); }
SECTIONS
{
  . = 0x09400000;
  .vectors : { KEEP(*(.vectors)) } :rx
  .text : { *(.text.start) *(.text .text.*) } :rx
  .rodata : { *(.rodata .rodata.*) . = ALIGN(16); } :rx
  ASSERT(. < 0x09420000, "code overflow")
  . = 0x09420000;
  .data : { LONG(0); *(.data .data.*) . = ALIGN(8); } :rw
  .bss (NOLOAD) : {
    __bss_start = .;
    *(.bss .bss.* COMMON)
    . = ALIGN(16);
    __bss_end = .;
  } :rw
  .stacks (NOLOAD) : {
    . += 0x400; __und_top = .;
    . += 0x400; __abt_top = .;
    . += 0x400; __fiq_top = .;
    . += 0x400; __irq_top = .;
    . += 0x400; __svc_top = .;
    . += 0x10000; __stack_top = .;
  } :rw
  ASSERT(SIZEOF(.vectors) == 32 && _start == 0x09400000, "invalid vectors")
  ASSERT(. <= 0x09440000, "overlaps report")
  .report 0x09440000 (NOLOAD) : {
    __report = .;
    KEEP(*(.report))
    . = ALIGN(16);
  } :log
  ASSERT(SIZEOF(.report) > 0 && SIZEOF(.report) == 2048, "invalid report")
  /DISCARD/ : { *(.comment .note* .ARM.exidx* .ARM.extab* .eh_frame*) }
}
