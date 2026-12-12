#include "matrix_job_backend.h"
#include "../ort_custom_op/fixed_projection_sha256.h"
#include <algorithm>
#include <cstring>
#include <limits>
#include <utility>

namespace asr { namespace hal {
namespace {
struct Node { unsigned k; const char* raw_sha; const char* panel_sha; };
const Node nodes[]={
#include "matrix_job_nodes.inc"
};
const Node& spec(unsigned node) {
    if (node!=1 && node!=2) throw std::invalid_argument("asr.fixed/invalid_input: matrix node");
    return nodes[node-1];
}
using Clock=std::chrono::steady_clock;
std::uint64_t elapsed(Clock::time_point t) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now()-t).count();
}
}
MatrixJobBackend::MatrixJobBackend(std::unique_ptr<MatrixPort> port):port_(std::move(port)) {
    if (!port_) throw std::invalid_argument("missing matrix transport");
}
void MatrixJobBackend::bind_constant(unsigned node,const std::int8_t* raw,std::size_t bytes,
        MatrixBindTiming* timing) {
    const Node& n=spec(node);
    std::lock_guard<std::mutex> lock(mutex_);
    if (timing) *timing=MatrixBindTiming{};
    if (offline_) throw std::runtime_error("asr.fixed/backend_offline");
    const auto cold=Clock::now();
    if (!raw || bytes!=192u*n.k ||
        fixed::Sha256Hex(reinterpret_cast<const std::uint8_t*>(raw),bytes)!=n.raw_sha)
        throw std::invalid_argument("asr.fixed/invalid_input: constant matrix B");
    MatrixHandles& h=slots_[node-1];
    if (h.b) return; // A separate session initializer still had to prove its identity.
    std::vector<std::uint8_t> panel(bytes);
    for (unsigned j=0;j<12;++j)
        for (unsigned k=0;k<n.k;++k)
            std::memcpy(panel.data()+(j*n.k+k)*16,raw+k*192+j*16,16);
    if (fixed::Sha256Hex(panel.data(),bytes)!=n.panel_sha)
        throw std::runtime_error("asr.fixed/protocol: matrix layout");
    const MatrixHandles next=port_->install(node,panel);
    const MatrixHandles other=slots_[2-node];
    for (auto id : {next.a,next.b,next.c}) {
        if (!id || id==other.a || id==other.b || id==other.c ||
            next.a==next.b || next.a==next.c || next.b==next.c) {
            offline_=true; port_->quarantine();
            throw std::runtime_error("asr.fixed/protocol: matrix handles");
        }
    }
    h=next; ++counts_.b_loads; counts_.b_bytes+=bytes;
    const auto prepare_install_ns=elapsed(cold);
    counts_.cold_b_ns+=prepare_install_ns;
    if (timing) {
        timing->prepare_install_ns=prepare_install_ns;
        timing->b_bytes=bytes;
        timing->installed=true;
    }
}
std::vector<std::int32_t> MatrixJobBackend::run(unsigned node,const std::uint8_t* a,
        std::size_t bytes,std::uint8_t za,const fixed::RunContext& run,
        MatrixJobTiming* timing) {
    const Node& n=spec(node);
    std::lock_guard<std::mutex> lock(mutex_);
    if (offline_) throw std::runtime_error("asr.fixed/backend_offline");
    if (timing) *timing=MatrixJobTiming{};
    const MatrixHandles h=slots_[node-1];
    if (!h.b || !a || bytes!=32u*n.k)
        throw std::invalid_argument("asr.fixed/invalid_input: matrix A range or B lease");
    if (run.cancelled()) throw std::runtime_error("asr.fixed/cancelled");
    if (generation_==std::numeric_limits<std::uint64_t>::max())
        throw std::overflow_error("asr.fixed/resource: generation exhausted");
    std::vector<std::int32_t> output(32*192);
    const auto stage=Clock::now();
    port_->stage_a(h.a,a,bytes);
    const auto stage_ns=elapsed(stage);
    if (timing) {
        timing->stage_a_copy_sync_ns=stage_ns;
        timing->a_copy_bytes=bytes;
    }
    ++counts_.a_copies; counts_.a_bytes+=bytes; counts_.stage_a_ns+=stage_ns;
    if (run.cancelled()) {
        port_->discard_staged_a(h.a);
        throw std::runtime_error("asr.fixed/cancelled");
    }
    const auto descriptor_begin=timing ? Clock::now() : Clock::time_point{};
    const auto g=++generation_;
    const asr_matrix_job_v1 desc{1,node,static_cast<std::uint32_t>(g),
        static_cast<std::uint32_t>(g>>32),h.a,h.b,h.c,za};
    if (timing) {
        timing->descriptor_ns=elapsed(descriptor_begin);
        timing->generation=g;
    }
    ++counts_.submits;
    try {
        const auto submit_begin=timing ? Clock::now() : Clock::time_point{};
        const auto c=port_->submit(desc,run);
        if (timing) timing->submit_to_terminal_ns=elapsed(submit_begin);
        if (c.status==fixed::BackendStatus::timeout) throw std::runtime_error("asr.fixed/backend_timeout");
        const auto validate_begin=timing ? Clock::now() : Clock::time_point{};
        if (c.status!=fixed::BackendStatus::success || c.generation!=g ||
            !c.irq_retired || c.bytes!=output.size()*sizeof(output[0]))
            throw std::runtime_error("asr.fixed/protocol: matrix completion");
        if (timing) timing->terminal_validate_ns=elapsed(validate_begin);
        ++counts_.irq_retired;
        const auto acquire_begin=timing ? Clock::now() : Clock::time_point{};
        port_->read_c(h.c,output.data(),output.size());
        if (timing) {
            timing->private_c_read_ns=elapsed(acquire_begin);
            timing->submit_to_c_readable_ns=elapsed(submit_begin);
            timing->private_c_copy_bytes=output.size()*sizeof(output[0]);
        }
        counts_.c_bytes+=c.bytes;
    } catch (...) {
        offline_=true; port_->quarantine(); throw;
    }
    if (run.cancelled()) throw std::runtime_error("asr.fixed/cancelled");
    return output;
}
MatrixCounters MatrixJobBackend::counters() const {
    std::lock_guard<std::mutex> lock(mutex_); return counts_;
}
fixed::BackendResult MatrixJobBackend::execute(const PreparedJob&,const fixed::CallIdentity&,
                                               const fixed::RunContext&) {
    throw std::logic_error("asr.fixed/protocol: packet route on matrix-only backend");
}
}}
