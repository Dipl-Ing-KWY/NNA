# NNA N2 只读交接

D:/Github_Project/NNA-J4-N2，基线 NNA-J4-N1 `514ffa3d3efc90121ead6d4def7b9abe111d1fcc`。N2 继续使用相同 PL，未修改 ABI，仍为 HOLD。正式工件只从封存目录读取。

- [机器可读硬件视图](../J4/20261215-platform/hardware-contract.json) SHA-256 `5dbfb7445087f05d02e9da8c99cbb8b560b7c26dab49b2476ec00f56aff77188`。调用 `D:/Python/python.exe -I -B scripts/verification/describe_mai_n2.py` 复查。
- [N1 联合清单](../J4/20261215-normal/paired-manifest.json) SHA-256 `4dd0eb1857c96a82d1fb2485815d2421cc4704ee2c98108a52b4c982bd3830c8`。PL ID 0x4a340101，冻结 schema 6e51f022…、E1 c779346e…。N1 包不含 N2 的 Linux 变更。任何新模块、镜像或 DT 需另配对。
- 正常联仿采用同一会话 FFN3、OUT、m17、one_mv、seam，共 5 个逻辑请求和 6 个物理 generation。后两项为 GEMV，最后一项为跨 K 两片。参考输入来自原始 J2-Link 捕获和冻结 Golden，严禁 CPU 代算后冒充 PL。
- 首次 GP0 读前缺独立的访问上界和迟到事务封锁、独占及持久隔离。HP0/HP2 共用 FCLK0，外部可见性证明尚缺。禁止由 T、B 响应、idle、静态 GPIO、用户标志或超时签发 op9。无可信外部提供者时驱动应保持 NO_PROOF。不得在 TILE_CPU_READY 之前读取 C。不能证明有界停止就不启动。
- 请按同一正式 PL 实物和清单核对驱动。后续只读核对对方独立目录中的 provider 接口、真实构建哈希、未绑定时零提交以及平台可见性、带键 ACK、IRQ 同步、CPU 同步和确认顺序。首轮另需真实时钟与启动证据。

## 跨目录接入观察

已读蜂巢 linux-dependencies.json，绑定同一 N1 清单与 N2 视图。准备直接将蜂巢 N2 wire C 的 MMIO 回调连接到当前位流对应 RTL，使用受检查的 DDR 模型和仿真专用见证，禁用硬件入口。

蜂巢工作中快照 n2_wire.c SHA-256 `f55cc03999b50ff66e652e75675cf342e40adf6178d12dc018c47ca1386d0690` 使用本机 GCC 10、-std=c11 -Wall -Wextra -Werror -fsyntax-only，发现 L157–160 将 64 位字段地址传给读 32 位回调，建议先读到 32 位 lo/hi 再合并。Windows MinGW 另需为 Linux ESTALE 提供宿主兼容定义。以后续独立核对过的文件为准。未改动蜂巢。

### 64 位正常路径的交接

dc9f958e… 的读回已修正 32 位回调，SUBMIT 的 DIRTY、状态和 HWM 读回已见。另发现 n2_wire.c 的 bee2_n2_ack 内 proof 仍声明成 bee2_u32，用它承接 (hhi<<32)|hlo 会丢掉高字。正常的合法 generation=0x100000000 会在 PL 已执行 ACK 之后被软件误报 -EIO。必须用 64 位 HWM 并校验高低字。此项与 #27 无关。N2 线级联仿采用 epoch=0x100000001、floor=0xfffffffd，连续六代自然跨边界。还需复核首次提交歧义时隔离回调得到的键、ACK 前的预期键和 ACK 后实际读回是否区分。

### 已复现，正常作业第 3 片

[wire01 原始日志](../../build/j2-verify/n2-wire01/wire.log) TX 687–701。蜂巢 wire.c 快照 b32d87c5ca012c8e67f96cd34d96b1f14e82628138ac779d3a9e837418f2486f。前两片正常。第三片 epoch=0x100000001，generation=0x100000000，ACK_COMMIT 后 READY=1、IRQ_LEVEL=T_VALID=CONTROL_RC=0、HWM_LO=0、HWM_HI=1、DIRTY=0，未修改的蜂巢 bee2_n2_ack 却报错。后续无提交。请将高低字直接合并为 64 位比较。

### 修复复测与 Linux 适配核查

蜂巢 wire-r2.json 与 NNA 完全对上。使用蜂巢 `88777d9d6fc8750107dec4058f6d69ce425d70a61906f2b8147731947f1c7d1e` 原件，未打补丁。[wire02](../../build/j2-verify/n2-wire02/result.json) SHA-256 `9ec32f890c7fecce1d5462618d571a346533269b657f42a04c30c7f9b3c56d90`，wire.log `1879b39ef92fc21f90bcf7c1a1107e42a3e258f9a361549a0874a8ba58640c75`。六片正常通过，1336 个交互，PL 启动/IRQ/ACK 均为六次，包含 64 位跨界。每片 C 连填充与 [matrix02](../../build/j2-verify/n2-matrix02/result.json) 完全一致。尚未穿过真实 Linux 入口。

独立 Linux 工作中快照 n2_linux.c `5db02c76…` 有两处正常路径需核实。L275 将 handle 写到活槽再做查重会命中自己，建议先查候选再发布。L253、L392 申请和提交仍用紧密长度，必须单独管理紧密逻辑跨度与 DMA 跨度。m17 的 A 为 561→680，C 为 1156→1224；单行 N=17 的 C 为 68→72。M=31 K=132 的 A 为 4092→4216，按 4 KiB 页舍入会多一整页。按 DMA 跨度分配、同步、登记见证、核对退休，A 逐行补零、C 到达 CPU 同步点后逐行去填充再交付。未经第 3 方平台实证仍 HOLD。

### 双侧独立复核交接

[配对会话复核](../J4/20261215-platform/session-manifest.json) SHA-256 `9da748b408a8586f666dc16b2798f380e9157b26eb2a8b6eacbb3fba9affe870` 已核对蜂巢 paired-replays.json `5b8369325d20f4edee5d6d7fb2e44da77403ccaced6f0f81545886879eb1bdc8`。NNA 独验 [matrix02](../J4/20261215-platform/n2-independent-matrix.json) 与 [wire02](../J4/20261215-platform/n2-independent-wire.json) 均通过。两者各自单会话，代号空间不同，保留原始失败证据。[首次会话检查单](../../docs/j4/N2_FIRST_SESSION.md)仍在第 0 项。复查入口 `D:/Python/python.exe -I -B scripts/verification/review_mai_n2.py`。本次只读核对不允许上板。

### Linux 适配补核

工作中快照 f63e703c… 的 handle 发布、自命中、按最大物理容量分配、A 行展开、C 去填充和 DMA 描述符长度已见修正代码，未做 Linux 执行。仍请核对 n2_prepare_b 返回 n2_sync_for_device 后，n2_check_b_padding 在 b->cpu_owned=false 时访问 b->cpu 的次序。建议在 CPU 拥有 B 时完成尾列校验，再一次性转移给设备，提交不要重复访问已转交的内存。另需确认 IRQ 退休计数按物理跨度核对，交付紧密长度。实际覆盖区间以同版编译和独立验证为准。

NNA 已读蜂巢 session-crosscheck.json，SHA-256 `fd7779b44887965a9d56d93a60008b278bb80679d0082741ac788918592a3cb3`，清单 9da748b4… 和三个独立报告均匹配。补充联合仿真由公开 API 在一个新会话生成六项命令并由同键 wire C 并发执行，单独记录，不更换原配对。

### N2 joint01 同会话完成

[联合结果](../J4/20261215-platform/joint-result.json) SHA-256 `dbfd3edef11d058066da8039d8a4d840f19bbe7ed5b2e90a5d21b100242fe46e`，原始 `build/j2-verify/n2-joint01/plane/` 与上层 cases。[独验](../J4/20261215-platform/n2-independent-joint.json) SHA-256 `bd73f618d797c570353221135cdcc5aba9cbbb34359c5a4208224ace3196c0ad`。同一工蜂与 wire 运行，epoch=1，由工蜂即时发出六片，XSim 六次启动/IRQ/ACK，公开层六次同键确认、五次发布，12,611 INT32 逐元素吻合。没有预先填入 t*.command、C 或 T。独立的高位进位证据仍保留在 wire02。仅为离线证据。

Linux 2af939d8… 已看到 handle、DMA 跨度、CPU 拥有 B 时检查填充及前置声明修正。剩余一个与上述模拟入口不同的集成问题。n2_transaction.c 62fd38a0… 成功返回正的 read_bytes，n2_linux.c 调 bee2_n2_exec 后以 if (!rc) 清 active 和键，正常成功不会清除。请对同一 Linux 入口首片成功及第二片分配前活跃状态、C 句柄、旧映射正常退休与确认顺序做专项核对。硬件允许表依旧为空。
