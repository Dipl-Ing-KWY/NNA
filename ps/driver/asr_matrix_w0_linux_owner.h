/* SPDX-License-Identifier: GPL-2.0 */
#ifndef ASR_MATRIX_W0_LINUX_OWNER_H
#define ASR_MATRIX_W0_LINUX_OWNER_H

#include <linux/completion.h>
#include <linux/device.h>
#include <linux/dma-mapping.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/resource.h>
#include <linux/types.h>

#include "asr_matrix_w0_backing.h"
#include "asr_matrix_w0_regs.h"
#include "asr_matrix_w0_submit_core.h"

/*
 * Board and boot facts are inputs. This structure deliberately has no
 * compiled-in physical address or pool default. The caller must fill it from
 * a separately reviewed boot-attestation source before experimental opt-in.
 */
struct asr_matrix_w0_linux_config {
	int experimental_enable;
	int boot_identity_attested;
	int placement_attested;
	int exclusive_irq_attested;
	int no_iommu_attested;
	/* W3-only attestation. W0 leaves these fields unused. */
	int gp0_completion_bound_attested;
	u64 gp0_completion_upper_bound_ns;
	struct device_node *w0_node;
	struct device_node *pool_node;
	char pool_name[ASR_MATRIX_W0_POOL_NAME_BYTES];
	u8 expected_fdt_sha256[32];
	phys_addr_t regs_phys;
	resource_size_t regs_bytes;
	phys_addr_t pool_phys;
	dma_addr_t pool_dma;
	u64 pool_bytes;
	u64 ddr_start;
	u64 ddr_bytes;
	u64 hp0_dma_start;
	u64 hp0_dma_bytes;
	u64 map_phys;
	u64 map_dma;
	u64 map_bytes;
	u64 hp2_dma_start;
	u64 hp2_dma_bytes;
	u64 hp2_map_phys;
	u64 hp2_map_dma;
	u64 hp2_map_bytes;
};

/*
 * The existing userspace adapter owns opaque-handle lookup, source-buffer
 * sealing and generation pinning. Every pointer/ref returned by these hooks
 * must remain valid through OFFLINE/quarantine; no close/unbind may free it.
 * Callbacks run under the owner's persistent process mutex except quarantine.
 */
struct asr_matrix_w0_linux_handle_ops {
	int (*resolve_and_pin)(void *ctx,
		const struct asr_matrix_job_v1 *request,
		struct asr_matrix_span spans[3], struct asr_matrix_w0_refs *refs);
	int (*validate_tokens)(void *ctx,
		const struct asr_matrix_job_v1 *request,
		const struct asr_matrix_dma_job *job);
	int (*prepare_for_device)(void *ctx, struct asr_matrix_w0_refs *refs);
	int (*dma_drained)(void *ctx, const struct asr_matrix_dma_job *job,
		const struct asr_w0_terminal *terminal);
	int (*acquire_private_c_for_cpu)(void *ctx);
	void (*publish_c_generation)(void *ctx,
		struct asr_matrix_w0_refs *refs, u64 generation);
	void (*quarantine_forever)(void *ctx,
		struct asr_matrix_w0_refs *refs);
	int (*consume_published_c)(void *ctx,
		struct asr_matrix_w0_refs *refs, u64 generation);
};

/* Permanent built-in storage. It has no remove/unregister/free API. */
struct asr_matrix_w0_linux_owner {
	struct asr_matrix_w0_core core;
	struct asr_matrix_w0_backing_lease lease;
	struct asr_matrix_w0_regs regs;
	struct asr_matrix_w0_linux_config config;
	struct asr_matrix_w0_linux_handle_ops handle_ops;
	void *handle_ctx;
	struct device *pool_dev;
	struct device_node *w0_node;
	struct device_node *pool_node;
	struct resource mmio_resource;
	void __iomem *mmio;
	struct mutex submit_lock;
	struct completion irq_completion;
	atomic_t irq_seen;
	atomic_t irq_disabled;
	int irq;
	int irq_registered;
	int quarantined;
	int initialized;
};

/* The boot binding owns the policy for whether the attested tree can change. */
bool asr_matrix_w0_linux_overlays_enabled(void);

/*
 * Explicit experimental boot-time constructor. It fails unless exact FDT,
 * enabled DT nodes, fixed resource identities, exclusive IRQ and dedicated
 * HP0 placement facts are independently attested. No teardown exists.
 */
int asr_matrix_w0_linux_owner_init(struct asr_matrix_w0_linux_owner *owner,
	const struct asr_matrix_w0_linux_config *config,
	const struct asr_matrix_w0_linux_handle_ops *handle_ops, void *handle_ctx);

int asr_matrix_w0_linux_owner_submit(struct asr_matrix_w0_linux_owner *owner,
	unsigned int cmd, unsigned int bytes, const void *request,
	struct asr_matrix_w0_result *result);
int asr_matrix_w0_linux_owner_consume(struct asr_matrix_w0_linux_owner *owner,
	u64 generation);
void asr_matrix_w0_linux_owner_quarantine(
	struct asr_matrix_w0_linux_owner *owner);

/* Used by the restricted ioctl adapter; never exposes DMA or CPU addresses. */
int asr_matrix_w0_linux_owner_ready(
	const struct asr_matrix_w0_linux_owner *owner);

#endif
