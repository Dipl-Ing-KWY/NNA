/* W3 single-entry offline experiment. Not an FSBL, Linux image or field transport.
 * PS initialization uses only a translated, private register aperture. The
 * original observer is a separate, unchanged payload staged by this guest. */
typedef unsigned int u32;
typedef struct { u32 op, pa, mask, value; } command;
#include "bound_tables.h"

#define WORD(pa) (*(volatile u32 *)(pa))
#define PS(pa) WORD(((u32)(pa)) ^ 0xc0000000u)
#define PORT(off) WORD(0x30000000u+(off))
#define S ((volatile state *)0x2d000u)
#define SYNC() __asm__ volatile ("dsb sy" ::: "memory")
typedef struct {
    u32 magic, epoch, stage, first, table, attempts, blocks, verified, words, ops, last, reserved;
} state;
extern void tail(void);
extern void silent(void) __attribute__((noreturn));
extern void enter_observer(void) __attribute__((noreturn));

static __attribute__((noreturn,noinline)) void fail(u32 detail) {
    if (!S->first) {
        S->first = (S->stage << 16) | detail;
        SYNC();
        PORT(8) = (S->epoch << 8) | 15u;
    }
    silent();
}
#define REQUIRE(test, code) do { if (!(test)) fail(code); } while (0)

/* The testbench supplies a new completion ack from the independent RTL
 * domain. A returned-word limit is not a bound for a nonreturning access. */
static void advance(u32 phase) {
    u32 event = (S->epoch << 8) | phase;
    REQUIRE(S->stage == phase && phase <= 5 && S->first == 0, 1);
    SYNC();
    PORT(8) = event;
    SYNC();
    for (u32 n = 0; n < 128; ++n) {
        u32 answer = PORT(12);
        if (answer == event) {
            S->stage = phase+1;
            return;
        }
        REQUIRE(answer == (phase == 1 ? 0u : event-1), 2);
    }
    fail(3);
}

static void core(void) {
    u32 mask, id, vector, status;
    __asm__ volatile ("mrs %0, cpsr" : "=r"(mask));
    __asm__ volatile ("mrc p15,0,%0,c0,c0,5" : "=r"(id));
    __asm__ volatile ("mrc p15,0,%0,c12,c0,0" : "=r"(vector));
    __asm__ volatile ("mrc p15,0,%0,c1,c0,0" : "=r"(status));
    REQUIRE((mask & 0x3ffu) == 0x1dfu && !(id & 255) && vector == 0x20000 &&
            !(status & 0x42003005), 4);
}

static void isolated(u32 held, u32 lock) {
    core();
    REQUIRE(PORT(4) == 0x3fu && S->epoch == PORT(0), 5);
    REQUIRE(PS(0xf800025c) == 0 && PS(0xf8000244) == held && PS(0xf800000c) == lock, 6);
    u32 done = PS(0xf800700c);
    S->last = done;
    REQUIRE(!(done & 4), 7);
    u32 levels = PS(0xf8000900) & 15;
    REQUIRE((levels == 0 || levels == 10) && (PS(0xf8000240) & 15) == 15 &&
            (PS(0xf8007000) & 0xc0000000u) == 0x40000000u, 8);
    REQUIRE(PS(0xf8005000) == 0x1c0 && !(PS(0xf8f00628) & 1) &&
            (PS(0xf8007014) & 0xc1f7f000u) == 0x40000000u &&
            !(PS(0xf8003000) & 15) && !(PS(0xf8003d00) & 1) &&
            (PS(0xf8003e00) & 0x70) == 0x70, 9);
    for (u32 i = 0; i < 8; ++i) REQUIRE(!(PS(0xf8003100u+8*i) & 15), 10);
    REQUIRE(PS(0xf8f00000) == 3 && PS(0xf8f00004) == 0x511 &&
            PS(0xf8f00040) == 0x100000 && PS(0xf8f00044) == 0xffe00000u &&
            PS(0xf8f02100) == 0 && PS(0xf8000910) == 0x18, 11);
}
static void ready(u32 held, u32 lock) {
    isolated(held, lock);
    REQUIRE(PS(0xf8000170) == 0x300600 && PS(0xf8000108) == 0x36008 &&
            PS(0xf800010c) == 63 && !PS(0xf8000178) && PS(0xf8006054) == 1, 12);
}

static void initialize(void) {
    u32 silicon = PS(0xf8007080) >> 28;
    REQUIRE(silicon < 3, 13);
    /* Tables come from byte-compared, pinned XSA and ELF, reside in guest
     * read-only memory, and have a fixed compiled-in extent for each revision. */
    for (u32 i = 0; i < 5; ++i) {
        S->table = i+1;
        for (u32 j = offsets[silicon][i]; j < offsets[silicon][i+1]; ++j) {
            const command *cmd = &commands[j];
            if (cmd->op == 0x22) {
                PS(cmd->pa) = cmd->value;
            } else if (cmd->op == 0x33) {
                u32 before = PS(cmd->pa);
                PS(cmd->pa) = (before & ~cmd->mask) | (cmd->mask & cmd->value);
            } else if (cmd->op == 0x42) {
                u32 n;
                for (n = 1; n <= 65; ++n) {
                    S->attempts = n;
                    if ((PS(cmd->pa) & cmd->mask) != 0) break;
                }
                REQUIRE(n <= 65, 14);
            } else fail(15);
            ++S->ops;
        }
        SYNC();
    }
}

static void transfer(u32 write) {
    const u32 base[3] = {0x08000000, 0x080b7000, 0x08200000};
    const u32 lengths[3] = {747296, 70672, 464};
    const volatile u32 *input = (const volatile u32 *)0x04000000;
    for (u32 region = 0; region < 3; ++region) {
        volatile u32 *dst = (volatile u32 *)base[region];
        for (u32 pos = 0; pos < lengths[region]/4;) {
            u32 n = lengths[region]/4-pos;
            if (n > 8192) n = 8192;
            if (write) {
                for (u32 i = 0; i < n; ++i) dst[pos+i] = input[i];
                SYNC();
            }
            for (u32 i = 0; i < n; ++i) REQUIRE(dst[pos+i] == input[i], 16);
            input += n;
            pos += n;
            if (write) {
                S->words += n;
                ++S->blocks;
            } else ++S->verified;
        }
    }
}

__attribute__((noreturn)) void chain(void) {
    for (u32 i = 0; i < sizeof(state)/4; ++i)
        if (WORD(0x2d000u+4*i)) silent();
    u32 epoch = PORT(0);
    if (!epoch || epoch > 255 || PORT(12)) silent();
    S->epoch = epoch;
    S->stage = 1;
    S->magic = 0x57334331;
    SYNC();
    __asm__ volatile ("mov r7, #0xa5" ::: "memory"); /* reserved with -ffixed-r7 */
    isolated(0, 1);
    initialize();
    ready(0, 1);
    advance(1);

    /* Unlike the legacy branch, no REBOOT_STATUS tagging, PCAP unlock,
     * SLCR-open handoff, fabric release, or command to load the PL. */
    ready(0, 1);
    REQUIRE(!(PS(0xf8000258) & 0xf0000000u), 17);
    advance(2);

    ready(0, 1);
    PS(0xf8000008) = 0xdf0d;
    SYNC();
    REQUIRE(PS(0xf800000c) == 0 && !PS(0xf8000244), 18);
    PS(0xf8000244) = 2;
    SYNC();
    REQUIRE(PS(0xf8000244) == 2 && !PS(0xf800000c), 19);
    PS(0xf8000244) = 0x22;
    SYNC();
    REQUIRE(PS(0xf8000244) == 0x22 && !PS(0xf800000c), 20);
    PS(0xf8000004) = 0x767b;
    SYNC();
    ready(0x22, 1);
    advance(3);

    ready(0x22, 1);
    tail();
    ready(0x22, 1);
    advance(4);

    ready(0x22, 1);
    for (u32 i = 0; i < 464; i += 4) REQUIRE(!WORD(0x08200000u+i), 23);
    transfer(1);
    REQUIRE(S->blocks == 27 && S->words == 204608, 21);
    ready(0x22, 1);
    advance(5);

    ready(0x22, 1);
    transfer(0);
    REQUIRE(S->verified == 27, 22);
    ready(0x22, 1);
    /* Only the independent external observer is allowed to supply event 6. */
    enter_observer();
}
