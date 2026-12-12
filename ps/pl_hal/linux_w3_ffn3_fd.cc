#include "linux_ffn3_matrix_port.h"
#include "asr_w3_ffn3_uapi.h"

#include <cerrno>
#include <fcntl.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <system_error>
#include <unistd.h>

namespace asr { namespace hal {
namespace {

static_assert(sizeof(asr_w3_ffn3_caps_v1) == 60, "W3 caps v1 layout");
static_assert(sizeof(asr_w3_ffn3_handles_v1) == 12, "W3 handles v1 layout");
static_assert(sizeof(asr_w3_ffn3_completion_v1) == 72, "W3 completion v1 layout");

int real_open(void*, const char* path, int flags) { return ::open(path, flags); }
int real_fstat(void*, int fd, struct stat* st) { return ::fstat(fd, st); }
int real_ioctl(void*, int fd, unsigned long request, void* arg) {
    return ::ioctl(fd, request, arg);
}
ssize_t real_write(void*, int fd, const void* data, std::size_t n) {
    return ::write(fd, data, n);
}
ssize_t real_read(void*, int fd, void* data, std::size_t n) {
    return ::read(fd, data, n);
}
int real_close(void*, int fd) { return ::close(fd); }

W3TransportOps default_ops()
{
    W3TransportOps ops{};
    ops.open_device = &real_open;
    ops.stat_fd = &real_fstat;
    ops.ioctl_call = &real_ioctl;
    ops.write_bytes = &real_write;
    ops.read_bytes = &real_read;
    ops.close_fd = &real_close;
    return ops;
}

std::uint64_t join(std::uint32_t low, std::uint32_t high)
{
    return (std::uint64_t(high) << 32) | low;
}

class FdW3Session final : public W3KernelSession {
public:
    explicit FdW3Session(const W3TransportOps& ops) : ops_(ops)
    {
        if (!ops_.open_device || !ops_.stat_fd || !ops_.ioctl_call ||
            !ops_.write_bytes || !ops_.read_bytes || !ops_.close_fd)
            throw std::invalid_argument("incomplete W3 transport operations");
        fd_ = ops_.open_device(ops_.context, ASR_W3_FFN3_DEVICE,
                               O_RDWR | O_CLOEXEC | O_NOFOLLOW);
        if (fd_ < 0)
            throw std::system_error(errno ? errno : ENODEV, std::generic_category(),
                                    "open W3 FFN3 device");
        struct stat st{};
        const int ret = ops_.stat_fd(ops_.context, fd_, &st);
        if (ret || !S_ISCHR(st.st_mode)) {
            const int error = ret ? (errno ? errno : ENODEV) : ENODEV;
            close_fd();
            throw std::system_error(error, std::generic_category(), "W3 FFN3 character device");
        }
    }

    ~FdW3Session() override { close_fd(); }

    bool query(W0KernelAttestation* result) override
    {
        asr_w3_ffn3_caps_v1 q{};
        if (ops_.ioctl_call(ops_.context, fd_, ASR_W3_FFN3_QUERY, &q) != 0)
            return false;
        const auto has = [&](std::uint32_t flag) { return (q.flags & flag) != 0; };
        result->contract_version = q.version;
        result->identity = q.id;
        result->build = q.build;
        result->config = q.config;
        result->abi = q.abi;
        result->clock = {q.fclk0_ctrl, q.fclk0_gate, q.iopll_ctrl, q.boot_mode,
                         q.pll_status, q.ps_hz, join(q.ccf_hz_lo, q.ccf_hz_hi),
                         q.ccf_enabled == 1};
        result->exclusive_irq = has(ASR_W3_CAP_EXCLUSIVE_IRQ);
        result->owner_idle = has(ASR_W3_CAP_IDLE);
        result->irq_disabled = has(ASR_W3_CAP_IRQ_DISABLED);
        result->permanently_owned_backing = has(ASR_W3_CAP_PERMANENT);
        result->no_userspace_mmap = has(ASR_W3_CAP_NO_MMAP);
        result->no_release_on_close = has(ASR_W3_CAP_NO_CLOSE_FREE);
        result->no_unbind_or_reprobe = has(ASR_W3_CAP_NO_UNBIND);
        result->verified_fixed_pool = has(ASR_W3_CAP_FIXED_POOL);
        return true;
    }

    bool allocate_fixed_ffn3(W0KernelFfn3Buffers* result) override
    {
        asr_w3_ffn3_handles_v1 h{};
        if (ops_.ioctl_call(ops_.context, fd_, ASR_W3_FFN3_ALLOC, &h) != 0)
            return false;
        handles_ = h;
        *result = {{h.a, ASR_W3_FFN3_A_SIZE}, {h.b, ASR_W3_FFN3_B_SIZE},
                   {h.c, ASR_W3_FFN3_C_SIZE}};
        return true;
    }

    bool seal_fixed_ffn3_b(std::uint32_t handle, const std::uint8_t* data,
                           std::size_t n) override
    {
        return handle == handles_.b && data && n == ASR_W3_FFN3_B_SIZE &&
               ops_.write_bytes(ops_.context, fd_, data, n) == static_cast<ssize_t>(n);
    }

    bool stage_ffn3_a(std::uint32_t handle, const std::uint8_t* data,
                      std::size_t n) override
    {
        return handle == handles_.a && data && n == ASR_W3_FFN3_A_SIZE &&
               ops_.write_bytes(ops_.context, fd_, data, n) == static_cast<ssize_t>(n);
    }

    bool discard_staged_a(std::uint32_t handle) noexcept override
    {
        return handle == handles_.a &&
               ops_.ioctl_call(ops_.context, fd_, ASR_W3_FFN3_DISCARD_A, nullptr) == 0;
    }

    bool submit(const asr_matrix_job_v1& descriptor, W0KernelCompletion* result) override
    {
        asr_w3_ffn3_completion_v1 done{};
        // Never retry submit: EINTR or transport failure leaves acceptance ambiguous.
        if (ops_.ioctl_call(ops_.context, fd_, ASR_MATRIX_SUBMIT_V1,
                            const_cast<asr_matrix_job_v1*>(&descriptor)) != 0 ||
            ops_.ioctl_call(ops_.context, fd_, ASR_W3_FFN3_COMPLETION, &done) != 0)
            return false;
        readable_generation_ = join(done.generation_lo, done.generation_hi);
        result->descriptor = done.descriptor;
        result->terminal = {readable_generation_, done.status, done.error, done.node,
                            done.rd_bytes, done.wr_bytes, done.rd_pending, done.wr_pending};
        result->irq_quiesced = (done.flags & ASR_W3_DONE_IRQ_QUIESCED) != 0;
        result->c_acquired_for_cpu = (done.flags & ASR_W3_DONE_CPU_ACQUIRED) != 0;
        return true;
    }

    std::size_t read_retired_ffn3_c(std::uint32_t handle, std::uint64_t generation,
                                    std::uint8_t* data, std::size_t n) override
    {
        if (handle != handles_.c || !generation || generation != readable_generation_ ||
            n != ASR_W3_FFN3_C_SIZE || !data)
            return 0;
        const auto ret = ops_.read_bytes(ops_.context, fd_, data, n);
        if (ret != static_cast<ssize_t>(n)) return 0;
        readable_generation_ = 0;
        return n;
    }

    void quarantine_permanently() noexcept override
    {
        (void)ops_.ioctl_call(ops_.context, fd_, ASR_W3_FFN3_QUARANTINE, nullptr);
    }

private:
    void close_fd() noexcept
    {
        if (fd_ >= 0) {
            (void)ops_.close_fd(ops_.context, fd_);
            fd_ = -1;
        }
    }

    W3TransportOps ops_{};
    int fd_ = -1;
    asr_w3_ffn3_handles_v1 handles_{};
    std::uint64_t readable_generation_ = 0;
};

} // namespace

std::unique_ptr<MatrixPort> make_linux_w3_ffn3_fd_port(bool explicit_enable)
{
    if (!explicit_enable)
        throw std::runtime_error("W3 FFN3 device requires explicit enablement");
    return make_linux_w3_ffn3_matrix_port(
        std::unique_ptr<W3KernelSession>(new FdW3Session(default_ops())), true);
}

std::unique_ptr<MatrixPort> make_linux_w3_ffn3_fd_port_with_ops(
    bool explicit_enable, const W3TransportOps& ops)
{
    if (!explicit_enable)
        throw std::runtime_error("W3 FFN3 device requires explicit enablement");
    return make_linux_w3_ffn3_matrix_port(
        std::unique_ptr<W3KernelSession>(new FdW3Session(ops)), true);
}

}} // namespace asr::hal
