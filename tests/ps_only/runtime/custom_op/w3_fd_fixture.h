#pragma once
#include "linux_ffn3_matrix_port.h"
#include "asr_w3_ffn3_uapi.h"

#include <algorithm>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <iterator>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

namespace w3verify {
using namespace asr;
using namespace asr::hal;
constexpr std::size_t kABytes = 20480, kBBytes = 122880, kCBytes = 24576;
constexpr std::size_t kCCount = 6144;

void check(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}
std::vector<std::uint8_t> bytes(const char* path) {
    std::ifstream in(path, std::ios::binary);
    check(bool(in), "fixture open");
    std::vector<std::uint8_t> out(std::istreambuf_iterator<char>(in), {});
    check(!in.bad(), "fixture read");
    return out;
}
std::vector<std::int32_t> oracle(const std::vector<std::uint8_t>& a,
                                const std::vector<std::uint8_t>& b,
                                std::uint8_t za) {
    check(a.size() == kABytes && b.size() == kBBytes, "oracle extents");
    std::vector<std::int32_t> out(kCCount);
    for (std::size_t m = 0; m != 32; ++m)
        for (std::size_t n = 0; n != 192; ++n) {
            std::int64_t sum = 0;
            for (std::size_t k = 0; k != 640; ++k) {
                const auto w = static_cast<std::int8_t>(b[k * 192 + n]);
                sum += (static_cast<int>(a[m * 640 + k]) - za) * w;
            }
            check(sum >= INT32_MIN && sum <= INT32_MAX, "oracle INT32 range");
            out[m * 192 + n] = static_cast<std::int32_t>(sum);
        }
    return out;
}

enum class Fault {
    none, open_error, stat_error, regular_file, query_error, bad_contract,
    bad_id, bad_build, bad_config, bad_abi, bad_clock_ctrl, bad_clock_gate,
    bad_clock_pll, bad_clock_strap, bad_clock_lock, bad_clock_ps_hz,
    bad_clock_ccf_hz, bad_clock_enable, bad_capability,
    alloc_error,
    short_b, write_eintr, short_a, submit_eintr, wait_timeout, wait_eintr,
    bad_generation, bad_node, bad_status, bad_error, bad_rd_bytes, bad_wr_bytes,
    bad_rd_pending, bad_wr_pending, bad_irq, bad_acquire, bad_echo, short_read, read_eintr,
    changed_identity, changed_clock
};
struct Fixture {
    Fault fault = Fault::none;
    unsigned opens = 0, stats = 0, queries = 0, allocs = 0, writes = 0;
    unsigned submits = 0, completions = 0, reads = 0, quarantines = 0, closes = 0;
    int bad_cap_index = -1;
    int fd = 57;
    int open_flags = 0;
    std::string path;
    std::vector<std::uint8_t> a, panel, c;
    asr_matrix_job_v1 descriptor{};

    static int open_device(void* p, const char* name, int flags) {
        auto& self = *static_cast<Fixture*>(p);
        ++self.opens; self.path = name; self.open_flags = flags;
        if (self.fault == Fault::open_error) { errno = ENOENT; return -1; }
        return self.fd;
    }
    static int stat_fd(void* p, int fd, struct stat* st) {
        auto& self = *static_cast<Fixture*>(p); ++self.stats;
        if (fd != self.fd || self.fault == Fault::stat_error) { errno = EBADF; return -1; }
        st->st_mode = self.fault == Fault::regular_file ? S_IFREG | 0600 : S_IFCHR | 0600;
        return 0;
    }
    static int ioctl_call(void* p, int fd, unsigned long request, void* arg) {
        auto& self = *static_cast<Fixture*>(p);
        check(fd == self.fd, "ioctl fd");
        if (request == ASR_W3_FFN3_QUERY) {
            ++self.queries;
            if (self.fault == Fault::query_error) { errno = EIO; return -1; }
            auto& q = *static_cast<asr_w3_ffn3_caps_v1*>(arg);
            q.version = ASR_W3_FFN3_CONTRACT; q.flags = 0xff;
            if (self.bad_cap_index >= 0) q.flags &= ~(1u << self.bad_cap_index);
            q.id = ASR_W3_FFN3_ID; q.build = ASR_W3_FFN3_BUILD;
            q.config = ASR_W3_FFN3_CONFIG; q.abi = ASR_W3_FFN3_ABI;
            q.fclk0_ctrl = 0x00300600; q.fclk0_gate = 0;
            q.iopll_ctrl = 0x00036000; q.boot_mode = 0; q.pll_status = 0x3f;
            q.ps_hz = 33333333; q.ccf_hz_lo = 99999999; q.ccf_hz_hi = 0;
            q.ccf_enabled = 1;
            switch (self.fault) {
            case Fault::bad_contract: ++q.version; break;
            case Fault::bad_id: ++q.id; break;
            case Fault::bad_build: ++q.build; break;
            case Fault::bad_config: ++q.config; break;
            case Fault::bad_abi: ++q.abi; break;
            case Fault::bad_clock_ctrl: q.fclk0_ctrl ^= 0x100; break;
            case Fault::bad_clock_gate: q.fclk0_gate = 1; break;
            case Fault::bad_clock_pll: q.iopll_ctrl |= 0x10; break;
            case Fault::bad_clock_strap: q.iopll_ctrl |= 0x8; q.boot_mode = 0x10; break;
            case Fault::bad_clock_lock: q.pll_status = 0; break;
            case Fault::bad_clock_ps_hz: ++q.ps_hz; break;
            case Fault::bad_clock_ccf_hz: q.ccf_hz_lo = 50000000; break;
            case Fault::bad_clock_enable: q.ccf_enabled = 0; break;
            default: break;
            }
            if (self.fault == Fault::changed_identity && self.queries >= 3) ++q.config;
            if (self.fault == Fault::changed_clock && self.queries >= 3) q.ccf_hz_lo = 50000000;
            return 0;
        }
        if (request == ASR_W3_FFN3_ALLOC) {
            ++self.allocs;
            if (self.fault == Fault::alloc_error) { errno = ENOMEM; return -1; }
            auto& h = *static_cast<asr_w3_ffn3_handles_v1*>(arg);
            h = {0x101, 0x102, 0x103}; return 0;
        }
        if (request == ASR_MATRIX_SUBMIT_V1) {
            ++self.submits;
            if (self.fault == Fault::submit_eintr) { errno = EINTR; return -1; }
            self.descriptor = *static_cast<asr_matrix_job_v1*>(arg);
            return 0;
        }
        if (request == ASR_W3_FFN3_COMPLETION) {
            ++self.completions;
            if (self.fault == Fault::wait_timeout) { errno = ETIMEDOUT; return -1; }
            if (self.fault == Fault::wait_eintr) { errno = EINTR; return -1; }
            auto& done = *static_cast<asr_w3_ffn3_completion_v1*>(arg);
            done.descriptor = self.descriptor;
            if (self.fault == Fault::bad_echo) ++done.descriptor.generation_lo;
            done.generation_lo = self.descriptor.generation_lo;
            done.generation_hi = self.descriptor.generation_hi;
            done.status = 2; done.error = 0; done.node = 2;
            done.rd_bytes = 143360; done.wr_bytes = kCBytes;
            done.rd_pending = 0; done.wr_pending = 0;
            done.flags = ASR_W3_DONE_IRQ_QUIESCED | ASR_W3_DONE_CPU_ACQUIRED;
            switch (self.fault) {
            case Fault::bad_generation: ++done.generation_lo; break;
            case Fault::bad_node: done.node = 1; break;
            case Fault::bad_status: done.status = 1; break;
            case Fault::bad_error: done.error = 1; break;
            case Fault::bad_rd_bytes: --done.rd_bytes; break;
            case Fault::bad_wr_bytes: --done.wr_bytes; break;
            case Fault::bad_rd_pending: done.rd_pending = 1; break;
            case Fault::bad_wr_pending: done.wr_pending = 1; break;
            case Fault::bad_irq: done.flags &= ~ASR_W3_DONE_IRQ_QUIESCED; break;
            case Fault::bad_acquire: done.flags &= ~ASR_W3_DONE_CPU_ACQUIRED; break;
            default: break;
            }
            self.make_c(); return 0;
        }
        if (request == ASR_W3_FFN3_DISCARD_A) return 0;
        if (request == ASR_W3_FFN3_QUARANTINE) { ++self.quarantines; return 0; }
        throw std::runtime_error("unexpected ioctl request");
    }
    static ssize_t write_bytes(void* p, int fd, const void* src, std::size_t n) {
        auto& self = *static_cast<Fixture*>(p); check(fd == self.fd, "write fd");
        ++self.writes;
        if (self.fault == Fault::write_eintr) { errno = EINTR; return -1; }
        if (self.writes == 1) {
            const auto* b = static_cast<const std::uint8_t*>(src);
            self.panel.assign(b, b + n);
            if (self.fault == Fault::short_b) return static_cast<ssize_t>(n - 1);
        } else {
            const auto* a = static_cast<const std::uint8_t*>(src);
            self.a.assign(a, a + n);
            if (self.fault == Fault::short_a) return static_cast<ssize_t>(n - 1);
        }
        return static_cast<ssize_t>(n);
    }
    static ssize_t read_bytes(void* p, int fd, void* dst, std::size_t n) {
        auto& self = *static_cast<Fixture*>(p); check(fd == self.fd, "read fd");
        ++self.reads;
        if (self.fault == Fault::read_eintr) { errno = EINTR; return -1; }
        check(self.c.size() == kCBytes && n == kCBytes, "private C extent");
        std::memcpy(dst, self.c.data(), n);
        if (self.fault == Fault::short_read) return static_cast<ssize_t>(n - 1);
        return static_cast<ssize_t>(n);
    }
    static int close_fd(void* p, int fd) {
        auto& self = *static_cast<Fixture*>(p); check(fd == self.fd, "close fd");
        ++self.closes; return 0;
    }
    W3TransportOps ops() {
        return {this, open_device, stat_fd, ioctl_call, write_bytes, read_bytes, close_fd};
    }
    void make_c() {
        check(a.size() == kABytes && panel.size() == kBBytes, "completion before full A/B");
        c.assign(kCBytes, 0);
        // Independently interpret the fixed N-major, K-major, 16-lane panel.
        for (std::size_t m = 0; m != 32; ++m)
            for (std::size_t n = 0; n != 192; ++n) {
                std::int64_t sum = 0;
                for (std::size_t k = 0; k != 640; ++k) {
                    const auto packed = panel[(n / 16 * 640 + k) * 16 + n % 16];
                    const auto w = static_cast<std::int8_t>(packed);
                    sum += (static_cast<int>(a[m * 640 + k]) - descriptor.za) * w;
                }
                const auto word = static_cast<std::uint32_t>(static_cast<std::int32_t>(sum));
                const auto at = (m * 192 + n) * 4;
                for (unsigned b = 0; b != 4; ++b) c[at + b] = static_cast<std::uint8_t>(word >> (8 * b));
            }
    }
    std::uint8_t self_za = 7;
};

class Session final : public hal::W3KernelSession {
public:
    Session(W0KernelAttestation value, unsigned* observed_allocs)
        : value_(value), observed_allocs_(observed_allocs) {}
    bool query(hal::W0KernelAttestation* out) override { *out = value_; return true; }
    bool allocate_fixed_ffn3(hal::W0KernelFfn3Buffers*) override {
        if (observed_allocs_) ++*observed_allocs_;
        return false;
    }
    bool seal_fixed_ffn3_b(std::uint32_t, const std::uint8_t*, std::size_t) override { return false; }
    bool stage_ffn3_a(std::uint32_t, const std::uint8_t*, std::size_t) override { return false; }
    bool discard_staged_a(std::uint32_t) noexcept override { return false; }
    bool submit(const asr_matrix_job_v1&, hal::W0KernelCompletion*) override { return false; }
    std::size_t read_retired_ffn3_c(std::uint32_t, std::uint64_t, std::uint8_t*, std::size_t) override { return 0; }
    void quarantine_permanently() noexcept override {}
private:
    W0KernelAttestation value_{};
    unsigned* observed_allocs_;
};

W0KernelAttestation good_attestation(bool w3) {
    W0KernelAttestation x{}; x.contract_version = 1;
    x.identity = ASR_W3_FFN3_ID;
    x.build = w3 ? ASR_W3_FFN3_BUILD : ASR_W0_BUILD_IRQ_SOURCE_V1;
    x.config = w3 ? ASR_W3_FFN3_CONFIG : 0xf6064001; x.abi = 1;
    x.clock = {0x00300600, 0, 0x00036000, 0, 0x3f, 33333333, 99999999, true};
    x.exclusive_irq = x.owner_idle = x.irq_disabled = x.permanently_owned_backing = true;
    x.no_userspace_mmap = x.no_release_on_close = x.no_unbind_or_reprobe = x.verified_fixed_pool = true;
    return x;
}

}
