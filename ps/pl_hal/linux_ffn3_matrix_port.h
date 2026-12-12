#ifndef ASR_LINUX_FFN3_MATRIX_PORT_H
#define ASR_LINUX_FFN3_MATRIX_PORT_H

#include "matrix_job_backend.h"
#include "asr_matrix_w0_review.h"
#include "asr_w0_clock.h"

#include <cstddef>
#include <cstdint>
#include <memory>
#include <sys/stat.h>
#include <sys/types.h>

namespace asr {
namespace hal {

// Kernel-owned FFN3 resources exposed as whole opaque handles. A real provider
// must implement these operations in a kernel contract that pins buffers,
// device owner, clock/identity, IRQ and lifetime resources through OFFLINE.
// The repository currently ships no provider for this interface.
struct W0KernelAttestation {
    std::uint32_t contract_version = 0;
    std::uint32_t identity = 0, build = 0, config = 0, abi = 0;
    asr_w0_clock_snapshot clock{};
    bool exclusive_irq = false;
    bool owner_idle = false;
    bool irq_disabled = false;
    bool permanently_owned_backing = false;
    bool no_userspace_mmap = false;
    bool no_release_on_close = false;
    bool no_unbind_or_reprobe = false;
    // Must name a pool proven for the exact kernel/DT boot. No production pool
    // is selected by this userspace boundary.
    bool verified_fixed_pool = false;
};

struct W0KernelBuffer {
    std::uint32_t handle = 0;
    std::size_t bytes = 0;
};

struct W0KernelFfn3Buffers {
    W0KernelBuffer a, b, c;
};

struct W0KernelCompletion {
    asr_matrix_job_v1 descriptor{};
    asr_w0_terminal terminal{};
    // The kernel must have ACKed/cleared the source and observed the IRQ
    // handler exit before returning this completion.
    bool irq_quiesced = false;
    // CPU cache synchronization for the completed C buffer has finished.
    bool c_acquired_for_cpu = false;
};

class W0KernelSession {
public:
    virtual ~W0KernelSession() = default;
    virtual bool query(W0KernelAttestation* result) = 0;
    // Called after the fixed B profile and packed-panel digest are accepted.
    // The kernel must allocate from its independently verified fixed pool.
    virtual bool allocate_fixed_ffn3(W0KernelFfn3Buffers* result) = 0;
    virtual bool seal_fixed_ffn3_b(std::uint32_t handle,
                                   const std::uint8_t* panel, std::size_t bytes) = 0;
    // Copies into kernel-owned backing. No address or mapping reaches userspace.
    virtual bool stage_ffn3_a(std::uint32_t handle,
                              const std::uint8_t* source, std::size_t bytes) = 0;
    virtual bool discard_staged_a(std::uint32_t handle) noexcept = 0;
    // Must atomically recheck live clock, identity, sealed ownership, profile
    // and lease lifetime immediately before hardware START.
    virtual bool submit(const asr_matrix_job_v1& descriptor,
                        W0KernelCompletion* result) = 0;
    virtual std::size_t read_retired_ffn3_c(std::uint32_t handle,
                                            std::uint64_t generation,
                                            std::uint8_t* destination,
                                            std::size_t capacity) = 0;
    // Must retain device-visible backing independently of process/fd lifetime,
    // even if the process dies before making this best-effort quarantine call.
    // A user-space implementation cannot emulate or substitute this guarantee.
    virtual void quarantine_permanently() noexcept = 0;
};

class W3KernelSession : public W0KernelSession {
public:
    ~W3KernelSession() override = default;
};

// Injectable syscall boundary used by the independent HOST transport tests.
// Production passes no ops and uses libc/POSIX directly.
struct W3TransportOps {
    void* context = nullptr;
    int (*open_device)(void*, const char*, int) = nullptr;
    int (*stat_fd)(void*, int, struct stat*) = nullptr;
    int (*ioctl_call)(void*, int, unsigned long, void*) = nullptr;
    ssize_t (*write_bytes)(void*, int, const void*, std::size_t) = nullptr;
    ssize_t (*read_bytes)(void*, int, void*, std::size_t) = nullptr;
    int (*close_fd)(void*, int) = nullptr;
};

// Explicit opt-in factory. No default runtime path calls this. The feature gate
// must be true and the kernel endpoint must attest every required property.
std::unique_ptr<MatrixPort> make_linux_ffn3_matrix_port(
    std::unique_ptr<W0KernelSession> session, bool explicit_enable = false);

// Linux-only implementation in linux_ffn3_fd.cc. Opens the dedicated device
// only after explicit enablement. Legacy/runtime factories do not call it.
std::unique_ptr<MatrixPort> make_linux_ffn3_fd_port(bool explicit_enable = false);

// W3 has its own device endpoint and exact four-field identity. It reuses the
// same fixed FFN3 lease and retirement contract as W0.
std::unique_ptr<MatrixPort> make_linux_w3_ffn3_matrix_port(
    std::unique_ptr<W3KernelSession> session, bool explicit_enable = false);
std::unique_ptr<MatrixPort> make_linux_w3_ffn3_fd_port(bool explicit_enable = false);
std::unique_ptr<MatrixPort> make_linux_w3_ffn3_fd_port_with_ops(
    bool explicit_enable, const W3TransportOps& ops);

} // namespace hal
} // namespace asr

#endif
