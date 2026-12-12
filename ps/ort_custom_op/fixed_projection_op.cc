#include "fixed_projection_op.h"
#include "job_planner.h"
#include "fixed_projection_sha256.h"
#ifdef ASR_MATRIX_HOST_DEV
#include "matrix_job_backend.h"
#endif

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <exception>
#include <iterator>
#include <limits>
#include <memory>
#include <mutex>
#include <new>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace asr {
namespace fixed {
struct OpShape {
    hal::Projection projection;
    const char *node;
    const char *weight_sha256;
    const char *schedule_sha256;
    bool t5_adapter;
    std::int64_t a[3], b[2], y[3];
};
#include "fixed_projection_op_shapes.inc"
#ifdef ASR_POINTWISE_CONV1
static constexpr OpShape kConv1Shape = {hal::Projection::conv1, "conv1", nullptr, nullptr, false,
                                        {1, 608, 128}, {128, 384}, {1, 608, 384}};
#endif
#ifdef ASR_FFN_BATCH
#include "ffn_batch_shapes.inc"
static_assert(static_cast<int>(hal::Projection::out) == 0 &&
              static_cast<int>(hal::Projection::ffn3) == 1 &&
              static_cast<int>(hal::Projection::ffn3_next) == 2,
              "Batch projection IDs must preserve the three existing ordinals");
#endif
enum class ProjectionOpKind { legacy, ffn3_next, batch };
struct InputError : std::runtime_error {
    explicit InputError(const char *message) : std::runtime_error(message) {}
};

struct CachedPacket {
    CachedPacket(std::vector<std::int8_t> weights, hal::PacketTemplate packet)
        : b_snapshot(std::move(weights)), packet_template(std::move(packet)) {}
    const std::vector<std::int8_t> b_snapshot;
    const hal::PacketTemplate packet_template;
};
struct SlotRelease {
    std::mutex *lock = nullptr;
    bool *busy = nullptr;
    bool active = false;
    ~SlotRelease() {
        if (active) {
            std::lock_guard<std::mutex> guard(*lock);
            *busy = false;
        }
    }
};

struct SharedState {
    explicit SharedState(std::shared_ptr<Backend> b) : backend(std::move(b)), next(1), borrowers(0) {}
    std::mutex lock;
    std::shared_ptr<Backend> backend;
    std::shared_ptr<RunContext> run;
    std::uint64_t next;
    std::size_t borrowers;
};
static bool same_run(const RunIdentity &a, const RunIdentity &b) {
    return a.capture_epoch == b.capture_epoch && a.stream_generation == b.stream_generation &&
           a.chunk_sequence == b.chunk_sequence;
}
static bool same_call(const CallIdentity &a, const CallIdentity &b) {
    return same_run(a.run,b.run) && a.invocation_sequence == b.invocation_sequence;
}
struct Borrow {
    explicit Borrow(const std::shared_ptr<SharedState> &state) : state_(state), acquired_(false) {
        std::lock_guard<std::mutex> guard(state_->lock);
        if (!state_->run) throw std::runtime_error("asr.fixed/no_run: context missing");
        if (!state_->next) throw std::runtime_error("asr.fixed/resource: invocation sequence exhausted");
        run_ = state_->run;
        id_.run = run_->identity();
        id_.invocation_sequence = state_->next;
        if (state_->next == (std::numeric_limits<std::uint64_t>::max)()) state_->next = 0;
        else ++state_->next;
        ++state_->borrowers;
        acquired_ = true;
    }
    ~Borrow() {
        if (acquired_) {
            std::lock_guard<std::mutex> guard(state_->lock);
            --state_->borrowers;
        }
    }
    std::shared_ptr<SharedState> state_;
    std::shared_ptr<RunContext> run_;
    CallIdentity id_{};
    bool acquired_;
};

struct FixedProjectionKernel {
#ifdef ASR_POINTWISE_CONV1
    static const std::atomic<bool> &cancellation_flag(const RunContext &run) noexcept {
        return run.cancelled_;
    }
#endif
    FixedProjectionKernel(const OrtApi &api, std::shared_ptr<SharedState> state,
                          ProjectionOpKind kind, const OpShape *bound_shape)
        : api_(api), state_(std::move(state)),
          kind_(kind), bound_shape_(bound_shape),
          profile_(std::getenv("ASR_PROFILE_PROJECTION") != nullptr),
          legacy_pack_(std::getenv("ASR_PROJECTION_LEGACY_PACK") &&
                       std::strcmp(std::getenv("ASR_PROJECTION_LEGACY_PACK"), "1") == 0) {}
    OrtStatusPtr ComputeV2(OrtKernelContext *raw) noexcept {
        try {
            const auto start = ProfileNow();
            Borrow borrow(state_);
            Ort::KernelContext ctx(raw);
            auto a = ctx.GetInput(0);
            auto b = ctx.GetInput(1);
            auto za = ctx.GetInput(2);
            auto zb = ctx.GetInput(3);
            if (!a.IsTensor() || !b.IsTensor() || !za.IsTensor() || !zb.IsTensor() ||
                a.GetTensorMemoryInfo().GetDeviceType() != OrtMemoryInfoDeviceType_CPU ||
                b.GetTensorMemoryInfo().GetDeviceType() != OrtMemoryInfoDeviceType_CPU ||
                za.GetTensorMemoryInfo().GetDeviceType() != OrtMemoryInfoDeviceType_CPU ||
                zb.GetTensorMemoryInfo().GetDeviceType() != OrtMemoryInfoDeviceType_CPU)
                throw InputError("asr.fixed/invalid_input: inputs must be dense CPU tensors");
            const auto ai = a.GetTensorTypeAndShapeInfo();
            const auto bi = b.GetTensorTypeAndShapeInfo();
            const auto zai = za.GetTensorTypeAndShapeInfo();
            const auto zbi = zb.GetTensorTypeAndShapeInfo();
            if (ai.GetElementType() != ONNX_TENSOR_ELEMENT_DATA_TYPE_UINT8 ||
                bi.GetElementType() != ONNX_TENSOR_ELEMENT_DATA_TYPE_INT8 ||
                zai.GetElementType() != ONNX_TENSOR_ELEMENT_DATA_TYPE_UINT8 ||
                zbi.GetElementType() != ONNX_TENSOR_ELEMENT_DATA_TYPE_INT8 ||
                !zai.GetShape().empty() || !zbi.GetShape().empty() ||
                zai.GetElementCount() != 1 || zbi.GetElementCount() != 1)
                throw InputError("asr.fixed/invalid_input: input type or scalar shape mismatch");
            const std::vector<std::int64_t> ashape = ai.GetShape();
            const std::vector<std::int64_t> bshape = bi.GetShape();
            const OpShape *shape = nullptr;
            const auto first_shape = bound_shape_ ? bound_shape_ : std::begin(kOpShapes);
            const auto end_shape = bound_shape_ ? bound_shape_ + 1 : std::end(kOpShapes);
            for (auto entry = first_shape; entry != end_shape; ++entry) {
                const OpShape &candidate = *entry;
                if ((kind_ != ProjectionOpKind::ffn3_next || candidate.projection == hal::Projection::ffn3) &&
                    ashape == std::vector<std::int64_t>(std::begin(candidate.a),std::end(candidate.a)) &&
                    bshape == std::vector<std::int64_t>(std::begin(candidate.b),std::end(candidate.b))) {
                    shape=&candidate; break;
                }
            }
#ifdef ASR_POINTWISE_CONV1
            if (!shape && kind_ == ProjectionOpKind::legacy &&
                ashape == std::vector<std::int64_t>{1, 608, 128} &&
                bshape == std::vector<std::int64_t>{128, 384})
                shape = &kConv1Shape;
#endif
            if (!shape)
                throw InputError("asr.fixed/invalid_input: unsupported projection shape");
            const bool dynamic_conv1_identity = shape->node && std::strcmp(shape->node, "conv1") == 0;
            if (!dynamic_conv1_identity &&
                (!shape->node || !shape->weight_sha256 || !shape->schedule_sha256))
                throw InputError("asr.fixed/invalid_input: generated model identity is incomplete");
            const hal::Projection projection = kind_ == ProjectionOpKind::ffn3_next
                                                ? hal::Projection::ffn3_next : shape->projection;
            const bool t5_static_path = shape->t5_adapter &&
                (projection == hal::Projection::out || projection == hal::Projection::ffn3);
            const std::size_t rows = static_cast<std::size_t>(shape->a[0]*shape->a[1]);
            const std::size_t k = static_cast<std::size_t>(shape->b[0]);
            const std::size_t cols = static_cast<std::size_t>(shape->b[1]);
            if (ai.GetElementCount()!=rows*k || bi.GetElementCount()!=k*cols ||
                *zb.GetTensorData<std::int8_t>() != 0)
                throw InputError("asr.fixed/invalid_input: input length or B zero point mismatch");
            if (borrow.run_->cancelled()) throw std::runtime_error("asr.fixed/cancelled");
            const hal::MatrixInputs input{static_cast<std::uint32_t>(rows),static_cast<std::uint32_t>(k),
                static_cast<std::uint32_t>(cols), a.GetTensorData<std::uint8_t>(), rows*k,
                b.GetTensorData<std::int8_t>(),k*cols,*za.GetTensorData<std::uint8_t>()};
#ifdef ASR_MATRIX_HOST_DEV
            if (auto* matrix=dynamic_cast<hal::MatrixJobBackend*>(state_->backend.get())) {
                const unsigned node = projection==hal::Projection::out ? 1 :
                                      projection==hal::Projection::ffn3 ? 2 : 0;
                if (!node || !bound_shape_ || shape!=bound_shape_)
                    throw InputError("asr.fixed/invalid_input: unbound matrix projection");
                hal::MatrixJobTiming matrix_timing;
                auto values=matrix->run(node,input.a,input.a_bytes,input.za,*borrow.run_,
                                        profile_ ? &matrix_timing : nullptr);
                auto output=ctx.GetOutput(0,std::vector<std::int64_t>(std::begin(shape->y),std::end(shape->y)));
                if (!output.IsTensor() || output.GetTensorMemoryInfo().GetDeviceType()!=OrtMemoryInfoDeviceType_CPU ||
                    output.GetTensorTypeAndShapeInfo().GetElementCount()!=values.size())
                    throw std::runtime_error("asr.fixed/resource: matrix output");
                auto* dst=output.GetTensorMutableData<std::int32_t>();
                std::uint64_t c_copy_ns=0;
                {
                    std::lock_guard<std::mutex> commit(borrow.run_->commit_mutex_);
                    if (borrow.run_->cancelled()) throw std::runtime_error("asr.fixed/cancelled");
                    const auto c_copy_begin=ProfileNow();
                    std::memcpy(dst,values.data(),values.size()*sizeof(values[0]));
                    const auto c_copy_end=ProfileNow();
                    if (profile_) c_copy_ns=c_copy_end-c_copy_begin;
                }
                if (profile_) {
                    std::fprintf(stderr,
                        "ASR_MATRIX_CUSTOM_OP_PROFILE scope=matrix_port chunk=%llu invocation=%llu generation=%llu node=%s total_ns=%llu stage_a_copy_sync_ns=%llu a_bytes=%llu descriptor_ns=%llu submit_to_terminal_ns=%llu terminal_validate_ns=%llu private_c_read_ns=%llu submit_to_c_readable_ns=%llu private_c_copy_bytes=%llu ort_c_copy_ns=%llu ort_c_copy_bytes=%llu\n",
                        static_cast<unsigned long long>(borrow.id_.run.chunk_sequence),
                        static_cast<unsigned long long>(borrow.id_.invocation_sequence),
                        static_cast<unsigned long long>(matrix_timing.generation),
                        shape->node ? shape->node : "unknown",
                        static_cast<unsigned long long>(ProfileNow()-start),
                        static_cast<unsigned long long>(matrix_timing.stage_a_copy_sync_ns),
                        static_cast<unsigned long long>(matrix_timing.a_copy_bytes),
                        static_cast<unsigned long long>(matrix_timing.descriptor_ns),
                        static_cast<unsigned long long>(matrix_timing.submit_to_terminal_ns),
                        static_cast<unsigned long long>(matrix_timing.terminal_validate_ns),
                        static_cast<unsigned long long>(matrix_timing.private_c_read_ns),
                        static_cast<unsigned long long>(matrix_timing.submit_to_c_readable_ns),
                        static_cast<unsigned long long>(matrix_timing.private_c_copy_bytes),
                        static_cast<unsigned long long>(c_copy_ns),
                        static_cast<unsigned long long>(values.size()*sizeof(values[0])));
                }
                return nullptr;
            }
#endif
            const auto pack_start = ProfileNow();
            hal::PackTiming pack_timing;
            std::uint64_t lookup_ns = 0;
            bool cache_hit = false;
            std::size_t template_bytes = 0;
            std::shared_ptr<const CachedPacket> cached;
            SlotRelease release;
            std::shared_ptr<hal::ReusablePacketBuffer> overflow;
            bool buffer_reused = false;
            std::unique_ptr<hal::PreparedJob> job_ptr;
            if (legacy_pack_ && t5_static_path && shape->weight_sha256 &&
                Sha256Hex(reinterpret_cast<const std::uint8_t *>(input.b), input.b_bytes) !=
                    shape->weight_sha256)
                throw InputError("asr.fixed/invalid_input: fixed weight identity mismatch");
            if (legacy_pack_) {
                job_ptr.reset(new hal::PreparedJob(projection, input,
                                                   profile_ ? &pack_timing : nullptr));
            } else {
                const auto lookup_start = ProfileNow();
                hal::PackTiming template_timing;
                {
                    std::lock_guard<std::mutex> guard(packet_lock_);
                    if (cached_packet_ &&
                        cached_packet_->packet_template.projection() == projection &&
                        ((t5_static_path && shape->schedule_sha256 &&
                         (cached_packet_->packet_template.schedule_sha256() &&
                          std::strcmp(cached_packet_->packet_template.schedule_sha256(), shape->schedule_sha256) == 0)) ||
                         (!t5_static_path && cached_packet_->b_snapshot.size() == input.b_bytes &&
                          std::memcmp(cached_packet_->b_snapshot.data(), input.b, input.b_bytes) == 0))) {
                        cached = cached_packet_;
                        cache_hit = true;
                    } else {
                        lookup_ns = ProfileNow() - lookup_start;
                        if (t5_static_path && shape->weight_sha256 &&
                            Sha256Hex(reinterpret_cast<const std::uint8_t *>(input.b), input.b_bytes) !=
                                shape->weight_sha256)
                            throw InputError("asr.fixed/invalid_input: fixed weight identity mismatch");
                        hal::PacketTemplate packet = hal::BuildPacketTemplate(
                            projection, input.b, input.b_bytes,
                            profile_ ? &template_timing : nullptr);
                        if (t5_static_path && shape->schedule_sha256 &&
                            std::strcmp(packet.schedule_sha256(), shape->schedule_sha256) != 0)
                            throw InputError("asr.fixed/invalid_input: generated schedule identity mismatch");
                        std::vector<std::int8_t> b_snapshot;
                        if (!t5_static_path)
                            b_snapshot.assign(input.b, input.b + input.b_bytes);
                        cached.reset(new CachedPacket(std::move(b_snapshot), std::move(packet)));
                        cached_packet_ = cached;
                    }
                }
                if (cache_hit) lookup_ns = ProfileNow() - lookup_start;
                pack_timing.init_ns = template_timing.init_ns;
                pack_timing.weight_ns = template_timing.weight_ns;
                template_bytes = cached->packet_template.size();
                hal::PackTiming job_timing;
                if (!t5_static_path) {
                    try {
                        job_ptr.reset(new hal::PreparedJob(projection, input,
                                                           cached->packet_template,
                                                           profile_ ? &job_timing : nullptr));
                    } catch (const std::invalid_argument &) {
                        throw InputError("asr.fixed/invalid_input: fixed template weight or table mismatch");
                    }
                    pack_timing.init_ns += job_timing.init_ns;
                    pack_timing.dynamic_ns += job_timing.dynamic_ns;
                    if (profile_)
                        std::fprintf(stderr,
                            "ASR_PROJECTION_BUFFER chunk=%llu invocation=%llu retained=0 reused=0 tx_bytes=%llu dynamic_bytes=%llu template_bytes=%llu\n",
                            static_cast<unsigned long long>(borrow.id_.run.chunk_sequence),
                            static_cast<unsigned long long>(borrow.id_.invocation_sequence),
                            static_cast<unsigned long long>(job_ptr->tx().size()),
                            static_cast<unsigned long long>(job_ptr->dynamic_bytes()),
                            static_cast<unsigned long long>(cached->packet_template.size()));
                } else {
                std::shared_ptr<hal::ReusablePacketBuffer> buffer;
                {
                    std::lock_guard<std::mutex> guard(packet_lock_);
                    if (!reusable_slot_busy_) {
                        if (reusable_slot_owner_ != cached) {
                            auto replacement = std::make_shared<hal::ReusablePacketBuffer>();
                            reusable_slot_owner_ = cached;
                            reusable_slot_ = std::move(replacement);
                        }
                        buffer_reused = reusable_slot_->initialized_for(cached->packet_template);
                        reusable_slot_busy_ = true;
                        release.lock = &packet_lock_;
                        release.busy = &reusable_slot_busy_;
                        release.active = true;
                        buffer = reusable_slot_;
                    }
                }
                if (!buffer) {
                    overflow.reset(new hal::ReusablePacketBuffer());
                    buffer = overflow;
                }
                try {
                    job_ptr.reset(new hal::PreparedJob(projection, input,
                                                       cached->packet_template, buffer,
                                                       profile_ ? &job_timing : nullptr));
                } catch (const std::invalid_argument &) {
                    throw InputError("asr.fixed/invalid_input: fixed template weight or table mismatch");
                }
                if (profile_) {
                    pack_timing.init_ns += job_timing.init_ns;
                    pack_timing.dynamic_ns += job_timing.dynamic_ns;
                    std::fprintf(stderr,
                        "ASR_PROJECTION_BUFFER chunk=%llu invocation=%llu retained=%u reused=%u tx_bytes=%llu dynamic_bytes=%llu template_bytes=%llu\n",
                        static_cast<unsigned long long>(borrow.id_.run.chunk_sequence),
                        static_cast<unsigned long long>(borrow.id_.invocation_sequence),
                        release.active ? 1U : 0U, buffer_reused ? 1U : 0U,
                        static_cast<unsigned long long>(job_ptr->tx().size()),
                        static_cast<unsigned long long>(job_ptr->dynamic_bytes()),
                        static_cast<unsigned long long>(cached->packet_template.size()));
                }
                }
            }
            if (t5_static_path && shape->schedule_sha256 && job_ptr->schedule_sha256() &&
                std::strcmp(job_ptr->schedule_sha256(), shape->schedule_sha256) != 0)
                throw InputError("asr.fixed/invalid_input: generated schedule identity mismatch");
            const auto pack_end = ProfileNow();
            const hal::PreparedJob &job = *job_ptr;
            if (borrow.run_->cancelled()) throw std::runtime_error("asr.fixed/cancelled");
            BackendResult result;
            const auto backend_start = ProfileNow();
            try {
                result=state_->backend->execute(job, borrow.id_, *borrow.run_);
            } catch (const std::exception &e) {
                throw std::runtime_error(std::string("asr.fixed/backend_exception: ") + e.what());
            } catch (...) {
                throw std::runtime_error("asr.fixed/backend_exception: unknown");
            }
            const auto backend_end = ProfileNow();
            const int status=static_cast<int>(result.status);
            if (status < static_cast<int>(BackendStatus::success) ||
                status > static_cast<int>(BackendStatus::offline))
                throw std::runtime_error("asr.fixed/protocol: status");
            if (!same_call(result.identity,borrow.id_))
                throw std::runtime_error("asr.fixed/protocol: identity");
            if (result.schedule_sha256 != job.schedule_sha256())
                throw std::runtime_error("asr.fixed/protocol: schedule");
            if (result.status != BackendStatus::success) {
                static const char *const names[] = {"success", "backend_error", "cancelled", "backend_timeout", "backend_offline"};
                char raw_text[32];
                std::snprintf(raw_text, sizeof(raw_text), " raw=0x%08x", static_cast<unsigned>(result.raw_status));
                throw std::runtime_error(std::string("asr.fixed/")+names[status]+raw_text);
            }
            if (result.raw_status)
                throw std::runtime_error("asr.fixed/protocol: raw_status");
            if (result.completed_works != job.work_count())
                throw std::runtime_error("asr.fixed/protocol: work_count");
            if (result.output_le.size() != job.aggregate_bytes() || result.output_le.size() != rows*cols*4)
                throw std::runtime_error("asr.fixed/protocol: output_bytes");
            const auto output_start = ProfileNow();
            std::vector<std::int32_t> decoded(rows*cols);
            for (std::size_t i=0; i<rows*cols; ++i) {
                const std::size_t j=4*i;
                const std::uint32_t u=static_cast<std::uint32_t>(result.output_le[j]) |
                    (static_cast<std::uint32_t>(result.output_le[j+1])<<8) |
                    (static_cast<std::uint32_t>(result.output_le[j+2])<<16) |
                    (static_cast<std::uint32_t>(result.output_le[j+3])<<24);
                const std::int64_t signed_value = u <= 0x7fffffffu ? static_cast<std::int64_t>(u) :
                    static_cast<std::int64_t>(u) - (static_cast<std::int64_t>(1)<<32);
                decoded[i]=static_cast<std::int32_t>(signed_value);
            }
            auto output=ctx.GetOutput(0,std::vector<std::int64_t>(std::begin(shape->y),std::end(shape->y)));
            if (!output.IsTensor() ||
                output.GetTensorMemoryInfo().GetDeviceType() != OrtMemoryInfoDeviceType_CPU)
                throw std::runtime_error("asr.fixed/resource: output is not a CPU tensor");
            const auto output_info = output.GetTensorTypeAndShapeInfo();
            if (output_info.GetElementType() != ONNX_TENSOR_ELEMENT_DATA_TYPE_INT32 ||
                output_info.GetShape() != std::vector<std::int64_t>(std::begin(shape->y),std::end(shape->y)) ||
                output_info.GetElementCount() != decoded.size())
                throw std::runtime_error("asr.fixed/resource: output tensor shape or type mismatch");
            std::int32_t *dst=output.GetTensorMutableData<std::int32_t>();
            if (!dst)
                throw std::runtime_error("asr.fixed/resource: missing output span");
            if (!borrow.run_->commit_allowed()) throw std::runtime_error("asr.fixed/cancelled");
            std::memcpy(dst,decoded.data(),decoded.size()*sizeof(decoded[0]));
            if (profile_) {
                const auto end = ProfileNow();
                std::fprintf(stderr,
                    "ASR_PROJECTION_PACK_PHASE chunk=%llu invocation=%llu node=%s mode=%s cache_hit=%u lookup_ns=%llu init_ns=%llu weight_ns=%llu dynamic_ns=%llu template_bytes=%llu\n",
                    static_cast<unsigned long long>(borrow.id_.run.chunk_sequence),
                    static_cast<unsigned long long>(borrow.id_.invocation_sequence),
                    shape->node ? shape->node : "unknown", legacy_pack_ ? "legacy" : "cached", cache_hit ? 1U : 0U,
                    static_cast<unsigned long long>(lookup_ns),
                    static_cast<unsigned long long>(pack_timing.init_ns),
                    static_cast<unsigned long long>(pack_timing.weight_ns),
                    static_cast<unsigned long long>(pack_timing.dynamic_ns),
                    static_cast<unsigned long long>(template_bytes));
                std::fprintf(stderr,
                    "ASR_HYBRID_OP_PROFILE chunk=%llu invocation=%llu total_ns=%llu pack_ns=%llu lookup_ns=%llu init_ns=%llu weight_ns=%llu dynamic_ns=%llu backend_ns=%llu validate_ns=%llu output_ns=%llu\n",
                    static_cast<unsigned long long>(borrow.id_.run.chunk_sequence),
                    static_cast<unsigned long long>(borrow.id_.invocation_sequence),
                    end - start, pack_end - pack_start,
                    static_cast<unsigned long long>(lookup_ns),
                    static_cast<unsigned long long>(pack_timing.init_ns),
                    static_cast<unsigned long long>(pack_timing.weight_ns),
                    static_cast<unsigned long long>(pack_timing.dynamic_ns), backend_end - backend_start,
                    output_start - backend_end, end - output_start);
            }
            return nullptr;
        } catch (const InputError &e) {
            return api_.CreateStatus(ORT_INVALID_ARGUMENT,e.what());
        } catch (const std::bad_alloc &) {
            return api_.CreateStatus(ORT_FAIL,"asr.fixed/resource: allocation failure");
        } catch (const std::exception &e) {
            const char *message = e.what();
            if (std::strncmp(message,"asr.fixed/",10) == 0)
                return api_.CreateStatus(ORT_FAIL,message);
            return api_.CreateStatus(ORT_FAIL,"asr.fixed/resource: adapter failure");
        } catch (...) {
            return api_.CreateStatus(ORT_FAIL,"asr.fixed/resource: unknown adapter failure");
        }
    }
    unsigned long long ProfileNow() const noexcept {
        if (!profile_) return 0;
        const auto now = std::chrono::steady_clock::now().time_since_epoch();
        return static_cast<unsigned long long>(std::chrono::duration_cast<std::chrono::nanoseconds>(now).count());
    }
    const OrtApi &api_;
    std::shared_ptr<SharedState> state_;
    const ProjectionOpKind kind_;
    const OpShape *const bound_shape_;
    const bool profile_;
    const bool legacy_pack_;
    std::mutex packet_lock_;
    std::shared_ptr<const CachedPacket> cached_packet_;
    std::shared_ptr<const CachedPacket> reusable_slot_owner_;
    std::shared_ptr<hal::ReusablePacketBuffer> reusable_slot_;
    bool reusable_slot_busy_ = false;
};
#ifdef ASR_POINTWISE_CONV1
const std::atomic<bool> &cancellation_flag(const RunContext &run) noexcept {
    return FixedProjectionKernel::cancellation_flag(run);
}
#endif
struct FixedProjectionOp : Ort::CustomOpBase<FixedProjectionOp,FixedProjectionKernel,true> {
    explicit FixedProjectionOp(std::shared_ptr<SharedState> state, ProjectionOpKind kind = ProjectionOpKind::legacy)
        : state_(std::move(state)), kind_(kind) { end_ver_=1; }
    const char *GetName() const {
        if (kind_ == ProjectionOpKind::batch) return "FixedMatMulIntegerBatch";
        return kind_ == ProjectionOpKind::ffn3_next ? "FixedMatMulIntegerFfn3Next" : "FixedMatMulInteger";
    }
    std::size_t GetInputTypeCount() const { return 4; }
    std::size_t GetOutputTypeCount() const { return 1; }
    ONNXTensorElementDataType GetInputType(std::size_t i) const {
        return i==0 || i==2 ? ONNX_TENSOR_ELEMENT_DATA_TYPE_UINT8 : ONNX_TENSOR_ELEMENT_DATA_TYPE_INT8;
    }
    ONNXTensorElementDataType GetOutputType(std::size_t) const { return ONNX_TENSOR_ELEMENT_DATA_TYPE_INT32; }
    OrtStatusPtr CreateKernelV2(const OrtApi &api,const OrtKernelInfo *info,void **kernel) const noexcept {
        const OpShape *bound_shape = nullptr;
#ifdef ASR_FFN_BATCH
        if (kind_ == ProjectionOpKind::batch) {
            std::int64_t projection_id = 0;
            if (auto *error = api.KernelInfoGetAttribute_int64(info, "projection_id", &projection_id))
                return error;
            if (projection_id <= 0 || projection_id > static_cast<std::int64_t>(sizeof(kBatchShapes)/sizeof(kBatchShapes[0])))
                return api.CreateStatus(ORT_INVALID_ARGUMENT, "asr.fixed/invalid_input: invalid projection_id");
            bound_shape = &kBatchShapes[projection_id - 1];
        }
#else
        (void)info;
#endif
        try {
#ifdef ASR_MATRIX_HOST_DEV
            if (auto* matrix=dynamic_cast<hal::MatrixJobBackend*>(state_->backend.get())) {
                const bool profile=std::getenv("ASR_PROFILE_PROJECTION")!=nullptr;
                if (kind_!=ProjectionOpKind::legacy)
                    throw InputError("asr.fixed/invalid_input: unsupported matrix op");
                int is_constant=0;
                auto weights=Ort::ConstKernelInfo(info).GetTensorConstantInput(1,&is_constant);
                if (!is_constant || !weights || !weights.IsTensor())
                    throw InputError("asr.fixed/invalid_input: matrix B must be constant");
                const auto meta=weights.GetTensorTypeAndShapeInfo();
                const auto dims=meta.GetShape();
                if (meta.GetElementType()!=ONNX_TENSOR_ELEMENT_DATA_TYPE_INT8 || dims.size()!=2 ||
                    dims[1]!=192 || (dims[0]!=2432 && dims[0]!=640))
                    throw InputError("asr.fixed/invalid_input: matrix B shape");
                const unsigned node=dims[0]==2432 ? 1 : 2;
                for (const auto& candidate:kOpShapes) {
                    if (candidate.projection==(node==1 ? hal::Projection::out : hal::Projection::ffn3))
                        bound_shape=&candidate;
                }
                if (!bound_shape) throw InputError("asr.fixed/invalid_input: matrix node missing");
                hal::MatrixBindTiming bind_timing;
                matrix->bind_constant(node,weights.GetTensorData<std::int8_t>(),meta.GetElementCount(),
                                      profile ? &bind_timing : nullptr);
                if (profile && bind_timing.installed) {
                    std::fprintf(stderr,
                        "ASR_MATRIX_B_INIT_PROFILE node=%s installs=1 bytes=%llu total_ns=%llu scope=validate_pack_layout_install\n",
                        bound_shape->node ? bound_shape->node : "unknown",
                        static_cast<unsigned long long>(bind_timing.b_bytes),
                        static_cast<unsigned long long>(bind_timing.prepare_install_ns));
                }
            }
#endif
            *kernel=new FixedProjectionKernel(api,state_,kind_,bound_shape); return nullptr;
        }
#ifdef ASR_MATRIX_HOST_DEV
        catch (const InputError& e) { return api.CreateStatus(ORT_INVALID_ARGUMENT,e.what()); }
        catch (const std::invalid_argument& e) { return api.CreateStatus(ORT_INVALID_ARGUMENT,e.what()); }
#endif
        catch (...) { return api.CreateStatus(ORT_FAIL,"asr.fixed/resource: kernel creation failed"); }
    }
    std::shared_ptr<SharedState> state_;
    const ProjectionOpKind kind_;
};
struct Registration::Impl {
    explicit Impl(Ort::SessionOptions &options,std::shared_ptr<Backend> backend,bool enable_ffn3_next,
                  bool enable_ffn_batch)
        : state(new SharedState(std::move(backend))), op(state),
          ffn3_next_op(state,ProjectionOpKind::ffn3_next), batch_op(state,ProjectionOpKind::batch),
          domain("asr.test.hal") {
        domain.Add(&op);
        if (enable_ffn3_next) domain.Add(&ffn3_next_op);
        if (enable_ffn_batch) domain.Add(&batch_op);
        options.Add(domain);
    }
    std::shared_ptr<SharedState> state;
    FixedProjectionOp op;
    FixedProjectionOp ffn3_next_op;
    FixedProjectionOp batch_op;
    Ort::CustomOpDomain domain;
};
Registration::Registration(Ort::SessionOptions &options,std::shared_ptr<Backend> backend)
    : Registration(options,std::move(backend),false) {}
Registration::Registration(Ort::SessionOptions &options,std::shared_ptr<Backend> backend,bool enable_ffn3_next) {
    if (!backend) throw std::invalid_argument("backend is required");
    impl_.reset(new Impl(options,std::move(backend),enable_ffn3_next,false));
}
Registration::Registration(Ort::SessionOptions &options,std::shared_ptr<Backend> backend,bool enable_ffn3_next,
                           bool enable_ffn_batch) {
    if (!backend) throw std::invalid_argument("backend is required");
#ifndef ASR_FFN_BATCH
    if (enable_ffn_batch) throw std::invalid_argument("FFN batch support was not built");
#endif
    impl_.reset(new Impl(options,std::move(backend),enable_ffn3_next,enable_ffn_batch));
}
Registration::~Registration() = default;
void Registration::begin_run(std::shared_ptr<RunContext> run) {
    if (!run || !run->identity().capture_epoch || !run->identity().stream_generation)
        throw std::invalid_argument("valid run context is required");
    std::lock_guard<std::mutex> guard(impl_->state->lock);
    if (impl_->state->run || impl_->state->borrowers) throw std::logic_error("run already bound");
    impl_->state->run=std::move(run);
}
void Registration::end_run() {
    std::lock_guard<std::mutex> guard(impl_->state->lock);
    if (!impl_->state->run || impl_->state->borrowers) throw std::logic_error("run missing or in use");
    impl_->state->run.reset();
}
void Registration::run_with_context(std::shared_ptr<RunContext> run,
                                   const std::function<void()> &callback) {
    if (!callback) throw std::invalid_argument("run callback is required");

    // Keep begin_run outside the cleanup region: a failed bind must leave any
    // existing binding untouched and must not trigger end_run().
    begin_run(run);
    try {
        if (run->cancelled()) throw std::runtime_error("asr.fixed/cancelled");
        callback();
    } catch (...) {
        end_run();
        throw;
    }
    // Keep normal cleanup outside the try so it is performed exactly once and
    // any end_run failure is reported directly.
    end_run();
}
} // namespace fixed
} // namespace asr
