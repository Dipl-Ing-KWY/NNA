/* SPDX-License-Identifier: GPL-2.0 */
#ifndef ASR_MATRIX_W0_BACKING_H
#define ASR_MATRIX_W0_BACKING_H

#include <linux/types.h>

#define ASR_MATRIX_W0_POOL_NAME_BYTES 64u
#define ASR_MATRIX_W0_PAGE_BYTES 4096u
#define ASR_MATRIX_W0_ARENA_BYTES 167936u
#define ASR_MATRIX_W0_ALLOC_ORDER 6u
#define ASR_MATRIX_W0_ALLOC_BYTES 262144u

enum asr_matrix_w0_backing_state {
	ASR_MATRIX_W0_BACKING_EMPTY = 0,
	ASR_MATRIX_W0_BACKING_PREPARING,
	ASR_MATRIX_W0_BACKING_SEALED,
	ASR_MATRIX_W0_BACKING_QUARANTINED
};

/*
 * Resolved facts supplied by the built-in provider after matching its
 * review-bound DT/config evidence. No physical address is compiled into this
 * interface. `resolved_node` and `pool_identity` are stable identities for
 * the exact enabled reserved-memory node and its exclusive allocator pool.
 * `placement_attested` covers DDR exclusions and the approved HP0 aperture;
 * these flags are inputs to this guard, not evidence that a board has passed.
 */
struct asr_matrix_w0_backing_witness {
	const void *resolved_node;
	const void *pool_identity;
	const void *permanent_owner_identity;
	void *pool_cpu_base;
	char expected_name[ASR_MATRIX_W0_POOL_NAME_BYTES];
	char resolved_name[ASR_MATRIX_W0_POOL_NAME_BYTES];
	int resolved;
	int enabled;
	int exclusive;
	int placement_attested;
	int permanent_owner_attested;
	int no_iommu;
	/* A newly declared, empty, owner-private bitmap can establish its CPU
	 * base from its first proven dedicated allocation at offset zero. */
	int fresh_private_pool;
	__u64 pool_phys;
	__u64 pool_dma;
	__u64 pool_bytes;
	__u64 ddr_start;
	__u64 ddr_bytes;
	__u64 hp0_dma_start;
	__u64 hp0_dma_bytes;
	__u64 map_phys;
	__u64 map_dma;
	__u64 map_bytes;
	/* Independent HP2 translation for W3. W0 leaves it unused. */
	__u64 hp2_dma_start;
	__u64 hp2_dma_bytes;
	__u64 hp2_map_phys;
	__u64 hp2_map_dma;
	__u64 hp2_map_bytes;
	/* Pinned bitmap has pageno zero at pool base; require this to be zero. */
	__u64 pool_bitmap_offset;
	__u32 page_bytes;
	__u32 allocation_order;
};

struct asr_matrix_w0_backing_allocation {
	const void *pool_identity;
	void *cpu;
	__u64 phys;
	__u64 dma;
	__u64 pool_offset;
	__u64 requested_bytes;
	__u64 allocated_bytes;
	void *slot[3];
};

struct asr_matrix_w0_backing_span {
	__u64 phys;
	__u64 dma;
	__u64 bytes;
};

struct asr_matrix_w0_backing_lease {
	enum asr_matrix_w0_backing_state state;
	const void *permanent_owner_identity;
	struct asr_matrix_w0_backing_witness witness;
	struct asr_matrix_w0_backing_allocation allocation;
	struct asr_matrix_w0_backing_span spans[3];
};

/*
 * Deliberately no generic allocator, free, unregister, IRQ-enable or START
 * operation exists here. The selected allocator callback must allocate only
 * from the supplied named attached pool. Context and lease storage must be
 * permanent built-in owner storage. The resolver/attestor is a trusted
 * adapter, not a user-controlled request path.
 */
struct asr_matrix_w0_backing_ops {
	int (*resolve_attested_pool)(void *ctx,
		struct asr_matrix_w0_backing_witness *witness);
	int (*attach_named_pool)(void *ctx, const char *name,
		const void *resolved_node);
	const void *(*attached_pool_identity)(void *ctx);
	int (*allocate_dedicated)(void *ctx, const void *pool_identity,
		__u64 requested_bytes, __u32 order,
		struct asr_matrix_w0_backing_allocation *allocation);
	void (*quarantine_forever)(void *ctx,
		const struct asr_matrix_w0_backing_lease *lease);
};

/*
 * Returns 1 with a sealed permanent lease, 0 for a pre-side-effect admission
 * rejection, and -1 for any uncertainty after attach begins. All post-attach
 * failures quarantine; no resource release or retry path is provided.
 */
int asr_matrix_w0_backing_provision(
	const struct asr_matrix_w0_backing_ops *ops, void *ctx,
	struct asr_matrix_w0_backing_lease *lease,
	const void *permanent_owner_identity);

/* Use these from submit-core owner/pool and exact-span callbacks. */
int asr_matrix_w0_backing_qualifies(
	const struct asr_matrix_w0_backing_lease *lease,
	const void *permanent_owner_identity);
int asr_matrix_w0_backing_contains(
	const struct asr_matrix_w0_backing_lease *lease,
	const void *permanent_owner_identity, unsigned int slot,
	__u64 dma, __u64 capacity);

#endif
