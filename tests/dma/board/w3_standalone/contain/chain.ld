OUTPUT_ARCH(arm)
ENTRY(_start)
PHDRS { body PT_LOAD FLAGS(5); }
SECTIONS {
  . = 0x20000;
  .image : { KEEP(*(.vectors)) *(.text.start) *(.text*) *(.rodata*) } :body
  ASSERT(. <= 0x2c000, "sandbox program overflows OCM model")
  .unexpected : { *(.data*) *(.bss*) *(COMMON) }
  ASSERT(SIZEOF(.unexpected) == 0, "no implicit writable data")
  /DISCARD/ : { *(.comment .note* .ARM.exidx* .ARM.extab* .eh_frame*) }
}
