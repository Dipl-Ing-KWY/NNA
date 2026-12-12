/* SPDX-License-Identifier: GPL-2.0 */
#include "asr_matrix_w0_backing.h"
#ifdef ASR_W3_P1_LINUX
#include "asr_w3_ffn3_profile.h"
#endif

#define ASR_MATRIX_W0_A_BYTES 20480u
#define ASR_MATRIX_W0_B_BYTES 122880u
#define ASR_MATRIX_W0_C_BYTES 24576u
#define ASR_MATRIX_W0_DMA_LIMIT ((__u64)1 << 32)

_Static_assert(ASR_MATRIX_W0_A_BYTES + ASR_MATRIX_W0_B_BYTES +
	ASR_MATRIX_W0_C_BYTES == ASR_MATRIX_W0_ARENA_BYTES,
	"fixed FFN3 A/B/C arena geometry");
_Static_assert(ASR_MATRIX_W0_A_BYTES % ASR_MATRIX_W0_PAGE_BYTES == 0 &&
	ASR_MATRIX_W0_B_BYTES % ASR_MATRIX_W0_PAGE_BYTES == 0 &&
	ASR_MATRIX_W0_C_BYTES % ASR_MATRIX_W0_PAGE_BYTES == 0,
	"fixed FFN3 buffers are page aligned");
_Static_assert(ASR_MATRIX_W0_PAGE_BYTES << ASR_MATRIX_W0_ALLOC_ORDER ==
	ASR_MATRIX_W0_ALLOC_BYTES,
	"Linux allocation order extent");
_Static_assert(ASR_MATRIX_W0_ARENA_BYTES > ASR_MATRIX_W0_ALLOC_BYTES / 2 &&
	ASR_MATRIX_W0_ARENA_BYTES <= ASR_MATRIX_W0_ALLOC_BYTES,
	"rounded coherent allocation covers exactly the required order");

static int asr_matrix_w0_range_end(__u64 start, __u64 bytes, __u64 *end)
{
	if (!bytes || start > ~(__u64)0 - bytes)
		return 0;
	*end = start + bytes;
	return 1;
}

static int asr_matrix_w0_contains(__u64 outer_start, __u64 outer_bytes,
		__u64 inner_start, __u64 inner_bytes)
{
	__u64 outer_end, inner_end;

	return asr_matrix_w0_range_end(outer_start, outer_bytes, &outer_end) &&
		asr_matrix_w0_range_end(inner_start, inner_bytes, &inner_end) &&
		inner_start >= outer_start && inner_end <= outer_end;
}

static int asr_matrix_w0_name_equal(const char left[ASR_MATRIX_W0_POOL_NAME_BYTES],
		const char right[ASR_MATRIX_W0_POOL_NAME_BYTES])
{
	unsigned int i;

	if (!left[0] || !right[0])
		return 0;
	for (i = 0; i < ASR_MATRIX_W0_POOL_NAME_BYTES; ++i) {
		if (left[i] != right[i])
			return 0;
		if (!left[i])
			return 1;
	}
	return 0;
}

static int asr_matrix_w0_witness_valid(
		const struct asr_matrix_w0_backing_witness *w)
{
	__u64 pool_end, map_end, map_dma_end, map_offset, translated_dma;

#ifdef ASR_W3_P1_LINUX
	if (w) {
		const struct asr_w3_mapping_proof proof = {
			.ddr_start = w->ddr_start, .ddr_bytes = w->ddr_bytes,
			.pool_phys = w->pool_phys, .pool_dma = w->pool_dma,
			.pool_bytes = w->pool_bytes,
			.hp0_dma_start = w->hp0_dma_start,
			.hp0_dma_bytes = w->hp0_dma_bytes,
			.hp0_map_phys = w->map_phys, .hp0_map_dma = w->map_dma,
			.hp0_map_bytes = w->map_bytes,
			.hp2_dma_start = w->hp2_dma_start,
			.hp2_dma_bytes = w->hp2_dma_bytes,
			.hp2_map_phys = w->hp2_map_phys,
			.hp2_map_dma = w->hp2_map_dma,
			.hp2_map_bytes = w->hp2_map_bytes,
		};
		if (!asr_w3_hp_maps_same_pool(&proof))
			return 0;
	}
#endif
	if (!w || !w->resolved_node || !w->pool_identity ||
		(!w->pool_cpu_base && w->fresh_private_pool != 1) ||
		w->resolved != 1 || w->enabled != 1 || w->exclusive != 1 ||
		w->placement_attested != 1 || w->no_iommu != 1 ||
		!asr_matrix_w0_name_equal(w->expected_name,
			w->resolved_name) || w->page_bytes != ASR_MATRIX_W0_PAGE_BYTES ||
		w->allocation_order != ASR_MATRIX_W0_ALLOC_ORDER ||
		!asr_matrix_w0_range_end(w->pool_phys, w->pool_bytes, &pool_end) ||
		!asr_matrix_w0_range_end(w->map_phys, w->map_bytes, &map_end) ||
		!asr_matrix_w0_range_end(w->map_dma, w->map_bytes, &map_dma_end) ||
		!asr_matrix_w0_range_end(w->pool_dma, w->pool_bytes, &translated_dma) ||
		!asr_matrix_w0_contains(w->ddr_start, w->ddr_bytes,
			w->pool_phys, w->pool_bytes) ||
		!asr_matrix_w0_contains(w->map_phys, w->map_bytes,
			w->pool_phys, w->pool_bytes) ||
		w->pool_phys < w->map_phys || w->pool_dma < w->map_dma)
		return 0;

	map_offset = w->pool_phys - w->map_phys;
	if (w->map_dma > ~(__u64)0 - map_offset ||
		w->map_dma + map_offset != w->pool_dma ||
		!asr_matrix_w0_contains(w->hp0_dma_start, w->hp0_dma_bytes,
			w->pool_dma, w->pool_bytes) || translated_dma > ASR_MATRIX_W0_DMA_LIMIT ||
		pool_end <= w->pool_phys || map_end <= w->map_phys ||
		map_dma_end <= w->map_dma ||
		w->pool_bytes < ASR_MATRIX_W0_ALLOC_BYTES ||
		w->pool_bitmap_offset != 0 ||
		(w->pool_phys & (ASR_MATRIX_W0_PAGE_BYTES - 1u)) ||
		(w->pool_dma & (ASR_MATRIX_W0_PAGE_BYTES - 1u)) ||
		(w->pool_bytes & (ASR_MATRIX_W0_PAGE_BYTES - 1u)) ||
		(w->map_phys & (ASR_MATRIX_W0_PAGE_BYTES - 1u)) ||
		(w->map_dma & (ASR_MATRIX_W0_PAGE_BYTES - 1u)) ||
		(w->map_bytes & (ASR_MATRIX_W0_PAGE_BYTES - 1u)))
		return 0;
	return 1;
}

static int asr_matrix_w0_allocation_valid(
		const struct asr_matrix_w0_backing_witness *w,
		const struct asr_matrix_w0_backing_allocation *a)
{
	__u64 phys, dma, end, dma_end;
	unsigned int i, j;
	__UINTPTR_TYPE__ cpu_base, cpu_end, expected_cpu;

	if (!a || a->pool_identity != w->pool_identity || !a->cpu || !w->pool_cpu_base ||
		a->requested_bytes != ASR_MATRIX_W0_ARENA_BYTES ||
		a->allocated_bytes != ASR_MATRIX_W0_ALLOC_BYTES ||
		a->pool_offset < w->pool_bitmap_offset ||
		a->pool_offset > ~(__u64)0 - a->allocated_bytes ||
		a->pool_offset + a->allocated_bytes > w->pool_bytes ||
		a->pool_offset % ASR_MATRIX_W0_ALLOC_BYTES ||
		w->pool_phys > ~(__u64)0 - a->pool_offset ||
		w->pool_dma > ~(__u64)0 - a->pool_offset)
		return 0;

	phys = w->pool_phys + a->pool_offset;
	dma = w->pool_dma + a->pool_offset;
	if (a->phys != phys || a->dma != dma ||
		(a->phys & (ASR_MATRIX_W0_PAGE_BYTES - 1u)) ||
		(a->dma & (ASR_MATRIX_W0_PAGE_BYTES - 1u)) ||
		!asr_matrix_w0_range_end(a->phys, a->allocated_bytes, &end) ||
		!asr_matrix_w0_contains(w->ddr_start, w->ddr_bytes,
			a->phys, a->allocated_bytes) ||
		!asr_matrix_w0_contains(w->hp0_dma_start, w->hp0_dma_bytes,
			a->dma, a->allocated_bytes) ||
		!asr_matrix_w0_contains(w->map_phys, w->map_bytes,
			a->phys, a->allocated_bytes) ||
		!asr_matrix_w0_contains(w->map_dma, w->map_bytes,
			a->dma, a->allocated_bytes) ||
		!asr_matrix_w0_range_end(a->dma, a->allocated_bytes, &dma_end) ||
		dma_end > ASR_MATRIX_W0_DMA_LIMIT)
		return 0;

	if (w->map_dma > ~(__u64)0 - (a->phys - w->map_phys) ||
		w->map_dma + (a->phys - w->map_phys) != a->dma)
		return 0;
	if (w->pool_bytes > ~(__UINTPTR_TYPE__)0 ||
		a->allocated_bytes > ~(__UINTPTR_TYPE__)0)
		return 0;
	cpu_base = (__UINTPTR_TYPE__)w->pool_cpu_base;
	if (cpu_base > ~(__UINTPTR_TYPE__)0 - (__UINTPTR_TYPE__)w->pool_bytes ||
		(cpu_base & (ASR_MATRIX_W0_PAGE_BYTES - 1u)) ||
		(__UINTPTR_TYPE__)a->cpu != cpu_base + a->pool_offset)
		return 0;
	cpu_end = (__UINTPTR_TYPE__)a->cpu;
	if (cpu_end > ~(__UINTPTR_TYPE__)0 -
			(__UINTPTR_TYPE__)a->allocated_bytes)
		return 0;
	cpu_end += a->allocated_bytes;
	for (i = 0; i < 3; ++i) {
		__u64 offsets[3] = { 0, ASR_MATRIX_W0_A_BYTES,
			ASR_MATRIX_W0_A_BYTES + ASR_MATRIX_W0_B_BYTES };
		__UINTPTR_TYPE__ offset = (__UINTPTR_TYPE__)offsets[i];

		if (!a->slot[i])
			return 0;
		expected_cpu = (__UINTPTR_TYPE__)a->cpu + offset;
		if (expected_cpu >= cpu_end ||
			(__UINTPTR_TYPE__)a->slot[i] != expected_cpu)
			return 0;
		for (j = 0; j < i; ++j)
			if (a->slot[i] == a->slot[j])
				return 0;
	}
	return 1;
}

static void asr_matrix_w0_quarantine(
		const struct asr_matrix_w0_backing_ops *ops, void *ctx,
		struct asr_matrix_w0_backing_lease *lease)
{
	lease->state = ASR_MATRIX_W0_BACKING_QUARANTINED;
	ops->quarantine_forever(ctx, lease);
}

int asr_matrix_w0_backing_provision(
	const struct asr_matrix_w0_backing_ops *ops, void *ctx,
	struct asr_matrix_w0_backing_lease *lease,
	const void *permanent_owner_identity)
{
	struct asr_matrix_w0_backing_witness witness = { 0 };
	struct asr_matrix_w0_backing_allocation allocation = { 0 };
	__u64 offsets[3] = { 0, ASR_MATRIX_W0_A_BYTES,
		ASR_MATRIX_W0_A_BYTES + ASR_MATRIX_W0_B_BYTES };
	__u64 sizes[3] = { ASR_MATRIX_W0_A_BYTES, ASR_MATRIX_W0_B_BYTES,
		ASR_MATRIX_W0_C_BYTES };
	unsigned int i;

	if (!ops || !ops->resolve_attested_pool || !ops->attach_named_pool ||
		!ops->attached_pool_identity || !ops->allocate_dedicated ||
		!ops->quarantine_forever || !lease || !permanent_owner_identity ||
		lease->state != ASR_MATRIX_W0_BACKING_EMPTY)
		return 0;

	/* Resolution is a read-only admission operation; no attach/allocation yet. */
	if (ops->resolve_attested_pool(ctx, &witness) ||
		!asr_matrix_w0_witness_valid(&witness) ||
		witness.permanent_owner_attested != 1 ||
		witness.permanent_owner_identity != permanent_owner_identity)
		return 0;

	lease->state = ASR_MATRIX_W0_BACKING_PREPARING;
	lease->permanent_owner_identity = permanent_owner_identity;
	lease->witness = witness;
	if (ops->attach_named_pool(ctx, witness.expected_name,
			witness.resolved_node)) {
		asr_matrix_w0_quarantine(ops, ctx, lease);
		return -1;
	}
	/* Some OF reserved-memory helpers can report success without attachment. */
	if (ops->attached_pool_identity(ctx) != witness.pool_identity) {
		asr_matrix_w0_quarantine(ops, ctx, lease);
		return -1;
	}

	/* The sole allocator operation is pool-specific; there is no fallback. */
	if (ops->allocate_dedicated(ctx, witness.pool_identity,
			ASR_MATRIX_W0_ARENA_BYTES, ASR_MATRIX_W0_ALLOC_ORDER,
			&allocation)) {
		lease->allocation = allocation;
		asr_matrix_w0_quarantine(ops, ctx, lease);
		return -1;
	}
	lease->allocation = allocation;
	if (!lease->witness.pool_cpu_base && witness.fresh_private_pool == 1 &&
	    !allocation.pool_offset)
		lease->witness.pool_cpu_base = allocation.cpu;
	if (ops->attached_pool_identity(ctx) != witness.pool_identity ||
		!asr_matrix_w0_allocation_valid(&lease->witness, &allocation)) {
		asr_matrix_w0_quarantine(ops, ctx, lease);
		return -1;
	}

	{
		struct asr_matrix_w0_backing_span spans[3] = { { 0 } };

	for (i = 0; i < 3; ++i) {
		__u64 offset = offsets[i];
		__u64 end, dma_end;

		if ((offset & (ASR_MATRIX_W0_PAGE_BYTES - 1u)) ||
			offset > ASR_MATRIX_W0_ALLOC_BYTES - sizes[i] ||
			allocation.phys > ~(__u64)0 - offset ||
			allocation.dma > ~(__u64)0 - offset ||
			!asr_matrix_w0_range_end(allocation.phys + offset,
				sizes[i], &end) ||
			!asr_matrix_w0_range_end(allocation.dma + offset,
				sizes[i], &dma_end) || dma_end > ASR_MATRIX_W0_DMA_LIMIT ||
			!asr_matrix_w0_contains(witness.ddr_start, witness.ddr_bytes,
				allocation.phys + offset, sizes[i]) ||
			!asr_matrix_w0_contains(witness.hp0_dma_start,
				witness.hp0_dma_bytes, allocation.dma + offset, sizes[i])) {
			asr_matrix_w0_quarantine(ops, ctx, lease);
			return -1;
		}
		spans[i].phys = allocation.phys + offset;
		spans[i].dma = allocation.dma + offset;
		spans[i].bytes = sizes[i];
	}
	for (i = 0; i < 3; ++i)
		lease->spans[i] = spans[i];
	}
	lease->state = ASR_MATRIX_W0_BACKING_SEALED;
	return 1;
}

int asr_matrix_w0_backing_qualifies(
	const struct asr_matrix_w0_backing_lease *lease,
	const void *permanent_owner_identity)
{
	return lease && lease->state == ASR_MATRIX_W0_BACKING_SEALED &&
		permanent_owner_identity &&
		lease->permanent_owner_identity == permanent_owner_identity &&
		lease->witness.permanent_owner_identity == permanent_owner_identity &&
		lease->witness.permanent_owner_attested == 1 &&
		asr_matrix_w0_witness_valid(&lease->witness) &&
		asr_matrix_w0_allocation_valid(&lease->witness,
			&lease->allocation) &&
		lease->spans[0].phys == lease->allocation.phys &&
		lease->spans[0].dma == lease->allocation.dma &&
		lease->spans[0].bytes == ASR_MATRIX_W0_A_BYTES &&
		lease->spans[1].phys == lease->allocation.phys + ASR_MATRIX_W0_A_BYTES &&
		lease->spans[1].dma == lease->allocation.dma + ASR_MATRIX_W0_A_BYTES &&
		lease->spans[1].bytes == ASR_MATRIX_W0_B_BYTES &&
		lease->spans[2].phys == lease->allocation.phys +
			ASR_MATRIX_W0_A_BYTES + ASR_MATRIX_W0_B_BYTES &&
		lease->spans[2].dma == lease->allocation.dma +
			ASR_MATRIX_W0_A_BYTES + ASR_MATRIX_W0_B_BYTES &&
		lease->spans[2].bytes == ASR_MATRIX_W0_C_BYTES;
}

int asr_matrix_w0_backing_contains(
	const struct asr_matrix_w0_backing_lease *lease,
	const void *permanent_owner_identity, unsigned int slot,
	__u64 dma, __u64 capacity)
{
	static const __u64 offsets[3] = { 0, ASR_MATRIX_W0_A_BYTES,
		ASR_MATRIX_W0_A_BYTES + ASR_MATRIX_W0_B_BYTES };
	static const __u64 sizes[3] = { ASR_MATRIX_W0_A_BYTES,
		ASR_MATRIX_W0_B_BYTES, ASR_MATRIX_W0_C_BYTES };

	return slot < 3 &&
		asr_matrix_w0_backing_qualifies(lease, permanent_owner_identity) &&
		lease->allocation.dma <= ~(__u64)0 - offsets[slot] &&
		dma == lease->allocation.dma + offsets[slot] &&
		capacity == sizes[slot];
}
