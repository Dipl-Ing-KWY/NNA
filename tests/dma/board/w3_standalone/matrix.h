#ifndef W3_STANDALONE_MATRIX_H
#define W3_STANDALONE_MATRIX_H

/*
 * W3-P1 RAM-only matrix test controller, specification v0.1 (P7-003).
 * This interface is freestanding C11: no libc, allocation, or host headers.
 * The board implementation supplies the platform callbacks and embedded
 * input/golden arrays; host verification supplies different callbacks to the
 * exact same w3_matrix_run() state machine.
 */
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define W3_MMIO_BASE       UINT32_C(0x43c40000)
#define W3_MMIO_SPAN       UINT32_C(0x00010000)
#define W3_GIC_INTID       UINT32_C(63)
#define W3_REPORT_BASE     UINT32_C(0x08200000)
#define W3_REPORT_LIMIT    UINT32_C(0x08400000)
#define W3_DATA_LOW        UINT32_C(0x08000000)
#define W3_DATA_HIGH       UINT32_C(0x10000000)
#define W3_GUARD_BYTES     UINT32_C(4096)
#define W3_OUTPUTS         UINT32_C(6144)
#define W3_GUARD_PATTERN   UINT8_C(0xA7)
#define W3_C_POISON        UINT8_C(0xD3)
/* Candidate offline qualification threshold only; not a hardware permit. */
#define W3_CANDIDATE_MAX_CLOCK_ERROR_PPM UINT32_C(10000)
#define W3_PLATFORM_ABI_VERSION UINT32_C(1)
#define W3_REPORT_ABI_VERSION   UINT32_C(1)

typedef enum w3_matrix_job {
    W3_JOB_FFN3 = 0,
    W3_JOB_OUT = 1
} w3_matrix_job;

typedef enum w3_matrix_phase {
    W3_PHASE_RESET = 0,
    W3_PHASE_PREFLIGHT,
    W3_PHASE_IDENTITY,
    W3_PHASE_LAYOUT,
    W3_PHASE_ARMED,
    W3_PHASE_SUBMITTED,
    W3_PHASE_IRQ_DELIVERED,
    W3_PHASE_ACKED,
    W3_PHASE_GOLDEN_CHECK,
    W3_PHASE_SUCCESS,
    W3_PHASE_ISOLATED
} w3_matrix_phase;

typedef enum w3_matrix_error {
    W3_ERR_NONE = 0,
    W3_ERR_BAD_ARGUMENT,
    W3_ERR_REENTRY,
    W3_ERR_PREFLIGHT,
    W3_ERR_CLOCK,
    W3_ERR_TIMER,
    W3_ERR_IDENTITY,
    W3_ERR_NON_IDLE,
    W3_ERR_DESCRIPTOR,
    W3_ERR_INPUT_BINDING,
    W3_ERR_MEMORY_LAYOUT,
    W3_ERR_GUARD,
    W3_ERR_MMIO_IO,
    W3_ERR_READBACK,
    W3_ERR_TIMEOUT,
    W3_ERR_IRQ,
    W3_ERR_STATUS,
    W3_ERR_COUNTERS,
    W3_ERR_TERMINAL,
    W3_ERR_ACK,
    W3_ERR_GOLDEN,
    W3_ERR_LATE_EVENT
} w3_matrix_error;

/* Every permit is an affirmative same-session platform attestation.  The
 * callback must leave all fields zero unless it proves them; no field may be
 * inferred from a build flag, old log, or nominal configuration. */
typedef struct w3_matrix_attestation {
    uint32_t version;
    uint32_t board_part_ok;          /* exact Zynq-7020 / xc7z020clg400-2 */
    uint32_t boot_jtag_sd_removed;   /* cold POR, original SD removed */
    uint32_t no_os_or_other_debugger;
    uint32_t cpu0_exclusive;
    uint32_t cpu1_held_reset;
    uint32_t all_other_masters_quiescent;
    uint32_t ddr_exclusive_range;    /* complete [08000000,10000000) lease */
    uint32_t elf_and_report_nonoverlap;
    uint32_t arm_privileged_cpu0;
    uint32_t mmu_dcache_icache_off;
    uint32_t pl310_disabled_clean;
    uint32_t no_cached_alias_or_dma_speculation;
    uint32_t ps_init_identity_ok;
    uint32_t bitstream_identity_ok;
    uint32_t fabric_postconfig_ok;
    uint32_t hp0_hp2_reset_and_quiescence_proven;
    uint32_t gp0_access_upper_bound_proven;
    uint32_t irq63_cpu0_exclusive_configured;
    uint32_t independent_timer_valid;
    uint32_t input_payload_hashes_ok;
    uint32_t ps_clock_tree_identity_ok;
    uint32_t fclk0_ungated_no_bypass;
    uint32_t clock_measurement_accepted; /* independently reviewed in this session */
    uint32_t authorized_job;             /* one frozen build choice: enum below */
    uint64_t measured_fclk0_hz;
    uint32_t measured_clock_error_ppm;
    uint32_t session_nonce_hi;
    uint32_t session_nonce_lo;
} w3_matrix_attestation;

typedef struct w3_matrix_job_desc {
    uint32_t node;
    uint32_t generation;
    uint32_t generation_hi;
    uint32_t za;
    uint32_t k;
    uint32_t a_base;
    uint32_t a_bytes;
    uint32_t b_base;
    uint32_t b_bytes;
    uint32_t c_base;
    uint32_t c_bytes;
    uint32_t a_guard_before;
    uint32_t b_guard_before;
    uint32_t c_guard_before;
} w3_matrix_job_desc;

typedef struct w3_matrix_platform {
    uint32_t abi_version;
    /* One-shot capture of all PS-only permits; must not access PL/MMIO/DMA.
     * Every int callback in this interface returns 0 on success, nonzero on
     * failure. All addresses passed below are absolute physical addresses. */
    int (*preflight)(void *ctx, w3_matrix_attestation *out);
    /* Recheck same-session PS clock/identity and GP0 hard-bound permit. Must
     * not touch PL; 0 means unchanged and still proven, nonzero fail-closed. */
    int (*live_guard)(void *ctx);
    /* Physical uncached/device-safe memory access over the leased DDR range. */
    int (*mem_read)(void *ctx, uint32_t pa, void *dst, uint32_t bytes);
    int (*mem_write)(void *ctx, uint32_t pa, const void *src, uint32_t bytes);
    /* Permitted only after PS-only permits and GP0 bound are checked. */
    int (*mmio_read32)(void *ctx, uint32_t pa, uint32_t *value);
    int (*mmio_write32)(void *ctx, uint32_t pa, uint32_t value);
    /* Full system/device ordering barrier; not a compiler-only barrier. */
    void (*system_barrier)(void *ctx);
    /* Monotonic, independent timer. Returns raw ticks and its frequency. */
    int (*timer_read)(void *ctx, uint64_t *ticks);
    uint64_t timer_hz;
    /* Read the CPU-interface IAR exactly once. Store its raw token in `iar`;
     * INTID 63 means delivered, spurious ID 1023 means no IRQ, every other
     * ID is an error. irq63_complete writes EOI for that saved token exactly
     * once, and is callable only after successful MMIO ACK and IRQ-source
     * deassertion. The state machine then reads IAR once more and requires
     * spurious ID 1023 as the clean post-EOI check. */
    int (*irq63_pending)(void *ctx, uint32_t *iar);
    int (*irq63_complete)(void *ctx);
    void *ctx;
} w3_matrix_platform;

typedef struct w3_matrix_report {
    uint32_t abi_version;
    uint32_t phase;
    uint32_t failure_phase; /* phase at first error; retained when isolated */
    uint32_t error;
    uint32_t job;
    uint32_t node;
    uint32_t generation;
    uint32_t generation_hi;
    uint64_t measured_fclk0_hz;
    uint32_t measured_clock_error_ppm;
    uint32_t session_nonce_hi;
    uint32_t session_nonce_lo;
    uint32_t id_words[4];
    uint32_t pre_submit_state;
    uint32_t pre_submit_error;
    uint32_t irq_source_before;
    uint32_t irq_source_after;
    uint32_t terminal_state;
    uint32_t terminal_error;
    uint32_t counters[10]; /* offsets 0x38..0x5c, raw and unsaturated required */
    uint64_t start_ticks;
    uint64_t irq_ticks;
    uint64_t ack_ticks;
    uint64_t visible_ticks;
    uint32_t mismatches;
    uint32_t first_mismatch_index;
    uint32_t expected_word;
    uint32_t observed_word;
    uint32_t guard_failures;
    uint32_t irq_deliveries;
    uint32_t irq_eois;
    uint32_t irq_iar_token;
    uint64_t timer_hz;
    uint64_t timer_last;
    uint64_t eoi_ticks;
    uint64_t verification_ticks;
    uint32_t reserved[8];
} w3_matrix_report;

/* One executable image may attempt one job only.  The only legal sequence is
 * FFN3 in a fresh cold-boot session; OUT requires a separate authorized cold
 * boot. `job` must equal the immutable build choice attested in preflight.
 * Failure latches ISOLATED and never retries, aborts, ACKs, or releases
 * the memory lease.  `timeout_ticks` is a caller-provided bounded budget. */
int w3_matrix_run(const w3_matrix_platform *platform, w3_matrix_job job,
                  uint64_t timeout_ticks, w3_matrix_report *report);

/* Fixed immutable payload symbols supplied by the platform build.  Hashes
 * are checked by preflight against the frozen reference manifest. */
extern const uint8_t w3_ffn3_a_u8[];
extern const uint8_t w3_ffn3_bpanel_i8[];
extern const uint8_t w3_ffn3_c_i32le[];
extern const uint8_t w3_out_a_u8[];
extern const uint8_t w3_out_bpanel_i8[];
extern const uint8_t w3_out_c_i32le[];

#ifdef __cplusplus
}
#endif
#endif
