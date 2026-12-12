/* SPDX-License-Identifier: GPL-2.0 */
/*
 * HOST-only integration of the real submit core, sealed backing guard and
 * injected W0 register transaction. Addresses and register/IRQ behavior are
 * synthetic. No MMIO mapping, IRQ registration or hardware access occurs.
 */
#include "asr_matrix_w0_backing.h"
#include "asr_matrix_w0_regs.h"
#include "asr_matrix_w0_submit_core.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SYNTH_POOL_PHYS 0x20000000ULL
#define SYNTH_POOL_DMA  0x30000000ULL
#define SYNTH_POOL_SIZE 0x00100000ULL
#define SYNTH_POOL_OFF  0x00040000ULL
#define SYNTH_PAGE 4096u
#define SYNTH_LOGICAL_ARENA 167936u
#define SYNTH_ORDER_BYTES 262144u

static _Alignas(SYNTH_PAGE) unsigned char synthetic_pool[SYNTH_POOL_SIZE];

enum fault_case { FAULT_NONE, FAULT_BAD_CLOCK, FAULT_BAD_ABI,
	FAULT_BAD_BACKING, FAULT_BAD_GENERATION, FAULT_IRQ_DROPS,
	FAULT_SYNC_UNQUIESCED, FAULT_LATE_CLOCK, FAULT_LATE_TOKEN,
	FAULT_LATE_BACKING, FAULT_ACK_ISOLATED, FAULT_OLD_BUILD,
	FAULT_IRQ_BAD_VERSION, FAULT_NO_DELIVERY, FAULT_IRQ_AFTER_ACK,
	FAULT_IRQ_AFTER_SYNC };

struct fixture {
	struct asr_matrix_w0_backing_lease lease;
	struct asr_matrix_w0_core core;
	struct asr_matrix_w0_regs regs;
	struct asr_matrix_w0_regs_io io;
	const struct asr_matrix_w0_core *authorized_core;
	enum fault_case fault;
	int node_token, pool_token;
	unsigned int attached, quarantine_calls, starts, publications;
	unsigned int locks, drains, acks, cache_acquires, quarantines;
	unsigned int writes[16], write_values[16], write_count;
	unsigned int reads[64], read_count;
	unsigned int retire_events[8], retire_count;
	unsigned int clock_calls, token_calls;
	unsigned int status, error, node, generation_lo, generation_hi;
	unsigned int a, b, c, za, rd_bytes, wr_bytes, rd_pending, wr_pending;
	int irq;
	__u64 generation;
};

static void check(int ok, const char *why)
{
	if (!ok) {
		fprintf(stderr, "FAIL W0 register integration HOST: %s\n", why);
		exit(1);
	}
}

static void retire_event(struct fixture *f, unsigned int event)
{
	if (f->retire_count < sizeof(f->retire_events) / sizeof(f->retire_events[0]))
		f->retire_events[f->retire_count++] = event;
}

static void witness_good(struct fixture *f,
		struct asr_matrix_w0_backing_witness *w)
{
	memset(w, 0, sizeof(*w));
	strcpy(w->expected_name, "w0-ffn3-pool");
	strcpy(w->resolved_name, "w0-ffn3-pool");
	w->resolved_node = &f->node_token;
	w->pool_identity = &f->pool_token;
	w->permanent_owner_identity = &f->core;
	w->pool_cpu_base = synthetic_pool;
	w->resolved = w->enabled = w->exclusive = 1;
	w->placement_attested = w->permanent_owner_attested = w->no_iommu = 1;
	w->pool_phys = SYNTH_POOL_PHYS;
	w->pool_dma = SYNTH_POOL_DMA;
	w->pool_bytes = SYNTH_POOL_SIZE;
	w->ddr_start = 0x10000000ULL;
	w->ddr_bytes = 0x30000000ULL;
	w->hp0_dma_start = 0x30000000ULL;
	w->hp0_dma_bytes = 0x10000000ULL;
	w->map_phys = SYNTH_POOL_PHYS;
	w->map_dma = SYNTH_POOL_DMA;
	w->map_bytes = SYNTH_POOL_SIZE;
	w->page_bytes = SYNTH_PAGE;
	w->allocation_order = 6;
}

static int resolve_pool(void *ctx, struct asr_matrix_w0_backing_witness *w)
{
	witness_good(ctx, w);
	return 0;
}

static int attach_pool(void *ctx, const char *name, const void *node)
{
	struct fixture *f = ctx;
	check(strcmp(name, "w0-ffn3-pool") == 0 && node == &f->node_token,
	      "backing did not attach the exact synthetic pool");
	f->attached = 1;
	return 0;
}

static const void *attached_identity(void *ctx)
{
	struct fixture *f = ctx;
	return f->attached ? &f->pool_token : NULL;
}

static int allocate_pool(void *ctx, const void *pool, __u64 bytes,
			__u32 order, struct asr_matrix_w0_backing_allocation *a)
{
	(void)ctx;
	check(pool != NULL && bytes == SYNTH_LOGICAL_ARENA && order == 6,
	      "provider changed dedicated FFN3 arena request");
	memset(a, 0, sizeof(*a));
	a->pool_identity = pool;
	a->cpu = synthetic_pool + SYNTH_POOL_OFF;
	a->pool_offset = SYNTH_POOL_OFF;
	a->requested_bytes = SYNTH_LOGICAL_ARENA;
	a->allocated_bytes = SYNTH_ORDER_BYTES;
	a->phys = SYNTH_POOL_PHYS + SYNTH_POOL_OFF;
	a->dma = SYNTH_POOL_DMA + SYNTH_POOL_OFF;
	a->slot[0] = a->cpu;
	a->slot[1] = (unsigned char *)a->cpu + 20480;
	a->slot[2] = (unsigned char *)a->cpu + 143360;
	return 0;
}

static void quarantine_backing(void *ctx,
		const struct asr_matrix_w0_backing_lease *lease)
{
	struct fixture *f = ctx;
	check(lease->state == ASR_MATRIX_W0_BACKING_QUARANTINED,
	      "uncertain backing was not quarantined");
	++f->quarantine_calls;
}

static const struct asr_matrix_w0_backing_ops backing_ops = {
	.resolve_attested_pool = resolve_pool,
	.attach_named_pool = attach_pool,
	.attached_pool_identity = attached_identity,
	.allocate_dedicated = allocate_pool,
	.quarantine_forever = quarantine_backing,
};

static int read32(void *ctx, __u32 offset, __u32 *value)
{
	struct fixture *f = ctx;
	if (f->read_count < sizeof(f->reads) / sizeof(f->reads[0]))
		f->reads[f->read_count++] = offset;
	switch (offset) {
	case 0: *value = 0x4d4a5631u; break;
	case 4: *value = f->fault == FAULT_OLD_BUILD ? 0xf6060001u : 0xf6060002u; break;
	case 8: *value = f->fault == FAULT_BAD_ABI ? 0xf6064000u : 0xf6064001u; break;
	case 12: *value = 1; break;
	case 20: *value = f->status; break;
	case 24: *value = f->error; break;
	case 28: *value = f->node; break;
	case 32: *value = f->generation_lo; break;
	case 36: *value = f->generation_hi; break;
	case 40: *value = f->a; break;
	case 44: *value = f->b; break;
	case 48: *value = f->c; break;
	case 52: *value = f->za; break;
	case 64: *value = f->rd_bytes; break;
	case 68: *value = f->wr_bytes; break;
	case 72: *value = f->rd_pending; break;
	case 76: *value = f->wr_pending; break;
	case 96:
		*value = (f->fault == FAULT_IRQ_BAD_VERSION ? 0x00020000u :
			  0x00010000u) | (unsigned int)f->irq;
		break;
	default: return -1;
	}
	return 0;
}

static int write32(void *ctx, __u32 offset, __u32 value)
{
	struct fixture *f = ctx;
	if (f->write_count >= sizeof(f->writes) / sizeof(f->writes[0]))
		return -1;
	f->writes[f->write_count] = offset;
	f->write_values[f->write_count++] = value;
	switch (offset) {
	case 16:
		if (value == 1) {
			++f->starts;
			f->status = 2;
			f->error = 0;
			f->node = 2;
			f->generation_lo = f->fault == FAULT_BAD_GENERATION ? 8u : 7u;
			f->generation_hi = 0;
			f->rd_bytes = 143360;
			f->wr_bytes = 24576;
			f->rd_pending = f->wr_pending = 0;
			f->irq = 1;
		} else if (value == 4) {
			++f->acks;
			retire_event(f, 2); /* ACK write after DMA drain */
			f->status = f->fault == FAULT_ACK_ISOLATED ? 3u : 0u;
			f->irq = f->fault == FAULT_IRQ_AFTER_ACK;
		} else return -1;
		break;
	case 28: f->node = value; break;
	case 32: f->generation_lo = value; break;
	case 36: f->generation_hi = value; break;
	case 40: f->a = value; break;
	case 44: f->b = value; break;
	case 48: f->c = value; break;
	case 52:
		f->za = value;
		if (f->fault == FAULT_LATE_BACKING)
			f->lease.witness.enabled = 0;
		break;
	default: return -1;
	}
	return 0;
}

static int clock_snapshot(void *ctx, struct asr_w0_clock_snapshot *s)
{
	struct fixture *f = ctx;
	++f->clock_calls;
	*s = (struct asr_w0_clock_snapshot){0};
	s->fclk0_ctrl = (f->fault == FAULT_BAD_CLOCK ||
		(f->fault == FAULT_LATE_CLOCK && f->clock_calls >= 2)) ?
		0x00600600u : 0x00300600u;
	s->iopll_ctrl = 0x00036000u;
	s->pll_status = 0x3fu;
	s->ps_hz = 33333333u;
	s->ccf_hz = (f->fault == FAULT_BAD_CLOCK ||
		(f->fault == FAULT_LATE_CLOCK && f->clock_calls >= 2)) ?
		49999999u : 99999999u;
	s->ccf_enabled = 1;
	return 0;
}

static int wait_irq(void *ctx)
{
	struct fixture *f = ctx;
	f->read_count = 0;
	if (f->fault == FAULT_IRQ_DROPS)
		f->irq = 0;
	if (f->fault == FAULT_BAD_GENERATION)
		f->generation_lo = 8;
	return f->fault == FAULT_NO_DELIVERY ? -1 : 0;
}

static int synchronize_irq(void *ctx)
{
	struct fixture *f = ctx;
	retire_event(f, 3); /* real OS handler-exit hook, simulated here */
	if (f->fault == FAULT_IRQ_AFTER_SYNC)
		f->irq = 1;
	return f->fault != FAULT_SYNC_UNQUIESCED;
}

static int validate_tokens(void *ctx, const struct asr_matrix_job_v1 *req,
		const struct asr_matrix_dma_job *job)
{
	struct fixture *f = ctx;
	++f->token_calls;
	return !(f->fault == FAULT_LATE_TOKEN && f->token_calls >= 2) &&
		req->a_handle == 0x31 && req->b_handle == 0x32 &&
		req->c_handle == 0x33 && job->generation == 7;
}

static void lock_owner(void *ctx) { ++((struct fixture *)ctx)->locks; }
static void unlock_owner(void *ctx) { --((struct fixture *)ctx)->locks; }

static int qualify_owner_pool(void *ctx, const struct asr_matrix_w0_core *core)
{
	struct fixture *f = ctx;
	return core == f->authorized_core && f->fault != FAULT_BAD_BACKING &&
		asr_matrix_w0_backing_qualifies(&f->lease, core);
}

static int resolve_and_pin(void *ctx, const struct asr_matrix_job_v1 *req,
		struct asr_matrix_span spans[3], struct asr_matrix_w0_refs *refs)
{
	struct fixture *f = ctx;
	unsigned int i;
	if (req->a_handle != 0x31 || req->b_handle != 0x32 || req->c_handle != 0x33)
		return 0;
	for (i = 0; i < 3; ++i) {
		spans[i].handle = 0x31 + i;
		spans[i].dma = f->lease.spans[i].dma;
		spans[i].capacity = f->lease.spans[i].bytes;
		refs->opaque[i] = f->lease.allocation.slot[i];
	}
	return 1;
}

static int pool_contains(void *ctx, const struct asr_matrix_span *span)
{
	struct fixture *f = ctx;
	unsigned int i;
	for (i = 0; i < 3; ++i)
		if (span->dma == f->lease.spans[i].dma &&
		    span->capacity == f->lease.spans[i].bytes)
			return asr_matrix_w0_backing_contains(&f->lease, &f->core, i,
						      span->dma, span->capacity);
	return 0;
}

static int prepare_device(void *ctx, struct asr_matrix_w0_refs *refs)
{
	struct fixture *f = ctx;
	return refs->opaque[0] == f->lease.allocation.slot[0] &&
		refs->opaque[1] == f->lease.allocation.slot[1] &&
		refs->opaque[2] == f->lease.allocation.slot[2];
}

static int live_identity(void *ctx, __u32 *id, __u32 *build, __u32 *config,
		__u32 *abi, struct asr_w0_clock_snapshot *clock)
{
	(void)ctx;
	*id = 0x4d4a5631; *build = 0xf6060002;
	*config = 0xf6064001;
	*abi = 1;
	*clock = (struct asr_w0_clock_snapshot){
		.fclk0_ctrl = 0x00300600u, .iopll_ctrl = 0x00036000u,
		.pll_status = 0x3fu, .ps_hz = 33333333u,
		.ccf_hz = 99999999u, .ccf_enabled = 1
	};
	return 0;
}

static int start_if_live(void *ctx, const struct asr_matrix_job_v1 *req,
		const struct asr_matrix_dma_job *job)
{
	struct fixture *f = ctx;
	return asr_matrix_w0_regs_start_if_live(&f->regs, req, job);
}

static int wait_terminal(void *ctx, const struct asr_matrix_dma_job *job,
		struct asr_w0_terminal *terminal)
{
	struct fixture *f = ctx;
	static const unsigned int expected[] =
		{0, 4, 8, 12, 96, 0, 4, 8, 12, 20, 24, 28, 32, 36, 64, 68, 72, 76, 20};
	unsigned int i;
	int ret = asr_matrix_w0_regs_wait_terminal(&f->regs, job, terminal);
	if (!ret) {
		if (f->read_count != sizeof(expected) / sizeof(expected[0])) {
			fprintf(stderr, "terminal read count=%u expected=%u offsets:", f->read_count,
				(unsigned int)(sizeof(expected) / sizeof(expected[0])));
			for (i = 0; i < f->read_count; ++i)
				fprintf(stderr, " %u", f->reads[i]);
			fputc('\n', stderr);
			check(0, "terminal readback omitted/repeated an RTL status field");
		}
		for (i = 0; i < f->read_count; ++i)
			check(f->reads[i] == expected[i],
			      "terminal register readback order differs from RTL receipt");
	}
	return ret;
}

static int dma_drained(void *ctx, const struct asr_matrix_dma_job *job,
		const struct asr_w0_terminal *terminal)
{
	struct fixture *f = ctx;
	++f->drains;
	retire_event(f, 1);
	return job->generation == terminal->generation && f->generation == job->generation;
}

static int ack_quiesce(void *ctx)
{
	struct fixture *f = ctx;
	return asr_matrix_w0_regs_ack_and_quiesce_irq(&f->regs);
}

static int acquire_c(void *ctx)
{
	struct fixture *f = ctx;
	++f->cache_acquires;
	retire_event(f, 4); /* CPU/cache acquisition is after IRQ synchronization */
	return 1;
}

static void publish_c(void *ctx, struct asr_matrix_w0_refs *refs, __u64 generation)
{
	struct fixture *f = ctx;
	check(generation == f->generation && refs->opaque[2] == f->lease.allocation.slot[2],
	      "C publication lost its pinned backing or generation");
	++f->publications;
}

static void quarantine_refs(void *ctx, struct asr_matrix_w0_refs *refs)
{
	(void)refs;
	++((struct fixture *)ctx)->quarantines;
}

static int consume_c(void *ctx, struct asr_matrix_w0_refs *refs, __u64 generation)
{
	struct fixture *f = ctx;
	return refs->opaque[2] == f->lease.allocation.slot[2] && generation == f->generation ? 0 : -1;
}

static const struct asr_matrix_w0_submit_ops submit_ops = {
	.lock = lock_owner, .unlock = unlock_owner,
	.qualify_owner_pool = qualify_owner_pool, .resolve_and_pin = resolve_and_pin,
	.pool_contains = pool_contains, .prepare_for_device = prepare_device,
	.live_clock_identity = live_identity, .start_if_live = start_if_live,
	.wait_terminal = wait_terminal, .dma_drained = dma_drained,
	.ack_and_quiesce_irq = ack_quiesce, .acquire_private_c_for_cpu = acquire_c,
	.publish_c_generation = publish_c, .quarantine_forever = quarantine_refs,
	.consume_published_c = consume_c,
};

static struct asr_matrix_job_v1 request(void)
{
	return (struct asr_matrix_job_v1){1u, 2u, 7u, 0u, 0x31u, 0x32u, 0x33u, 1u};
}

static void setup(struct fixture *f, enum fault_case fault)
{
	memset(f, 0, sizeof(*f));
	f->fault = fault;
	f->generation = 7;
	f->status = 0;
	f->io = (struct asr_matrix_w0_regs_io){
		.ctx = f, .read32 = read32, .write32 = write32,
		.clock_snapshot = clock_snapshot, .wait_irq = wait_irq,
		.synchronize_irq = synchronize_irq,
		.validate_tokens = validate_tokens,
	};
	check(asr_matrix_w0_backing_provision(&backing_ops, f, &f->lease, &f->core) == 1,
	      "synthetic dedicated pool did not seal");
	check(asr_matrix_w0_regs_init(&f->regs, &f->io, &f->lease, &f->core) == 1,
	      "injected register transaction did not bind sealed lease");
	f->core.bound_ops = &submit_ops;
	f->core.bound_ctx = f;
	f->authorized_core = &f->core;
}

static void check_write_trace(const struct fixture *f)
{
	/* Independent literals from matrix_w0_mmio.sv and the archived XSim descriptor. */
	static const unsigned expected_offsets[] = {28, 32, 36, 40, 44, 48, 52, 16, 16};
	static const unsigned expected_values[] = {2, 7, 0, 0x30040000, 0x30045000,
		0x30063000, 1, 1, 4};
	unsigned int i;
	check(f->write_count == sizeof(expected_offsets) / sizeof(expected_offsets[0]),
	      "register sequence omitted/repeated shadow, START or ACK write");
	for (i = 0; i < f->write_count; ++i)
		check(f->writes[i] == expected_offsets[i] && f->write_values[i] == expected_values[i],
		      "register write order/value differs from RTL shadow contract");
}

static void positive_transaction(void)
{
	struct fixture f;
	struct asr_matrix_job_v1 req = request();
	struct asr_matrix_w0_result result;
	setup(&f, FAULT_NONE);
	check(asr_matrix_w0_dispatch(&f.core, &submit_ops, &f, ASR_MATRIX_SUBMIT_V1,
				     sizeof(req), &req, &result) == 0,
	      "submit core rejected valid synthetic W0 transaction");
	check(f.starts == 1 && f.acks == 1 && f.publications == 1 &&
	      f.drains == 1 && f.cache_acquires == 1 && !f.quarantines,
	      "submit did not ACK/quiesce/acquire before exactly one C publication");
	check(result.generation == 7 && result.terminal.generation == 7 &&
	      result.terminal.status == 2 && result.terminal.node == 2 &&
	      result.terminal.error == 0 && result.terminal.rd_bytes == 143360 &&
	      result.terminal.wr_bytes == 24576 && !result.terminal.rd_pending &&
	      !result.terminal.wr_pending,
	      "terminal readback differs from fixed FFN3 XSim receipt");
	check_write_trace(&f);
	check(f.regs.state == ASR_W0_REGS_ACKED && f.irq == 0 && f.acks == 1,
	      "ACK did not transition RTL to READY and quiesce modeled IRQ");
	check(f.retire_count == 4 && f.retire_events[0] == 1 &&
	      f.retire_events[1] == 2 && f.retire_events[2] == 3 &&
	      f.retire_events[3] == 4,
	      "retirement order must be drain, ACK, synchronize handler, then CPU acquire");
}

static void rejection_and_retirement_failures(void)
{
	static const enum fault_case cases[] = { FAULT_BAD_CLOCK, FAULT_BAD_ABI,
		FAULT_BAD_BACKING, FAULT_BAD_GENERATION, FAULT_IRQ_DROPS,
		FAULT_SYNC_UNQUIESCED, FAULT_LATE_CLOCK, FAULT_LATE_TOKEN,
		FAULT_LATE_BACKING, FAULT_ACK_ISOLATED, FAULT_OLD_BUILD,
		FAULT_IRQ_BAD_VERSION, FAULT_NO_DELIVERY, FAULT_IRQ_AFTER_ACK,
		FAULT_IRQ_AFTER_SYNC };
	unsigned int i;
	for (i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
		struct fixture f;
		struct asr_matrix_job_v1 req = request();
		struct asr_matrix_w0_result result;
		int ret;
		setup(&f, cases[i]);
		ret = asr_matrix_w0_dispatch(&f.core, &submit_ops, &f,
				ASR_MATRIX_SUBMIT_V1, sizeof(req), &req, &result);
		check(ret != 0 && !f.publications,
	      "fault path unexpectedly published C");
		if (cases[i] == FAULT_BAD_CLOCK || cases[i] == FAULT_BAD_ABI ||
		    cases[i] == FAULT_BAD_BACKING || cases[i] == FAULT_OLD_BUILD ||
		    cases[i] == FAULT_IRQ_BAD_VERSION) {
			if (f.starts || f.acks) {
				fprintf(stderr, "precondition fault=%u starts=%u acks=%u writes=%u\n",
					(unsigned int)cases[i], f.starts, f.acks, f.write_count);
				check(0, "clock/ABI/backing denial reached START or ACK");
			}
		} else if (cases[i] == FAULT_LATE_CLOCK || cases[i] == FAULT_LATE_TOKEN ||
			 cases[i] == FAULT_LATE_BACKING)
			check(!f.starts && f.acks == 0 && f.write_count == 7,
			      "late pre-START drift was not caught after shadow writes");
		else
			check(f.starts == 1 &&
			      f.acks == ((cases[i] == FAULT_SYNC_UNQUIESCED ||
					  cases[i] == FAULT_ACK_ISOLATED ||
					  cases[i] == FAULT_IRQ_AFTER_ACK ||
					  cases[i] == FAULT_IRQ_AFTER_SYNC) ? 1u : 0u),
			      "terminal/IRQ mismatch ACK sequence differed from expected boundary");
		if (cases[i] == FAULT_BAD_BACKING) {
			check(f.core.owner.state == ASR_MATRIX_IDLE && !f.core.refs.opaque[0] &&
			      !f.core.c_unread && !f.quarantines,
			      "clean pre-pin backing denial mutated persistent owner state");
		} else {
			check(f.core.owner.state == ASR_MATRIX_OFFLINE && !f.core.c_unread &&
			      f.quarantines == 1,
			      "uncertain transaction did not retain an OFFLINE unpublished lease");
		}
		if (cases[i] == FAULT_ACK_ISOLATED)
			check(f.retire_count == 2 && f.retire_events[0] == 1 &&
			      f.retire_events[1] == 2 && !f.cache_acquires,
			      "ACK that clears IRQ but leaves ISOLATED was treated as READY");
	}
}

static void absent_backend_stays_unavailable(void)
{
	struct fixture f;
	struct asr_matrix_w0_regs regs = {0};
	struct asr_matrix_w0_regs_io io = {0};
	memset(&f, 0, sizeof(f));
	witness_good(&f, &f.lease.witness);
	f.lease.state = ASR_MATRIX_W0_BACKING_SEALED;
	f.lease.permanent_owner_identity = &f.core;
	check(!asr_matrix_w0_regs_init(&regs, &io, &f.lease, &f.core),
	      "provider initialized with absent MMIO/OS hooks");
}

int main(void)
{
	positive_transaction();
	rejection_and_retirement_failures();
	absent_backend_stays_unavailable();
	puts("PASS W0 register HOST: ordered IRQ source samples and separate delivery/handler exit; 15 fail-closed cases; no physical backend");
	return 0;
}
