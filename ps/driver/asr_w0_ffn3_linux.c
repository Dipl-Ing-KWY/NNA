/* SPDX-License-Identifier: GPL-2.0 */
#include <linux/capability.h>
#include <linux/compat.h>
#include <linux/fs.h>
#include <linux/init.h>
#include <linux/kernel.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/string.h>
#include <linux/uaccess.h>

#include "asr_matrix_w0_linux_owner.h"
#include "asr_w0_clock_linux.h"
#include "asr_w3_ffn3_profile.h"
#include "asr_w0_ffn3_session.h"
#include "asr_w0_linux_sha256.h"

#ifdef MODULE
#error "FFN3 owner requires built-in boot-lifetime state"
#endif

/* Deliberately absent from the repository. The opt-in reviewer may supply
 * this header from an independent exact-boot attestation. */
#ifdef ASR_W3_P1_LINUX
#ifdef ASR_W3_HAVE_BOOT_ATTESTATION
#include "asr_w3_boot_attestation.h"
#else
#define ASR_W3_BOARD_CONFIG { 0 }
#define ASR_W3_BOARD_NODE_PATH ""
#define ASR_W3_BOARD_POOL_PATH ""
#endif
#elif defined(ASR_W0_HAVE_BOOT_ATTESTATION)
#include "asr_w0_boot_attestation.h"
#else
#define ASR_W0_BOARD_CONFIG { 0 }
#define ASR_W0_BOARD_NODE_PATH ""
#define ASR_W0_BOARD_POOL_PATH ""
#endif

static_assert(sizeof(struct asr_matrix_job_v1) == 32);
static_assert(sizeof(struct asr_profile_ffn3_caps_v1) == 60);
static_assert(sizeof(struct asr_profile_ffn3_handles_v1) == 12);
static_assert(sizeof(struct asr_profile_ffn3_completion_v1) == 72);

struct asr_w0_endpoint {
	struct asr_matrix_w0_linux_owner owner;
	struct asr_w0_ffn3_session_state session;
	struct asr_matrix_w0_result done;
};

static struct asr_w0_endpoint w0;
/* Outer serialization also covers copies and session state. The hard IRQ
 * handler takes neither this mutex nor the submit-core mutex. */
static DEFINE_MUTEX(w0_file_lock);

static int slots_pinned(const struct asr_w0_endpoint *ep,
			const struct asr_matrix_w0_refs *refs)
{
	unsigned int i;

	for (i = 0; i < 3; ++i)
		if (!refs->opaque[i] ||
		    refs->opaque[i] != ep->owner.lease.allocation.slot[i])
			return 0;
	return 1;
}

static int w0_pin(void *ctx, const struct asr_matrix_job_v1 *req,
		  struct asr_matrix_span spans[3], struct asr_matrix_w0_refs *refs)
{
	struct asr_w0_endpoint *ep = ctx;
	const struct asr_matrix_w0_backing_lease *lease = &ep->owner.lease;
	unsigned int i;

	if (!asr_w0_ffn3_can_submit(&ep->session) ||
	    req->a_handle != ASR_MATRIX_PROFILE_A_HANDLE ||
	    req->b_handle != ASR_MATRIX_PROFILE_B_HANDLE ||
	    req->c_handle != ASR_MATRIX_PROFILE_C_HANDLE)
		return 0;
	for (i = 0; i < 3; ++i) {
		spans[i].handle = ASR_MATRIX_PROFILE_A_HANDLE + i;
		spans[i].dma = lease->spans[i].dma;
		spans[i].capacity = lease->spans[i].bytes;
		refs->opaque[i] = lease->allocation.slot[i];
	}
	return 1;
}

static int w0_tokens(void *ctx, const struct asr_matrix_job_v1 *req,
		    const struct asr_matrix_dma_job *job)
{
	struct asr_w0_endpoint *ep = ctx;
	const struct asr_matrix_w0_core *core = &ep->owner.core;

	return asr_w0_ffn3_can_submit(&ep->session) &&
		core->owner.state == ASR_MATRIX_BUSY &&
		job->generation == core->owner.last_generation &&
		req->a_handle == ASR_MATRIX_PROFILE_A_HANDLE &&
		req->b_handle == ASR_MATRIX_PROFILE_B_HANDLE &&
		req->c_handle == ASR_MATRIX_PROFILE_C_HANDLE &&
		slots_pinned(ep, &core->refs);
}

static int w0_prepare(void *ctx, struct asr_matrix_w0_refs *refs)
{
	return slots_pinned(ctx, refs);
}

static int w0_drained(void *ctx, const struct asr_matrix_dma_job *job,
		      const struct asr_w0_terminal *terminal)
{
	struct asr_w0_endpoint *ep = ctx;

	/* W0 COMPLETE is emitted from the mover's completed statuses, exact
	 * accepted bytes and both zero pending counts. Independent physical
	 * validation of that contract remains an enablement prerequisite. */
	return slots_pinned(ep, &ep->owner.core.refs) &&
		terminal->generation == job->generation &&
		terminal->status == ASR_W0_STATUS_COMPLETE && !terminal->error &&
	    terminal->rd_bytes == ASR_MATRIX_PROFILE_A_SIZE + ASR_MATRIX_PROFILE_B_SIZE &&
	    terminal->wr_bytes == ASR_MATRIX_PROFILE_C_SIZE &&
		!terminal->rd_pending && !terminal->wr_pending;
}

static int w0_acquire(void *ctx)
{
	struct asr_w0_endpoint *ep = ctx;

	return slots_pinned(ep, &ep->owner.core.refs) &&
		atomic_read(&ep->owner.irq_disabled);
}

static void w0_publish(void *ctx, struct asr_matrix_w0_refs *refs, u64 generation)
{
	/* The core retains C and records the readable generation under its lock.
	 * The whole original allocation remains permanently reserved. */
	(void)ctx;
	(void)generation;
	refs->opaque[0] = NULL;
	refs->opaque[1] = NULL;
}

static void w0_quarantined(void *ctx, struct asr_matrix_w0_refs *refs)
{
	struct asr_w0_endpoint *ep = ctx;

	(void)refs;
	ep->session.offline = 1;
}

static int w0_consumed(void *ctx, struct asr_matrix_w0_refs *refs, u64 generation)
{
	struct asr_w0_endpoint *ep = ctx;

	return refs->opaque[2] == ep->owner.lease.allocation.slot[2] &&
		generation == ep->done.generation ? 0 : -EIO;
}

static const struct asr_matrix_w0_linux_handle_ops handles_ops = {
	.resolve_and_pin = w0_pin, .validate_tokens = w0_tokens,
	.prepare_for_device = w0_prepare, .dma_drained = w0_drained,
	.acquire_private_c_for_cpu = w0_acquire, .publish_c_generation = w0_publish,
	.quarantine_forever = w0_quarantined, .consume_published_c = w0_consumed,
};

static int w0_open(struct inode *inode, struct file *file)
{
	int ret;

	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	mutex_lock(&w0_file_lock);
	if (!asr_w0_ffn3_can_open(&w0.session))
		ret = -EBUSY;
	else if (!asr_matrix_w0_linux_owner_ready(&w0.owner))
		ret = -ENODEV;
	else {
		ret = nonseekable_open(inode, file);
		if (!ret)
			w0.session.opened = 1;
	}
	mutex_unlock(&w0_file_lock);
	return ret;
}

static int w0_close(struct inode *inode, struct file *file)
{
	(void)inode;
	(void)file;
	mutex_lock(&w0_file_lock);
	w0.session.opened = 0;
	/* Generation numbering belongs to this one fd session. A later fd
	 * cannot replace its owner, B, or any potentially device-visible C. */
	if (w0.session.handles_issued)
		asr_matrix_w0_linux_owner_quarantine(&w0.owner);
	mutex_unlock(&w0_file_lock);
	return 0;
}

static ssize_t w0_write(struct file *file, const char __user *data,
			size_t bytes, loff_t *offset)
{
	static const u8 expected_b[32] = {
		0x3d,0x1f,0x25,0xe2,0xaf,0x9b,0x59,0x6f,0x2f,0xff,0xe3,0xb0,0x27,0x20,0x86,0xee,
		0xaf,0xf7,0xc3,0xcd,0x30,0x45,0x78,0x52,0x20,0x4a,0x64,0x75,0x4d,0xbf,0x6f,0x36,
	};
	unsigned int slot;
	u8 digest[32], *destination;
	ssize_t ret = -EINVAL;

	(void)file;
	(void)offset;
	mutex_lock(&w0_file_lock);
	slot = asr_w0_ffn3_write_slot(&w0.session,
		w0.owner.core.owner.state == ASR_MATRIX_IDLE, w0.owner.core.c_unread, bytes);
	if (!slot)
		goto out;
	destination = w0.owner.lease.allocation.slot[slot - 1];
	if (copy_from_user(destination, data, bytes)) {
		ret = -EFAULT;
		goto quarantine;
	}
	if (slot == ASR_MATRIX_PROFILE_B_HANDLE) {
		asr_w0_linux_sha256(destination, ASR_MATRIX_PROFILE_B_SIZE, digest);
		if (memcmp(digest, expected_b, sizeof(digest))) {
			ret = -EINVAL;
			goto quarantine;
		}
		w0.session.b_sealed = 1;
	} else {
		w0.session.a_staged = 1;
	}
	ret = bytes;
	goto out;
quarantine:
	asr_matrix_w0_linux_owner_quarantine(&w0.owner);
out:
	mutex_unlock(&w0_file_lock);
	return ret;
}

static ssize_t w0_read(struct file *file, char __user *data, size_t bytes,
		       loff_t *offset)
{
	ssize_t ret = -EINVAL;

	(void)file;
	(void)offset;
	mutex_lock(&w0_file_lock);
	if (!asr_w0_ffn3_can_read(&w0.session,
		w0.owner.core.owner.state == ASR_MATRIX_IDLE, w0.owner.core.c_unread, bytes) ||
	    !w0.done.generation || w0.done.generation != w0.owner.core.unread_c_generation)
		goto out;
	/* Consume the exact generation before copying from the permanent slot.
	 * The outer mutex excludes the next submit until the copy returns. */
	ret = asr_matrix_w0_linux_owner_consume(&w0.owner, w0.done.generation);
	if (ret) {
		asr_matrix_w0_linux_owner_quarantine(&w0.owner);
		goto out;
	}
	w0.done = (struct asr_matrix_w0_result){ 0 };
	if (copy_to_user(data, w0.owner.lease.allocation.slot[2], bytes)) {
		asr_matrix_w0_linux_owner_quarantine(&w0.owner);
		ret = -EFAULT;
		goto out;
	}
	ret = bytes;
out:
	mutex_unlock(&w0_file_lock);
	return ret;
}

static int w0_query(void __user *arg)
{
	struct asr_profile_ffn3_caps_v1 q = { 0 };
	struct asr_w0_clock_snapshot clock;
	void __iomem *mmio = w0.owner.mmio;

	if (!asr_matrix_w0_linux_owner_ready(&w0.owner) ||
	    w0.owner.core.owner.state != ASR_MATRIX_IDLE || w0.owner.core.c_unread ||
	    !atomic_read(&w0.owner.irq_disabled) ||
	    asr_w0_capture_clock(&clock) || !asr_w0_clock_nominal_hz(&clock))
		return -ENODEV;
	q.id = readl(mmio + ASR_W0_REG_ID);
	q.build = readl(mmio + ASR_W0_REG_BUILD);
	q.config = readl(mmio + ASR_W0_REG_CONFIG);
	q.abi = readl(mmio + ASR_W0_REG_ABI);
	if (!asr_matrix_profile_identity_ok(q.id, q.build, q.config, q.abi) ||
	    readl(mmio + ASR_W0_REG_STATUS) != ASR_W0_STATUS_READY ||
	    readl(mmio + ASR_W0_REG_ERROR) ||
	    readl(mmio + ASR_W0_REG_RD_PENDING) || readl(mmio + ASR_W0_REG_WR_PENDING) ||
	    asr_w0_irq_source_level(readl(mmio + ASR_W0_REG_IRQ_SOURCE)) != 0)
		return -ENODEV;
	q.version = ASR_MATRIX_PROFILE_CONTRACT;
	q.flags = ASR_MATRIX_PROFILE_CAP_EXCLUSIVE_IRQ | ASR_MATRIX_PROFILE_CAP_IDLE |
		ASR_MATRIX_PROFILE_CAP_IRQ_DISABLED | ASR_MATRIX_PROFILE_CAP_PERMANENT |
		ASR_MATRIX_PROFILE_CAP_NO_MMAP | ASR_MATRIX_PROFILE_CAP_NO_CLOSE_FREE |
		ASR_MATRIX_PROFILE_CAP_NO_UNBIND | ASR_MATRIX_PROFILE_CAP_FIXED_POOL;
	q.fclk0_ctrl = clock.fclk0_ctrl;
	q.fclk0_gate = clock.fclk0_gate;
	q.iopll_ctrl = clock.iopll_ctrl;
	q.boot_mode = clock.boot_mode;
	q.pll_status = clock.pll_status;
	q.ps_hz = clock.ps_hz;
	q.ccf_hz_lo = lower_32_bits(clock.ccf_hz);
	q.ccf_hz_hi = upper_32_bits(clock.ccf_hz);
	q.ccf_enabled = clock.ccf_enabled;
	return copy_to_user(arg, &q, sizeof(q)) ? -EFAULT : 0;
}

static int w0_completion(void __user *arg)
{
	const struct asr_w0_terminal *t = &w0.done.terminal;
	struct asr_profile_ffn3_completion_v1 result = { 0 };

	if (!w0.owner.core.c_unread || !w0.done.generation ||
	    w0.done.generation != w0.owner.core.unread_c_generation)
		return -ENODATA;
	result.descriptor = w0.done.descriptor;
	result.generation_lo = lower_32_bits(t->generation);
	result.generation_hi = upper_32_bits(t->generation);
	result.status = t->status;
	result.error = t->error;
	result.node = t->node;
	result.rd_bytes = t->rd_bytes;
	result.wr_bytes = t->wr_bytes;
	result.rd_pending = t->rd_pending;
	result.wr_pending = t->wr_pending;
	result.flags = ASR_MATRIX_PROFILE_DONE_IRQ_QUIESCED |
		ASR_MATRIX_PROFILE_DONE_CPU_ACQUIRED;
	return copy_to_user(arg, &result, sizeof(result)) ? -EFAULT : 0;
}

static long w0_ioctl(struct file *file, unsigned int cmd, unsigned long value)
{
	const struct asr_profile_ffn3_handles_v1 handles = {
		ASR_MATRIX_PROFILE_A_HANDLE, ASR_MATRIX_PROFILE_B_HANDLE, ASR_MATRIX_PROFILE_C_HANDLE,
	};
	struct asr_matrix_job_v1 request;
	void __user *arg = (void __user *)value;
	long ret = -EIO;

	(void)file;
	mutex_lock(&w0_file_lock);
	if (!w0.session.opened || w0.session.offline)
		goto out;
	switch (cmd) {
	case ASR_MATRIX_PROFILE_QUERY:
		ret = w0_query(arg);
		break;
	case ASR_MATRIX_PROFILE_ALLOC:
		if (w0.session.handles_issued) {
			ret = -EBUSY;
		} else if (copy_to_user(arg, &handles, sizeof(handles))) {
			ret = -EFAULT;
		} else {
			w0.session.handles_issued = 1;
			ret = 0;
		}
		break;
	case ASR_MATRIX_PROFILE_DISCARD_A:
		ret = -EINVAL;
		if (w0.session.a_staged && w0.owner.core.owner.state == ASR_MATRIX_IDLE &&
		    !w0.owner.core.c_unread) {
			w0.session.a_staged = 0;
			ret = 0;
		}
		break;
	case ASR_MATRIX_SUBMIT_V1:
		if (!asr_w0_ffn3_can_submit(&w0.session)) {
			ret = -EINVAL;
		} else if (copy_from_user(&request, arg, sizeof(request))) {
			ret = -EFAULT;
		} else {
			ret = asr_matrix_w0_linux_owner_submit(&w0.owner, cmd,
					sizeof(request), &request, &w0.done);
			if (!ret) {
				const struct asr_w0_terminal *t = &w0.done.terminal;

				/* Dispatch returned only after ACK, IRQ synchronization,
				 * coherent CPU acquire and publication of this generation. */
				pr_info("ASR_%s_JOB_RETIRED gen=%llu node=%u status=%u error=%u rd=%u wr=%u rd_pending=%u wr_pending=%u irq_quiesced=1 cpu_acquired=1\n",
					ASR_MATRIX_PROFILE_LABEL,
					(unsigned long long)t->generation, t->node, t->status, t->error,
					t->rd_bytes, t->wr_bytes, t->rd_pending, t->wr_pending);
			}
			/* A may be reused only after a new successful stage. */
			w0.session.a_staged = 0;
		}
		break;
	case ASR_MATRIX_PROFILE_COMPLETION:
		ret = w0_completion(arg);
		break;
	case ASR_MATRIX_PROFILE_QUARANTINE:
		asr_matrix_w0_linux_owner_quarantine(&w0.owner);
		ret = 0;
		break;
	default:
		ret = -ENOTTY;
	}
out:
	mutex_unlock(&w0_file_lock);
	return ret;
}

static const struct file_operations w0_fops = {
	.owner = THIS_MODULE, .open = w0_open, .release = w0_close,
	.read = w0_read, .write = w0_write, .unlocked_ioctl = w0_ioctl,
#ifdef CONFIG_COMPAT
	.compat_ioctl = compat_ptr_ioctl,
#endif
};

static struct miscdevice w0_misc = {
	.minor = MISC_DYNAMIC_MINOR, .name = ASR_MATRIX_PROFILE_MISC_NAME,
	.fops = &w0_fops, .mode = 0600,
};

/* Stock Navigator has OF_OVERLAY=y. Keep its Kconfig intact and reject
 * binding in the owner before any MMIO, pool or IRQ acquisition. */
bool asr_matrix_w0_linux_overlays_enabled(void)
{
	return IS_ENABLED(CONFIG_OF_OVERLAY);
}

static struct asr_matrix_w0_linux_config w0_boot_config __initdata =
	ASR_MATRIX_PROFILE_BOARD_CONFIG;

static int __init w0_boot_init(void)
{
	struct asr_matrix_w0_linux_config cfg;
	int ret;

	/* A link-only image has a zero seed. Keep the actual endpoint path
	 * in the built-in object so an offline link also checks its symbols. */
	if (READ_ONCE(w0_boot_config.experimental_enable) != 1)
		return 0;
	cfg = w0_boot_config;
	cfg.w0_node = of_find_node_by_path(ASR_MATRIX_PROFILE_BOARD_NODE_PATH);
	cfg.pool_node = of_find_node_by_path(ASR_MATRIX_PROFILE_BOARD_POOL_PATH);
	ret = asr_matrix_w0_linux_owner_init(&w0.owner, &cfg, &handles_ops, &w0);
	of_node_put(cfg.pool_node);
	of_node_put(cfg.w0_node);
	if (ret)
		return ret;
	ret = misc_register(&w0_misc);
	if (ret)
		asr_matrix_w0_linux_owner_quarantine(&w0.owner);
	else
		pr_info("ASR_%s_OWNER_READY fdt=%*phN virq=%d hwirq=63 pool_phys=%llx alloc=%llu dma_a=%llx dma_b=%llx dma_c=%llx\n",
			ASR_MATRIX_PROFILE_LABEL,
			32, cfg.expected_fdt_sha256, w0.owner.irq,
			(unsigned long long)w0.owner.lease.allocation.phys,
			(unsigned long long)w0.owner.lease.allocation.allocated_bytes,
			(unsigned long long)w0.owner.lease.spans[0].dma,
			(unsigned long long)w0.owner.lease.spans[1].dma,
			(unsigned long long)w0.owner.lease.spans[2].dma);
	return ret;
}
late_initcall(w0_boot_init);
