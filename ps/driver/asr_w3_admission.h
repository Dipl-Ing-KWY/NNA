/* SPDX-License-Identifier: GPL-2.0 */
#ifndef ASR_W3_ADMISSION_H
#define ASR_W3_ADMISSION_H

#ifdef __KERNEL__
#include <linux/types.h>
typedef __u64 asr_w3_u64;
#else
#include <stdint.h>
typedef uint64_t asr_w3_u64;
#endif

#define ASR_W3_GP0_BASE 0x43c40000ULL
#define ASR_W3_GP0_BYTES 0x00010000ULL
#define ASR_W3_DDR_WINDOW_BYTES (1ULL << 30)
#define ASR_W3_DMA32_LIMIT (1ULL << 32)

struct asr_w3_mapping_proof {
	asr_w3_u64 ddr_start, ddr_bytes;
	asr_w3_u64 pool_phys, pool_dma, pool_bytes;
	asr_w3_u64 hp0_dma_start, hp0_dma_bytes;
	asr_w3_u64 hp0_map_phys, hp0_map_dma, hp0_map_bytes;
	asr_w3_u64 hp2_dma_start, hp2_dma_bytes;
	asr_w3_u64 hp2_map_phys, hp2_map_dma, hp2_map_bytes;
};

static inline int asr_w3_range_inside(asr_w3_u64 start, asr_w3_u64 bytes,
		asr_w3_u64 outer, asr_w3_u64 outer_bytes)
{
	if (!bytes || !outer_bytes || start > ~(asr_w3_u64)0 - bytes ||
		outer > ~(asr_w3_u64)0 - outer_bytes)
		return 0;
	return start >= outer && start + bytes <= outer + outer_bytes;
}

static inline int asr_w3_gp0_window_ok(asr_w3_u64 regs_phys, asr_w3_u64 regs_bytes)
{
	return regs_phys == ASR_W3_GP0_BASE && regs_bytes == ASR_W3_GP0_BYTES;
}

static inline int asr_w3_map_pool_ok(asr_w3_u64 pool_phys, asr_w3_u64 pool_dma,
		asr_w3_u64 pool_bytes, asr_w3_u64 dma_start, asr_w3_u64 dma_bytes,
		asr_w3_u64 map_phys, asr_w3_u64 map_dma, asr_w3_u64 map_bytes)
{
	asr_w3_u64 translated;
	if (!pool_bytes || ((pool_phys | pool_dma | map_phys | map_dma |
		pool_bytes | map_bytes) & 7ULL) || pool_dma >= ASR_W3_DMA32_LIMIT ||
		pool_bytes > ASR_W3_DMA32_LIMIT - pool_dma ||
		!asr_w3_range_inside(pool_dma, pool_bytes, dma_start, dma_bytes) ||
		!asr_w3_range_inside(pool_dma, pool_bytes, map_dma, map_bytes) ||
		pool_dma < map_dma || pool_phys < map_phys)
		return 0;
	if (map_phys > ~(asr_w3_u64)0 - (pool_dma - map_dma))
		return 0;
	translated = map_phys + (pool_dma - map_dma);
	return translated == pool_phys &&
		asr_w3_range_inside(pool_phys, pool_bytes, map_phys, map_bytes);
}

/* Requires exact-boot evidence for identical HP0/HP2 device addresses. */
static inline int asr_w3_hp_maps_same_pool(const struct asr_w3_mapping_proof *p)
{
	if (!p || p->ddr_start != 0 || p->ddr_bytes != ASR_W3_DDR_WINDOW_BYTES ||
		p->hp0_dma_start != 0 || p->hp2_dma_start != 0 ||
		p->hp0_dma_bytes != ASR_W3_DDR_WINDOW_BYTES ||
		p->hp2_dma_bytes != ASR_W3_DDR_WINDOW_BYTES ||
		p->hp0_map_phys != p->hp2_map_phys ||
		p->hp0_map_dma != p->hp2_map_dma ||
		p->hp0_map_bytes != p->hp2_map_bytes ||
		((p->ddr_start | p->ddr_bytes | p->hp0_dma_start |
		  p->hp0_dma_bytes | p->hp2_dma_start | p->hp2_dma_bytes |
		  p->hp0_map_phys | p->hp0_map_dma | p->hp0_map_bytes |
		  p->hp2_map_phys | p->hp2_map_dma | p->hp2_map_bytes) & 7ULL) ||
		!asr_w3_range_inside(p->pool_phys, p->pool_bytes,
			p->ddr_start, p->ddr_bytes) ||
		!asr_w3_map_pool_ok(p->pool_phys, p->pool_dma, p->pool_bytes,
			p->hp0_dma_start, p->hp0_dma_bytes,
			p->hp0_map_phys, p->hp0_map_dma, p->hp0_map_bytes) ||
		!asr_w3_map_pool_ok(p->pool_phys, p->pool_dma, p->pool_bytes,
			p->hp2_dma_start, p->hp2_dma_bytes,
			p->hp2_map_phys, p->hp2_map_dma, p->hp2_map_bytes))
		return 0;
	return 1;
}

/* Attestation is a precondition. A software wait timeout is not this proof. */
static inline int asr_w3_completion_bound_ok(int attested, asr_w3_u64 upper_bound_ns)
{
	return attested == 1 && upper_bound_ns != 0;
}

#endif
