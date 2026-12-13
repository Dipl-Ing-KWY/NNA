/* CPU0 secure Group 0 handling for the frozen W3D IRQ63 contract. */
typedef unsigned int u32;

extern volatile u32 report[512];

#define GICD_BASE 0xf8f01000u
#define GICC_BASE 0xf8f00100u
#define REG(base, off) (*(volatile u32 *)((base) + (off)))
#define GICD_CTLR       REG(GICD_BASE, 0x000u)
#define GICD_IGROUPR1   REG(GICD_BASE, 0x084u)
#define GICD_ISENABLER1 REG(GICD_BASE, 0x104u)
#define GICD_ICENABLER1 REG(GICD_BASE, 0x184u)
#define GICD_ISPENDR1   REG(GICD_BASE, 0x204u)
#define GICD_ICPENDR1   REG(GICD_BASE, 0x284u)
#define GICD_ISACTIVER1 REG(GICD_BASE, 0x304u)
#define GICD_ICACTIVER1 REG(GICD_BASE, 0x384u)
#define GICD_IPRIORITYR_WORD REG(GICD_BASE, 0x43cu)
#define GICD_ITARGETSR_WORD  REG(GICD_BASE, 0x83cu)
#define GICD_ICFGR3     REG(GICD_BASE, 0xc0cu)
#define GICC_CTLR       REG(GICC_BASE, 0x000u)
#define GICC_PMR        REG(GICC_BASE, 0x004u)
#define GICC_BPR        REG(GICC_BASE, 0x008u)
#define GICC_IAR        REG(GICC_BASE, 0x00cu)
#define GICC_EOIR       REG(GICC_BASE, 0x010u)
#define GICC_RPR        REG(GICC_BASE, 0x014u)
#define GICC_HPPIR      REG(GICC_BASE, 0x018u)
#define GT_LOW          (*(volatile u32 *)0xf8f00200u)

#define SPI63 (1u << 31)
#define GIC_ID_MASK 0x3ffu
#define GIC_CPU_MASK 0x1c00u
#define NO_IRQ 1023u
#define REPORT_GIC 64u
#define JOB0 96u
#define JOB1 128u
#define WAIT_LIMIT 10000000u

enum {
    G_OK = 0,
    G_ERR_STATE = 1,
    G_ERR_DIRTY = 2,
    G_ERR_CONFIG = 3,
    G_ERR_JOB = 4,
    G_ERR_PENDING_TIMEOUT = 5,
    G_ERR_IRQ_TIMEOUT = 6,
    G_ERR_IRQ_COUNT = 7,
    G_ERR_TOKEN = 8,
    G_ERR_FRAME = 9,
    G_ERR_ACTIVE = 10,
    G_ERR_PENDING = 11,
    G_ERR_RESTORE = 12
};

/* report[64..95] snapshot/diagnostic words. */
enum {
    S_MAGIC = 0, S_DIST_CTLR, S_CPU_CTLR, S_PMR, S_BPR, S_GROUP,
    S_ENABLE, S_PENDING, S_ACTIVE, S_PRIORITY, S_TARGET, S_ICFGR3,
    S_HPPIR, S_RPR, S_CPSR, S_JOB, S_ERR, S_STAGE, S_SETUP_DIST,
    S_SETUP_CPU, S_SETUP_PMR, S_SETUP_BPR, S_SETUP_GROUP, S_SETUP_ENABLE,
    S_SETUP_PRIORITY, S_SETUP_TARGET, S_SETUP_ICFGR3, S_SETUP_HPPIR,
    S_RESTORED, S_RESTORE_DIST, S_RESTORE_CPU, S_RESERVED
};

static u32 saved_group, saved_enable, saved_priority, saved_target;
static u32 saved_dist_ctlr, saved_cpu_ctlr, saved_pmr, saved_bpr, saved_icfgr3;
static volatile u32 owned, ready, current_job, first_error, irq_count, irq_token;
static volatile u32 completed_mask;

static u32 g_read_cpsr(void)
{
    u32 value;
    __asm__ volatile("mrs %0, cpsr" : "=r"(value));
    return value;
}

static void g_irq_off(void) { __asm__ volatile("cpsid i" ::: "memory"); }
static void g_irq_on(void) { __asm__ volatile("cpsie i" ::: "memory"); }
static void g_dsb(void) { __asm__ volatile("dsb sy" ::: "memory"); }

static u32 g_reg_byte(u32 word, u32 byte)
{
    return (word >> (byte * 8u)) & 0xffu;
}

static u32 g_replace_byte(u32 old, u32 byte, u32 value)
{
    u32 shift = byte * 8u;
    return (old & ~(0xffu << shift)) | ((value & 0xffu) << shift);
}

static u32 g_fail(u32 error, u32 stage)
{
    g_irq_off();
    if (owned != 0u) {
        GICD_ICENABLER1 = SPI63;
        g_dsb();
    }
    if (first_error == 0u) {
        first_error = error;
        report[REPORT_GIC + S_ERR] = error;
        report[REPORT_GIC + S_STAGE] = stage;
        if (current_job < 2u) {
            u32 base = current_job == 0u ? JOB0 : JOB1;
            report[base + 15u] = error;
        }
    }
    return error;
}

static u32 g_bit(u32 value) { return (value & SPI63) != 0u; }
static u32 g_hppir(void) { return GICC_HPPIR & GIC_ID_MASK; }

static void g_snapshot(void)
{
    report[REPORT_GIC + S_GROUP] = GICD_IGROUPR1 & SPI63;
    report[REPORT_GIC + S_ENABLE] = GICD_ISENABLER1 & SPI63;
    report[REPORT_GIC + S_PENDING] = GICD_ISPENDR1 & SPI63;
    report[REPORT_GIC + S_ACTIVE] = GICD_ISACTIVER1 & SPI63;
    report[REPORT_GIC + S_PRIORITY] = g_reg_byte(GICD_IPRIORITYR_WORD, 3u);
    report[REPORT_GIC + S_TARGET] = g_reg_byte(GICD_ITARGETSR_WORD, 3u);
    report[REPORT_GIC + S_ICFGR3] = GICD_ICFGR3;
    report[REPORT_GIC + S_HPPIR] = g_hppir();
    report[REPORT_GIC + S_RPR] = GICC_RPR;
    report[REPORT_GIC + S_CPSR] = g_read_cpsr();
}

u32 g_setup(void)
{
    u32 cpsr = g_read_cpsr();
    g_irq_off();
    ready = 0u; owned = 0u; current_job = 0xffffffffu; first_error = 0u;
    irq_count = 0u; irq_token = 0u; completed_mask = 0u;
    report[REPORT_GIC + S_MAGIC] = 0x35514749u; /* PSGAP identity */
    report[REPORT_GIC + S_ERR] = 0u;
    report[REPORT_GIC + S_STAGE] = 1u;
    if ((cpsr & 0x1fu) != 0x1fu || ((cpsr >> 7) & 1u) == 0u)
        return g_fail(G_ERR_STATE, 1u);

    saved_dist_ctlr = GICD_CTLR;
    saved_cpu_ctlr = GICC_CTLR;
    saved_pmr = GICC_PMR;
    saved_bpr = GICC_BPR;
    saved_group = GICD_IGROUPR1 & SPI63;
    saved_enable = GICD_ISENABLER1 & SPI63;
    saved_priority = g_reg_byte(GICD_IPRIORITYR_WORD, 3u);
    saved_target = g_reg_byte(GICD_ITARGETSR_WORD, 3u);
    saved_icfgr3 = GICD_ICFGR3;
    report[REPORT_GIC + S_DIST_CTLR] = saved_dist_ctlr;
    report[REPORT_GIC + S_CPU_CTLR] = saved_cpu_ctlr;
    report[REPORT_GIC + S_PMR] = saved_pmr;
    report[REPORT_GIC + S_BPR] = saved_bpr;
    report[REPORT_GIC + S_SETUP_DIST] = saved_dist_ctlr;
    report[REPORT_GIC + S_SETUP_CPU] = saved_cpu_ctlr;
    report[REPORT_GIC + S_SETUP_PMR] = saved_pmr;
    report[REPORT_GIC + S_SETUP_BPR] = saved_bpr;
    report[REPORT_GIC + S_SETUP_GROUP] = saved_group;
    report[REPORT_GIC + S_SETUP_ENABLE] = saved_enable;
    report[REPORT_GIC + S_SETUP_PRIORITY] = saved_priority;
    report[REPORT_GIC + S_SETUP_TARGET] = saved_target;
    report[REPORT_GIC + S_SETUP_ICFGR3] = GICD_ICFGR3;
    report[REPORT_GIC + S_SETUP_HPPIR] = g_hppir();
    g_snapshot();

    if (g_bit(GICD_ISACTIVER1) || g_bit(GICD_ISPENDR1) || g_bit(GICD_ISENABLER1))
        return g_fail(G_ERR_DIRTY, 3u);

    /* Ownership begins only after a clean inactive SPI63 snapshot. */
    owned = 1u;
    /* Configure only SPI63; never touch another interrupt's bits. */
    GICD_IGROUPR1 &= ~SPI63; /* secure Group 0 */
    GICD_ITARGETSR_WORD = g_replace_byte(GICD_ITARGETSR_WORD, 3u, 1u);
    GICD_IPRIORITYR_WORD = g_replace_byte(GICD_IPRIORITYR_WORD, 3u, 0x80u);
    /* ICFGR3 bit31 selects edge. Preserve every other bit, including RO bit30. */
    GICD_ICFGR3 &= ~0x80000000u;
    GICC_PMR = (GICC_PMR & ~0xffu) | 0xf0u;
    GICD_CTLR = saved_dist_ctlr | 1u;
    GICC_CTLR = saved_cpu_ctlr | 1u;
    g_dsb();
    if (g_bit(GICD_IGROUPR1) || g_reg_byte(GICD_ITARGETSR_WORD, 3u) != 1u ||
        g_reg_byte(GICD_IPRIORITYR_WORD, 3u) != 0x80u ||
        (GICC_PMR & 0xffu) != 0xf0u ||
        (GICD_CTLR & 1u) == 0u || (GICC_CTLR & 1u) == 0u ||
        (GICD_ICFGR3 & 0xc0000000u) != 0x40000000u)
        return g_fail(G_ERR_CONFIG, 6u);
    GICD_ISENABLER1 = SPI63;
    g_dsb();
    if (!g_bit(GICD_ISENABLER1)) return g_fail(G_ERR_CONFIG, 7u);
    ready = 1u;
    report[REPORT_GIC + S_STAGE] = 8u;
    g_snapshot();
    return G_OK;
}

u32 g_arm(u32 job)
{
    u32 base;
    g_irq_off();
    if (ready != 1u || first_error != 0u || job > 1u ||
        ((g_read_cpsr() >> 7) & 1u) == 0u)
        return g_fail(G_ERR_JOB, 10u);
    if ((completed_mask & (1u << job)) != 0u ||
        job != ((completed_mask & 1u) != 0u ? 1u : 0u) ||
        g_bit(GICD_ISACTIVER1) || g_bit(GICD_ISPENDR1) ||
        g_hppir() == 63u)
        return g_fail(G_ERR_DIRTY, 11u);
    base = job == 0u ? JOB0 : JOB1;
    for (u32 i = 0u; i < 32u; ++i) report[base + i] = 0u;
    current_job = job; irq_count = 0u; irq_token = 0u;
    report[base] = 0u;
    report[REPORT_GIC + S_JOB] = job;
    report[REPORT_GIC + S_STAGE] = 12u;
    return G_OK;
}

u32 g_unmask(u32 job)
{
    u32 base;
    g_irq_off();
    if (job > 1u || current_job != job || ready != 1u || first_error != 0u)
        return g_fail(G_ERR_JOB, 20u);
    base = job == 0u ? JOB0 : JOB1;
    if (((g_read_cpsr() >> 7) & 1u) == 0u)
        return g_fail(G_ERR_STATE, 21u);
    /* Both jobs are armed while clean, before either START can be committed. */
    report[base + 10u] = GICD_ISPENDR1 & SPI63;
    report[base + 11u] = g_hppir();
    if (report[base + 10u] != 0u || report[base + 11u] != NO_IRQ ||
        irq_count != 0u || report[base] != 0u)
        return g_fail(G_ERR_DIRTY, 24u);
    report[REPORT_GIC + S_STAGE] = 25u;
    g_dsb();
    g_irq_on();
    return G_OK;
}

u32 g_precommit(u32 job)
{
    u32 base;
    u32 cpsr = g_read_cpsr();
    if (job > 1u || current_job != job || ready != 1u || first_error != 0u)
        return g_fail(G_ERR_JOB, 26u);
    base = job == 0u ? JOB0 : JOB1;
    if (((cpsr >> 7) & 1u) != 0u || irq_count != 0u || report[base] != 0u ||
        (GICD_ISENABLER1 & SPI63) != SPI63 ||
        (GICD_ISACTIVER1 & SPI63) != 0u ||
        (GICD_ISPENDR1 & SPI63) != 0u || g_hppir() != NO_IRQ)
        return g_fail(G_ERR_DIRTY, 27u);
    g_dsb();
    return G_OK;
}
u32 g_wait(u32 job)
{
    u32 base, n;
    if (job > 1u || current_job != job || first_error != 0u)
        return g_fail(G_ERR_JOB, 30u);
    base = job == 0u ? JOB0 : JOB1;
    for (n = 0u; n < WAIT_LIMIT && irq_count == 0u; ++n) { }
    if (n == WAIT_LIMIT) return g_fail(G_ERR_IRQ_TIMEOUT, 31u);
    g_irq_off();
    if (irq_count != 1u || report[base] != 1u)
        return g_fail(G_ERR_IRQ_COUNT, 32u);
    if (report[base + 1u] == 0u ||
        (report[base + 1u] & GIC_ID_MASK) != 63u ||
        (report[base + 1u] & GIC_CPU_MASK) != 0u)
        return g_fail(G_ERR_TOKEN, 33u);
    if ((report[base + 2u] & 0x1fu) != 0x1fu ||
        (report[base + 2u] & 0x80u) != 0u ||
        (report[base + 3u] & 0x1fu) != 0x12u ||
        (report[base + 3u] & 0x80u) == 0u ||
        (report[base + 4u] & 3u) != 0u)
        return g_fail(G_ERR_FRAME, 34u);
    if (report[base + 5u] != SPI63 || report[base + 9u] != 0u)
        return g_fail(G_ERR_ACTIVE, 35u);
    report[REPORT_GIC + S_STAGE] = 36u;
    return G_OK;
}

void on_irq(u32 spsr, u32 cpsr, u32 lr_irq, u32 irq_entry_gt)
{
    u32 have_job = current_job < 2u;
    u32 base = current_job == 0u ? JOB0 : JOB1;
    u32 token;
    u32 iar_gt;
    u32 n;
    token = GICC_IAR; /* The sole IAR read, exactly once per real IRQ. */
    __asm__ volatile("ldr %0, [%1]" : "=r"(iar_gt) : "r"(0xf8f00200u) : "memory");
    n = irq_count + 1u;
    irq_count = n;
    irq_token = token;
    if (have_job != 0u) {
        report[base] = n;
        report[base + 1u] = token;
        report[base + 16u] = irq_entry_gt;
        report[base + 17u] = iar_gt;
        report[base + 2u] = spsr;
        report[base + 3u] = cpsr;
        __asm__ volatile("mrc p15, 0, %0, c0, c0, 5" : "=r"(report[base + 4u]));
        report[base + 5u] = GICD_ISACTIVER1 & SPI63;
        report[base + 6u] = 0u;
        report[base + 7u] = 0u;
        report[base + 8u] = 0u;
        report[base + 9u] = 0u;
        report[base + 12u] = lr_irq;
        report[base + 13u] = GICD_ISACTIVER1 & SPI63;
        report[base + 14u] = g_hppir();
    } else {
        report[REPORT_GIC + S_JOB] = 0xffffffffu;
        report[REPORT_GIC + 29u] = token;
        report[REPORT_GIC + 30u] = cpsr;
        report[REPORT_GIC + 31u] = lr_irq;
    }
    if (have_job == 0u || n != 1u || (token & GIC_ID_MASK) != 63u ||
        (token & GIC_CPU_MASK) != 0u || report[base + 5u] != SPI63 ||
        (cpsr & 0x1fu) != 0x12u || (cpsr & 0x80u) == 0u) {
        if (first_error == 0u) {
            first_error = (have_job == 0u) ? G_ERR_JOB :
                ((token & GIC_ID_MASK) == 63u ? G_ERR_FRAME : G_ERR_TOKEN);
            report[REPORT_GIC + S_ERR] = first_error;
            report[REPORT_GIC + S_STAGE] = 40u;
            if (have_job != 0u) report[base + 15u] = first_error;
        }
        GICD_ICENABLER1 = SPI63;
        g_dsb();
    }
}

u32 g_eoi(u32 job)
{
    u32 base, token;
    g_irq_off();
    if (job > 1u || current_job != job || first_error != 0u)
        return g_fail(G_ERR_JOB, 50u);
    base = job == 0u ? JOB0 : JOB1;
    if (irq_count != 1u || report[base] != 1u || report[base + 9u] != 0u)
        return g_fail(G_ERR_IRQ_COUNT, 51u);
    token = irq_token;
    if ((token & GIC_ID_MASK) != 63u || (token & GIC_CPU_MASK) != 0u)
        return g_fail(G_ERR_TOKEN, 52u);
    if ((GICD_ISACTIVER1 & SPI63) != SPI63)
        return g_fail(G_ERR_ACTIVE, 53u);
    if ((GICD_ISPENDR1 & SPI63) != 0u)
        return g_fail(G_ERR_PENDING, 54u);
    report[base + 13u] = GICD_ISACTIVER1 & SPI63;
    g_dsb();
    GICC_EOIR = token;
    report[base + 6u] = token;
    report[base + 9u] = 1u;
    g_dsb();
    report[base + 7u] = GICD_ISACTIVER1 & SPI63;
    report[base + 8u] = GICD_ISPENDR1 & SPI63;
    report[base + 14u] = g_hppir();
    if (report[base + 7u] != 0u) return g_fail(G_ERR_ACTIVE, 55u);
    if (report[base + 8u] != 0u) return g_fail(G_ERR_PENDING, 56u);
    completed_mask |= 1u << job;
    report[REPORT_GIC + S_STAGE] = 57u;
    return G_OK;
}

u32 g_restore(void)
{
    g_irq_off();
    if (ready != 1u || first_error != 0u) return g_fail(G_ERR_RESTORE, 60u);
    if (irq_count != 0u && irq_count != 1u) return g_fail(G_ERR_IRQ_COUNT, 61u);
    if (g_bit(GICD_ISACTIVER1) || g_bit(GICD_ISPENDR1))
        return g_fail(G_ERR_RESTORE, 62u);
    GICD_ICENABLER1 = SPI63;
    g_dsb();
    if (g_bit(GICD_ISENABLER1)) return g_fail(G_ERR_RESTORE, 63u);
    if (saved_group != 0u) GICD_IGROUPR1 |= SPI63;
    else GICD_IGROUPR1 &= ~SPI63;
    GICD_ITARGETSR_WORD = g_replace_byte(GICD_ITARGETSR_WORD, 3u, saved_target);
    GICD_IPRIORITYR_WORD = g_replace_byte(GICD_IPRIORITYR_WORD, 3u, saved_priority);
    GICD_ICFGR3 = (GICD_ICFGR3 & ~0x80000000u) | (saved_icfgr3 & 0x80000000u);
    if (saved_enable != 0u) GICD_ISENABLER1 = SPI63;
    GICD_CTLR = (GICD_CTLR & ~1u) | (saved_dist_ctlr & 1u);
    GICC_CTLR = (GICC_CTLR & ~1u) | (saved_cpu_ctlr & 1u);
    GICC_PMR = (GICC_PMR & ~0xffu) | (saved_pmr & 0xffu);
    g_dsb();
    /* BPR and every unrelated interrupt field were never rewritten. */
    if ((GICD_IGROUPR1 & SPI63) != saved_group ||
        (GICD_ISENABLER1 & SPI63) != saved_enable ||
        g_reg_byte(GICD_ITARGETSR_WORD, 3u) != saved_target ||
        g_reg_byte(GICD_IPRIORITYR_WORD, 3u) != saved_priority ||
        ((GICD_ICFGR3 ^ saved_icfgr3) & 0x80000000u) != 0u ||
        GICD_CTLR != saved_dist_ctlr || GICC_CTLR != saved_cpu_ctlr ||
        GICC_PMR != saved_pmr || GICC_BPR != saved_bpr)
        return g_fail(G_ERR_RESTORE, 64u);
    ready = 0u;
    report[REPORT_GIC + S_RESTORED] = 1u;
    report[REPORT_GIC + S_RESTORE_DIST] = GICD_CTLR;
    report[REPORT_GIC + S_RESTORE_CPU] = GICC_CTLR;
    report[REPORT_GIC + S_STAGE] = 65u;
    return G_OK;
}
