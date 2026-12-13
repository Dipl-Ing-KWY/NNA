OUTPUT_ARCH(arm)
ENTRY(_start)
PHDRS
{
  image PT_LOAD FLAGS(5);
  checksum PT_LOAD FLAGS(4);
  state PT_LOAD FLAGS(6);
  mailbox PT_LOAD FLAGS(6);
}
SECTIONS
{
  . = 0x00020000;
  .vectors : { KEEP(*(.vectors)) } :image
  .text : {
    *(.text.guard) *(.text .text.*) *(.rodata .rodata.*)
    FILL(0x00)
    . = ALIGN(0x1000);
  } :image
  ASSERT(SIZEOF(.vectors) == 32 && . == 0x00021000, "guard code exceeds 4096-byte checksum image")
  . = 0x00021000;
  .checksum : { KEEP(*(.checksum)) } :checksum
  ASSERT(SIZEOF(.checksum) == 4, "checksum word must be 32-bit")
  . = 0x00027000;
  .state : { KEEP(*(.state)) } :state
  ASSERT(SIZEOF(.state) == 32, "state must contain exactly eight LE32 words")
  . = 0x00027100;
  .mailbox : { KEEP(*(.mailbox)) } :mailbox
  ASSERT(SIZEOF(.mailbox) == 4, "mailbox must be one LE32 word")
  ASSERT(ADDR(.state) >= 0x00020000 && ADDR(.mailbox) < 0x00028000,
         "guard load segments must remain in OCM [0x20000,0x28000)")
  /DISCARD/ : { *(.comment .note* .ARM.exidx* .ARM.extab* .eh_frame*) }
}
