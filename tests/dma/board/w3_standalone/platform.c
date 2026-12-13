/* SPDX-License-Identifier: GPL-2.0
 * Physical ARM image, PS observation only. No routine in this translation
 * unit can submit to PL, configure the GIC, or access an A/B/C page.
 */
#include "matrix.h"
#include "asr_w0_linux_sha256.h"
#include "payload_hashes.h"

typedef struct {
    uint32_t magic, lifecycle, exception, lr, spsr, rc;
    uint32_t verified, invalid_ps, sctlr, entry_cpsr, mpidr, vbar;
    uint32_t nominal_hz, job, report_words, forbidden_calls;
    uint32_t raw[32];
    w3_matrix_report job_report;
} observation;

__attribute__((section(".report"),used)) observation record;
_Static_assert(offsetof(observation, job_report) == 192, "report ABI");
_Static_assert(sizeof(observation) <= 4096, "report range");
extern const uint32_t selected_job;

/* The witnessed FSBL PS values and masks are checked independently by the
 * host before download. This list contains PS addresses only.
 * These samples never prove EOS, HP safety or physical ownership. */
static const struct { uint32_t pa, mask, value; } samples[] = {
    {0xf800025c, ~0u, 0}, {0xf8000170, ~0u, 0x00300600},
    {0xf8000108, ~0u, 0x36008}, {0xf800010c, ~0u, 0x3f},
    {0xf8000178, ~0u, 0}, {0xf8000244, ~0u, 0x22},
    {0xf8006054, ~0u, 1}, {0xf8000910, ~0u, 0x18},
    {0xf800000c, ~0u, 1}, {0xf8f02100, ~0u, 0},
    {0xf8005000, ~0u, 0x1c0}, {0xf8f00628, 1, 0},
    {0xf8007014, 0xc1f7f000, 0x40000000},
    {0xf8003000, 15, 0}, {0xf8003d00, 1, 0}, {0xf8003e00, 0x70, 0x70},
    {0xf8003100, 15, 0}, {0xf8003108, 15, 0}, {0xf8003110, 15, 0},
    {0xf8003118, 15, 0}, {0xf8003120, 15, 0}, {0xf8003128, 15, 0},
    {0xf8003130, 15, 0}, {0xf8003138, 15, 0},
    {0xf8f00000, ~0u, 3}, {0xf8f00004, ~0u, 0x511},
    {0xf8000240, 15, 15}, {0xf8000900, 15, 0}, {0xf800700c, 4, 0}
};
_Static_assert(sizeof(samples)/sizeof(samples[0]) <= 32, "sample bitmap");

static void barrier(void *ctx)
{
    (void)ctx;
    __asm__ volatile ("dsb sy\nisb" ::: "memory");
}

static int observe(void *ctx, w3_matrix_attestation *a)
{
    observation *o = ctx;
    *a = (w3_matrix_attestation){0};
    a->version = W3_PLATFORM_ABI_VERSION;
    __asm__ volatile ("mrc p15,0,%0,c1,c0,0" : "=r"(o->sctlr));
    __asm__ volatile ("mrc p15,0,%0,c0,c0,5" : "=r"(o->mpidr));
    __asm__ volatile ("mrc p15,0,%0,c12,c0,0" : "=r"(o->vbar));
    if (o->vbar != 0x08000000 || (o->sctlr & 0x02003005u) ||
        (o->mpidr & 255) || o->entry_cpsr != 0x400001df) return -1;
    a->arm_privileged_cpu0 = a->mmu_dcache_icache_off = 1;
    for (unsigned i = 0; i < sizeof(samples)/sizeof(samples[0]); ++i) {
        uint32_t value = *(volatile const uint32_t *)(uintptr_t)samples[i].pa;
        o->raw[i] = value;
        if (samples[i].pa == 0xf8000900 && (value & 15) == 10) continue;
        if ((value & samples[i].mask) != samples[i].value) {
            o->invalid_ps = 1u << i;
            return -1;
        }
    }
    o->nominal_hz = 99999999;
    a->ps_clock_tree_identity_ok = a->fclk0_ungated_no_bypass = 1;
    a->cpu1_held_reset = 1;
    for (unsigned i = 0; i < sizeof(payloads)/sizeof(payloads[0]); ++i) {
        unsigned char digest[32];
        asr_w0_linux_sha256(payloads[i].data, payloads[i].size, digest);
        for (unsigned j = 0; j < sizeof(digest); ++j)
            if (digest[j] != payloads[i].digest[j]) return -1;
        o->verified |= 1u << i;
    }
    a->input_payload_hashes_ok = 1;
    /* GP0 transaction bounds, HP reset release, measured FCLK and physical
     * session custody are unavailable. They stay zero, even on a good PS. */
    barrier(ctx);
    return 0;
}

static int denied(void *ctx) { ((observation *)ctx)->forbidden_calls++; return -1; }
static int no_load(void *c, uint32_t p, void *b, uint32_t n)
{ (void)p; (void)b; (void)n; return denied(c); }
static int no_store(void *c, uint32_t p, const void *b, uint32_t n)
{ (void)p; (void)b; (void)n; return denied(c); }
static int no_read(void *c, uint32_t p, uint32_t *v)
{ (void)p; (void)v; return denied(c); }
static int no_write(void *c, uint32_t p, uint32_t v)
{ (void)p; (void)v; return denied(c); }
static int no_ticks(void *c, uint64_t *v) { (void)v; return denied(c); }
static int no_iar(void *c, uint32_t *v) { (void)v; return denied(c); }

void w3_ps_main(uint32_t entry_cpsr)
{
    static const w3_matrix_platform ps = {
        .abi_version = W3_PLATFORM_ABI_VERSION, .preflight = observe, .live_guard = denied,
        .mem_read = no_load, .mem_write = no_store,
        .mmio_read32 = no_read, .mmio_write32 = no_write,
        .system_barrier = barrier, .timer_read = no_ticks, .timer_hz = 0,
        .irq63_pending = no_iar, .irq63_complete = denied, .ctx = &record
    };
    record.entry_cpsr = entry_cpsr;
    record.job = selected_job;
    record.report_words = sizeof(record)/4;
    record.rc = (uint32_t)w3_matrix_run(&ps, (w3_matrix_job)selected_job, 1,
                                        &record.job_report);
    barrier(0);
    record.lifecycle = 2;  /* Report complete. Not a matrix pass. */
    barrier(0);
}

/* No startup library or host ABI. */
void *memset(void *dst, int byte, size_t count)
{
    unsigned char *p = dst;
    while (count--) *p++ = (unsigned char)byte;
    return dst;
}
void *memcpy(void *dst, const void *src, size_t count)
{
    unsigned char *p = dst;
    const unsigned char *s = src;
    while (count--) *p++ = *s++;
    return dst;
}
