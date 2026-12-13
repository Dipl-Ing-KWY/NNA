#include "matrix.h"

/* Minimal freestanding controller.  All platform operations are bounded,
 * synchronous operations; in particular timer/IAR/MMIO callbacks must not
 * spin waiting for hardware. */

#define REG_ID0       UINT32_C(0x00)
#define REG_ID1       UINT32_C(0x04)
#define REG_ID2       UINT32_C(0x08)
#define REG_ID3       UINT32_C(0x0c)
#define REG_CONTROL   UINT32_C(0x10)
#define REG_STATE     UINT32_C(0x14)
#define REG_ERROR     UINT32_C(0x18)
#define REG_NODE      UINT32_C(0x1c)
#define REG_GEN_LO    UINT32_C(0x20)
#define REG_GEN_HI    UINT32_C(0x24)
#define REG_A_BASE    UINT32_C(0x28)
#define REG_B_BASE    UINT32_C(0x2c)
#define REG_C_BASE    UINT32_C(0x30)
#define REG_ZA        UINT32_C(0x34)
#define REG_COUNT0    UINT32_C(0x38)
#define REG_PENDING_R UINT32_C(0x48)
#define REG_PENDING_W UINT32_C(0x4c)
#define REG_IRQ_SOURCE UINT32_C(0x60)

#define MEMORY_CHUNK UINT32_C(256)
#define POLL_LIMIT UINT32_C(10000000)
#define TIMER_STALL_LIMIT UINT32_C(1000000)

typedef struct job_payload {
    w3_matrix_job_desc desc;
    const uint8_t *a;
    const uint8_t *bpanel;
    const uint8_t *golden;
    uint32_t expected_read_cmds;
    uint32_t expected_write_cmds;
    uint32_t expected_read_bytes;
    uint32_t expected_write_bytes;
    uint32_t expected_vectors;
} job_payload;

static volatile uint32_t g_run_consumed;

static void zero_bytes(void *ptr, uint32_t count)
{
    uint8_t *p = (uint8_t *)ptr;
    uint32_t i;
    for (i = 0; i < count; ++i) p[i] = 0;
}

static int all_true(uint32_t v) { return v == 1U; }

static int gate_attestation(const w3_matrix_attestation *a,
                            const w3_matrix_platform *p,
                            w3_matrix_report *r)
{
    uint64_t measured;
    if (a->version != 1U || !all_true(a->board_part_ok) ||
        !all_true(a->boot_jtag_sd_removed) ||
        !all_true(a->no_os_or_other_debugger) ||
        !all_true(a->cpu0_exclusive) || !all_true(a->cpu1_held_reset) ||
        !all_true(a->all_other_masters_quiescent) ||
        !all_true(a->ddr_exclusive_range) ||
        !all_true(a->elf_and_report_nonoverlap) ||
        !all_true(a->arm_privileged_cpu0) ||
        !all_true(a->mmu_dcache_icache_off) ||
        !all_true(a->pl310_disabled_clean) ||
        !all_true(a->no_cached_alias_or_dma_speculation) ||
        !all_true(a->ps_init_identity_ok) ||
        !all_true(a->bitstream_identity_ok) ||
        !all_true(a->fabric_postconfig_ok) ||
        !all_true(a->hp0_hp2_reset_and_quiescence_proven) ||
        !all_true(a->gp0_access_upper_bound_proven) ||
        !all_true(a->irq63_cpu0_exclusive_configured) ||
        !all_true(a->independent_timer_valid) ||
        !all_true(a->input_payload_hashes_ok) ||
        !all_true(a->ps_clock_tree_identity_ok) ||
        !all_true(a->fclk0_ungated_no_bypass) ||
        !all_true(a->clock_measurement_accepted) ||
        a->authorized_job > W3_JOB_OUT ||
        (a->session_nonce_hi == 0U && a->session_nonce_lo == 0U)) {
        r->error = W3_ERR_PREFLIGHT;
        return -1;
    }
    measured = a->measured_fclk0_hz;
    if (measured < UINT64_C(99000000) || measured > UINT64_C(101000000) ||
        a->measured_clock_error_ppm > W3_CANDIDATE_MAX_CLOCK_ERROR_PPM) {
        r->error = W3_ERR_CLOCK;
        return -1;
    }
    if (p->timer_hz == 0U) {
        r->error = W3_ERR_PREFLIGHT;
        return -1;
    }
    return 0;
}

static int read32(const w3_matrix_platform *p, uint32_t off, uint32_t *v)
{
    return p->mmio_read32(p->ctx, W3_MMIO_BASE + off, v);
}

static int write32(const w3_matrix_platform *p, uint32_t off, uint32_t v)
{
    return p->mmio_write32(p->ctx, W3_MMIO_BASE + off, v);
}

static int check_identity(const w3_matrix_platform *p, w3_matrix_report *r)
{
    static const uint32_t offsets[4] = {REG_ID0, REG_ID1, REG_ID2, REG_ID3};
    static const uint32_t expected[4] = {
        UINT32_C(0x4d4a5631), UINT32_C(0xf6060003),
        UINT32_C(0xf6064301), UINT32_C(1)
    };
    uint32_t i, value;
    for (i = 0; i < 4U; ++i) {
        if (read32(p, offsets[i], &value) != 0) {
            r->error = W3_ERR_MMIO_IO;
            return -1;
        }
        r->id_words[i] = value;
        if (value != expected[i]) {
            r->error = W3_ERR_IDENTITY;
            return -1;
        }
    }
    return 0;
}

static int read_idle(const w3_matrix_platform *p, w3_matrix_report *r,
                     uint32_t record)
{
    uint32_t state, error, pr, pw, irq;
    if (read32(p, REG_STATE, &state) || read32(p, REG_ERROR, &error) ||
        read32(p, REG_PENDING_R, &pr) || read32(p, REG_PENDING_W, &pw) ||
        read32(p, REG_IRQ_SOURCE, &irq)) {
        r->error = W3_ERR_MMIO_IO;
        return -1;
    }
    if (record) {
        r->pre_submit_state = state;
        r->pre_submit_error = error;
        r->irq_source_before = irq;
    }
    if (state != 0U || error != 0U || pr != 0U || pw != 0U ||
        irq != UINT32_C(0x00010000)) {
        r->error = W3_ERR_NON_IDLE;
        return -1;
    }
    return 0;
}

static int make_payload(w3_matrix_job job, job_payload *j)
{
    zero_bytes(j, (uint32_t)sizeof(*j));
    if (job == W3_JOB_FFN3) {
        j->desc.node = 2U; j->desc.generation = 1U; j->desc.za = 1U;
        j->desc.k = 640U;
        j->desc.a_base = UINT32_C(0x08401000); j->desc.a_bytes = 20480U;
        j->desc.b_base = UINT32_C(0x08501000); j->desc.b_bytes = 122880U;
        j->desc.c_base = UINT32_C(0x08601000); j->desc.c_bytes = 24576U;
        j->desc.a_guard_before = UINT32_C(0x08400000);
        j->desc.b_guard_before = UINT32_C(0x08500000);
        j->desc.c_guard_before = UINT32_C(0x08600000);
        j->a = w3_ffn3_a_u8; j->bpanel = w3_ffn3_bpanel_i8;
        j->golden = w3_ffn3_c_i32le;
        j->expected_read_cmds = 52U; j->expected_write_cmds = 384U;
        j->expected_read_bytes = 143360U; j->expected_write_bytes = 24576U;
        j->expected_vectors = 15360U;
    } else if (job == W3_JOB_OUT) {
        j->desc.node = 1U; j->desc.generation = 2U; j->desc.za = 114U;
        j->desc.k = 2432U;
        j->desc.a_base = UINT32_C(0x08801000); j->desc.a_bytes = 77824U;
        j->desc.b_base = UINT32_C(0x08901000); j->desc.b_bytes = 466944U;
        j->desc.c_base = UINT32_C(0x08a01000); j->desc.c_bytes = 24576U;
        j->desc.a_guard_before = UINT32_C(0x08800000);
        j->desc.b_guard_before = UINT32_C(0x08900000);
        j->desc.c_guard_before = UINT32_C(0x08a00000);
        j->a = w3_out_a_u8; j->bpanel = w3_out_bpanel_i8;
        j->golden = w3_out_c_i32le;
        j->expected_read_cmds = 150U; j->expected_write_cmds = 384U;
        j->expected_read_bytes = 544768U; j->expected_write_bytes = 24576U;
        j->expected_vectors = 58368U;
    } else {
        return -1;
    }
    j->desc.generation_hi = 0U;
    return 0;
}

static int memory_ranges_ok(const job_payload *j)
{
    uint64_t a0 = j->desc.a_base, b0 = j->desc.b_base, c0 = j->desc.c_base;
    uint64_t a1 = a0 + j->desc.a_bytes, b1 = b0 + j->desc.b_bytes;
    uint64_t c1 = c0 + j->desc.c_bytes;
    uint64_t ag0 = a0 - W3_GUARD_BYTES, ag1 = a1 + W3_GUARD_BYTES;
    uint64_t bg0 = b0 - W3_GUARD_BYTES, bg1 = b1 + W3_GUARD_BYTES;
    uint64_t cg0 = c0 - W3_GUARD_BYTES, cg1 = c1 + W3_GUARD_BYTES;
    uint64_t low = W3_DATA_LOW, high = W3_DATA_HIGH;
    if ((a0 | b0 | c0) & 7U) return 0;
    if (a0 < low + W3_GUARD_BYTES || b0 < low + W3_GUARD_BYTES ||
        c0 < low + W3_GUARD_BYTES || a1 + W3_GUARD_BYTES > high ||
        b1 + W3_GUARD_BYTES > high || c1 + W3_GUARD_BYTES > high)
        return 0;
    if (j->desc.a_guard_before != a0 - W3_GUARD_BYTES ||
        j->desc.b_guard_before != b0 - W3_GUARD_BYTES ||
        j->desc.c_guard_before != c0 - W3_GUARD_BYTES) return 0;
    if (!(ag1 <= bg0 || bg1 <= ag0) ||
        !(ag1 <= cg0 || cg1 <= ag0) ||
        !(bg1 <= cg0 || cg1 <= bg0))
        return 0;
    if (ag0 < W3_REPORT_LIMIT || bg0 < W3_REPORT_LIMIT ||
        cg0 < W3_REPORT_LIMIT)
        return 0;
    return 1;
}

static int fill_guard(const w3_matrix_platform *p, uint32_t pa,
                      w3_matrix_report *r)
{
    uint8_t buf[MEMORY_CHUNK];
    uint32_t i, at;
    for (at = 0; at < W3_GUARD_BYTES; at += MEMORY_CHUNK) {
        for (i = 0; i < MEMORY_CHUNK; ++i) buf[i] = W3_GUARD_PATTERN;
        if (p->mem_write(p->ctx, pa + at, buf, MEMORY_CHUNK) != 0) {
            r->error = W3_ERR_MEMORY_LAYOUT; return -1;
        }
    }
    return 0;
}

static int check_guard(const w3_matrix_platform *p, uint32_t pa,
                       w3_matrix_report *r)
{
    uint8_t buf[MEMORY_CHUNK];
    uint32_t i, at;
    for (at = 0; at < W3_GUARD_BYTES; at += MEMORY_CHUNK) {
        if (p->mem_read(p->ctx, pa + at, buf, MEMORY_CHUNK) != 0) {
            r->error = W3_ERR_MEMORY_LAYOUT; return -1;
        }
        for (i = 0; i < MEMORY_CHUNK; ++i) {
            if (buf[i] != W3_GUARD_PATTERN) {
                ++r->guard_failures;
                r->error = W3_ERR_GUARD;
                return -1;
            }
        }
    }
    return 0;
}

static int copy_payload(const w3_matrix_platform *p, uint32_t pa,
                        const uint8_t *data, uint32_t bytes,
                        w3_matrix_report *r)
{
    if (p->mem_write(p->ctx, pa, data, bytes) != 0) {
        r->error = W3_ERR_MEMORY_LAYOUT; return -1;
    }
    return 0;
}

static int fill_poison(const w3_matrix_platform *p, uint32_t pa,
                       uint32_t bytes, w3_matrix_report *r)
{
    uint8_t buf[MEMORY_CHUNK];
    uint32_t i, at;
    for (i = 0; i < MEMORY_CHUNK; ++i) buf[i] = W3_C_POISON;
    for (at = 0; at < bytes; at += MEMORY_CHUNK) {
        uint32_t n = bytes - at;
        if (n > MEMORY_CHUNK) n = MEMORY_CHUNK;
        if (p->mem_write(p->ctx, pa + at, buf, n) != 0) {
            r->error = W3_ERR_MEMORY_LAYOUT; return -1;
        }
    }
    return 0;
}

static int check_poison(const w3_matrix_platform *p, uint32_t pa,
                        uint32_t bytes, w3_matrix_report *r)
{
    uint8_t buf[MEMORY_CHUNK];
    uint32_t i, at;
    for (at = 0; at < bytes; at += MEMORY_CHUNK) {
        uint32_t n = bytes - at;
        if (n > MEMORY_CHUNK) n = MEMORY_CHUNK;
        if (p->mem_read(p->ctx, pa + at, buf, n) != 0) {
            r->error = W3_ERR_MEMORY_LAYOUT; return -1;
        }
        for (i = 0; i < n; ++i) {
            if (buf[i] != W3_C_POISON) {
                r->error = W3_ERR_MEMORY_LAYOUT; return -1;
            }
        }
    }
    return 0;
}

static int compare_region(const w3_matrix_platform *p, uint32_t pa,
                          const uint8_t *expected, uint32_t bytes,
                          uint32_t output_words, w3_matrix_report *r)
{
    uint8_t buf[MEMORY_CHUNK];
    uint32_t at, i;
    for (at = 0; at < bytes; at += MEMORY_CHUNK) {
        uint32_t n = bytes - at;
        if (n > MEMORY_CHUNK) n = MEMORY_CHUNK;
        if (p->mem_read(p->ctx, pa + at, buf, n) != 0) {
            r->error = W3_ERR_MEMORY_LAYOUT; return -1;
        }
        for (i = 0; i < n; ++i) {
            if (buf[i] != expected[at + i]) {
                uint32_t byte_index = at + i;
                uint32_t word_index = byte_index >> 2;
                if (r->mismatches == 0U) {
                    r->first_mismatch_index = word_index;
                    r->expected_word = (uint32_t)expected[word_index * 4U] |
                        ((uint32_t)expected[word_index * 4U + 1U] << 8) |
                        ((uint32_t)expected[word_index * 4U + 2U] << 16) |
                        ((uint32_t)expected[word_index * 4U + 3U] << 24);
                    {
                        uint32_t chunk_word = (i & ~UINT32_C(3));
                        r->observed_word = (uint32_t)buf[chunk_word] |
                            ((uint32_t)buf[chunk_word + 1U] << 8) |
                            ((uint32_t)buf[chunk_word + 2U] << 16) |
                            ((uint32_t)buf[chunk_word + 3U] << 24);
                    }
                }
                ++r->mismatches;
            }
        }
    }
    if (output_words != 0U && bytes != output_words * 4U) {
        r->error = W3_ERR_DESCRIPTOR; return -1;
    }
    return r->mismatches == 0U ? 0 : -1;
}

static int prepare_memory(const w3_matrix_platform *p, const job_payload *j,
                          w3_matrix_report *r)
{
    uint32_t a_after = j->desc.a_base + j->desc.a_bytes;
    uint32_t b_after = j->desc.b_base + j->desc.b_bytes;
    uint32_t c_after = j->desc.c_base + j->desc.c_bytes;
    if (!memory_ranges_ok(j)) { r->error = W3_ERR_MEMORY_LAYOUT; return -1; }
    if (fill_guard(p, j->desc.a_guard_before, r) ||
        fill_guard(p, a_after, r) ||
        fill_guard(p, j->desc.b_guard_before, r) ||
        fill_guard(p, b_after, r) ||
        fill_guard(p, j->desc.c_guard_before, r) ||
        fill_guard(p, c_after, r)) return -1;
    if (copy_payload(p, j->desc.a_base, j->a, j->desc.a_bytes, r) ||
        copy_payload(p, j->desc.b_base, j->bpanel, j->desc.b_bytes, r) ||
        fill_poison(p, j->desc.c_base, j->desc.c_bytes, r) ||
        check_poison(p, j->desc.c_base, j->desc.c_bytes, r)) return -1;
    if (compare_region(p, j->desc.a_base, j->a, j->desc.a_bytes, 0U, r) ||
        compare_region(p, j->desc.b_base, j->bpanel, j->desc.b_bytes, 0U, r)) {
        if (r->error == W3_ERR_NONE) r->error = W3_ERR_INPUT_BINDING;
        return -1;
    }
    if (check_guard(p, j->desc.a_guard_before, r) || check_guard(p, a_after, r) ||
        check_guard(p, j->desc.b_guard_before, r) || check_guard(p, b_after, r) ||
        check_guard(p, j->desc.c_guard_before, r) || check_guard(p, c_after, r))
        return -1;
    return 0;
}

static int write_descriptor(const w3_matrix_platform *p, const job_payload *j,
                             w3_matrix_report *r)
{
    static const uint32_t offsets[7] = {
        REG_NODE, REG_GEN_LO, REG_GEN_HI, REG_A_BASE, REG_B_BASE,
        REG_C_BASE, REG_ZA
    };
    uint32_t values[7], i, got;
    values[0] = j->desc.node; values[1] = j->desc.generation;
    values[2] = j->desc.generation_hi; values[3] = j->desc.a_base;
    values[4] = j->desc.b_base; values[5] = j->desc.c_base;
    values[6] = j->desc.za;
    for (i = 0; i < 7U; ++i) {
        if (write32(p, offsets[i], values[i]) != 0) {
            r->error = W3_ERR_MMIO_IO; return -1;
        }
    }
    p->system_barrier(p->ctx);
    /* A late shadow write can invalidate an earlier address. Validate the
     * complete image only after all seven writes have retired. */
    for (i = 0; i < 7U; ++i) {
        if (read32(p, offsets[i], &got) != 0) {
            r->error = W3_ERR_MMIO_IO; return -1;
        }
        if (got != values[i]) { r->error = W3_ERR_READBACK; return -1; }
    }
    return 0;
}

static int get_ticks(const w3_matrix_platform *p, uint64_t *ticks,
                     w3_matrix_report *r)
{
    if (p->timer_read(p->ctx, ticks) != 0 || *ticks < r->timer_last) {
        r->error = W3_ERR_TIMER; return -1;
    }
    r->timer_last = *ticks;
    return 0;
}

static int wait_irq(const w3_matrix_platform *p, uint64_t start,
                    uint64_t timeout, w3_matrix_report *r)
{
    uint64_t now, previous;
    uint32_t polls = 0U, stalled = 0U, iar;
    if (get_ticks(p, &previous, r) != 0) return -1;
    for (;;) {
        if (get_ticks(p, &now, r) != 0) return -1;
        if (now < start) { r->error = W3_ERR_TIMER; return -1; }
        if (now - start >= timeout) { r->error = W3_ERR_TIMEOUT; return -1; }
        if (now == previous) {
            if (++stalled >= TIMER_STALL_LIMIT) {
                r->error = W3_ERR_TIMER; return -1;
            }
        } else {
            previous = now;
            stalled = 0U;
        }
        if (p->irq63_pending(p->ctx, &iar) != 0) {
            r->error = W3_ERR_IRQ; return -1;
        }
        ++polls;
        r->irq_iar_token = iar;
        if (iar == W3_GIC_INTID) {
            r->irq_deliveries = 1U;
            if (get_ticks(p, &now, r) != 0) return -1;
            if (now < start) { r->error = W3_ERR_TIMER; return -1; }
            if (now - start >= timeout) { r->error = W3_ERR_TIMEOUT; return -1; }
            if (now == start) { r->error = W3_ERR_TIMER; return -1; }
            r->irq_ticks = now;
            return 0;
        }
        if (iar != UINT32_C(1023)) { r->error = W3_ERR_IRQ; return -1; }
        if (polls >= POLL_LIMIT) { r->error = W3_ERR_TIMER; return -1; }
    }
}

static int read_counters(const w3_matrix_platform *p, const job_payload *j,
                         w3_matrix_report *r)
{
    uint32_t i, value;
    for (i = 0; i < 10U; ++i) {
        if (read32(p, REG_COUNT0 + i * 4U, &value) != 0) {
            r->error = W3_ERR_MMIO_IO; return -1;
        }
        r->counters[i] = value;
        if (value == UINT32_MAX) { r->error = W3_ERR_COUNTERS; return -1; }
    }
    if (r->counters[0] != j->expected_read_cmds ||
        r->counters[1] != j->expected_write_cmds ||
        r->counters[2] != j->expected_read_bytes ||
        r->counters[3] != j->expected_write_bytes ||
        r->counters[4] != 0U || r->counters[5] != 0U ||
        r->counters[6] != j->expected_vectors || r->counters[7] == 0U) {
        r->error = W3_ERR_COUNTERS; return -1;
    }
    return 0;
}

static int verify_terminal(const w3_matrix_platform *p, const job_payload *j,
                           w3_matrix_report *r)
{
    uint32_t state, error, node, genlo, genhi, abase, bbase, cbase, za, irq;
    if (read32(p, REG_STATE, &state) || read32(p, REG_ERROR, &error) ||
        read32(p, REG_NODE, &node) || read32(p, REG_GEN_LO, &genlo) ||
        read32(p, REG_GEN_HI, &genhi) || read32(p, REG_A_BASE, &abase) ||
        read32(p, REG_B_BASE, &bbase) || read32(p, REG_C_BASE, &cbase) ||
        read32(p, REG_ZA, &za) || read32(p, REG_IRQ_SOURCE, &irq)) {
        r->error = W3_ERR_MMIO_IO; return -1;
    }
    r->terminal_state = state; r->terminal_error = error;
    r->irq_source_after = irq;
    if (state != 2U || error != 0U || node != j->desc.node ||
        genlo != j->desc.generation || genhi != j->desc.generation_hi ||
        abase != j->desc.a_base || bbase != j->desc.b_base ||
        cbase != j->desc.c_base || za != j->desc.za ||
        irq != UINT32_C(0x00010001)) {
        r->error = W3_ERR_TERMINAL; return -1;
    }
    return read_counters(p, j, r);
}

static int acknowledge_and_eoi(const w3_matrix_platform *p,
                               const job_payload *j, uint64_t timeout,
                               w3_matrix_report *r)
{
    uint32_t state, error, irq, iar, node, genlo, genhi, abase, bbase, cbase, za;
    if (write32(p, REG_CONTROL, 4U) != 0) {
        r->error = W3_ERR_ACK; return -1;
    }
    p->system_barrier(p->ctx);
    if (get_ticks(p, &r->ack_ticks, r) != 0) return -1;
    if (r->ack_ticks - r->start_ticks >= timeout) {
        r->error = W3_ERR_TIMEOUT; return -1;
    }
    /* Post-ACK PS-only guard precedes any further GP0 or DDR access. */
    if (p->live_guard(p->ctx) != 0) {
        r->error = W3_ERR_PREFLIGHT; return -1;
    }
    if (check_identity(p, r) != 0) return -1;
    if (read32(p, REG_STATE, &state) || read32(p, REG_ERROR, &error) ||
        read32(p, REG_IRQ_SOURCE, &irq) || read32(p, REG_NODE, &node) ||
        read32(p, REG_GEN_LO, &genlo) || read32(p, REG_GEN_HI, &genhi) ||
        read32(p, REG_A_BASE, &abase) || read32(p, REG_B_BASE, &bbase) ||
        read32(p, REG_C_BASE, &cbase) || read32(p, REG_ZA, &za)) {
        r->error = W3_ERR_MMIO_IO; return -1;
    }
    if (state != 0U || error != 0U || irq != UINT32_C(0x00010000) ||
        node != j->desc.node || genlo != j->desc.generation ||
        genhi != j->desc.generation_hi || abase != j->desc.a_base ||
        bbase != j->desc.b_base || cbase != j->desc.c_base || za != j->desc.za) {
        r->error = W3_ERR_ACK; return -1;
    }
    /* EOI is forbidden until the successful ACK and source withdrawal above. */
    if (p->irq63_complete(p->ctx) != 0) {
        r->error = W3_ERR_IRQ; return -1;
    }
    r->irq_eois = 1U;
    if (p->irq63_pending(p->ctx, &iar) != 0 || iar != UINT32_C(1023)) {
        r->error = W3_ERR_LATE_EVENT; return -1;
    }
    if (get_ticks(p, &r->eoi_ticks, r) != 0) return -1;
    return 0;
}

static int verify_guards(const w3_matrix_platform *p, const job_payload *j,
                         w3_matrix_report *r)
{
    return check_guard(p, j->desc.a_guard_before, r) ||
           check_guard(p, j->desc.a_base + j->desc.a_bytes, r) ||
           check_guard(p, j->desc.b_guard_before, r) ||
           check_guard(p, j->desc.b_base + j->desc.b_bytes, r) ||
           check_guard(p, j->desc.c_guard_before, r) ||
           check_guard(p, j->desc.c_base + j->desc.c_bytes, r) ? -1 : 0;
}

static void fail_at(w3_matrix_report *r, uint32_t phase, uint32_t error)
{
    if (r->error == W3_ERR_NONE) r->error = error;
    r->failure_phase = phase;
    r->phase = W3_PHASE_ISOLATED;
}

int w3_matrix_run(const w3_matrix_platform *p, w3_matrix_job job,
                  uint64_t timeout_ticks, w3_matrix_report *r)
{
    w3_matrix_attestation att;
    job_payload payload;
    uint32_t phase = W3_PHASE_RESET, iar;
    uint64_t now;
    if (r == 0) return -1;
    if (g_run_consumed != 0U) {
        /* A second call may not erase the first call's evidence. */
        if (r->abi_version != W3_REPORT_ABI_VERSION) {
            zero_bytes(r, (uint32_t)sizeof(*r));
            r->abi_version = W3_REPORT_ABI_VERSION;
            r->error = W3_ERR_REENTRY;
            fail_at(r, phase, r->error);
        }
        return -1;
    }
    g_run_consumed = 1U;
    zero_bytes(r, (uint32_t)sizeof(*r));
    r->abi_version = W3_REPORT_ABI_VERSION;
    r->job = (uint32_t)job;
    if (p == 0 || timeout_ticks == 0U || p->abi_version != W3_PLATFORM_ABI_VERSION ||
        p->preflight == 0 || p->live_guard == 0 ||
        p->mem_read == 0 || p->mem_write == 0 ||
        p->mmio_read32 == 0 || p->mmio_write32 == 0 ||
        p->system_barrier == 0 || p->timer_read == 0 ||
        p->irq63_pending == 0 || p->irq63_complete == 0 ||
        make_payload(job, &payload) != 0) {
        r->error = W3_ERR_BAD_ARGUMENT;
        fail_at(r, phase, r->error);
        return -1;
    }
    r->node = payload.desc.node;
    r->generation = payload.desc.generation;
    r->generation_hi = payload.desc.generation_hi;
    phase = W3_PHASE_PREFLIGHT; r->phase = phase;
    zero_bytes(&att, (uint32_t)sizeof(att));
    {
        int preflight_rc = p->preflight(p->ctx, &att);
        r->measured_fclk0_hz = att.measured_fclk0_hz;
        r->measured_clock_error_ppm = att.measured_clock_error_ppm;
        r->session_nonce_hi = att.session_nonce_hi;
        r->session_nonce_lo = att.session_nonce_lo;
        if (preflight_rc != 0 || gate_attestation(&att, p, r) != 0) {
            fail_at(r, phase, r->error == W3_ERR_NONE ? W3_ERR_PREFLIGHT : r->error);
            return -1;
        }
    }
    if (att.authorized_job != (uint32_t)job) {
        r->error = W3_ERR_PREFLIGHT;
        fail_at(r, phase, r->error);
        return -1;
    }
    r->timer_hz = p->timer_hz;
    phase = W3_PHASE_IDENTITY; r->phase = phase;
    /* No PL transaction occurs until every S2.1--S2.4 permit passed above. */
    if (p->live_guard(p->ctx) != 0) {
        r->error = W3_ERR_PREFLIGHT; fail_at(r, phase, r->error); return -1;
    }
    if (check_identity(p, r) || read_idle(p, r, 1U)) {
        fail_at(r, phase, r->error); return -1;
    }
    if (p->irq63_pending(p->ctx, &iar) != 0 || iar != UINT32_C(1023)) {
        r->error = W3_ERR_IRQ; fail_at(r, phase, r->error); return -1;
    }
    phase = W3_PHASE_LAYOUT; r->phase = phase;
    if (p->live_guard(p->ctx) != 0) {
        r->error = W3_ERR_PREFLIGHT; fail_at(r, phase, r->error); return -1;
    }
    if (prepare_memory(p, &payload, r) != 0) {
        fail_at(r, phase, r->error); return -1;
    }
    p->system_barrier(p->ctx);
    phase = W3_PHASE_ARMED; r->phase = phase;
    /* Revalidate identity and idle immediately before descriptor writes. */
    if (p->live_guard(p->ctx) != 0) {
        r->error = W3_ERR_PREFLIGHT; fail_at(r, phase, r->error); return -1;
    }
    if (check_identity(p, r) || read_idle(p, r, 1U) ||
        write_descriptor(p, &payload, r) != 0) {
        fail_at(r, phase, r->error); return -1;
    }
    p->system_barrier(p->ctx);
    if (p->live_guard(p->ctx) != 0) {
        r->error = W3_ERR_PREFLIGHT; fail_at(r, phase, r->error); return -1;
    }
    if (check_identity(p, r) || read_idle(p, r, 0U)) {
        fail_at(r, phase, r->error); return -1;
    }
    if (p->irq63_pending(p->ctx, &iar) != 0 || iar != UINT32_C(1023)) {
        r->error = W3_ERR_IRQ; fail_at(r, phase, r->error); return -1;
    }
    if (get_ticks(p, &now, r) != 0) {
        fail_at(r, phase, r->error); return -1;
    }
    r->start_ticks = now;
    /* Exactly one START write. Any ambiguous return is terminal isolation. */
    if (write32(p, REG_CONTROL, 1U) != 0) {
        r->error = W3_ERR_MMIO_IO; fail_at(r, phase, r->error); return -1;
    }
    p->system_barrier(p->ctx);
    phase = W3_PHASE_SUBMITTED; r->phase = phase;
    if (wait_irq(p, r->start_ticks, timeout_ticks, r) != 0) {
        fail_at(r, phase, r->error); return -1;
    }
    phase = W3_PHASE_IRQ_DELIVERED; r->phase = phase;
    /* A lost live clock/identity/GP0-bound permit forbids even a status read. */
    if (p->live_guard(p->ctx) != 0) {
        r->error = W3_ERR_PREFLIGHT; fail_at(r, phase, r->error); return -1;
    }
    if (check_identity(p, r) != 0) {
        fail_at(r, phase, r->error); return -1;
    }
    /* The delivered IRQ must be the one terminal transition; never accept
     * BUSY, OFFLINE, an error, a drifted descriptor, or partial counters. */
    if (verify_terminal(p, &payload, r) != 0) {
        fail_at(r, phase, r->error); return -1;
    }
    if (get_ticks(p, &now, r) != 0 || now < r->start_ticks ||
        now - r->start_ticks >= timeout_ticks) {
        if (r->error == W3_ERR_NONE) r->error = W3_ERR_TIMEOUT;
        fail_at(r, phase, r->error); return -1;
    }
    if (acknowledge_and_eoi(p, &payload, timeout_ticks, r) != 0) {
        fail_at(r, phase, r->error); return -1;
    }
    if (r->eoi_ticks - r->start_ticks >= timeout_ticks) {
        r->error = W3_ERR_TIMEOUT; fail_at(r, phase, r->error); return -1;
    }
    phase = W3_PHASE_ACKED; r->phase = phase;
    p->system_barrier(p->ctx);
    if (get_ticks(p, &r->visible_ticks, r) != 0) {
        fail_at(r, phase, r->error); return -1;
    }
    if (r->visible_ticks < r->start_ticks ||
        r->visible_ticks - r->start_ticks >= timeout_ticks) {
        r->error = W3_ERR_TIMEOUT; fail_at(r, phase, r->error); return -1;
    }
    phase = W3_PHASE_GOLDEN_CHECK; r->phase = phase;
    if (verify_guards(p, &payload, r) != 0) {
        fail_at(r, phase, r->error); return -1;
    }
    if (compare_region(p, payload.desc.a_base, payload.a,
                       payload.desc.a_bytes, 0U, r) != 0 ||
        compare_region(p, payload.desc.b_base, payload.bpanel,
                       payload.desc.b_bytes, 0U, r) != 0) {
        if (r->error == W3_ERR_NONE) r->error = W3_ERR_INPUT_BINDING;
        fail_at(r, phase, r->error); return -1;
    }
    r->mismatches = 0U;
    if (compare_region(p, payload.desc.c_base, payload.golden,
                       payload.desc.c_bytes, W3_OUTPUTS, r) != 0) {
        if (r->error == W3_ERR_NONE) r->error = W3_ERR_GOLDEN;
        fail_at(r, phase, r->error); return -1;
    }
    /* Late delivery or a frozen timebase invalidates even a matching C. */
    if (p->irq63_pending(p->ctx, &iar) != 0 || iar != UINT32_C(1023)) {
        r->error = W3_ERR_LATE_EVENT; fail_at(r, phase, r->error); return -1;
    }
    if (get_ticks(p, &r->verification_ticks, r) != 0 ||
        r->verification_ticks == r->irq_ticks) {
        fail_at(r, phase, W3_ERR_TIMER); return -1;
    }
    r->phase = W3_PHASE_SUCCESS;
    r->failure_phase = W3_PHASE_RESET; /* zero means no failure was observed */
    r->error = W3_ERR_NONE;
    return 0;
}
