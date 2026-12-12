// One owner lifetime. Never included in the default file application.
#include "linux_ffn3_matrix_port.h"
#include "fixed_projection_sha256.h"
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif
#include <cstdio>
#include <cstring>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
std::vector<std::uint8_t> input(const char* name, size_t count, const char* sha) {
    std::ifstream in(std::string("golden/FFN3.") + name, std::ios::binary);
    std::vector<std::uint8_t> data(count);
    if (!in.read(reinterpret_cast<char*>(data.data()), count) ||
        in.peek() != std::char_traits<char>::eof() || in.bad() ||
        asr::fixed::Sha256Hex(data.data(), data.size()) != sha)
        throw std::runtime_error(std::string("invalid golden input ") + name);
    return data;
}
}  // namespace

int main(int argc, char** argv) {
    if (argc != 2 || std::strcmp(argv[1], "--one-authorized-ffn3-job")) return 2;
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) < 0) return 1;
#endif
    try {
        const auto a = input("a.u8", 20480, "0bf74a4774196a8363057e8e89e73da4f7582cf82a2aa1ebf35b906b993c8a0c");
        const auto b = input("b.i8", 122880, "3666fad16d5093df478272dabbde67d0745824bea90d5e17b090327bc1c8b8e3");
        const auto c = input("c.i32le", 24576, "7a43e98330d44143f1725f88043c0c5b6a7670f2d8865105b8aefef1bf81ddcb");
        asr::fixed::RunContext ctx({1, 1, 1});
        asr::hal::MatrixJobBackend backend(asr::hal::make_linux_w3_ffn3_fd_port(true));
        asr::hal::MatrixJobTiming t{};
        backend.bind_constant(2, reinterpret_cast<const std::int8_t*>(b.data()), b.size());
        const auto result = backend.run(2, a.data(), a.size(), 1, ctx, &t);
        const auto counters = backend.counters();
        if (result.size() != 6144 || counters.b_loads != 1 || counters.submits != 1 ||
            counters.irq_retired != 1 || counters.c_bytes != 24576 || t.generation != 1)
            throw std::runtime_error("invalid FFN3 retirement");
        // Both supported targets are little-endian. Keep stdout binary and separate from logs.
        if (std::fwrite(result.data(), 4, result.size(), stdout) != result.size() || std::fflush(stdout))
            throw std::runtime_error("cannot persist C");
        for (std::size_t i = 0; i < result.size(); ++i)
            if (std::memcmp(&result[i], &c[4 * i], 4)) {
                std::fprintf(stderr, "FAIL mismatch row=%u col=%u\n", unsigned(i/192), unsigned(i%192));
                return 1;
            }
        std::fprintf(stderr, "FFN3 GOLDEN MATCH words=6144 generation=1 irq_retired=1 "
                     "submit_to_terminal_ns=%llu private_c_read_ns=%llu\n",
                     static_cast<unsigned long long>(t.submit_to_terminal_ns),
                     static_cast<unsigned long long>(t.private_c_read_ns));
        return 0;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "FAIL %s\n", e.what());
        return 1;
    }
}
