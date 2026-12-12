/* SPDX-License-Identifier: GPL-2.0 */
#include "asr_matrix_w0_regs.h"
#include "asr_w3_ffn3_profile.h"

#include <linux/errno.h>

#define ASR_W0_FFN3_READ_BYTES   143360u
#define ASR_W0_FFN3_WRITE_BYTES  24576u
#define ASR_W0_FFN3_A_CAPACITY   20480u
#define ASR_W0_FFN3_B_CAPACITY   122880u
#define ASR_W0_FFN3_C_CAPACITY   24576u

static int asr_matrix_w0_regs_complete_io(const struct asr_matrix_w0_regs_io *io)
{
	return io && io->read32 && io->write32 && io->clock_snapshot &&
		io->wait_irq && io->synchronize_irq &&
		io->validate_tokens;
}

int asr_matrix_w0_regs_init(struct asr_matrix_w0_regs *provider,
		const struct asr_matrix_w0_regs_io *io,
		const struct asr_matrix_w0_backing_lease *lease,
		const void *permanent_owner_identity)
{
	if (!provider || provider->state != ASR_W0_REGS_UNBOUND ||
		!asr_matrix_w0_regs_complete_io(io) || !lease ||
		!permanent_owner_identity ||
		!asr_matrix_w0_backing_qualifies(lease, permanent_owner_identity))
		return 0;
	__builtin_memset(provider, 0, sizeof(*provider));
	provider->io = *io;
	provider->lease = lease;
	provider->permanent_owner_identity = permanent_owner_identity;
	provider->state = ASR_W0_REGS_IDLE;
	return 1;
}

static int asr_matrix_w0_regs_identity(struct asr_matrix_w0_regs *p)
{
	__u32 id, build, config, abi;

	if (p->io.read32(p->io.ctx, ASR_W0_REG_ID, &id) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_BUILD, &build) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_CONFIG, &config) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_ABI, &abi) ||
		!asr_matrix_profile_identity_ok(id, build, config, abi))
		return 0;
	return 1;
}

static int asr_matrix_w0_regs_clock_ok(struct asr_matrix_w0_regs *p)
{
	struct asr_w0_clock_snapshot snapshot = { 0 };

	return !p->io.clock_snapshot(p->io.ctx, &snapshot) &&
		asr_w0_clock_nominal_hz(&snapshot) == 99999999u;
}

static int asr_matrix_w0_regs_irq_level(struct asr_matrix_w0_regs *p)
{
	__u32 value;

	if (p->io.read32(p->io.ctx, ASR_W0_REG_IRQ_SOURCE, &value))
		return -1;
	return asr_w0_irq_source_level(value);
}

static int asr_matrix_w0_regs_job_ok(struct asr_matrix_w0_regs *p,
		const struct asr_matrix_job_v1 *request,
		const struct asr_matrix_dma_job *job)
{
	__u64 generation;

	if (!p || !request || !job ||
		!asr_matrix_w0_backing_qualifies(p->lease,
			p->permanent_owner_identity))
		return 0;
	generation = ((__u64)request->generation_hi << 32) | request->generation_lo;
	if (request->abi != 1 || request->node != 2 || request->za > 255 ||
		!request->a_handle || !request->b_handle || !request->c_handle ||
		request->a_handle == request->b_handle ||
		request->a_handle == request->c_handle ||
		request->b_handle == request->c_handle ||
		!generation || generation != job->generation ||
		request->node != job->node || request->za != job->za ||
		job->node != 2)
		return 0;
	if (!asr_matrix_w0_backing_contains(p->lease, p->permanent_owner_identity,
			0, job->a, ASR_W0_FFN3_A_CAPACITY) ||
		!asr_matrix_w0_backing_contains(p->lease, p->permanent_owner_identity,
			1, job->b, ASR_W0_FFN3_B_CAPACITY) ||
		!asr_matrix_w0_backing_contains(p->lease, p->permanent_owner_identity,
			2, job->c, ASR_W0_FFN3_C_CAPACITY))
		return 0;
	return p->io.validate_tokens(p->io.ctx, request, job) == 1;
}

static int asr_matrix_w0_regs_ready(struct asr_matrix_w0_regs *p)
{
	__u32 status, error, rd_pending, wr_pending;
	int irq;

	/* Clock is sampled before the first PL read in this preflight snapshot. */
	if (!asr_matrix_w0_regs_clock_ok(p) ||
		!asr_matrix_w0_regs_identity(p) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_STATUS, &status) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_ERROR, &error) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_RD_PENDING, &rd_pending) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_WR_PENDING, &wr_pending))
		return 0;
	irq = asr_matrix_w0_regs_irq_level(p);
	return status == ASR_W0_STATUS_READY && !error && !rd_pending &&
		!wr_pending && irq == 0;
}

static int asr_matrix_w0_regs_terminal_read(struct asr_matrix_w0_regs *p,
		struct asr_w0_terminal *t)
{
	__u32 status_again, gen_lo, gen_hi;

	if (!asr_matrix_w0_regs_clock_ok(p) ||
		!asr_matrix_w0_regs_identity(p) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_STATUS, &t->status) ||
		t->status != ASR_W0_STATUS_COMPLETE ||
		p->io.read32(p->io.ctx, ASR_W0_REG_ERROR, &t->error) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_NODE, &t->node) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_GEN_LO, &gen_lo) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_GEN_HI, &gen_hi) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_RD_BYTES, &t->rd_bytes) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_WR_BYTES, &t->wr_bytes) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_RD_PENDING, &t->rd_pending) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_WR_PENDING, &t->wr_pending) ||
		p->io.read32(p->io.ctx, ASR_W0_REG_STATUS, &status_again) ||
		status_again != ASR_W0_STATUS_COMPLETE)
		return 0;
	t->generation = ((__u64)gen_hi << 32) | gen_lo;
	return 1;
}

int asr_matrix_w0_regs_start_if_live(void *ctx,
		const struct asr_matrix_job_v1 *request,
		const struct asr_matrix_dma_job *job)
{
	struct asr_matrix_w0_regs *p = ctx;
	__u64 generation;

	if (!p || (p->state != ASR_W0_REGS_IDLE &&
		p->state != ASR_W0_REGS_ACKED) ||
		!asr_matrix_w0_regs_job_ok(p, request, job) ||
		!asr_matrix_w0_regs_ready(p) || job->generation <= p->last_generation)
		goto fail;
	generation = job->generation;

	/* Match matrix_w0_mmio.sv shadow inputs exactly. START is the final write. */
	if (p->io.write32(p->io.ctx, ASR_W0_REG_NODE, job->node) ||
		p->io.write32(p->io.ctx, ASR_W0_REG_GEN_LO, (__u32)generation) ||
		p->io.write32(p->io.ctx, ASR_W0_REG_GEN_HI, (__u32)(generation >> 32)) ||
		p->io.write32(p->io.ctx, ASR_W0_REG_A, job->a) ||
		p->io.write32(p->io.ctx, ASR_W0_REG_B, job->b) ||
		p->io.write32(p->io.ctx, ASR_W0_REG_C, job->c) ||
		p->io.write32(p->io.ctx, ASR_W0_REG_ZA, job->za))
		goto fail;

	/* Revalidate all admission facts at the irreversible boundary. */
	if (!asr_matrix_w0_regs_job_ok(p, request, job) ||
		!asr_matrix_w0_regs_ready(p) || !asr_matrix_w0_regs_clock_ok(p) ||
		p->io.write32(p->io.ctx, ASR_W0_REG_CONTROL, ASR_W0_CMD_START))
		goto fail;
	p->request = *request;
	p->job = *job;
	p->last_generation = job->generation;
	p->state = ASR_W0_REGS_STARTED;
	return 0;

fail:
	if (p)
		p->state = ASR_W0_REGS_FAULT;
	return -EIO;
}

int asr_matrix_w0_regs_wait_terminal(void *ctx,
		const struct asr_matrix_dma_job *job,
		struct asr_w0_terminal *terminal)
{
	struct asr_matrix_w0_regs *p = ctx;
	struct asr_w0_terminal t = { 0 };
	int irq;

	if (!terminal)
		return -EINVAL;
	*terminal = (struct asr_w0_terminal){ 0 };
	if (!p || !job || p->state != ASR_W0_REGS_STARTED ||
		job->generation != p->job.generation || job->node != p->job.node ||
		job->a != p->job.a || job->b != p->job.b || job->c != p->job.c ||
		job->za != p->job.za ||
		p->io.validate_tokens(p->io.ctx, &p->request, job) != 1 ||
		p->io.wait_irq(p->io.ctx)) {
		if (p)
			p->state = ASR_W0_REGS_FAULT;
		return -EIO;
	}
	/* On IRQ wake, sample clock and exact identity before touching IRQ_SOURCE. */
	if (!asr_matrix_w0_regs_clock_ok(p) ||
		!asr_matrix_w0_regs_identity(p)) {
		p->state = ASR_W0_REGS_FAULT;
		return -EIO;
	}
	irq = asr_matrix_w0_regs_irq_level(p);
	if (irq != 1 || !asr_matrix_w0_regs_terminal_read(p, &t) ||
		t.generation != job->generation || t.node != 2 || t.error ||
		t.rd_bytes != ASR_W0_FFN3_READ_BYTES ||
		t.wr_bytes != ASR_W0_FFN3_WRITE_BYTES || t.rd_pending || t.wr_pending) {
		p->state = ASR_W0_REGS_FAULT;
		return -EIO;
	}
	p->terminal = t;
	p->state = ASR_W0_REGS_TERMINAL;
	*terminal = t;
	return 0;
}

static int asr_matrix_w0_regs_same_terminal(
		const struct asr_w0_terminal *a, const struct asr_w0_terminal *b)
{
	return a->generation == b->generation && a->status == b->status &&
		a->error == b->error && a->node == b->node &&
		a->rd_bytes == b->rd_bytes && a->wr_bytes == b->wr_bytes &&
		a->rd_pending == b->rd_pending && a->wr_pending == b->wr_pending;
}

static int asr_matrix_w0_regs_post_ack_ready(struct asr_matrix_w0_regs *p)
{
	__u32 status, error, rd_pending, wr_pending;

	return asr_matrix_w0_regs_clock_ok(p) &&
		asr_matrix_w0_regs_identity(p) &&
		!p->io.read32(p->io.ctx, ASR_W0_REG_STATUS, &status) &&
		!p->io.read32(p->io.ctx, ASR_W0_REG_ERROR, &error) &&
		!p->io.read32(p->io.ctx, ASR_W0_REG_RD_PENDING, &rd_pending) &&
		!p->io.read32(p->io.ctx, ASR_W0_REG_WR_PENDING, &wr_pending) &&
		status == ASR_W0_STATUS_READY && !error && !rd_pending && !wr_pending &&
		asr_matrix_w0_regs_irq_level(p) == 0;
}

int asr_matrix_w0_regs_ack_and_quiesce_irq(void *ctx)
{
	struct asr_matrix_w0_regs *p = ctx;
	struct asr_w0_terminal current = { 0 };

	if (!p || p->state != ASR_W0_REGS_TERMINAL ||
		!asr_matrix_w0_regs_clock_ok(p) ||
		!asr_matrix_w0_regs_identity(p) ||
		asr_matrix_w0_regs_irq_level(p) != 1 ||
		!asr_matrix_w0_regs_terminal_read(p, &current) ||
		!asr_matrix_w0_regs_same_terminal(&current, &p->terminal) ||
		asr_matrix_w0_regs_irq_level(p) != 1 ||
		p->io.validate_tokens(p->io.ctx, &p->request, &p->job) != 1 ||
		!asr_matrix_w0_regs_job_ok(p, &p->request, &p->job) ||
		p->io.write32(p->io.ctx, ASR_W0_REG_CONTROL, ASR_W0_CMD_ACK) ||
		!asr_matrix_w0_regs_post_ack_ready(p)) {
		if (p)
			p->state = ASR_W0_REGS_FAULT;
		return 0;
	}
	/* The actual Linux synchronize_irq implementation is injected and must
	 * return only after handler exit. A register ACK alone never retires C. */
	if (p->io.synchronize_irq(p->io.ctx) != 1 ||
		!asr_matrix_w0_regs_post_ack_ready(p)) {
		p->state = ASR_W0_REGS_FAULT;
		return 0;
	}
	p->state = ASR_W0_REGS_ACKED;
	return 1;
}
