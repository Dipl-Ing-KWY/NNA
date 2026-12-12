// SPDX-License-Identifier: GPL-2.0
/*
 * Experimental, built-in-only Linux backend for the fixed W0 FFN3 owner.
 * This translation unit intentionally has no platform_driver/remove path.
 * A successfully initialized owner is boot-lifetime state and is never
 * detached, reset, freed, or rebound. Kbuild must keep this object out of the
 * normal module and read-only probe targets.
 */
#include <linux/atomic.h>
#include <linux/clk.h>
#include <linux/dma-map-ops.h>
#include <linux/dma-mapping.h>
#include <linux/err.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/irq.h>
#include <linux/irqdomain.h>
#include <linux/of.h>
#include <linux/of_address.h>
#include <linux/of_fdt.h>
#include <linux/of_irq.h>
#include <linux/of_reserved_mem.h>
#include <linux/sizes.h>
#include <linux/string.h>
#include <linux/wait.h>

#include "asr_matrix_w0_linux_owner.h"
#include "asr_matrix_w0_regmap.h"
#include "asr_w0_clock_linux.h"
#include "asr_w3_ffn3_profile.h"
#include "asr_w0_linux_sha256.h"

#define ASR_W0_IRQ_WAIT_MS 5000
#define ASR_W0_FFN3_A_BYTES 20480u
#define ASR_W0_FFN3_B_BYTES 122880u

#ifndef CONFIG_DMA_DECLARE_COHERENT
#error "ASR W0 requires CONFIG_DMA_DECLARE_COHERENT and the pinned pool-only helper"
#endif
#ifndef CONFIG_OF_RESERVED_MEM
#error "ASR W0 requires OF reserved-memory support"
#endif

/*
 * Do not use dma_alloc_coherent(): pinned 31626ef9 dma_alloc_attrs() falls
 * through to a generic direct/IOMMU allocator when its coherent-pool helper
 * does not satisfy the request. This built-in-only provider invokes the
 * pool-only internal helper directly.
 */

static const struct asr_matrix_w0_submit_ops asr_w0_submit_ops;
static const void *asr_w0_backing_attached(void *ctx);

static int asr_w0_range_inside(u64 outer, u64 outer_bytes,
			       u64 inner, u64 inner_bytes)
{
	u64 outer_end, inner_end;

	if (!outer_bytes || !inner_bytes || outer > U64_MAX - outer_bytes ||
	    inner > U64_MAX - inner_bytes)
		return 0;
	outer_end = outer + outer_bytes;
	inner_end = inner + inner_bytes;
	return inner >= outer && inner_end <= outer_end;
}

static int asr_w0_hash_boot_fdt(const u8 expected[32])
{
	const __be32 *fdt = initial_boot_params;
	u8 digest[32];
	u32 total;

	if (!fdt || !expected || be32_to_cpu(fdt[0]) != 0xd00dfeedU)
		return -ENODEV;
	total = be32_to_cpu(fdt[1]);
	if (total < 40 || total > SZ_2M)
		return -EINVAL;
	asr_w0_linux_sha256((const u8 *)fdt, total, digest);
	{
		u8 diff = 0;
		unsigned int i;

		for (i = 0; i < sizeof(digest); ++i)
			diff |= digest[i] ^ expected[i];
		return diff ? -EKEYREJECTED : 0;
	}
}

static int asr_w0_pool_node_ok(const struct asr_matrix_w0_linux_config *cfg)
{
	struct device_node *from_device, *pool;
	struct device_node *node = NULL;
	struct device_node *parent;
	struct reserved_mem *rmem;
	struct resource res;
	int index, ret = -EINVAL, pool_refs = 0;

	if (!cfg->w0_node || !cfg->pool_node || !cfg->pool_name[0] ||
	    !of_device_is_available(cfg->w0_node) ||
	    !of_device_is_available(cfg->pool_node) ||
	    !of_device_is_compatible(cfg->w0_node, ASR_MATRIX_PROFILE_COMPATIBLE) ||
	    !of_device_is_compatible(cfg->pool_node, "shared-dma-pool") ||
	    of_property_read_bool(cfg->pool_node, "reusable") ||
	    of_property_read_bool(cfg->pool_node, "linux,dma-default") ||
	    of_property_read_bool(cfg->pool_node, "linux,cma-default") ||
	    !of_property_read_bool(cfg->pool_node, "no-map") ||
	    of_address_to_resource(cfg->pool_node, 0, &res) ||
	    res.start != cfg->pool_phys || resource_size(&res) != cfg->pool_bytes)
		return -EINVAL;
	parent = of_get_parent(cfg->pool_node);
	if (!parent || !of_device_is_compatible(parent, "reserved-memory")) {
		if (parent)
			of_node_put(parent);
		return -EINVAL;
	}
	of_node_put(parent);
	rmem = of_reserved_mem_lookup(cfg->pool_node);
	if (!rmem || rmem->base != cfg->pool_phys || rmem->size != cfg->pool_bytes)
		return -ENODEV;
	index = of_property_match_string(cfg->w0_node, "memory-region-names",
					 cfg->pool_name);
	if (index < 0)
		return index;
	from_device = of_parse_phandle(cfg->w0_node, "memory-region", index);
	if (!from_device)
		return -ENOENT;
	pool = cfg->pool_node;
	ret = from_device == pool ? 0 : -EXDEV;
	of_node_put(from_device);
	if (ret)
		return ret;
	/* No other node may attach this pool, even if presently disabled. */
	while ((node = of_find_all_nodes(node))) {
		int i;

		for (i = 0; ; ++i) {
			struct of_phandle_args args = { 0 };
			int parse = of_parse_phandle_with_args(node, "memory-region",
							       NULL, i, &args);

			if (parse)
				break;
			if (args.np == pool) {
				if (node != cfg->w0_node) {
					of_node_put(args.np);
					of_node_put(node);
					return -EBUSY;
				}
				pool_refs++;
			}
			of_node_put(args.np);
		}
	}
	return pool_refs == 1 ? 0 : -EINVAL;
}

static int asr_w0_mmio_irq_nodes_ok(const struct asr_matrix_w0_linux_config *cfg,
				   struct resource *mmio, int *irq)
{
	struct of_phandle_args spec = { 0 };
	struct device_node *node = NULL, *gic;
	struct irq_data *irq_data;
	int mapped, ret;

	ret = of_address_to_resource(cfg->w0_node, 0, mmio);
	if (ret)
		return ret;
	if (mmio->start != cfg->regs_phys || resource_size(mmio) != cfg->regs_bytes ||
	    cfg->regs_bytes < ASR_W0_REG_IRQ_SOURCE + sizeof(u32))
		return -ERANGE;
	ret = of_irq_parse_one(cfg->w0_node, 0, &spec);
	if (ret)
		return ret;
	gic = of_node_get(spec.np);
	if (of_find_property(cfg->w0_node, "interrupts-extended", NULL) ||
	    of_property_count_u32_elems(cfg->w0_node, "interrupts") != 3 ||
	    spec.args_count != 3 || spec.args[0] != 0 || spec.args[1] != 31 ||
	    spec.args[2] != IRQ_TYPE_LEVEL_HIGH ||
	    !(of_device_is_compatible(spec.np, "arm,cortex-a9-gic") ||
	      of_device_is_compatible(spec.np, "arm,pl390"))) {
		of_node_put(spec.np);
		of_node_put(gic);
		return -EINVAL;
	}
	of_node_put(spec.np);
	mapped = irq_of_parse_and_map(cfg->w0_node, 0);
	irq_data = mapped ? irq_get_irq_data(mapped) : NULL;
	/* A Linux virq is local to this boot. Check the actual domain and INTID. */
	if (!irq_data || !irq_data->domain ||
	    irq_domain_get_of_node(irq_data->domain) != gic || irqd_to_hwirq(irq_data) != 63 ||
	    irq_get_trigger_type(mapped) != IRQ_TYPE_LEVEL_HIGH ||
	    !irqd_irq_disabled(irq_data) || irq_has_action(mapped)) {
		of_node_put(gic);
		return -EINVAL;
	}
	/* No other OF consumer, enabled or disabled, may name this Linux IRQ. */
	while ((node = of_find_all_nodes(node))) {
		struct of_phandle_args other = { 0 };
		int i;

		if (node == cfg->w0_node)
			continue;
		for (i = 0; !of_irq_parse_one(node, i, &other); ++i) {
			int conflict = other.np == gic && other.args_count == 3 &&
				other.args[0] == spec.args[0] &&
				other.args[1] == spec.args[1];

			of_node_put(other.np);
			if (conflict) {
				of_node_put(node);
				of_node_put(gic);
				return -EBUSY;
			}
		}
	}
	of_node_put(gic);
	*irq = mapped;
	return 0;
}

static int asr_w0_boot_config_ok(struct asr_matrix_w0_linux_owner *owner,
				 const struct asr_matrix_w0_linux_config *cfg)
{
	struct asr_w0_clock_snapshot clock = { 0 };
	struct resource mmio;
	int irq, ret;

	/* Preserve the stock config for a link-only build. An overlay-capable
	 * kernel cannot satisfy this owner's immutable-tree admission. */
	if (asr_matrix_w0_linux_overlays_enabled())
		return -EOPNOTSUPP;
#ifdef ASR_W3_P1_LINUX
	if (!cfg || !asr_w3_gp0_window_ok(cfg->regs_phys, cfg->regs_bytes) ||
	    !asr_w3_completion_bound_ok(cfg->gp0_completion_bound_attested,
		cfg->gp0_completion_upper_bound_ns))
		return -EACCES;
	{
		const struct asr_w3_mapping_proof proof = {
			.ddr_start = cfg->ddr_start, .ddr_bytes = cfg->ddr_bytes,
			.pool_phys = cfg->pool_phys, .pool_dma = cfg->pool_dma,
			.pool_bytes = cfg->pool_bytes,
			.hp0_dma_start = cfg->hp0_dma_start,
			.hp0_dma_bytes = cfg->hp0_dma_bytes,
			.hp0_map_phys = cfg->map_phys, .hp0_map_dma = cfg->map_dma,
			.hp0_map_bytes = cfg->map_bytes,
			.hp2_dma_start = cfg->hp2_dma_start,
			.hp2_dma_bytes = cfg->hp2_dma_bytes,
			.hp2_map_phys = cfg->hp2_map_phys,
			.hp2_map_dma = cfg->hp2_map_dma,
			.hp2_map_bytes = cfg->hp2_map_bytes,
		};
		if (!asr_w3_hp_maps_same_pool(&proof))
			return -EACCES;
	}
#endif
	if (!cfg || cfg->experimental_enable != 1 ||
	    cfg->boot_identity_attested != 1 || cfg->placement_attested != 1 ||
	    cfg->exclusive_irq_attested != 1 || cfg->no_iommu_attested != 1 ||
	    cfg->regs_phys == 0 || cfg->pool_phys == 0 || cfg->pool_dma == 0 ||
	    !cfg->pool_bytes ||
	    cfg->pool_bytes < ASR_MATRIX_W0_ALLOC_BYTES ||
	    !asr_w0_range_inside(cfg->ddr_start, cfg->ddr_bytes,
			 cfg->pool_phys, cfg->pool_bytes) ||
	    !asr_w0_range_inside(cfg->hp0_dma_start, cfg->hp0_dma_bytes,
			 cfg->pool_dma, cfg->pool_bytes) ||
	    !asr_w0_range_inside(cfg->map_phys, cfg->map_bytes,
			 cfg->pool_phys, cfg->pool_bytes) ||
	    !asr_w0_range_inside(cfg->map_dma, cfg->map_bytes,
			 cfg->pool_dma, cfg->pool_bytes))
		return -EACCES;
	ret = asr_w0_hash_boot_fdt(cfg->expected_fdt_sha256);
	if (ret)
		return ret;
	ret = asr_w0_pool_node_ok(cfg);
	if (ret)
		return ret;
	ret = asr_w0_mmio_irq_nodes_ok(cfg, &mmio, &irq);
	if (ret)
		return ret;
	ret = asr_w0_capture_clock(&clock);
	if (ret || asr_w0_clock_nominal_hz(&clock) != 99999999u)
		return ret ? ret : -ERANGE;
	owner->mmio_resource = mmio;
	owner->irq = irq;
	return 0;
}

static void asr_w0_lock(void *ctx)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	mutex_lock(&owner->submit_lock);
}

static void asr_w0_unlock(void *ctx)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	mutex_unlock(&owner->submit_lock);
}

static int asr_w0_qualify_pool(void *ctx,
			       const struct asr_matrix_w0_core *core)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	return core == &owner->core && !owner->quarantined &&
		asr_w0_backing_attached(owner) == owner &&
		asr_matrix_w0_backing_qualifies(&owner->lease, owner);
}

static int asr_w0_resolve_pin(void *ctx,
		const struct asr_matrix_job_v1 *request,
		struct asr_matrix_span spans[3], struct asr_matrix_w0_refs *refs)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	if (!owner->handle_ops.resolve_and_pin)
		return 0;
	return owner->handle_ops.resolve_and_pin(owner->handle_ctx, request,
						 spans, refs);
}

static unsigned int asr_w0_span_slot(const struct asr_matrix_w0_linux_owner *owner,
				     const struct asr_matrix_span *span)
{
	unsigned int i;

	for (i = 0; i < ARRAY_SIZE(owner->lease.spans); ++i)
		if (span->dma == owner->lease.spans[i].dma &&
		    span->capacity == owner->lease.spans[i].bytes)
			return i;
	return ARRAY_SIZE(owner->lease.spans);
}

static int asr_w0_pool_contains(void *ctx, const struct asr_matrix_span *span)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;
	unsigned int slot;

	if (!span)
		return 0;
	slot = asr_w0_span_slot(owner, span);
	return slot < ARRAY_SIZE(owner->lease.spans) &&
		asr_matrix_w0_backing_contains(&owner->lease, owner, slot,
						       span->dma, span->capacity);
}

static int asr_w0_prepare_device(void *ctx, struct asr_matrix_w0_refs *refs)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;
	int ret;

	if (!owner->handle_ops.prepare_for_device)
		return 0;
	ret = owner->handle_ops.prepare_for_device(owner->handle_ctx, refs);
	if (ret == 1)
		dma_wmb();
	return ret == 1 ? 1 : 0;
}

static int asr_w0_live_identity(void *ctx, u32 *id, u32 *build, u32 *config,
				u32 *abi, struct asr_w0_clock_snapshot *clock)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;
	int ret;

	if (!owner->mmio || !id || !build || !config || !abi || !clock ||
	    asr_w0_backing_attached(owner) != owner)
		return -ENODEV;
	ret = asr_w0_capture_clock(clock);
	if (ret || asr_w0_clock_nominal_hz(clock) != 99999999u)
		return ret ? ret : -ERANGE;
	*id = readl(owner->mmio + ASR_W0_REG_ID);
	*build = readl(owner->mmio + ASR_W0_REG_BUILD);
	*config = readl(owner->mmio + ASR_W0_REG_CONFIG);
	*abi = readl(owner->mmio + ASR_W0_REG_ABI);
	return 0;
}

static int asr_w0_regs_read(void *ctx, u32 offset, u32 *value)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	if (!owner->mmio || !value || offset > owner->config.regs_bytes - sizeof(u32))
		return -EINVAL;
	*value = readl(owner->mmio + offset);
	return 0;
}

static int asr_w0_regs_write(void *ctx, u32 offset, u32 value)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	if (!owner->mmio || offset > owner->config.regs_bytes - sizeof(u32))
		return -EINVAL;
	if (offset == ASR_W0_REG_CONTROL && value == ASR_W0_CMD_START) {
		/* Keep the level IRQ masked until the ordered START write completes. */
		reinit_completion(&owner->irq_completion);
		atomic_set(&owner->irq_seen, 0);
	}
	writel(value, owner->mmio + offset);
	if (offset == ASR_W0_REG_CONTROL && value == ASR_W0_CMD_START &&
	    atomic_cmpxchg(&owner->irq_disabled, 1, 0) == 1)
		enable_irq(owner->irq);
	return 0;
}

static int asr_w0_regs_clock(void *ctx, struct asr_w0_clock_snapshot *clock)
{
	return asr_w0_capture_clock(clock);
}

static int asr_w0_regs_wait_irq(void *ctx)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;
	unsigned long done;

	done = wait_for_completion_timeout(&owner->irq_completion,
					  msecs_to_jiffies(ASR_W0_IRQ_WAIT_MS));
	if (done)
		return atomic_read(&owner->irq_seen) &&
			atomic_read(&owner->irq_disabled) ? 0 : -EIO;
	if (atomic_cmpxchg(&owner->irq_disabled, 0, 1) == 0)
		disable_irq_nosync(owner->irq);
	return -ETIMEDOUT;
}

static int asr_w0_regs_synchronize_irq(void *ctx)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	synchronize_irq(owner->irq);
	return atomic_read(&owner->irq_seen) && atomic_read(&owner->irq_disabled);
}

static int asr_w0_regs_validate_tokens(void *ctx,
		const struct asr_matrix_job_v1 *request,
		const struct asr_matrix_dma_job *job)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	return asr_w0_backing_attached(owner) == owner &&
		owner->handle_ops.validate_tokens ?
		owner->handle_ops.validate_tokens(owner->handle_ctx, request, job) : 0;
}

static int asr_w0_start_if_live(void *ctx,
		const struct asr_matrix_job_v1 *request,
		const struct asr_matrix_dma_job *job)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	return asr_matrix_w0_regs_start_if_live(&owner->regs, request, job);
}

static int asr_w0_wait_terminal(void *ctx,
		const struct asr_matrix_dma_job *job,
		struct asr_w0_terminal *terminal)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	return asr_matrix_w0_regs_wait_terminal(&owner->regs, job, terminal);
}

static int asr_w0_dma_drained(void *ctx,
		const struct asr_matrix_dma_job *job,
		const struct asr_w0_terminal *terminal)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	return owner->handle_ops.dma_drained ?
		owner->handle_ops.dma_drained(owner->handle_ctx, job, terminal) : 0;
}

static int asr_w0_ack_quiesce(void *ctx)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	return asr_matrix_w0_regs_ack_and_quiesce_irq(&owner->regs);
}

static int asr_w0_acquire_c(void *ctx)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;
	int ret;

	if (!owner->handle_ops.acquire_private_c_for_cpu)
		return 0;
	dma_rmb();
	ret = owner->handle_ops.acquire_private_c_for_cpu(owner->handle_ctx);
	return ret == 1 ? 1 : 0;
}

static void asr_w0_publish_c(void *ctx, struct asr_matrix_w0_refs *refs,
			     u64 generation)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	owner->handle_ops.publish_c_generation(owner->handle_ctx, refs, generation);
}

static void asr_w0_quarantine_refs(void *ctx, struct asr_matrix_w0_refs *refs)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	owner->quarantined = 1;
	owner->lease.state = ASR_MATRIX_W0_BACKING_QUARANTINED;
	/* Prevent a late level IRQ from retriggering after timeout/uncertainty. */
	if (owner->irq_registered &&
	    atomic_cmpxchg(&owner->irq_disabled, 0, 1) == 0)
		disable_irq_nosync(owner->irq);
	if (owner->irq_registered)
		synchronize_irq(owner->irq);
	if (owner->handle_ops.quarantine_forever)
		owner->handle_ops.quarantine_forever(owner->handle_ctx, refs);
}

static int asr_w0_consume_c(void *ctx, struct asr_matrix_w0_refs *refs,
			    u64 generation)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	return owner->handle_ops.consume_published_c ?
		owner->handle_ops.consume_published_c(owner->handle_ctx, refs,
						      generation) : -EOPNOTSUPP;
}

static const struct asr_matrix_w0_submit_ops asr_w0_submit_ops = {
	.lock = asr_w0_lock,
	.unlock = asr_w0_unlock,
	.qualify_owner_pool = asr_w0_qualify_pool,
	.resolve_and_pin = asr_w0_resolve_pin,
	.pool_contains = asr_w0_pool_contains,
	.prepare_for_device = asr_w0_prepare_device,
	.live_clock_identity = asr_w0_live_identity,
	.start_if_live = asr_w0_start_if_live,
	.wait_terminal = asr_w0_wait_terminal,
	.dma_drained = asr_w0_dma_drained,
	.ack_and_quiesce_irq = asr_w0_ack_quiesce,
	.acquire_private_c_for_cpu = asr_w0_acquire_c,
	.publish_c_generation = asr_w0_publish_c,
	.quarantine_forever = asr_w0_quarantine_refs,
	.consume_published_c = asr_w0_consume_c,
};

static int asr_w0_regs_init(struct asr_matrix_w0_linux_owner *owner)
{
	struct asr_matrix_w0_regs_io io = {
		.ctx = owner,
		.read32 = asr_w0_regs_read,
		.write32 = asr_w0_regs_write,
		.clock_snapshot = asr_w0_regs_clock,
		.wait_irq = asr_w0_regs_wait_irq,
		.synchronize_irq = asr_w0_regs_synchronize_irq,
		.validate_tokens = asr_w0_regs_validate_tokens,
	};

	return asr_matrix_w0_regs_init(&owner->regs, &io, &owner->lease, owner);
}

static irqreturn_t asr_w0_linux_irq(int irq, void *data)
{
	struct asr_matrix_w0_linux_owner *owner = data;

	if (irq != owner->irq || atomic_cmpxchg(&owner->irq_seen, 0, 1) != 0)
		return IRQ_HANDLED;
	/* Mask a level source once; never take submit_lock or touch MMIO here. */
	if (atomic_cmpxchg(&owner->irq_disabled, 0, 1) == 0)
		disable_irq_nosync(irq);
	complete(&owner->irq_completion);
	return IRQ_HANDLED;
}

static int asr_w0_backing_resolve(void *ctx,
		struct asr_matrix_w0_backing_witness *w)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;
	struct asr_matrix_w0_linux_config *c = &owner->config;
	struct resource res;

	if (!w || asr_w0_pool_node_ok(c) ||
	    of_address_to_resource(c->pool_node, 0, &res))
		return -EINVAL;
	memset(w, 0, sizeof(*w));
	w->resolved_node = c->pool_node;
	w->pool_identity = owner; /* stable private identity; DMA object is fresh */
	w->permanent_owner_identity = owner;
	w->expected_name[0] = c->pool_name[0];
	strscpy(w->expected_name, c->pool_name, sizeof(w->expected_name));
	strscpy(w->resolved_name, c->pool_name, sizeof(w->resolved_name));
	w->resolved = 1;
	w->enabled = of_device_is_available(c->pool_node) ? 1 : 0;
	w->exclusive = !of_property_read_bool(c->pool_node, "reusable") &&
		of_property_read_bool(c->pool_node, "no-map");
	w->placement_attested = c->placement_attested;
	w->permanent_owner_attested = c->boot_identity_attested;
	w->no_iommu = c->no_iommu_attested;
	w->pool_phys = c->pool_phys;
	w->pool_dma = c->pool_dma;
	w->pool_bytes = c->pool_bytes;
	w->ddr_start = c->ddr_start;
	w->ddr_bytes = c->ddr_bytes;
	w->hp0_dma_start = c->hp0_dma_start;
	w->hp0_dma_bytes = c->hp0_dma_bytes;
	w->map_phys = c->map_phys;
	w->map_dma = c->map_dma;
	w->map_bytes = c->map_bytes;
	w->hp2_dma_start = c->hp2_dma_start;
	w->hp2_dma_bytes = c->hp2_dma_bytes;
	w->hp2_map_phys = c->hp2_map_phys;
	w->hp2_map_dma = c->hp2_map_dma;
	w->hp2_map_bytes = c->hp2_map_bytes;
	w->page_bytes = ASR_MATRIX_W0_PAGE_BYTES;
	w->allocation_order = ASR_MATRIX_W0_ALLOC_ORDER;
	w->pool_bitmap_offset = 0;
	w->fresh_private_pool = 1;
	/* The exact base mapping is established by the first pool-only allocation. */
	w->pool_cpu_base = NULL;
	return 0;
}

static int asr_w0_backing_attach(void *ctx, const char *name,
				 const void *resolved_node)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;
	struct asr_matrix_w0_linux_config *c = &owner->config;

	if (strcmp(name, c->pool_name) || resolved_node != c->pool_node ||
	    !owner->pool_dev || owner->pool_dev->dma_mem)
		return -EINVAL;
	/*
	 * The generic OF helper may return success for a disabled reserved node.
	 * attached_pool_identity() below independently checks the exact dma_mem
	 * attachment, so a false-success can only lead to permanent quarantine.
	 */
	return of_reserved_mem_device_init_by_name(owner->pool_dev, c->w0_node,
						   c->pool_name);
}

static const void *asr_w0_backing_attached(void *ctx)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;
	struct reserved_mem *rmem;

	if (!owner->pool_dev || !owner->pool_dev->dma_mem)
		return NULL;
	rmem = of_reserved_mem_lookup(owner->config.pool_node);
	if (!rmem || !rmem->priv || owner->pool_dev->dma_mem != rmem->priv ||
	    rmem->base != owner->config.pool_phys ||
	    rmem->size != owner->config.pool_bytes)
		return NULL;
	return owner; /* stable private-owner identity, not a fictional dma_mem */
}

static int asr_w0_backing_alloc(void *ctx, const void *pool_identity,
		__u64 requested_bytes, __u32 order,
		struct asr_matrix_w0_backing_allocation *a)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;
	dma_addr_t dma = DMA_MAPPING_ERROR;
	void *cpu = NULL;
	int handled;

	if (!a || pool_identity != owner || requested_bytes !=
	    ASR_MATRIX_W0_ARENA_BYTES || order != ASR_MATRIX_W0_ALLOC_ORDER ||
	    !owner->pool_dev || !owner->pool_dev->dma_mem)
		return -EINVAL;
	/* Direct internal helper: no generic allocator fallback exists here. */
	handled = dma_alloc_from_dev_coherent(owner->pool_dev,
					      ASR_MATRIX_W0_ALLOC_BYTES,
					      &dma, &cpu);
	if (handled != 1 || !cpu || dma != owner->config.pool_dma)
		return -ENOSPC;
	memset(a, 0, sizeof(*a));
	a->pool_identity = owner;
	a->cpu = cpu;
	a->phys = owner->config.pool_phys;
	a->dma = dma;
	a->pool_offset = 0;
	a->requested_bytes = requested_bytes;
	a->allocated_bytes = ASR_MATRIX_W0_ALLOC_BYTES;
	a->slot[0] = cpu;
	a->slot[1] = (u8 *)cpu + ASR_W0_FFN3_A_BYTES;
	a->slot[2] = (u8 *)cpu + ASR_W0_FFN3_A_BYTES + ASR_W0_FFN3_B_BYTES;
	return 0;
}

static void asr_w0_backing_quarantine(void *ctx,
		const struct asr_matrix_w0_backing_lease *lease)
{
	struct asr_matrix_w0_linux_owner *owner = ctx;

	owner->quarantined = 1;
	owner->lease.state = ASR_MATRIX_W0_BACKING_QUARANTINED;
	/* Retain the region, coherent allocation, MMIO reservation and IRQ forever. */
	if (owner->irq_registered &&
	    atomic_cmpxchg(&owner->irq_disabled, 0, 1) == 0)
		disable_irq_nosync(owner->irq);
	if (owner->irq_registered)
		synchronize_irq(owner->irq);
}

static const struct asr_matrix_w0_backing_ops asr_w0_backing_ops = {
	.resolve_attested_pool = asr_w0_backing_resolve,
	.attach_named_pool = asr_w0_backing_attach,
	.attached_pool_identity = asr_w0_backing_attached,
	.allocate_dedicated = asr_w0_backing_alloc,
	.quarantine_forever = asr_w0_backing_quarantine,
};

int asr_matrix_w0_linux_owner_init(struct asr_matrix_w0_linux_owner *owner,
	const struct asr_matrix_w0_linux_config *config,
	const struct asr_matrix_w0_linux_handle_ops *handle_ops, void *handle_ctx)
{
	struct asr_w0_clock_snapshot clock;
	u32 id, build, config_id, abi;
	int ret;

	if (!owner || !config || !handle_ops || !handle_ctx || owner->initialized ||
	    !handle_ops->resolve_and_pin || !handle_ops->validate_tokens ||
	    !handle_ops->prepare_for_device || !handle_ops->dma_drained ||
	    !handle_ops->acquire_private_c_for_cpu ||
	    !handle_ops->publish_c_generation || !handle_ops->quarantine_forever ||
	    !handle_ops->consume_published_c)
		return -EINVAL;
	if (PAGE_SIZE != ASR_MATRIX_W0_PAGE_BYTES)
		return -EOPNOTSUPP;
	owner->initialized = 1; /* one-shot even after an uncertain failure */
	owner->config = *config;
	owner->handle_ops = *handle_ops;
	owner->handle_ctx = handle_ctx;
	owner->w0_node = of_node_get(config->w0_node);
	owner->pool_node = of_node_get(config->pool_node);
	mutex_init(&owner->submit_lock);
	init_completion(&owner->irq_completion);
	atomic_set(&owner->irq_seen, 0);
	atomic_set(&owner->irq_disabled, 1);
	ret = asr_w0_boot_config_ok(owner, config);
	if (ret)
		return ret;

	/* Everything below is permanent owner state; failure leaves it reserved. */
	if (!request_mem_region(owner->mmio_resource.start,
			resource_size(&owner->mmio_resource), ASR_MATRIX_PROFILE_OWNER_NAME))
		return -EBUSY;
	owner->mmio = ioremap(owner->mmio_resource.start,
			      resource_size(&owner->mmio_resource));
	if (!owner->mmio)
		return -ENOMEM;
	if (!asr_matrix_profile_identity_ok(readl(owner->mmio + ASR_W0_REG_ID),
				readl(owner->mmio + ASR_W0_REG_BUILD),
				readl(owner->mmio + ASR_W0_REG_CONFIG),
				readl(owner->mmio + ASR_W0_REG_ABI)) ||
	    readl(owner->mmio + ASR_W0_REG_STATUS) != ASR_W0_STATUS_READY ||
	    readl(owner->mmio + ASR_W0_REG_ERROR) ||
	    readl(owner->mmio + ASR_W0_REG_RD_PENDING) ||
	    readl(owner->mmio + ASR_W0_REG_WR_PENDING) ||
	    asr_w0_irq_source_level(readl(owner->mmio + ASR_W0_REG_IRQ_SOURCE)) != 0)
		return -ENODEV;
	owner->pool_dev = root_device_register("asr-matrix-w0-permanent");
	if (IS_ERR(owner->pool_dev)) {
		ret = PTR_ERR(owner->pool_dev);
		owner->pool_dev = NULL;
		return ret;
	}
	owner->pool_dev->coherent_dma_mask = DMA_BIT_MASK(32);
	owner->pool_dev->dma_mask = &owner->pool_dev->coherent_dma_mask;
	ret = asr_matrix_w0_backing_provision(&asr_w0_backing_ops, owner,
					      &owner->lease, owner);
	if (ret != 1)
		return ret ? -EIO : -ENODEV;
	if (!asr_w0_regs_init(owner))
		return -EIO;
	ret = request_irq(owner->irq, asr_w0_linux_irq,
			  IRQF_NO_AUTOEN | IRQF_NO_THREAD,
			  "asr-matrix-w0-owner", owner);
	if (ret)
		return ret;
	owner->irq_registered = 1;
	irq_set_status_flags(owner->irq, IRQ_DISABLE_UNLAZY);
	if (irq_get_trigger_type(owner->irq) != IRQ_TYPE_LEVEL_HIGH ||
	    asr_w0_irq_source_level(readl(owner->mmio + ASR_W0_REG_IRQ_SOURCE)) != 0)
		return -EBUSY;
	ret = asr_w0_live_identity(owner, &id, &build, &config_id, &abi, &clock);
	if (ret || !asr_matrix_profile_identity_ok(id, build, config_id, abi))
		return ret ? ret : -ENODEV;
	pr_info("ASR_%s_OWNER_CLOCK nominal_hz=%u ccf_hz=%lu id=%08x build=%08x config=%08x abi=%u\n",
		ASR_MATRIX_PROFILE_LABEL,
		asr_w0_clock_nominal_hz(&clock), (unsigned long)clock.ccf_hz,
		id, build, config_id, abi);
	owner->core.bound_ops = &asr_w0_submit_ops;
	owner->core.bound_ctx = owner;
	owner->core.owner.state = ASR_MATRIX_IDLE;
	return 0;
}

int asr_matrix_w0_linux_owner_submit(struct asr_matrix_w0_linux_owner *owner,
	unsigned int cmd, unsigned int bytes, const void *request,
	struct asr_matrix_w0_result *result)
{
	if (!asr_matrix_w0_linux_owner_ready(owner))
		return -ENODEV;
	return asr_matrix_w0_dispatch(&owner->core, &asr_w0_submit_ops, owner,
				     cmd, bytes, request, result);
}

int asr_matrix_w0_linux_owner_consume(struct asr_matrix_w0_linux_owner *owner,
	u64 generation)
{
	if (!asr_matrix_w0_linux_owner_ready(owner))
		return -ENODEV;
	return asr_matrix_w0_consume_c(&owner->core, &asr_w0_submit_ops, owner,
				       generation);
}

void asr_matrix_w0_linux_owner_quarantine(
	struct asr_matrix_w0_linux_owner *owner)
{
	if (!owner || !owner->initialized)
		return;
	mutex_lock(&owner->submit_lock);
	owner->core.owner.state = ASR_MATRIX_OFFLINE;
	asr_w0_quarantine_refs(owner, &owner->core.refs);
	mutex_unlock(&owner->submit_lock);
}

int asr_matrix_w0_linux_owner_ready(
	const struct asr_matrix_w0_linux_owner *owner)
{
	return owner && owner->initialized && !owner->quarantined &&
		owner->core.bound_ops == &asr_w0_submit_ops &&
		owner->core.bound_ctx == owner && owner->lease.state ==
		ASR_MATRIX_W0_BACKING_SEALED && owner->pool_dev &&
		asr_w0_backing_attached((void *)owner) == owner &&
		owner->mmio && owner->irq > 0;
}
