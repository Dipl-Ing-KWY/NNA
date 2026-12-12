#include "w3_fd_fixture.h"
#include <iostream>

using namespace w3verify;

namespace {
void rejected_caps(Fault fault, int bad_cap_index = -1) {
    Fixture f; f.fault = fault;
    f.bad_cap_index = bad_cap_index;
    bool rejected = false;
    try { (void)hal::make_linux_w3_ffn3_fd_port_with_ops(true, f.ops()); }
    catch (const std::exception&) { rejected = true; }
    check(rejected && f.opens == 1 && f.allocs == 0 && f.writes == 0 && f.submits == 0,
          "invalid FD/capability admitted before fixed allocation");
}

void run_positive(const std::vector<std::uint8_t>& a, const std::vector<std::uint8_t>& b,
                  std::uint8_t za) {
    Fixture f;
    f.self_za = za;
    auto port = hal::make_linux_w3_ffn3_fd_port_with_ops(true, f.ops());
    check(f.path == ASR_W3_FFN3_DEVICE && f.opens == 1 && f.stats == 1 && f.queries == 1 &&
          f.open_flags == (O_RDWR | O_CLOEXEC | O_NOFOLLOW),
          "W3 endpoint selection or initial query");
    hal::MatrixJobBackend backend(std::move(port));
    backend.bind_constant(2, reinterpret_cast<const std::int8_t*>(b.data()), b.size());
    const auto got = backend.run(2, a.data(), a.size(), f.self_za, fixed::RunContext({1, 1, 1}));
    check(got == oracle(a, b, f.self_za), "all 6144 INT32 values differ from independent oracle");
    const auto counts = backend.counters();
    check(f.queries == 3 && f.allocs == 1 && f.writes == 2 && f.submits == 1 && f.completions == 1 &&
          f.reads == 1 && f.quarantines == 0 && counts.b_loads == 1 &&
          counts.b_bytes == kBBytes && counts.a_bytes == kABytes &&
          counts.c_bytes == kCBytes && counts.submits == 1 && counts.irq_retired == 1,
          "W3 positive transaction counts/byte totals");
    check(f.descriptor.abi == 1 && f.descriptor.node == 2 && f.descriptor.za == f.self_za &&
          f.descriptor.generation_lo == 1 && f.descriptor.generation_hi == 0,
          "W3 descriptor identity/generation");
}

void run_fault(Fault fault, const std::vector<std::uint8_t>& a, const std::vector<std::uint8_t>& b) {
    Fixture f; f.fault = fault;
    auto port = hal::make_linux_w3_ffn3_fd_port_with_ops(true, f.ops());
    hal::MatrixJobBackend backend(std::move(port));
    bool failed = false;
    try {
        backend.bind_constant(2, reinterpret_cast<const std::int8_t*>(b.data()), b.size());
        (void)backend.run(2, a.data(), a.size(), f.self_za, fixed::RunContext({1, 1, 1}));
    } catch (const std::exception&) { failed = true; }
    check(failed && backend.counters().c_bytes == 0, "fault exposed successful result");
    const bool c_read_fault = fault == Fault::short_read || fault == Fault::read_eintr;
    check(f.quarantines == 1, "fault did not permanently quarantine session");
    check(f.reads == (c_read_fault ? 1u : 0u), "C read occurred before verified retirement");
    const auto submits = f.submits;
    try { (void)backend.run(2, a.data(), a.size(), f.self_za, fixed::RunContext({1, 1, 2})); }
    catch (const std::exception&) {}
    check(f.submits == submits, "offline W3 session retried or silently reused");
}

void test_selector_isolation() {
    unsigned allocations = 0;
    auto w3 = std::unique_ptr<Session>(new Session(good_attestation(true), &allocations));
    bool rejected = false;
    try { (void)hal::make_linux_ffn3_matrix_port(std::unique_ptr<hal::W0KernelSession>(w3.release()), true); }
    catch (const std::exception&) { rejected = true; }
    check(rejected && allocations == 0, "W0 selector accepted W3 identity");

    auto mixed = std::unique_ptr<Session>(new Session(good_attestation(false), &allocations));
    rejected = false;
    try { (void)hal::make_linux_w3_ffn3_matrix_port(std::unique_ptr<hal::W3KernelSession>(mixed.release()), true); }
    catch (const std::exception&) { rejected = true; }
    check(rejected && allocations == 0, "W3 selector accepted W0 identity tuple");
}

void test_w0_identity_predicate() {
    constexpr std::uint32_t id = 0x4d4a5631u;
    constexpr std::uint32_t build = ASR_W0_BUILD_IRQ_SOURCE_V1;
    constexpr std::uint32_t config = 0xf6064001u;
    constexpr std::uint32_t abi = 1u;
    check(asr_w0_irq_source_identity_ok(id, build, config, abi),
          "actual W0 shared identity predicate rejected pinned W0 tuple");
    check(!asr_w0_irq_source_identity_ok(id, ASR_W3_FFN3_BUILD,
                                         ASR_W3_FFN3_CONFIG, ASR_W3_FFN3_ABI),
          "actual W0 shared identity predicate accepted W3 tuple");
    check(!asr_w0_irq_source_identity_ok(id + 1, build, config, abi) &&
          !asr_w0_irq_source_identity_ok(id, build + 1, config, abi) &&
          !asr_w0_irq_source_identity_ok(id, build, config + 1, abi) &&
          !asr_w0_irq_source_identity_ok(id, build, config, abi + 1),
          "actual W0 shared identity predicate accepted a mutated tuple");
}
}

int main(int argc, char** argv) {
    try {
        check(argc == 3, "usage: test_w3_ffn3_fd_port A.bin B.bin");
        const auto a = bytes(argv[1]), b = bytes(argv[2]);
        check(a.size() == kABytes && b.size() == kBBytes, "fixed model fixture sizes");
        Fixture disabled;
        bool rejected = false;
        try { (void)hal::make_linux_w3_ffn3_fd_port_with_ops(false, disabled.ops()); }
        catch (const std::exception&) { rejected = true; }
        check(rejected && disabled.opens == 0, "disabled W3 factory touched endpoint");
        test_selector_isolation();
        test_w0_identity_predicate();
        for (Fault f : {Fault::open_error, Fault::stat_error, Fault::regular_file, Fault::query_error,
                        Fault::bad_contract,
                        Fault::bad_id, Fault::bad_build, Fault::bad_config, Fault::bad_abi,
                        Fault::bad_clock_ctrl, Fault::bad_clock_gate, Fault::bad_clock_pll,
                        Fault::bad_clock_strap, Fault::bad_clock_lock, Fault::bad_clock_ps_hz,
                        Fault::bad_clock_ccf_hz, Fault::bad_clock_enable})
            rejected_caps(f);
        for (int cap = 0; cap != 8; ++cap) rejected_caps(Fault::none, cap);
        run_positive(a, b, 7);
        run_positive(a, b, 1);
        for (Fault f : {Fault::alloc_error, Fault::short_b, Fault::write_eintr, Fault::short_a,
                        Fault::submit_eintr, Fault::wait_timeout, Fault::wait_eintr,
                        Fault::bad_generation, Fault::bad_echo, Fault::bad_node, Fault::bad_status, Fault::bad_error,
                        Fault::bad_rd_bytes, Fault::bad_wr_bytes, Fault::bad_rd_pending, Fault::bad_wr_pending,
                        Fault::bad_irq, Fault::bad_acquire, Fault::short_read, Fault::read_eintr,
                        Fault::changed_identity, Fault::changed_clock})
            run_fault(f, a, b);
        std::cout << "PASS W3 FD transport host: explicit endpoint, W0/W3 selector rejection, FFN3 INT32 oracle, completion and fail-closed faults; physical DMA=0\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "FAIL W3 FD transport host: " << e.what() << '\n';
        return 1;
    }
}
