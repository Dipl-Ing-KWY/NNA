// SPDX-License-Identifier: GPL-2.0
#ifndef ASR_MATRIX_W0_REVIEW_H
#define ASR_MATRIX_W0_REVIEW_H

#include "asr_matrix_submit_v1.h"
#include "asr_matrix_w0_regmap.h"

static inline int asr_w0_identity_ok(__u32 id, __u32 build, __u32 config, __u32 abi)
{
	return id == 0x4d4a5631 && build == 0xf6060001 &&
	       config == 0xf6064001 && abi == 1;
}

/* The old identity is retained for the historical read-only probe. */
static inline int asr_w0_irq_source_identity_ok(__u32 id, __u32 build,
					       __u32 config, __u32 abi)
{
	return build == ASR_W0_BUILD_IRQ_SOURCE_V1 &&
	       asr_w0_identity_ok(id, 0xf6060001u, config, abi);
}

static inline int asr_w0_irq_source_level(__u32 value)
{
	if ((value & ~ASR_W0_IRQ_SOURCE_ASSERTED) != ASR_W0_IRQ_SOURCE_V1)
		return -1;
	return value & ASR_W0_IRQ_SOURCE_ASSERTED;
}

/* Device snapshot taken at the IRQ, before ACK changes DONE to READY. */
struct asr_w0_terminal {
	__u64 generation;
	__u32 status, error, node, rd_bytes, wr_bytes, rd_pending, wr_pending;
};

/* Process context with submissions serialized. IRQ handlers must never take
 * the process serialization lock. All three backing refs are already pinned.
 * An unsuccessful barrier leaves the lease pinned indefinitely. */
struct asr_w0_retire_ops {
	int (*ack_and_quiesce_irq)(void *);
	int (*acquire_private_c_for_cpu)(void *);
	void (*publish_and_drop_job_refs)(void *);
};

static inline int asr_w0_finish(struct asr_matrix_owner *owner,
		const struct asr_matrix_dma_job *job, const struct asr_w0_terminal *irq,
		const struct asr_w0_retire_ops *ops, void *ctx)
{
	if (!owner || !job || !ops || !ops->ack_and_quiesce_irq ||
	    !ops->acquire_private_c_for_cpu || !ops->publish_and_drop_job_refs) {
		if (owner)
			owner->state = ASR_MATRIX_OFFLINE;
		return 0;
	}
	if (owner->state != ASR_MATRIX_BUSY)
		return 0;
	if (!irq || (job->node != 1 && job->node != 2) ||
	    owner->last_generation != job->generation || irq->generation != job->generation ||
	    irq->node != job->node || irq->status != 2 || irq->error ||
	    irq->rd_bytes != (job->node == 1 ? 544768u : 143360u) ||
	    irq->wr_bytes != 24576u || irq->rd_pending || irq->wr_pending ||
	    !ops->ack_and_quiesce_irq(ctx) || !ops->acquire_private_c_for_cpu(ctx)) {
		owner->state = ASR_MATRIX_OFFLINE;
		return 0;
	}
	if (!asr_matrix_retire(owner, job->generation, 1, 1, irq->wr_bytes))
		return 0;
	ops->publish_and_drop_job_refs(ctx);
	return 1;
}
#endif
