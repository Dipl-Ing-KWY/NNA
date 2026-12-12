/* SPDX-License-Identifier: GPL-2.0 */
#include "asr_matrix_w0_submit_core.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

_Static_assert(sizeof(struct asr_matrix_job_v1) == 32, "pointer-free submit size");
_Static_assert(ASR_MATRIX_SUBMIT_V1 == 0x40205030u, "fixed Linux submit command");

/* Deliberately synthetic intervals for the backend contract tests. */
#define MOCK_POOL_START 0x10000u
#define MOCK_POOL_END 0x39008u

enum fault {
	GOOD, UNQUALIFIED, QUALIFY_ERRNO, A_UNSTAGED, B_UNSEALED, C_NOT_PRIVATE, HANDLE,
	PARTIAL_PIN, MISSING_REF, EXTENT, OVERLAP, MISALIGNED, POOL_ESCAPE, ADDRESS_OVERFLOW,
	PREPARE, WRONG_CLOCK, WRONG_IDENTITY, CLOCK_UNREADABLE, START_UNCERTAIN,
	WAIT, LATE, WRONG_NODE, NO_DONE, HW_ERROR, READ_BYTES, WRITE_BYTES,
	READ_PENDING, WRITE_PENDING, NOT_DRAINED, IRQ, IRQ_ERRNO, CACHE, POST_ACQUIRE_ID, POST_ACQUIRE_CLOCK, CONSUME
};

struct fixture {
	struct asr_matrix_w0_core core;
	const struct asr_matrix_w0_core *authorized_core;
	enum fault fault;
	char trace[128];
	unsigned int used, locked, starts, publications, quarantines, consumes;
	int token[3];
	__u64 generation;
};

static void check(int condition, const char *why)
{
	if (!condition) {
		fprintf(stderr, "FAIL W0 submit core: %s\n", why);
		exit(1);
	}
}

static void event(struct fixture *f, char code)
{
	check(f->locked == 1, "backend callback without owner serialization");
	check(f->used + 1 < sizeof(f->trace), "trace capacity");
	f->trace[f->used++] = code;
	f->trace[f->used] = '\0';
}

static void lock(void *ctx)
{
	struct fixture *f = ctx;

	check(!f->locked, "nested owner lock");
	f->locked = 1;
	event(f, 'L');
}

static void unlock(void *ctx)
{
	struct fixture *f = ctx;

	event(f, 'U');
	f->locked = 0;
}

static int qualify(void *ctx, const struct asr_matrix_w0_core *core)
{
	struct fixture *f = ctx;

	event(f, 'Q');
	if (f->fault == QUALIFY_ERRNO)
		return -1;
	return core == f->authorized_core && f->fault != UNQUALIFIED;
}

static int pin(void *ctx, const struct asr_matrix_job_v1 *req,
	       struct asr_matrix_span spans[3], struct asr_matrix_w0_refs *refs)
{
	struct fixture *f = ctx;
	unsigned int i;

	event(f, 'P');
	if (f->fault == A_UNSTAGED || f->fault == B_UNSEALED ||
	    f->fault == C_NOT_PRIVATE || req->a_handle != 0x31 ||
	    req->b_handle != 0x32 || req->c_handle != 0x33)
		return 0;
	if (f->fault == PARTIAL_PIN) {
		refs->opaque[0] = &f->token[0];
		return -1;
	}
	spans[0] = (struct asr_matrix_span){0x31, 0x10000, 20480};
	spans[1] = (struct asr_matrix_span){0x32, 0x15000, 122880};
	spans[2] = (struct asr_matrix_span){0x33, 0x33000, 24576};
	for (i = 0; i < 3; ++i)
		refs->opaque[i] = &f->token[i];
	if (f->fault == MISSING_REF)
		refs->opaque[2] = NULL;
	switch (f->fault) {
	case EXTENT: --spans[2].capacity; break;
	case OVERLAP: spans[2].dma = spans[1].dma; break;
	case MISALIGNED: ++spans[0].dma; break;
	case POOL_ESCAPE: spans[2].dma = MOCK_POOL_END; break;
	case ADDRESS_OVERFLOW: spans[2].dma = 0xfffffffffffffff8ULL; break;
	default: break;
	}
	return 1;
}

static int pool_contains(void *ctx, const struct asr_matrix_span *span)
{
	struct fixture *f = ctx;

	event(f, 'B');
	return span->dma >= MOCK_POOL_START && span->dma < MOCK_POOL_END &&
		span->capacity <= MOCK_POOL_END - span->dma;
}

static int prepare(void *ctx, struct asr_matrix_w0_refs *refs)
{
	struct fixture *f = ctx;

	event(f, 'D');
	check(refs->opaque[0] == &f->token[0] && refs->opaque[1] == &f->token[1] &&
	      refs->opaque[2] == &f->token[2], "all three buffers pinned before sync");
	return f->fault != PREPARE;
}

static int live(void *ctx, __u32 *id, __u32 *build, __u32 *config, __u32 *abi,
		struct asr_w0_clock_snapshot *clock)
{
	struct fixture *f = ctx;

	event(f, 'V');
	*id = 0x4d4a5631;
	*build = ASR_W0_BUILD_IRQ_SOURCE_V1;
	*config = 0xf6064001;
	*abi = f->fault == WRONG_IDENTITY ? 2 : 1;
	*clock = (struct asr_w0_clock_snapshot){
		.fclk0_ctrl = f->fault == WRONG_CLOCK ? 0x00600600 : 0x00300600,
		.iopll_ctrl = 0x00036000, .pll_status = 0x3f,
		.ps_hz = 33333333, .ccf_hz = 99999999, .ccf_enabled = 1
	};
	if (f->starts && f->fault == POST_ACQUIRE_ID)
		*build = 0xf6060003u;
	if (f->starts && f->fault == POST_ACQUIRE_CLOCK)
		clock->fclk0_gate = 1;
	return f->fault == CLOCK_UNREADABLE ? -1 : 0;
}

static int start(void *ctx, const struct asr_matrix_job_v1 *req,
		 const struct asr_matrix_dma_job *job)
{
	struct fixture *f = ctx;

	check(f->used && f->trace[f->used - 1] == 'V', "START missed immediate live guard");
	event(f, 'S');
	check(f->core.owner.state == ASR_MATRIX_BUSY, "START outside BUSY");
	check(job->a == 0x10000 && job->b == 0x15000 && job->c == 0x33000,
	      "START addresses did not match resolved handles");
	check(job->node == 2 && job->za == req->za && job->generation ==
	      (((__u64)req->generation_hi << 32) | req->generation_lo),
	      "START did not receive exact fixed descriptor generation");
	f->generation = job->generation;
	++f->starts;
	return f->fault == START_UNCERTAIN ? -1 : 0;
}

static int wait_terminal(void *ctx, const struct asr_matrix_dma_job *job,
			 struct asr_w0_terminal *term)
{
	struct fixture *f = ctx;

	event(f, 'T');
	check(job->generation == f->generation && f->core.owner.state == ASR_MATRIX_BUSY,
	      "wait lost the outstanding job");
	*term = (struct asr_w0_terminal){job->generation, 2, 0, 2, 143360, 24576, 0, 0};
	switch (f->fault) {
	case LATE: --term->generation; break;
	case WRONG_NODE: term->node = 1; break;
	case NO_DONE: term->status = 1; break;
	case HW_ERROR: term->error = 1; break;
	case READ_BYTES: --term->rd_bytes; break;
	case WRITE_BYTES: --term->wr_bytes; break;
	case READ_PENDING: term->rd_pending = 1; break;
	case WRITE_PENDING: term->wr_pending = 1; break;
	default: break;
	}
	return f->fault == WAIT ? -1 : 0;
}

static int drain(void *ctx, const struct asr_matrix_dma_job *job,
		 const struct asr_w0_terminal *term)
{
	struct fixture *f = ctx;

	event(f, 'R');
	check(job && term && job->generation == f->generation &&
	      term->generation == f->generation && term->status == 2 &&
	      term->node == 2 && !term->error && term->rd_bytes == 143360 &&
	      term->wr_bytes == 24576 && !term->rd_pending && !term->wr_pending,
	      "DMA drain reached before a valid terminal");
	return f->fault != NOT_DRAINED;
}

static int irq(void *ctx)
{
	struct fixture *f = ctx;

	event(f, 'I');
	if (f->fault == IRQ_ERRNO)
		return -1;
	return f->fault != IRQ;
}

static int acquire(void *ctx)
{
	struct fixture *f = ctx;

	event(f, 'A');
	return f->fault != CACHE;
}

static void publish(void *ctx, struct asr_matrix_w0_refs *refs, __u64 generation)
{
	struct fixture *f = ctx;

	event(f, 'C');
	check(refs->opaque[2] == &f->token[2] && generation == f->generation,
	      "C publication lost its pinned generation");
	refs->opaque[0] = NULL;
	refs->opaque[1] = NULL;
	++f->publications;
}

static int held(const struct fixture *f, const struct asr_matrix_w0_refs *refs)
{
	if (f->fault == PARTIAL_PIN || f->fault == MISSING_REF)
		return refs->opaque[0] == &f->token[0];
	return refs->opaque[2] == &f->token[2];
}

static void quarantine(void *ctx, struct asr_matrix_w0_refs *refs)
{
	struct fixture *f = ctx;

	event(f, 'X');
	check(f->core.owner.state == ASR_MATRIX_OFFLINE && held(f, refs),
	      "OFFLINE must retain held backing");
	++f->quarantines;
}

static int consume(void *ctx, struct asr_matrix_w0_refs *refs, __u64 generation)
{
	struct fixture *f = ctx;

	event(f, 'F');
	check(refs->opaque[2] == &f->token[2] && generation == f->generation,
	      "release did not use the published generation/ref");
	if (f->fault == CONSUME)
		return -1;
	++f->consumes;
	return 0;
}

static const struct asr_matrix_w0_submit_ops backend = {
	.lock = lock, .unlock = unlock, .qualify_owner_pool = qualify, .resolve_and_pin = pin,
	.pool_contains = pool_contains, .prepare_for_device = prepare,
	.live_clock_identity = live, .start_if_live = start, .wait_terminal = wait_terminal,
	.dma_drained = drain, .ack_and_quiesce_irq = irq, .acquire_private_c_for_cpu = acquire,
	.publish_c_generation = publish, .quarantine_forever = quarantine,
	.consume_published_c = consume
};

static void setup(struct fixture *f, enum fault fault)
{
	memset(f, 0, sizeof(*f));
	f->core.bound_ops = &backend;
	f->core.bound_ctx = f;
	f->authorized_core = &f->core;
	f->fault = fault;
}

static struct asr_matrix_job_v1 request(__u64 generation)
{
	return (struct asr_matrix_job_v1){
		1, 2, (__u32)generation, (__u32)(generation >> 32), 0x31, 0x32, 0x33, 7
	};
}

static int submit(struct fixture *f, const struct asr_matrix_job_v1 *req,
		  struct asr_matrix_w0_result *result)
{
	memset(result, 0xa5, sizeof(*result));
	return asr_matrix_w0_dispatch(&f->core, &backend, f, ASR_MATRIX_SUBMIT_V1,
				      sizeof(*req), req, result);
}

static void check_invalid_result(const struct asr_matrix_w0_result *result)
{
	check(!result->generation && !result->descriptor.abi && !result->terminal.status,
	      "failure retained or published a completion");
}

static void success_and_reuse(void)
{
	struct fixture f, foreign;
	struct asr_matrix_w0_result result;
	const __u64 gen = 0x100000001ULL;
	struct asr_matrix_job_v1 req = request(gen), next = request(gen + 1);

	setup(&f, GOOD);
	check(submit(&f, &req, &result) == 0, "valid job rejected");
	check(result.generation == gen && result.terminal.generation == gen &&
	      !memcmp(&result.descriptor, &req, sizeof(req)) &&
	      !strcmp(f.trace, "LQPBBBDVSTRIAVCU"), "successful transaction order or result");
	check(submit(&f, &next, &result) != 0 && f.starts == 1 && f.publications == 1,
	      "unread C did not block a new job");
	check_invalid_result(&result);
	check(asr_matrix_w0_consume_c(&f.core, &backend, &f, gen + 1) != 0 &&
	      !f.consumes, "wrong generation consumed C");
	setup(&foreign, GOOD);
	check(asr_matrix_w0_consume_c(&f.core, &backend, &foreign, gen) != 0 &&
	      !foreign.used && f.core.refs.opaque[2] == &f.token[2],
	      "foreign context entered the owner's lock or released C");
	check(asr_matrix_w0_consume_c(&f.core, &backend, &f, gen) == 0 &&
	      f.consumes == 1, "valid C generation was not consumed once");
	check(asr_matrix_w0_consume_c(&f.core, &backend, &f, gen) != 0 &&
	      f.consumes == 1, "C generation was consumed twice");
	check(submit(&f, &req, &result) != 0 && f.starts == 1, "stale submission accepted");
	check(submit(&f, &next, &result) == 0 && result.generation == gen + 1 &&
	      f.starts == 2 && f.publications == 2 && !f.quarantines,
	      "clean next generation could not reuse the owner's sealed B");
}

static void admission_rejections(void)
{
	struct fixture f;
	struct asr_matrix_w0_result result;
	struct asr_matrix_w0_submit_ops incomplete = backend;
	struct asr_matrix_job_v1 req = request(1);
	const enum fault rejected[] = {
		UNQUALIFIED, QUALIFY_ERRNO, A_UNSTAGED, B_UNSEALED, C_NOT_PRIVATE, HANDLE
	};
	unsigned int i;

	setup(&f, GOOD);
	incomplete.dma_drained = NULL;
	check(asr_matrix_w0_dispatch(&f.core, NULL, &f, ASR_MATRIX_SUBMIT_V1,
				     sizeof(req), &req, &result) != 0, "null backend allowed");
	f.core.bound_ops = &incomplete;
	memset(&result, 0xa5, sizeof(result));
	check(asr_matrix_w0_dispatch(&f.core, &incomplete, &f, ASR_MATRIX_SUBMIT_V1,
				     sizeof(req), &req, &result) != 0, "partial backend allowed");
	check_invalid_result(&result);
	setup(&f, GOOD);
	check(asr_matrix_w0_dispatch(&f.core, &backend, &f, 0, sizeof(req), &req,
				     &result) != 0, "wrong ioctl allowed");
	check(asr_matrix_w0_dispatch(&f.core, &backend, &f, ASR_MATRIX_SUBMIT_V1,
				     sizeof(req) - 1, &req, &result) != 0, "short request allowed");
	check(asr_matrix_w0_dispatch(&f.core, &backend, &f, ASR_MATRIX_SUBMIT_V1,
				     sizeof(req) + 1, &req, &result) != 0, "long request allowed");
	req.node = 1;
	check(submit(&f, &req, &result) != 0, "OUT submitted to FFN3 core");
	req = request(1);
	req.za = 256;
	check(submit(&f, &req, &result) != 0, "invalid UINT8 Za accepted");
	check(!f.starts && !f.publications && !f.quarantines, "malformed request triggered backend job");
	for (i = 0; i < sizeof(rejected) / sizeof(rejected[0]); ++i) {
		setup(&f, rejected[i]);
		req = request(1);
		if (f.fault == HANDLE)
			req.b_handle = 0x44;
		check(submit(&f, &req, &result) != 0, "unqualified owner or slot accepted");
		check_invalid_result(&result);
		check(!f.starts && !f.publications && !f.quarantines &&
		      f.core.owner.state == ASR_MATRIX_IDLE, "clean admission rejection poisoned owner");
	}
	setup(&f, GOOD);
	f.authorized_core = NULL;
	req = request(1);
	check(submit(&f, &req, &result) != 0 && !f.starts && !f.publications,
	      "unassociated core accepted by backend");
}

static void transaction_failures(void)
{
	static const struct {
		enum fault fault;
		char last_stage;
	} cases[] = {
		{PARTIAL_PIN, 'P'}, {MISSING_REF, 'P'}, {EXTENT, 'P'}, {OVERLAP, 'B'},
		{MISALIGNED, 'B'}, {POOL_ESCAPE, 'B'},
		{ADDRESS_OVERFLOW, 'B'}, {PREPARE, 'D'}, {WRONG_CLOCK, 'V'},
		{WRONG_IDENTITY, 'V'}, {CLOCK_UNREADABLE, 'V'}, {START_UNCERTAIN, 'S'},
		{WAIT, 'T'}, {LATE, 'T'}, {WRONG_NODE, 'T'}, {NO_DONE, 'T'}, {HW_ERROR, 'T'},
		{READ_BYTES, 'T'}, {WRITE_BYTES, 'T'}, {READ_PENDING, 'T'}, {WRITE_PENDING, 'T'},
		{NOT_DRAINED, 'R'}, {IRQ, 'I'}, {IRQ_ERRNO, 'I'}, {CACHE, 'A'},
		{POST_ACQUIRE_ID, 'V'}, {POST_ACQUIRE_CLOCK, 'V'}
	};
	struct fixture f;
	struct asr_matrix_w0_result result;
	struct asr_matrix_job_v1 req = request(1);
	unsigned int i, starts;
	int ret;

	for (i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
		setup(&f, cases[i].fault);
		ret = submit(&f, &req, &result);
		if (!ret || f.used < 3 ||
		    f.trace[f.used - 3] != cases[i].last_stage)
			fprintf(stderr, "fault %d trace %s\n", f.fault, f.trace);
		check(ret && f.used >= 3 && f.trace[f.used - 3] == cases[i].last_stage &&
		      f.trace[f.used - 2] == 'X' && f.trace[f.used - 1] == 'U',
		      "failure passed its retirement/START barrier");
		if (f.fault == POST_ACQUIRE_ID || f.fault == POST_ACQUIRE_CLOCK)
			check(strstr(f.trace, "RIAVXU") != NULL, "drift must fail after acquire, before publish");
		check_invalid_result(&result);
		check(!f.publications && f.quarantines == 1 &&
		      held(&f, &f.core.refs), "fault released or published pinned backing");
		starts = f.starts;
		f.fault = GOOD;
		check(submit(&f, &req, &result) != 0 && f.starts == starts &&
		      f.quarantines == 1 && !f.publications,
		      "persistent OFFLINE owner accepted retry");
		check_invalid_result(&result);
	}
	setup(&f, GOOD);
	check(submit(&f, &req, &result) == 0, "consume fault setup failed");
	f.fault = CONSUME;
	check(asr_matrix_w0_consume_c(&f.core, &backend, &f, 1) != 0 &&
	      f.core.owner.state == ASR_MATRIX_OFFLINE && !f.consumes &&
	      f.quarantines == 1 && f.core.refs.opaque[2] == &f.token[2],
	      "failed C consume released backing");
	check(asr_matrix_w0_consume_c(&f.core, &backend, &f, 1) != 0 &&
	      f.quarantines == 1 && !f.consumes, "failed consume was retried");
}

int main(void)
{
	success_and_reuse();
	admission_rejections();
	transaction_failures();
	puts("PASS W0 FFN3 submit core HOST: 2 clean generations, exact 32-byte dispatch, "
	     "live clock/ABI guard before START, 27 transaction fault cases plus consume failure, "
	     "ordered drain/IRQ/cache barriers, persistent quarantine and no retry");
	return 0;
}
