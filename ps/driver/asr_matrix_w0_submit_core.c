/* SPDX-License-Identifier: GPL-2.0 */
#include "asr_matrix_w0_submit_core.h"
#include "asr_w3_ffn3_profile.h"

#include <linux/errno.h>
#include <linux/ioctl.h>

_Static_assert(sizeof(struct asr_matrix_job_v1) == 32, "FFN3 submit ABI size");
_Static_assert(ASR_MATRIX_SUBMIT_V1 == 0x40205030u, "FFN3 submit ioctl ABI");

struct asr_matrix_w0_finish_context {
	struct asr_matrix_w0_core *core;
	const struct asr_matrix_w0_submit_ops *ops;
	void *ctx;
	const struct asr_matrix_dma_job *job;
	const struct asr_w0_terminal *terminal;
	__u64 generation;
};

static int asr_matrix_w0_ops_valid(const struct asr_matrix_w0_submit_ops *ops)
{
	return ops && ops->lock && ops->unlock && ops->qualify_owner_pool &&
		ops->resolve_and_pin && ops->pool_contains && ops->prepare_for_device &&
		ops->live_clock_identity && ops->start_if_live && ops->wait_terminal &&
		ops->dma_drained && ops->ack_and_quiesce_irq &&
		ops->acquire_private_c_for_cpu && ops->publish_c_generation &&
		ops->quarantine_forever && ops->consume_published_c;
}

static int asr_matrix_w0_live_ok(const struct asr_matrix_w0_submit_ops *ops,
		void *ctx)
{
	struct asr_w0_clock_snapshot clock = { 0 };
	__u32 id = 0, build = 0, config = 0, abi = 0;

	if (ops->live_clock_identity(ctx, &id, &build, &config, &abi, &clock))
		return 0;
	return asr_matrix_profile_identity_ok(id, build, config, abi) &&
		asr_w0_clock_nominal_hz(&clock) == 99999999u;
}

static int asr_matrix_w0_finish_ack(void *opaque)
{
	struct asr_matrix_w0_finish_context *finish = opaque;

	if (finish->ops->dma_drained(finish->ctx, finish->job,
			finish->terminal) != 1)
		return 0;
	return finish->ops->ack_and_quiesce_irq(finish->ctx) == 1;
}

static int asr_matrix_w0_finish_acquire(void *opaque)
{
	struct asr_matrix_w0_finish_context *finish = opaque;
	/* Revalidate after CPU acquire and before asr_w0_finish can publish C. */
	return finish->ops->acquire_private_c_for_cpu(finish->ctx) == 1 &&
		asr_matrix_w0_live_ok(finish->ops, finish->ctx);
}

static void asr_matrix_w0_finish_publish(void *opaque)
{
	struct asr_matrix_w0_finish_context *finish = opaque;

	/* This operation must be infallible: C storage is pre-provisioned and
	 * keyed by generation before START; it retains C and drops A/B refs. */
	finish->ops->publish_c_generation(finish->ctx, &finish->core->refs,
		finish->generation);
	finish->core->unread_c_generation = finish->generation;
	finish->core->c_unread = 1;
}

static void asr_matrix_w0_quarantine(struct asr_matrix_w0_core *core,
		const struct asr_matrix_w0_submit_ops *ops, void *ctx)
{
	core->owner.state = ASR_MATRIX_OFFLINE;
	if (!core->quarantine_called) {
		core->quarantine_called = 1;
		ops->quarantine_forever(ctx, &core->refs);
	}
}

static int asr_matrix_w0_span_sizes_ok(const struct asr_matrix_job_v1 *request,
		const struct asr_matrix_span spans[3])
{
	return request->node == 2 && spans[0].handle == request->a_handle &&
		spans[1].handle == request->b_handle &&
		spans[2].handle == request->c_handle &&
		spans[0].capacity == 20480u && spans[1].capacity == 122880u &&
		spans[2].capacity == 24576u;
}

static int asr_matrix_w0_refs_empty(const struct asr_matrix_w0_refs *refs)
{
	return !refs->opaque[0] && !refs->opaque[1] && !refs->opaque[2];
}

int asr_matrix_w0_dispatch(struct asr_matrix_w0_core *core,
		const struct asr_matrix_w0_submit_ops *ops, void *ctx,
		unsigned int cmd, unsigned int bytes, const void *request,
		struct asr_matrix_w0_result *result)
{
	struct asr_matrix_job_v1 stable_request;
	struct asr_matrix_span spans[3] = { { 0 } };
	struct asr_matrix_dma_job job = { 0 };
	struct asr_w0_terminal terminal = { 0 };
	struct asr_matrix_w0_finish_context finish;
	struct asr_w0_retire_ops retire_ops;
	__u64 generation;
	int ret = -EINVAL, pin_result;

	if (result)
		*result = (struct asr_matrix_w0_result){ 0 };
	if (!core || !asr_matrix_w0_ops_valid(ops) || !request || !result ||
		cmd != ASR_MATRIX_SUBMIT_V1 || bytes != sizeof(stable_request))
		return -EINVAL;
	if (!core->bound_ops || !core->bound_ctx || core->bound_ops != ops ||
		core->bound_ctx != ctx)
		return -ENODEV;

	/* Snapshot caller memory before any lock or callback. */
	__builtin_memcpy(&stable_request, request, sizeof(stable_request));
	if (stable_request.abi != 1 || stable_request.node != 2 ||
		stable_request.za > 255)
		return -EINVAL;

	ops->lock(ctx);
	if (core->owner.state == ASR_MATRIX_OFFLINE || core->quarantine_called) {
		ret = -EIO;
		goto out_unlock;
	}
	if (core->owner.state != ASR_MATRIX_IDLE || core->c_unread) {
		ret = -EBUSY;
		goto out_unlock;
	}
	generation = ((__u64)stable_request.generation_hi << 32) |
		stable_request.generation_lo;
	if (!generation || generation <= core->owner.last_generation) {
		ret = -EINVAL;
		goto out_unlock;
	}
	/* Bind this permanent core/owner to its one validated pool backend. */
	if (ops->qualify_owner_pool(ctx, core) != 1) {
		ret = -ENODEV;
		goto out_unlock;
	}

	/* The provider retains partial resources in core->refs even on failure. */
	pin_result = ops->resolve_and_pin(ctx, &stable_request, spans, &core->refs);
	if (pin_result != 1) {
		if (pin_result == 0 && asr_matrix_w0_refs_empty(&core->refs)) {
			ret = -EINVAL; /* Known admission rejection, no owner mutation. */
			goto out_unlock;
		}
		asr_matrix_w0_quarantine(core, ops, ctx);
		ret = -EIO;
		goto out_unlock;
	}
	if (!core->refs.opaque[0] || !core->refs.opaque[1] ||
		!core->refs.opaque[2]) {
		asr_matrix_w0_quarantine(core, ops, ctx);
		ret = -EIO;
		goto out_unlock;
	}
	if (!asr_matrix_w0_span_sizes_ok(&stable_request, spans) ||
		ops->pool_contains(ctx, &spans[0]) != 1 ||
		ops->pool_contains(ctx, &spans[1]) != 1 ||
		ops->pool_contains(ctx, &spans[2]) != 1) {
		asr_matrix_w0_quarantine(core, ops, ctx);
		ret = -ERANGE;
		goto out_unlock;
	}

	/* Validate all portable descriptor rules before starting irreversible
	 * device preparation. asr_matrix_begin moves the persistent owner BUSY. */
	if (!asr_matrix_begin(&core->owner, &stable_request, spans, &job)) {
		asr_matrix_w0_quarantine(core, ops, ctx);
		ret = -EINVAL;
		goto out_unlock;
	}
	if (ops->prepare_for_device(ctx, &core->refs) != 1) {
		asr_matrix_w0_quarantine(core, ops, ctx);
		ret = -EIO;
		goto out_unlock;
	}
	/* Final live clock/ABI sample is followed immediately by START. The
	 * backend must repeat the predicate atomically at the actual START write. */
	if (!asr_matrix_w0_live_ok(ops, ctx) ||
		ops->start_if_live(ctx, &stable_request, &job)) {
		asr_matrix_w0_quarantine(core, ops, ctx);
		ret = -EIO;
		goto out_unlock;
	}
	if (ops->wait_terminal(ctx, &job, &terminal)) {
		asr_matrix_w0_quarantine(core, ops, ctx);
		ret = -EIO;
		goto out_unlock;
	}

	finish.core = core;
	finish.ops = ops;
	finish.ctx = ctx;
	finish.job = &job;
	finish.terminal = &terminal;
	finish.generation = job.generation;
	retire_ops.ack_and_quiesce_irq = asr_matrix_w0_finish_ack;
	retire_ops.acquire_private_c_for_cpu = asr_matrix_w0_finish_acquire;
	retire_ops.publish_and_drop_job_refs = asr_matrix_w0_finish_publish;
	if (!asr_w0_finish(&core->owner, &job, &terminal, &retire_ops, &finish)) {
		asr_matrix_w0_quarantine(core, ops, ctx);
		ret = -EIO;
		goto out_unlock;
	}

	result->descriptor = stable_request;
	result->terminal = terminal;
	result->generation = generation;
	ret = 0;
out_unlock:
	ops->unlock(ctx);
	return ret;
}

int asr_matrix_w0_consume_c(struct asr_matrix_w0_core *core,
		const struct asr_matrix_w0_submit_ops *ops, void *ctx,
		__u64 generation)
{
	int ret = -EINVAL;

	if (!core || !asr_matrix_w0_ops_valid(ops))
		return -EINVAL;
	if (!core->bound_ops || !core->bound_ctx || core->bound_ops != ops ||
		core->bound_ctx != ctx)
		return -ENODEV;
	ops->lock(ctx);
	if (core->owner.state == ASR_MATRIX_OFFLINE || core->quarantine_called) {
		ret = -EIO;
		goto out_unlock;
	}
	if (core->owner.state != ASR_MATRIX_IDLE || !core->c_unread ||
		!generation || generation != core->unread_c_generation) {
		ret = -EINVAL;
		goto out_unlock;
	}
	/* Revalidate the exact same core/backend/pool association before giving
	 * the generation-bound C lease to its consumer. */
	if (ops->qualify_owner_pool(ctx, core) != 1) {
		/* Do not invoke an unbound provider on persistent backing. Keep the
		 * unread C lease intact for its original qualified owner. */
		ret = -ENODEV;
		goto out_unlock;
	}
	if (ops->consume_published_c(ctx, &core->refs, generation)) {
		asr_matrix_w0_quarantine(core, ops, ctx);
		ret = -EIO;
		goto out_unlock;
	}
	core->refs = (struct asr_matrix_w0_refs){ { 0 } };
	core->c_unread = 0;
	core->unread_c_generation = 0;
	ret = 0;
out_unlock:
	ops->unlock(ctx);
	return ret;
}
