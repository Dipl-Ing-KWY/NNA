# J2 首个离线物理作业通路

适用入口为 `mai_j2_top`。用户于 2026-12-14 16:59（Europe/Berlin）批准冻结 J1 并启动离线 J2。[冻结记录](../../../reports/J2/20261214-pd03-rtl/freeze.json)固定原始输入。唯一的线上字段源是 [J1.3 schema](../../../contracts/mai_v2_j13/schema.json)，与 [E1](../../../reports/J1/20261214-j13-errata/MAI-v2-J1.3-E1.md) 一起使用。[SV 包](../../../contracts/mai_v2_j13/generated/mai_v2_pkg.sv)和 [C 头](../../../contracts/mai_v2_j13/generated/mai_v2.h)不变。保留原始文件的候选字样和 `deployable=false`。W3-P1、WR4.5、PD-03 原入口和板级构建均不切换。PD-03 仅新增一个默认关闭的尾部参数 `EARLY_FAULT`，J2 实例将其设为 1。

## 单时钟集成边界

| 模块或端口 | 方向及职责 | 首片约束 |
| --- | --- | --- |
| `clk, rstn` | 输入，全部寄存器在上升沿采样 | 低有效同步复位。测试平台同时清空互连与存储响应。时钟周期 10 ns 只表达目标 |
| `s_axi_*` → `mai_j2_mmio` | AXI-Lite LE32，从端相对偏移 | 唯一可信主机串行访问 4 KiB 窗口，独立 AW/W，整字提交，`BUILD_ID=0x4a320001` 仅用于本台架 |
| `arm_proven` | 输入，ARM 时核对 | 外部平台授予的准入前提。仅 ARM 提交时采样。持续授权、撤销、持久 epoch、floor、独占池、防别名和超时隔离仍由平台举证 |
| `job_d[511:0], job_start, job_ack` | MMIO 到数据面 | 16 个 D 字从低到高，提交即封存，单槽。只有成功且匹配的 ACK 可交还计算核 |
| `m8_pd_hp_top` | 原 PD-03 核，DUAL_HP 和 OVERLAP_A 开 | OP 保留在描述符。M=1 两种 OP 共用单行路径，其余走多行，GEMV 必须 M=1 |
| `mai_j2_mm2s` × 2 | HP0、HP2 各一条 AXI3 读通路 | ID 0、64 位、INCR、每突发 1–16 拍、各一笔在途，地址与长度按角色独立复核 |
| `mai_j2_writer` | HP0 AXI3 写通路 | ID 0、64 位、单拍 INCR。AW/W 独立持有。W 先到允许先收 B，地址也握手后才退休。HP2 无写口 |
| `vis_req, vis_epoch, vis_gen` | 输出，等待外部可见性证明 | 仅计算完成且本地读写全数退休后发出。输入 `vis_ack, vis_ack_epoch, vis_ack_gen` 同键才成功。在建立本地闭合或等待期间先采到低，再在请求期间采到同键高；长期保持高及错键无效。台架用共享 DDR 核对后回送，真实平台证明源待定 |
| `irq` | 输出，高电平 | T 快照先锁存，成功需匹配 ACK，失败保留首错并隔离。GIC 屏蔽、回读、同步与缓存所有权由软件管理 |

## 覆盖与退休

A 按 align8(K) 行距填零，从 HP0 读取。Bpanel-v1 连续 16 列，在整块 B 的字节序列上按 512 B 条纹轮换，HP2 先取偶数条纹，HP0 取奇数条纹。条纹可以跨 panel，各命令限于单个 4 KiB 页。每路在发起 AXI 前按独立游标核对 W0 的完整 72 位命令，严格检查 RID、RRESP 和每个突发的 RLAST，成功送完整命令后才回复有效 STS。T_RD*_ISSUED 与 RETIRED 分别计命令接收与成功 STS，外部突发单独核对。空条纹需要显式闭合且计数为零。

C 按 panel、行、列对接收。物理地址为 C 基址加 `row*align8(4*N)+4*col`。奇数尾 KEEP=0x0f，清高 32 位，写满 8 字节。其余 KEEP=0xff，LAST 仅出现在最后一拍。写计数从接收本地单拍命令到 AW、W 和成功 BID/BRESP 均收齐。W 已握手而 AW 受阻时可先记住 B，不能据此提前退休。同时核对 AW 和 W 实际握手总数。所有权持续到同一 epoch/generation 完成其全部证明。闭合还要求无多余响应、无未发请求、无待写 C、总字节和每路状态相符。

首错检测点取外部 AXI 与命令检查、PD-03 的 `active && fail_now`、已有计算核错误状态、写与终态计数检查。PD 的 `reject_now`、`lane_fault` 和寄存的 `core_error` 不依赖新发 ready。核内 `bad_input` 等先进入寄存错误状态，不能推断检测点早于此状态。直接把 `input_fire` 派生条件回馈 `run` 有组合反馈风险。同拍错误优先级依次为 HP0 读、HP2 读、PD、HP0 写、终态计数。首错停止产生新请求，已拉高的 AXI VALID 持有到握手，保留当拍实际传输。在故障采样拍 F 之后，F+1 锁存失败 T，F+2 拉高 IRQ。PD 内部未接收的私有结果可丢弃。失败快照不随后续排空更新，不能作为内存回收依据。失去合法响应或可见性证明可以一直等待，等待超时绝不转换为成功。复位擦除本地证据。只有外部已证明互连和两路 HP 隔离，才可在新 epoch 恢复。

## 蜂巢接入约束

沿用 schema 的发现、描述符、SHADOW、HWM、T、IRQ、ACK 顺序和错误码。外部基址、兼容串、生产 build allowlist、IRQ 号和平台隔离证据尚未给出。此阶段不得根据仿真 ID 访问实物。T 成功只给出物理通路证据，软件还需核验标签、屏蔽及同步 IRQ、交还缓存所有权，才可发布 TILE_CPU_READY。受信工蜂私有复制后按 E1 消费和幂等 CONFIRM_HANDOFF，包括末片。回复不明时同键查证，禁止跨片、重绑和回收。逻辑归并、最终 INT32 范围检查、取消裁决与 LOGICAL_PUBLISHED 归软件。硬件没有模型标识、逻辑 K 归并或 CONFIRM_HANDOFF 寄存器。

[运行证据与局限](../../../reports/J2/20261214-pd03-rtl/summary.md)和[验证判据](../../../tests/mai_j2/criteria.md)分别记录实际覆盖和独立检查方法。

## 离线复现

在仓库根执行以下命令，每次选用新输出目录。需有 Icarus、vvp 与 Vivado 2025.2 的 xvlog、xelab、xsim。入口不启动硬件服务。若新副本没有已批准的 ZIP，从冻结记录所指 J1 本地位置取得原件，或用原有 `generate_mai_v2_j13.py --check --zip <冻结记录中的 ZIP 路径>` 在空位置重建。入口要求 ZIP 字节摘要完全相同。

```powershell
D:/Python/python.exe -I -B scripts/verification/run_mai_j2.py --pins-only
D:/Python/python.exe -I -B scripts/verification/run_mai_j2.py --out build/j2-verify/replay01
```

可另用 `--guard-only --out build/j2-verify/guard-replay01` 快速跑准入和故障探针。完整入口包含该子集。Icarus 的 `tb_mai_j2_guard` 用 18 条完整物理描述符检查准入，其中 4 条只验证已开始正确的 AR，随后仿真整套复位。短描述符不能表示成 16 次完整写入，和用户句柄样例一起保留在软件解析器层。其余故障探针除 `core_boundary` 以测试专用 force 注入 PD 核错误外，都从顶层引脚驱动。XSim 的独立 `tb_mai_j2` 运行共享 DDR 双路事务和矩阵校验。保留所有输入和结果摘要，若仿真过程中源文件改变、行缺失或标签不符则拒收。
