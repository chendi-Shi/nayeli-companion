.syntax unified
.cpu cortex-m4
.thumb

.section .isr_vector, "a"
.word 0x20000000
.word reset
.word fault
.word fault
.word fault
.word fault
.word fault
.word 0
.word 0
.word 0
.word 0
.word fault
.word fault
.word 0
.word fault
.word fault

.section .text
.global reset
.thumb_func
reset:
    bl main
    b .

.thumb_func
fault:
    b .
