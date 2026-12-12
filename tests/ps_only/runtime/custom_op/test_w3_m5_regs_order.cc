extern "C" {
#include "asr_matrix_w0_regs.h"
}
#include "asr_w3_ffn3_profile.h"

#include <algorithm>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

extern "C" int asr_matrix_w0_backing_qualifies(const asr_matrix_w0_backing_lease* lease,
                                               const void* owner) {
    return lease && owner && lease->state == ASR_MATRIX_W0_BACKING_SEALED &&
        lease->permanent_owner_identity == owner;
}
extern "C" int asr_matrix_w0_backing_contains(const asr_matrix_w0_backing_lease* lease,
                                               const void* owner, unsigned int, __u64, __u64) {
    return asr_matrix_w0_backing_qualifies(lease, owner);
}

namespace {
struct Sim {
    asr_matrix_w0_regs regs{};
    asr_matrix_w0_backing_lease lease{};
    int owner_marker = 1;
    bool gate_during_wait = false;
    bool identity_drift_during_wait = false;
    bool identity_drift_on_ack = false;
    bool gated = false;
    bool wait_returned = false;
    bool acked = false;
    __u32 id = ASR_W3_FFN3_ID, build = ASR_W3_FFN3_BUILD;
    __u32 config = ASR_W3_FFN3_CONFIG, abi = ASR_W3_FFN3_ABI;
    unsigned irq_reads_after_wait = 0, terminal_reads_after_wait = 0;
    unsigned status_reads_after_ack = 0, ack_count = 0, sync_count = 0;
    unsigned acquire_count = 0, publish_count = 0;
    std::vector<std::string> trace;

    static int read32(void* ctx, __u32 offset, __u32* value) {
        auto& s = *static_cast<Sim*>(ctx);
        s.trace.push_back("read:" + std::to_string(offset));
        switch (offset) {
        case ASR_W0_REG_ID: *value = s.id; break;
        case ASR_W0_REG_BUILD: *value = s.build; break;
        case ASR_W0_REG_CONFIG: *value = s.config; break;
        case ASR_W0_REG_ABI: *value = s.abi; break;
        case ASR_W0_REG_STATUS:
            if (s.acked) ++s.status_reads_after_ack;
            *value = s.acked ? ASR_W0_STATUS_READY : ASR_W0_STATUS_COMPLETE;
            break;
        case ASR_W0_REG_ERROR: *value = 0; break;
        case ASR_W0_REG_NODE: *value = 2; break;
        case ASR_W0_REG_GEN_LO: *value = 1; break;
        case ASR_W0_REG_GEN_HI: *value = 0; break;
        case ASR_W0_REG_RD_BYTES: *value = 143360; break;
        case ASR_W0_REG_WR_BYTES: *value = 24576; break;
        case ASR_W0_REG_RD_PENDING: case ASR_W0_REG_WR_PENDING: *value = 0; break;
        case ASR_W0_REG_IRQ_SOURCE:
            if (s.wait_returned && !s.acked) ++s.irq_reads_after_wait;
            *value = ASR_W0_IRQ_SOURCE_V1 | (s.acked ? 0u : ASR_W0_IRQ_SOURCE_ASSERTED);
            break;
        default: *value = 0; break;
        }
        if (s.wait_returned && !s.acked && offset >= ASR_W0_REG_STATUS &&
            offset != ASR_W0_REG_IRQ_SOURCE)
            ++s.terminal_reads_after_wait;
        return 0;
    }
    static int write32(void* ctx, __u32 offset, __u32 value) {
        auto& s = *static_cast<Sim*>(ctx);
        s.trace.push_back("write:" + std::to_string(offset));
        if (offset == ASR_W0_REG_CONTROL && value == ASR_W0_CMD_ACK) {
            ++s.ack_count; s.acked = true;
            if (s.identity_drift_on_ack) ++s.config;
        }
        return 0;
    }
    static int clock_snapshot(void* ctx, asr_w0_clock_snapshot* out) {
        auto& s = *static_cast<Sim*>(ctx); s.trace.push_back("clock");
        *out = {0x00300600, s.gated ? 1u : 0u, 0x00036000, 0, 0x3f,
                33333333, 99999999, 1};
        return 0;
    }
    static int wait_irq(void* ctx) {
        auto& s = *static_cast<Sim*>(ctx); s.trace.push_back("wait");
        s.wait_returned = true;
        if (s.gate_during_wait) s.gated = true;
        if (s.identity_drift_during_wait) ++s.config;
        return 0;
    }
    static int synchronize_irq(void* ctx) {
        auto& s = *static_cast<Sim*>(ctx); s.trace.push_back("sync"); ++s.sync_count;
        return 1;
    }
    static int validate_tokens(void*, const asr_matrix_job_v1*, const asr_matrix_dma_job*) { return 1; }
    asr_matrix_w0_regs_io io() {
        return {this, read32, write32, clock_snapshot, wait_irq, synchronize_irq, validate_tokens};
    }
};

bool check(bool value, const char* message) {
    if (!value) std::cerr << "FAIL W3 M5 register order: " << message << '\n';
    return value;
}
asr_matrix_dma_job job() { return {0x1000, 0x2000, 0x3000, 7, 2, 1}; }
asr_matrix_job_v1 descriptor() { return {1, 2, 1, 0, 1, 2, 3, 7}; }
void setup(Sim& s) {
    s.lease.state = ASR_MATRIX_W0_BACKING_SEALED;
    s.lease.permanent_owner_identity = &s.owner_marker;
    s.regs.state = ASR_W0_REGS_UNBOUND;
    auto io = s.io();
    if (!asr_matrix_w0_regs_init(&s.regs, &io, &s.lease, &s.owner_marker))
        throw std::runtime_error("register provider init");
    s.regs.state = ASR_W0_REGS_STARTED;
    s.regs.request = descriptor(); s.regs.job = job(); s.regs.last_generation = 1;
}
int ack_cb(void* ctx) { return asr_matrix_w0_regs_ack_and_quiesce_irq(&static_cast<Sim*>(ctx)->regs); }
int acquire_cb(void* ctx) { static_cast<Sim*>(ctx)->trace.push_back("acquire"); ++static_cast<Sim*>(ctx)->acquire_count; return 1; }
void publish_cb(void* ctx) { static_cast<Sim*>(ctx)->trace.push_back("publish"); ++static_cast<Sim*>(ctx)->publish_count; }

bool test_stable_retirement() {
    Sim s; setup(s);
    auto j = job();
    asr_w0_terminal out{};
    if (asr_matrix_w0_regs_wait_terminal(&s.regs, &j, &out)) return false;
    asr_matrix_owner owner{ASR_MATRIX_BUSY, j.generation};
    const asr_w0_retire_ops retire{ack_cb, acquire_cb, publish_cb};
    if (!asr_w0_finish(&owner, &j, &out, &retire, &s) ||
        asr_w0_finish(&owner, &j, &out, &retire, &s)) return false;
    const std::vector<std::string> guard{"clock", "read:0", "read:4", "read:8", "read:12"};
    const std::vector<std::string> terminal{"read:20", "read:24", "read:28", "read:32", "read:36",
        "read:64", "read:68", "read:72", "read:76", "read:20"};
    const std::vector<std::string> ready{"read:20", "read:24", "read:72", "read:76", "read:96"};
    std::vector<std::string> ordered{"wait"};
    auto append = [&](const std::vector<std::string>& items) {
        ordered.insert(ordered.end(), items.begin(), items.end());
    };
    for (unsigned i = 0; i < 2; ++i) {
        append(guard); append({"read:96"}); append(guard); append(terminal);
    }
    append({"read:96", "write:16"}); append(guard); append(ready);
    append({"sync"}); append(guard); append(ready); append({"acquire", "publish"});
    if (s.trace != ordered) {
        for (const auto& event : s.trace) std::cerr << event << ' ';
        return false;
    }
    for (const auto& event : s.trace) std::cout << event << ' ';
    std::cout << "generation=" << out.generation << '\n';
    return check(owner.state == ASR_MATRIX_IDLE && out.generation == j.generation &&
                 s.ack_count == 1 && s.sync_count == 1 && s.acquire_count == 1 && s.publish_count == 1,
                 "one ordered successful retirement, no duplicate publication");
}

bool test_wait_clock_gate() {
    Sim s; s.gate_during_wait = true; setup(s);
    auto j = job(); asr_w0_terminal out{};
    const int ret = asr_matrix_w0_regs_wait_terminal(&s.regs, &j, &out);
    const auto wait = std::find(s.trace.begin(), s.trace.end(), "wait");
    const auto clock = std::find(wait, s.trace.end(), "clock");
    return check(ret != 0 && s.regs.state == ASR_W0_REGS_FAULT &&
                 wait != s.trace.end() && clock != s.trace.end() &&
                 s.irq_reads_after_wait == 0 && s.terminal_reads_after_wait == 0 &&
                 s.ack_count == 0 && s.publish_count == 0,
                 "clock gate during wait must fail before IRQ/terminal MMIO, ACK, or C publish");
}

bool test_wait_identity_drift() {
    Sim s; s.identity_drift_during_wait = true; setup(s);
    auto j = job(); asr_w0_terminal out{};
    const int ret = asr_matrix_w0_regs_wait_terminal(&s.regs, &j, &out);
    return check(ret != 0 && s.regs.state == ASR_W0_REGS_FAULT &&
                 s.irq_reads_after_wait == 0 && s.terminal_reads_after_wait == 0 &&
                 s.ack_count == 0 && s.publish_count == 0,
                 "identity drift during wait must fail before IRQ/terminal reads or ACK");
}

bool test_identity_drift_after_ack_blocks_publish() {
    Sim s; setup(s);
    s.regs.state = ASR_W0_REGS_TERMINAL;
    s.regs.request = descriptor(); s.regs.job = job(); s.regs.last_generation = 1;
    s.regs.terminal = {1, ASR_W0_STATUS_COMPLETE, 0, 2, 143360, 24576, 0, 0};
    s.identity_drift_on_ack = true;
    asr_matrix_owner owner{ASR_MATRIX_BUSY, 1};
    auto j = job();
    asr_w0_terminal terminal{1, 2, 0, 2, 143360, 24576, 0, 0};
    const asr_w0_retire_ops retire{ack_cb, acquire_cb, publish_cb};
    const int retired = asr_w0_finish(&owner, &j, &terminal, &retire, &s);
    const auto ack = std::find(s.trace.begin(), s.trace.end(), "write:16");
    const auto clock_after_ack = ack == s.trace.end() ? s.trace.end() :
        std::find(ack + 1, s.trace.end(), "clock");
    return check(!retired && owner.state == ASR_MATRIX_OFFLINE && s.ack_count == 1 &&
                 clock_after_ack != s.trace.end() && s.status_reads_after_ack == 0 &&
                 s.sync_count == 0 && s.acquire_count == 0 && s.publish_count == 0,
                 "post-ACK identity drift must be checked before READY and block C publication");
}
}

int main() {
#ifndef ASR_W3_P1_LINUX
    std::cerr << "FAIL W3 M5 register order: compile requires ASR_W3_P1_LINUX\n";
    return 1;
#else
    const bool ok = test_stable_retirement() && test_wait_clock_gate() && test_wait_identity_drift() &&
        test_identity_drift_after_ack_blocks_publish();
    if (ok) std::cout << "PASS W3 M5 register order: one stable retirement, no publication on wait or ACK drift\n";
    return ok ? 0 : 1;
#endif
}
