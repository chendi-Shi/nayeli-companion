MEMORY
{
    FLASH (rx) : ORIGIN = 0x00000000, LENGTH = 2048K
    RAM (rwx)  : ORIGIN = 0x1FFE0000, LENGTH = 128K
}

ENTRY(reset)

SECTIONS
{
    .isr_vector : {
        KEEP(*(.isr_vector))
    } > FLASH

    .text : {
        *(.text*)
        *(.rodata*)
    } > FLASH
}
