/* HC32F4A0PITB: hobby-servo PWM on PB8 (TIMA_4_PWM3).
 * Reset clock is the 8 MHz internal MRC, PCLK0 undivided.
 * Timer A unit 4 divides by 8, so 1 count = 1 us, period = 20 ms.
 */
#include <stdint.h>

#define GPIO_BASE   0x40053800u
#define GPIO_PWPR   (GPIO_BASE + 0x3FCu)
#define GPIO_PFSRB8 (GPIO_BASE + 0x402u + 0x40u * 1u + 0x4u * 8u)

#define FCG_BASE    0x40048000u
#define FCG2        (FCG_BASE + 0x08u)
#define FCG0PC      (FCG_BASE + 0x10u)
#define FCG2_TMRA4  (1u << 23)

#define TMRA4       0x4003AC00u
#define TMRA_PERAR  (TMRA4 + 0x04u)
#define TMRA_CMPAR3 (TMRA4 + 0x48u)
#define TMRA_BCSTRL (TMRA4 + 0x80u)
#define TMRA_PCONR3 (TMRA4 + 0x148u)

#define PERIOD      19999u
#define PULSE_MIN   500u
#define PULSE_MAX   2500u
/* Host writes these. Magic tells a fresh boot from a later button press. */
#define CTRL_MAGIC  (*(volatile uint16_t *)0x1FFE0000u)
#define CTRL_POS    (*(volatile uint16_t *)0x1FFE0002u)
#define CTRL_MODE   (*(volatile uint16_t *)0x1FFE0004u)
#define CTRL_KEY    0xA55Au
#define MODE_HOLD   0u
#define MODE_SWEEP  1u

static inline void reg16(uint32_t a, uint16_t v) { *(volatile uint16_t *)a = v; }
static inline void reg32(uint32_t a, uint32_t v) { *(volatile uint32_t *)a = v; }

static void delay(uint32_t n)
{
    while (n--) {
        __asm volatile("nop");
    }
}

static void servo_init(void)
{
    reg16(GPIO_PWPR, 0xA501u);
    reg16(GPIO_PFSRB8, 4u);
    reg16(GPIO_PWPR, 0xA500u);

    reg32(FCG0PC, 0xA5A50001u);
    reg32(FCG2, (*(volatile uint32_t *)FCG2) & ~FCG2_TMRA4);

    reg16(TMRA_PERAR, PERIOD);
    reg16(TMRA_CMPAR3, 1500u);
    /* OUTEN, high at period, low at compare, hold on start/stop */
    reg16(TMRA_PCONR3, 0x104Au);
    reg16(TMRA_BCSTRL, 0x32u);
    reg16(TMRA_BCSTRL, 0x33u);
}

static void set_us(uint16_t us)
{
    if (us < PULSE_MIN) us = PULSE_MIN;
    if (us > PULSE_MAX) us = PULSE_MAX;
    reg16(TMRA_CMPAR3, us);
}

static void sweep(uint16_t from, uint16_t to)
{
    int32_t p = from;
    int32_t step = (to >= from) ? 50 : -50;

    while ((step > 0 && p < to) || (step < 0 && p > to)) {
        if (CTRL_MODE != MODE_SWEEP) {
            return;
        }
        set_us((uint16_t)p);
        delay(800000u);
        p += step;
    }
    set_us(to);
    delay(2000000u);
}

int main(void)
{
    servo_init();
    if (CTRL_MAGIC != CTRL_KEY) {
        CTRL_POS = 1500u;
        CTRL_MODE = MODE_HOLD;
        CTRL_MAGIC = CTRL_KEY;
    }

    for (;;) {
        if (CTRL_MODE != MODE_SWEEP) {
            set_us(CTRL_POS);
            delay(40000u);
            continue;
        }
        sweep(1000u, 2000u);
        if (CTRL_MODE != MODE_SWEEP) {
            continue;
        }
        sweep(2000u, 1000u);
    }
}
