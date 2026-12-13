OUTPUT_ARCH(arm)
ENTRY(_start)
PHDRS { model PT_LOAD FLAGS(5); }
SECTIONS {
  . = 0x20000;
  .sim : { KEEP(*(.vectors)) *(.text.boot) *(.text*) *(.rodata*) } :model
  ASSERT(SIZEOF(.sim) <= 0x5000, "test image would overlap bounded scratch")
  /DISCARD/ : { *(.comment) *(.note*) *(.ARM.exidx*) *(.ARM.extab*) }
}
