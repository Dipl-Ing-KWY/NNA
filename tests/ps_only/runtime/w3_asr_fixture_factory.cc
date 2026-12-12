// Test-only adapter. Not a source of any installed target. Never opens a device.
#include "custom_op/w3_fd_fixture.h"
#include "fixed_projection_sha256.h"
#include <cstdio>
#include <cstdlib>

namespace asr { namespace hal {
std::unique_ptr<MatrixPort> make_linux_w3_ffn3_fd_port(bool enabled) {
    using namespace w3verify;
    static Fixture f;
    const auto* raw = std::getenv("W3_TEST_FAULT");
    const std::string mode(raw ? raw : "");
    if (mode == "open") f.fault = Fault::open_error;
    else if (mode == "identity") f.fault = Fault::bad_build;
    else if (mode == "timeout") f.fault = Fault::wait_timeout;
    else if (mode == "irq") f.fault = Fault::bad_irq;
    else if (mode == "short") f.fault = Fault::short_read;
    else if (mode == "status") f.fault = Fault::bad_error;
    else if (!mode.empty()) throw std::invalid_argument("unknown test fault");
    auto ops = f.ops();
    ops.read_bytes = [](void* p, int fd, void* dst, std::size_t n) -> ssize_t {
        auto& self = *static_cast<Fixture*>(p);
        auto count = Fixture::read_bytes(p, fd, dst, n);
        if (count == static_cast<ssize_t>(n))
            std::fprintf(stderr, "HOST_FD g=%u za=%u a=%s c=%s\n",
                         self.descriptor.generation_lo, self.descriptor.za,
                         fixed::Sha256Hex(self.a.data(), self.a.size()).c_str(),
                         fixed::Sha256Hex(self.c.data(), self.c.size()).c_str());
        return count;
    };
    std::fprintf(stderr, "HOST_ONLY_INJECTED_FD\n");
    return make_linux_w3_ffn3_fd_port_with_ops(enabled, ops);
}
}} // namespace asr::hal
