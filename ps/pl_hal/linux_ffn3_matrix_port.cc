#include "linux_ffn3_matrix_port.h"

#include "asr_w3_ffn3_uapi.h"
#include "../ort_custom_op/fixed_projection_sha256.h"

#include <algorithm>
#include <array>
#include <cstring>
#include <stdexcept>
#include <utility>
#include <vector>

namespace asr {
namespace hal {
namespace {

constexpr std::uint32_t kContractVersion = 1;
constexpr std::size_t kABytes = 32u * 640u;
constexpr std::size_t kBBytes = 640u * 192u;
constexpr std::size_t kCElements = 32u * 192u;
constexpr std::size_t kCBytes = kCElements * sizeof(std::int32_t);
constexpr std::uint32_t kNode = 2;
constexpr char kPackedBHash[] = "3d1f25e2af9b596f2fffe3b0272086eeaff7c3cd30457852204a64754dbf6f36";

std::uint64_t generation(const asr_matrix_job_v1& descriptor)
{
    return (static_cast<std::uint64_t>(descriptor.generation_hi) << 32) |
           descriptor.generation_lo;
}

bool valid_attestation(const W0KernelAttestation& value, bool w3)
{
    return value.contract_version == kContractVersion &&
           (w3 ? (value.identity == ASR_W3_FFN3_ID && value.build == ASR_W3_FFN3_BUILD &&
                  value.config == ASR_W3_FFN3_CONFIG && value.abi == ASR_W3_FFN3_ABI) :
                 asr_w0_irq_source_identity_ok(value.identity, value.build,
                                               value.config, value.abi)) &&
           asr_w0_clock_nominal_hz(&value.clock) == 99999999u &&
           value.exclusive_irq && value.owner_idle && value.irq_disabled &&
           value.permanently_owned_backing &&
           value.no_userspace_mmap && value.no_release_on_close &&
           value.no_unbind_or_reprobe && value.verified_fixed_pool;
}

class LinuxFfn3MatrixPort final : public MatrixPort {
public:
    LinuxFfn3MatrixPort(std::unique_ptr<W0KernelSession> session, bool w3)
        : session_(std::move(session)), w3_(w3)
    {
        require(static_cast<bool>(session_), "missing kernel FFN3 session");
        W0KernelAttestation attestation{};
        require(session_->query(&attestation) && valid_attestation(attestation, w3_),
                "kernel FFN3 capability, clock or identity attestation failed");
    }

    MatrixHandles install(unsigned node, const std::vector<std::uint8_t>& panel) override
    {
        require_live();
        revalidate();
        require(node == kNode && !installed_ && panel.size() == kBBytes &&
                fixed::Sha256Hex(panel.data(), panel.size()) == kPackedBHash,
                "FFN3 B panel identity or size mismatch");
        try {
            W0KernelFfn3Buffers buffers{};
            if (!session_->allocate_fixed_ffn3(&buffers) || !valid_buffers(buffers))
                throw std::runtime_error("kernel FFN3 allocation failed or returned invalid handles");
            buffers_ = buffers;
            require(session_->seal_fixed_ffn3_b(buffers_.b.handle, panel.data(), panel.size()),
                    "kernel rejected sealed FFN3 B");
            installed_ = true;
            return {buffers_.a.handle, buffers_.b.handle, buffers_.c.handle};
        } catch (...) {
            fail_closed();
            throw;
        }
    }

    void stage_a(std::uint32_t handle, const std::uint8_t* data,
                 std::size_t bytes) override
    {
        require_live();
        require(installed_ && handle == buffers_.a.handle && data &&
                bytes == kABytes && !staged_ && !c_readable_,
                "invalid FFN3 A staging request");
        try {
            require(session_->stage_ffn3_a(handle, data, bytes), "kernel rejected FFN3 A staging");
            staged_ = true;
        } catch (...) {
            fail_closed();
            throw;
        }
    }

    void discard_staged_a(std::uint32_t handle) noexcept override
    {
        if (!staged_ || handle != buffers_.a.handle) {
            fail_closed();
            return;
        }
        if (!session_->discard_staged_a(handle))
            fail_closed();
        else
            staged_ = false;
    }

    MatrixCompletion submit(const asr_matrix_job_v1& descriptor,
                            const fixed::RunContext& run) override
    {
        require_live();
        revalidate();
        const auto current_generation = generation(descriptor);
        require(installed_ && staged_ && !c_readable_ && !run.cancelled() &&
                descriptor.abi == 1 && descriptor.node == kNode &&
                descriptor.a_handle == buffers_.a.handle &&
                descriptor.b_handle == buffers_.b.handle &&
                descriptor.c_handle == buffers_.c.handle &&
                descriptor.za <= 255 && current_generation > last_generation_,
                "invalid FFN3 submission or ownership state");

        W0KernelCompletion completion{};
        try {
            // Once submit is entered, a false return may mean the request was
            // accepted before the transport failed. Never retry this generation.
            if (!session_->submit(descriptor, &completion)) {
                fail_closed();
                return {fixed::BackendStatus::error, current_generation, 0, false};
            }
            last_generation_ = current_generation;
            staged_ = false;
            if (!valid_completion(descriptor, completion)) {
                fail_closed();
                return {fixed::BackendStatus::error, current_generation, 0, false};
            }
            readable_generation_ = current_generation;
            c_readable_ = true;
            return {fixed::BackendStatus::success, current_generation, kCBytes, true};
        } catch (...) {
            fail_closed();
            throw;
        }
    }

    void read_c(std::uint32_t handle, std::int32_t* destination,
                std::size_t elements) override
    {
        require_live();
        require(handle == buffers_.c.handle && destination && elements == kCElements &&
                c_readable_ && readable_generation_ == last_generation_,
                "FFN3 C read before validated retirement");
        std::array<std::uint8_t, kCBytes> bytes{};
        try {
            require(session_->read_retired_ffn3_c(handle, readable_generation_,
                                                   bytes.data(), bytes.size()) == bytes.size(),
                    "short or failed private C read");
            for (std::size_t i = 0; i < kCElements; ++i) {
                const std::uint32_t word = std::uint32_t(bytes[4 * i]) |
                    (std::uint32_t(bytes[4 * i + 1]) << 8) |
                    (std::uint32_t(bytes[4 * i + 2]) << 16) |
                    (std::uint32_t(bytes[4 * i + 3]) << 24);
                std::memcpy(&destination[i], &word, sizeof(word));
            }
            c_readable_ = false;
        } catch (...) {
            fail_closed();
            throw;
        }
    }

    void quarantine() noexcept override { fail_closed(); }

private:
    static bool valid_buffers(const W0KernelFfn3Buffers& buffers)
    {
        return buffers.a.handle && buffers.b.handle && buffers.c.handle &&
               buffers.a.bytes == kABytes && buffers.b.bytes == kBBytes &&
               buffers.c.bytes == kCBytes &&
               buffers.a.handle != buffers.b.handle &&
               buffers.a.handle != buffers.c.handle &&
               buffers.b.handle != buffers.c.handle;
    }

    static void require(bool condition, const char* message)
    {
        if (!condition)
            throw std::runtime_error(message);
    }

    void require_live() const
    {
        require(!offline_, "FFN3 kernel session is permanently offline");
    }

    void revalidate()
    {
        W0KernelAttestation attestation{};
        try {
            require(session_->query(&attestation) && valid_attestation(attestation, w3_),
                    "kernel FFN3 live capability, clock or identity changed");
        } catch (...) {
            fail_closed();
            throw;
        }
    }

    void fail_closed() noexcept
    {
        if (offline_)
            return;
        offline_ = true;
        c_readable_ = false;
        staged_ = false;
        session_->quarantine_permanently();
    }

    bool valid_completion(const asr_matrix_job_v1& descriptor,
                          const W0KernelCompletion& completion) const
    {
        const std::uint64_t expected_generation = generation(descriptor);
        const auto& terminal = completion.terminal;
        const auto& echoed = completion.descriptor;
        return echoed.abi == descriptor.abi && echoed.node == descriptor.node &&
               echoed.generation_lo == descriptor.generation_lo &&
               echoed.generation_hi == descriptor.generation_hi &&
               echoed.a_handle == descriptor.a_handle &&
               echoed.b_handle == descriptor.b_handle &&
               echoed.c_handle == descriptor.c_handle && echoed.za == descriptor.za &&
               terminal.generation == expected_generation &&
               terminal.node == kNode && terminal.status == 2 && !terminal.error &&
               terminal.rd_bytes == 143360u && terminal.wr_bytes == kCBytes &&
               !terminal.rd_pending && !terminal.wr_pending &&
               completion.irq_quiesced && completion.c_acquired_for_cpu;
    }

    std::unique_ptr<W0KernelSession> session_;
    W0KernelFfn3Buffers buffers_{};
    std::uint64_t last_generation_ = 0;
    std::uint64_t readable_generation_ = 0;
    bool installed_ = false;
    bool staged_ = false;
    bool c_readable_ = false;
    bool offline_ = false;
    bool w3_ = false;
};

} // namespace

std::unique_ptr<MatrixPort> make_linux_ffn3_matrix_port(
    std::unique_ptr<W0KernelSession> session, bool explicit_enable)
{
    if (!explicit_enable)
        throw std::runtime_error("FFN3 kernel transport is disabled");
    return std::unique_ptr<MatrixPort>(new LinuxFfn3MatrixPort(std::move(session), false));
}

std::unique_ptr<MatrixPort> make_linux_w3_ffn3_matrix_port(
    std::unique_ptr<W3KernelSession> session, bool explicit_enable)
{
    if (!explicit_enable)
        throw std::runtime_error("W3 FFN3 kernel transport is disabled");
    return std::unique_ptr<MatrixPort>(new LinuxFfn3MatrixPort(std::move(session), true));
}

} // namespace hal
} // namespace asr
