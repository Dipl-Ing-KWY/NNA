/* Emulator only. No board loader, FSBL handoff, or direct access to a PC adapter.
 * The former function at 0x2a94 and its exact verified data are mapped only in
 * the isolated instruction model. This file alone cannot initialize a board. */
typedef unsigned int u32;
typedef struct { u32 base, length, offset; } table;
#include "ps7_bound.h"

typedef struct {
    u32 magic, stage, reason, commit;
    u32 completed, current, reads, token, vector, revision, in_call, pcfg;
} report;
#define R ((volatile report *)0x27000u)
#define READ(x) (*(volatile const u32 *)(x))
#define BARRIER() __asm__ volatile ("dsb sy" ::: "memory")

__attribute__((noreturn, noinline))
static void finish(u32 reason) {
    if (!R->reason && !R->commit) {
        R->reason = reason;
        BARRIER();
        R->commit = 0x5041524bu;
    }
    __asm__ volatile ("b sandbox_park");
    __builtin_unreachable();
}

/* The model binds exact copies of all 15 tables extracted from independently
 * checked XSA and ELF bytes. Check lengths, termination and operations before
 * allowing the first simulated device read. Code and tables are then RX / RO. */
static void validate(const table *t) {
    unsigned n = 0;
    while (n < t->length) {
        u32 opcode = READ(t->base + 4*n);
        if (!opcode && n+1 == t->length && expected[t->offset+n] == 0) return;
        if (opcode != 0x22 && opcode != 0x33 && opcode != 0x42) finish(6);
        unsigned step = (opcode & 15u)+1;
        if (step >= t->length-n) finish(6);
        for (unsigned j = 0; j < step; ++j, ++n)
            if (READ(t->base + 4*n) != expected[t->offset+n]) finish(6);
    }
    finish(6);
}

static void permission(u32 phase) {
    R->stage = phase;
    R->reads = 0;
    BARRIER();
    for (unsigned n = 1; n <= 4096; ++n) {
        u32 token = READ(0x27100u);
        R->reads = n;
        R->token = token;
        if (token == phase) return;
        if (token != phase-1) finish(2);
    }
    finish(1);
}

__attribute__((noreturn))
void sandbox_run(void) {
    R->magic = 0x53494d31u;
    u32 revision = READ(0x27104u);
    R->revision = revision;
    if (revision < 1 || revision > 3) finish(9);
    const table *set = bank[revision-1];
    for (unsigned i = 0; i < 5; ++i) validate(&set[i]);
    for (unsigned i = 0; i < 5; ++i) {
        if (!(i & 1u)) permission(1+(i>>1));
        R->current = set[i].base;
        R->in_call = 1;
        BARRIER();
        /* Model-only jump to the copied interpreter, bounded at 64 retries. */
        int code = ((int (*)(u32))0x2a94u)(set[i].base);
        R->in_call = 0;
        if (code != 0) finish(7);
        R->completed = i+1;
    }
    R->current = 0xf800700cu;
    R->in_call = 1;
    BARRIER();
    u32 sample = READ(0xf800700cu);
    R->pcfg = sample;
    R->in_call = 0;
    finish((sample & 4u) ? 8u : 4u);
}
