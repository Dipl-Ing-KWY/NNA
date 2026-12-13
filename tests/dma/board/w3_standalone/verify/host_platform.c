/* Host-only platform substitute for the production matrix.c state machine.
 * It never calculates matrix values. Positive C data is loaded only from an
 * independently captured XSim run of the real RTL and hash-checked by Python.
 */
#include "../matrix.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern const uint8_t w3_ffn3_a_u8[], w3_ffn3_bpanel_i8[], w3_ffn3_c_i32le[];
extern const uint8_t w3_out_a_u8[], w3_out_bpanel_i8[], w3_out_c_i32le[];

typedef struct { uint32_t base, size; uint8_t *bytes; } region;
typedef struct {
    const char *scenario;
    w3_matrix_job job;
    w3_matrix_attestation att;
    uint32_t id[4], desc[7], state, error, irq_source, counts[10];
    uint8_t a_mem[77824 + 8192], b_mem[466944 + 8192], c_mem[24576 + 8192];
    region ranges[3];
    uint64_t ticks, start_tick;
    uint64_t timeout_ticks;
    uint32_t timer_calls;
    uint32_t preflight_calls, live_calls, live_after_irq, live_after_ack;
    uint32_t mmio_reads, mmio_writes, starts, acks, memory_reads, memory_writes;
    uint32_t c_reads, irq_calls, eois, barriers, fault_after_start, identity_reads;
    uint32_t callback_error, malformed_readback, published;
    const char *xsim_path;
} host;

static int has(host *h, const char *s) { return strcmp(h->scenario, s) == 0; }
static void set_region(region *r, uint32_t base, uint32_t size, uint8_t *buf)
{ r->base = base; r->size = size; r->bytes = buf; }
static region *find_region(host *h, uint32_t pa, uint32_t bytes)
{
    uint64_t end = (uint64_t)pa + bytes;
    for (unsigned i = 0; i < 3; ++i)
        if (pa >= h->ranges[i].base && end <= (uint64_t)h->ranges[i].base + h->ranges[i].size)
            return &h->ranges[i];
    return NULL;
}
static int preflight(void *ctx, w3_matrix_attestation *out)
{
    host *h = ctx;
    ++h->preflight_calls;
    printf("EV preflight n=%u\n", h->preflight_calls);
    *out = h->att;
    if (has(h, "reentry")) out->board_part_ok = 0;
    if (strncmp(h->scenario, "deny_", 5) == 0) {
        const char *field = h->scenario + 5;
        uint32_t *p = NULL;
#define DENY_FIELD(n) if (strcmp(field, #n) == 0) p = &out->n
        DENY_FIELD(board_part_ok); else DENY_FIELD(boot_jtag_sd_removed);
        else DENY_FIELD(no_os_or_other_debugger); else DENY_FIELD(cpu0_exclusive);
        else DENY_FIELD(cpu1_held_reset); else DENY_FIELD(all_other_masters_quiescent);
        else DENY_FIELD(ddr_exclusive_range); else DENY_FIELD(elf_and_report_nonoverlap);
        else DENY_FIELD(arm_privileged_cpu0); else DENY_FIELD(mmu_dcache_icache_off);
        else DENY_FIELD(pl310_disabled_clean); else DENY_FIELD(no_cached_alias_or_dma_speculation);
        else DENY_FIELD(ps_init_identity_ok); else DENY_FIELD(bitstream_identity_ok);
        else DENY_FIELD(fabric_postconfig_ok); else DENY_FIELD(hp0_hp2_reset_and_quiescence_proven);
        else DENY_FIELD(gp0_access_upper_bound_proven); else DENY_FIELD(irq63_cpu0_exclusive_configured);
        else DENY_FIELD(independent_timer_valid); else DENY_FIELD(input_payload_hashes_ok);
        else DENY_FIELD(ps_clock_tree_identity_ok); else DENY_FIELD(fclk0_ungated_no_bypass);
        else DENY_FIELD(clock_measurement_accepted);
#undef DENY_FIELD
        if (p) *p = 0;
        else if (strcmp(field, "nonce") == 0) out->session_nonce_hi = out->session_nonce_lo = 0;
        else if (strcmp(field, "clock") == 0) out->measured_fclk0_hz = 102000000;
        else if (strcmp(field, "clock_error") == 0) out->measured_clock_error_ppm = 10001;
        else if (strcmp(field, "job") == 0) out->authorized_job = (uint32_t)(h->job == W3_JOB_FFN3 ? W3_JOB_OUT : W3_JOB_FFN3);
        else if (strcmp(field, "version") == 0) out->version = 2;
    }
    return 0;
}
static int live_guard(void *ctx)
{
    host *h = ctx;
    ++h->live_calls;
    if (h->starts && !h->acks) ++h->live_after_irq;
    if (h->acks) ++h->live_after_ack;
    printf("EV live_guard n=%u starts=%u acks=%u mmio_reads=%u\n",
           h->live_calls,h->starts,h->acks,h->mmio_reads);
    if (has(h, "drift_after_wait") && h->starts && !h->acks) return -1;
    if (has(h, "drift_after_ack") && h->acks) return -1;
    if (has(h, "drift_before_submit") && h->live_calls >= 3 && !h->starts) return -1;
    return 0;
}
static int mem_read(void *ctx, uint32_t pa, void *dst, uint32_t n)
{
    host *h = ctx; region *r = find_region(h, pa, n);
    ++h->memory_reads;
    if (!r || has(h, "memread_error")) return -1;
    if (pa >= r->base + 4096 && pa < r->base + r->size - 4096) {
        /* Count only reads from the active result interval, not its guards. */
        if (r == &h->ranges[2] && h->starts && h->acks) ++h->c_reads;
    }
    memcpy(dst, r->bytes + (pa - r->base), n);
    return 0;
}
static int mem_write(void *ctx, uint32_t pa, const void *src, uint32_t n)
{
    host *h = ctx; region *r = find_region(h, pa, n);
    ++h->memory_writes;
    if (!r || has(h, "memwrite_error")) return -1;
    memcpy(r->bytes + (pa - r->base), src, n);
    if ((has(h, "tamper_a") && r == &h->ranges[0] && pa == r->base + 4096) ||
        (has(h, "tamper_b") && r == &h->ranges[1] && pa == r->base + 4096))
        r->bytes[pa - r->base] ^= 1;
    return 0;
}
static uint32_t reg_value(host *h, uint32_t off)
{
    if (off <= 0x0c && !(off & 3)) { ++h->identity_reads; return h->id[off / 4]; }
    if (off == 0x14) return h->state;
    if (off == 0x18) return h->error;
    if (off >= 0x1c && off <= 0x34 && !(off & 3)) return h->desc[(off - 0x1c) / 4];
    if (off >= 0x38 && off <= 0x5c && !(off & 3)) return h->counts[(off - 0x38) / 4];
    if (off == 0x60) return h->irq_source;
    return 0;
}
static int mmio_read32(void *ctx, uint32_t pa, uint32_t *value)
{
    host *h = ctx; ++h->mmio_reads;
    if (pa < W3_MMIO_BASE || pa >= W3_MMIO_BASE + W3_MMIO_SPAN || (pa & 3) || has(h, "mmio_read_error")) return -1;
    uint32_t off = pa - W3_MMIO_BASE;
    printf("EV mmio_read off=%02x\n", off);
    if (has(h, "id0") && off == 0) h->id[0] ^= 1;
    if (has(h, "id1") && off == 4) h->id[1] ^= 1;
    if (has(h, "id2") && off == 8) h->id[2] ^= 1;
    if (has(h, "id3") && off == 12) h->id[3] ^= 1;
    if (has(h, "id_w0")) { h->id[1] = 0xf6060002; h->id[2] = 0xf6064001; }
    if (has(h, "id_unknown")) { h->id[0] = 0xdecafbad; h->id[1] = 0x12345678; h->id[2] = 0x87654321; h->id[3] = 7; }
    if (has(h, "id_mixed")) { h->id[1] = 0xf6060002; h->id[2] = 0xf6064301; }
    if (has(h, "id_drift") && h->starts && off <= 12) h->id[1] ^= 1;
    if (has(h, "descriptor_drift") && h->starts && off == 0x20) h->desc[1]++;
    if (has(h, "readback_mismatch") && h->malformed_readback && off == 0x20) { *value = h->desc[1] ^ 1; return 0; }
    *value = reg_value(h, off);
    return 0;
}
static int load_xsim_c(host *h)
{
    FILE *f = fopen(h->xsim_path, "rb");
    region *c = &h->ranges[2];
    if (!f) return -1;
    size_t n = fread(c->bytes + 4096, 1, 24576, f);
    int extra = fgetc(f); fclose(f);
    if (n != 24576 || extra != EOF) return -1;
    if (has(h, "c_mismatch")) c->bytes[4096 + 17] ^= 0x80;
#define CORRUPT_GUARD(name, index, at) if (has(h, name)) h->ranges[index].bytes[at] ^= 1
    CORRUPT_GUARD("guard_a_before",0,0); CORRUPT_GUARD("guard_a_after",0,h->ranges[0].size-1);
    CORRUPT_GUARD("guard_b_before",1,0); CORRUPT_GUARD("guard_b_after",1,h->ranges[1].size-1);
    CORRUPT_GUARD("guard_c_before",2,0); CORRUPT_GUARD("guard_c_after",2,h->ranges[2].size-1);
    CORRUPT_GUARD("guard_corrupt",0,0);
#undef CORRUPT_GUARD
    return 0;
}
static int mmio_write32(void *ctx, uint32_t pa, uint32_t value)
{
    host *h = ctx; ++h->mmio_writes;
    if (pa < W3_MMIO_BASE || pa >= W3_MMIO_BASE + W3_MMIO_SPAN || (pa & 3) || has(h, "mmio_write_error")) return -1;
    uint32_t off = pa - W3_MMIO_BASE;
    printf("EV mmio_write off=%02x value=%08x\n", off, value);
    if (off >= 0x1c && off <= 0x34 && !(off & 3)) {
        if (has(h, "readback_mismatch") && off == 0x20) h->malformed_readback = 1;
        h->desc[(off - 0x1c) / 4] = value;
        if (has(h, "descriptor_last_write") && off == 0x34) h->desc[3] ^= 1;
    } else if (off == 0x10 && value == 1) {
        ++h->starts;
        h->start_tick = h->ticks;
        printf("EV start n=%u\n", h->starts);
        h->state = has(h, "status_busy") ? 1 : (has(h, "status_offline") ? 3 : 2);
        h->error = has(h, "status_error") ? 2 : 0;
        h->irq_source = 0x00010001;
        if (has(h, "bad_pending")) h->counts[4] = 1;
        if (has(h, "bad_count")) h->counts[0]++;
        if (has(h, "counter_saturated")) h->counts[7] = UINT32_MAX;
        if (load_xsim_c(h) != 0) return -1;
    } else if (off == 0x10 && value == 4) {
        ++h->acks;
        printf("EV ack n=%u\n", h->acks);
        if (!has(h, "ack_stuck")) { h->state = 0; h->irq_source = 0x00010000; }
        if (has(h, "descriptor_after_ack")) h->desc[6] ^= 1;
    }
    return 0;
}
static void barrier(void *ctx) { ++((host *)ctx)->barriers; }
static int timer_read(void *ctx, uint64_t *ticks)
{
    host *h = ctx;
    ++h->timer_calls;
    if (has(h, "timer_error") && h->starts) return -1;
    if (!h->starts) h->ticks += 100;
    else if (!has(h, "timer_stall") && !has(h, "stuck_with_irq")) h->ticks += 100;
    if (has(h, "timer_backwards") && h->starts && h->timer_calls == 5)
        h->ticks = h->start_tick + 250; /* regresses from IRQ tick, still >= START */
    if (has(h, "ack_timer_backwards") && h->acks && h->timer_calls >= 6)
        h->ticks = h->start_tick + 250; /* regresses after ACK, still >= START */
    *ticks = h->ticks;
    return 0;
}
static int irq_pending(void *ctx, uint32_t *iar)
{
    host *h = ctx; ++h->irq_calls;
    if (has(h, "irq_error") && h->starts) return -1;
    if (has(h, "timeout") || has(h, "timer_stall")) *iar = 1023;
    else if (has(h, "late_irq") && h->starts && !h->acks) {
        /* Model the IAR read returning INTID 63 exactly at the deadline. The
         * controller's immediately following timer sample must reject it. */
        h->ticks = h->start_tick + h->timeout_ticks;
        *iar = 63;
        printf("EV late_irq iar=63 tick=%llu deadline=%llu\n",
               (unsigned long long)h->ticks,
               (unsigned long long)(h->start_tick + h->timeout_ticks));
        return 0;
    }
    else if (has(h, "bad_iar") && h->starts) *iar = 62;
    else if (has(h, "duplicate_irq") && h->acks) *iar = 63;
    else *iar = h->starts && !h->acks ? 63 : 1023;
    printf("EV irq iar=%u\n", *iar);
    return 0;
}
static int irq_complete(void *ctx)
{
    host *h = ctx; ++h->eois;
    printf("EV eoi n=%u\n", h->eois);
    if (has(h, "eoi_error")) return -1;
    return 0;
}
static void setup(host *h)
{
    memset(&h->att, 0, sizeof(h->att));
    h->att.version = 1;
#define YES(f) h->att.f = 1
    YES(board_part_ok); YES(boot_jtag_sd_removed); YES(no_os_or_other_debugger);
    YES(cpu0_exclusive); YES(cpu1_held_reset); YES(all_other_masters_quiescent);
    YES(ddr_exclusive_range); YES(elf_and_report_nonoverlap); YES(arm_privileged_cpu0);
    YES(mmu_dcache_icache_off); YES(pl310_disabled_clean); YES(no_cached_alias_or_dma_speculation);
    YES(ps_init_identity_ok); YES(bitstream_identity_ok); YES(fabric_postconfig_ok);
    YES(hp0_hp2_reset_and_quiescence_proven); YES(gp0_access_upper_bound_proven);
    YES(irq63_cpu0_exclusive_configured); YES(independent_timer_valid); YES(input_payload_hashes_ok);
    YES(ps_clock_tree_identity_ok); YES(fclk0_ungated_no_bypass); YES(clock_measurement_accepted);
#undef YES
    h->att.authorized_job = h->job; h->att.measured_fclk0_hz = 100000000;
    h->att.measured_clock_error_ppm = 0; h->att.session_nonce_lo = 1;
    h->id[0] = 0x4d4a5631; h->id[1] = 0xf6060003; h->id[2] = 0xf6064301; h->id[3] = 1;
    h->state = 0; h->error = 0; h->irq_source = 0x00010000;
    const uint32_t *count;
    static const uint32_t ffn[10] = {52,384,143360,24576,0,0,15360,24925,0,494};
    static const uint32_t out[10] = {150,384,544768,24576,0,0,58368,75129,0,494};
    count = h->job == W3_JOB_FFN3 ? ffn : out; memcpy(h->counts, count, sizeof(h->counts));
    if (h->job == W3_JOB_FFN3) {
        set_region(&h->ranges[0], 0x08400000, 20480 + 8192, h->a_mem);
        set_region(&h->ranges[1], 0x08500000, 122880 + 8192, h->b_mem);
        set_region(&h->ranges[2], 0x08600000, 24576 + 8192, h->c_mem);
    } else {
        set_region(&h->ranges[0], 0x08800000, 77824 + 8192, h->a_mem);
        set_region(&h->ranges[1], 0x08900000, 466944 + 8192, h->b_mem);
        set_region(&h->ranges[2], 0x08a00000, 24576 + 8192, h->c_mem);
    }
}
int main(int argc, char **argv)
{
    if (argc != 4) { fprintf(stderr, "usage: host_platform <scenario> <FFN3|OUT> <xsim-c.i32le>\n"); return 64; }
    host h; memset(&h, 0, sizeof(h)); h.scenario = argv[1]; h.job = strcmp(argv[2], "OUT") == 0 ? W3_JOB_OUT : W3_JOB_FFN3; h.xsim_path = argv[3]; setup(&h);
    h.timeout_ticks = (has(&h,"timeout") || has(&h,"late_irq")) ? 500 : 10000000;
    w3_matrix_platform p = { W3_PLATFORM_ABI_VERSION, preflight, live_guard, mem_read, mem_write,
        mmio_read32, mmio_write32, barrier, timer_read, has(&h,"timer_hz0") ? 0 : 1000000, irq_pending, irq_complete, &h };
    w3_matrix_report r; int rc = w3_matrix_run(&p, h.job, h.timeout_ticks, &r);
    uint32_t first_error = r.error, first_phase = r.phase, callbacks = h.preflight_calls + h.live_calls + h.mmio_reads + h.mmio_writes + h.memory_reads + h.memory_writes + h.irq_calls + h.eois;
    if (has(&h,"reentry")) {
        h.att.board_part_ok = 0;
        rc = w3_matrix_run(&p, h.job, h.timeout_ticks, &r);
        h.callback_error = (r.error == first_error && r.phase == first_phase &&
            callbacks == h.preflight_calls + h.live_calls + h.mmio_reads + h.mmio_writes + h.memory_reads + h.memory_writes + h.irq_calls + h.eois);
    }
    if (rc == 0) h.published = 1;
    printf("RESULT scenario=%s job=%s rc=%d error=%u phase=%u failure_phase=%u starts=%u acks=%u eoi=%u mmio_reads=%u mmio_writes=%u mem_reads=%u mem_writes=%u c_reads=%u preflight=%u live=%u live_after_irq=%u live_after_ack=%u mismatches=%u guards=%u reentry_same=%u counters=%u,%u,%u,%u,%u,%u,%u,%u,%u,%u\n",
        h.scenario, h.job == W3_JOB_FFN3 ? "FFN3" : "OUT", rc, r.error, r.phase, r.failure_phase,
        h.starts,h.acks,h.eois,h.mmio_reads,h.mmio_writes,h.memory_reads,h.memory_writes,h.c_reads,
        h.preflight_calls,h.live_calls,h.live_after_irq,h.live_after_ack,r.mismatches,r.guard_failures,h.callback_error,
        r.counters[0],r.counters[1],r.counters[2],r.counters[3],r.counters[4],r.counters[5],r.counters[6],r.counters[7],r.counters[8],r.counters[9]);
    return 0;
}
