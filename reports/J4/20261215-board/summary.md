# N3 真实矩阵通路离线交接 · 2026-12-15

**HOLD。可以审核配对和仿真，不能启动板测。** 已完成 N3 板级 RTL、100 MHz 约束下的布局布线、位流/XSA 导出，并与蜂巢 Linux 启动文件逐项核对。实际平台授权仍为空。现有 PS7 和 PL 观测只到本地总线，无法给出独立、同一作业的 DDR 写回和 CPU 可见性证明。首次 GP0 访问在停钟时的完整上界也未建立。当前镜像保持设备树禁用，不能靠打开节点验证计算。

- [同版审核清单](joint-review.json) SHA-256 `c8562ec6d748aa78760311639d4c1a7f7676c1b10d688e801b36f7af6a1bb14b`。包含 14 个组件的 SHA-256、7 份蜂巢回执、38 个矩阵文件、17 份与物理构建一致的仿真设计文件。记录明确区分仿真计数和未知的实板结果。
- [首次上电检查表](first-session.md) · [硬件与驱动契约](platform-contract.json) · [镜像逐项复核](boot-05-fit-05.json) · [独立复核](independent/n3-final-report.md) · [复现方法](reproduce.md)。
- 仅在 `D:/Github_Project/NNA-J4-N3` 新隔离副本写入，基线 `6df0d1bd071f91e78c3b97c27b5f0234eefeca17`。对端 `D:/Github_Project/Bienenstock-J4-N3` 只读。未操作板卡、介质、串口、JTAG、SSH 或 VM，未改运行服务或网络配置，未推送或合并。

## 一套可追溯的文件

[输入核对](intake.json) 覆盖 NNA N2 包 210 个索引项、蜂巢 N2 包 142 项及 16 个交接件。蜂巢封存 `J4-N2.patch` 的 SHA-256 为 `11530462e1d918c926c1c786c1d5b0317b19f409b10017418d60d3068252feb0`。两份补丁分别从对应基线还原到同一源码树 `85e77eef65c465c145204a8772ab78a773d41407`。冻结 MAI v2 2.0.0-j1.3+E1、同源常量和 Golden 保持不变。构建 ID 从 N1 的 `0x4a340101` 改为 `0x4a340301`。允许清单仍为空。

| 文件 | SHA-256 |
| --- | --- |
| [布线后硬件清单](hardware.json) | `e77ad017bd9c029008dc0d138aa3bb0f68fadc48072927b3b4bc5a3f1033dd55` |
| [navigator_mai_n3.bit](../../../artifacts/local/J4/N3/navigator_mai_n3.bit) | `23b50a304f5cd9cda123835861116c7b81b42b001cf5f6a6e49e8d25c14f68cb` |
| [navigator_mai_n3.xsa](../../../artifacts/local/J4/N3/navigator_mai_n3.xsa) | `9c43f833df09479e5e5335d68fba99220a40f73fef2fd2ddad6e006b740815e6` |
| 对端 build/n3/boot-05/BOOT.BIN | `ca34c91be914770b6567584d388bce2b14385a9d903469cdde25294b1e9fd81f` |
| 对端 build/n3/fit-05/image.ub | `cf9d0efa17ebaf1f7b046646fea01c8e4c056125c8bb39abe69255bdc1e0f2eb` |
| 对端 build/n3/module-driver-05/bee_matrix2_n3.ko | `f0a7725c028a18c7a60020f9646fac6f875fd5c5fa8e53554ae1bb21de6d5c2b` |
| 镜像中的 bee-matrix-worker | `157d6e251627298e92f7513b95e36d90719ea0c8c52b5558735d3da7733624dd` |

检查解开 BOOT.BIN 的四个分区，逐段比对两个 ELF、控制 DT 和经 Bootgen 字节序变换的 4,045,564 字节 PL 配置流。XSA 内唯一 bit 与独立 bit 相同。PS7 六份初始化文件与 N1 相同，HWH 按 N3 单独校验。FIT 默认配置中的 zImage、DT、ramdisk、模块与工蜂均做字节或摘要比较。脚本仅有 `boot.scr.review`，校验了头部、数据 CRC 和 FIT 哈希。内核版本为 `6.12.40-xilinx-bee-geps1`，模块由蜂巢使用留存的 ARM Kbuild 参数与带 Windows I/O 适配的 modpost 构建，检查了版本串和 105 项符号 CRC 的构建记录。未在目标内核加载。蜂巢单独的 FIT 创建步骤不含硬件配对，跨包结果见 [最终拆包记录](boot-05-fit-05.json) 和对端 `reports/J4/20261215-board/{linux-candidate,joint-crosscheck}.json`。

## 物理路径与观测能力

领航者 Zynq-7020、1 GiB DDR3、xc7z020clg400-2。Vivado 2025.2，单 FCLK0，GP0 转换器、HP0、HP2 和计算阵列共用 10 ns 时钟，同步释放复位。保持 `G0_SYNC_GUARD=1` 与 `STAGED_W0=1`。N1 缺少本轮快照，不能作为 N3 交付。新增 OBS1 使用既有 EMIO 方向，以 24 个小端 32 位字锁存状态。回读本地作业键、C 目标范围、时钟计数、AXI 计数、IRQ 上升沿及两组 AFI 队列。读取只在完整传输之间进行，冻结页无权限授予功能。无新增 MAI MMIO、用户句柄语义、模型字段或 PL 侧 CONFIRM_HANDOFF。

| 阶段 | WNS / ns | WHS / ns |
| --- | ---: | ---: |
| 综合 | -0.078 | +0.037 |
| 布局 | +0.237 | -0.123 |
| 布线 | +0.193 | +0.036 |

布线 WPWS +3.870 ns，39,901/39,901 网络完成布线。使用 LUT 17,486/53,200、FF 12,811/106,400、BRAM 64/140、DSP 196/220。DRC 警告 DPIP-1 6 条、DPOP-1 2 条、DPOP-2 195 条，方法学 SYNTH-6 64 条。无通过放宽约束消除负裕量的操作。[原始报告](../../../build/j3/n3b/routed_timing.rpt) 仅约束计时。选取 `n3b/routed.dcp` 直接重新导出，未使用后续优化检查点。原始根目录产生的 `989c2ad0…` 与最终导出文件不同，不交付前者。早期 n3a 在源码变动时中止，未混用。

[实际布线路径复查](native-paths.json) 追踪 HP0、HP2 各 25 个 AFI 位至各自应到达的快照位，最差建立/保持裕量分别 +6.506/+0.577 ns、+6.670/+0.802 ns。仅一个 BUFG。96 路 EMIO 输入首级、32 路回传、外部复位源和 IRQ 到 PS 的路径没有有限跨界裕量。首级至同步级 +9.252/+0.118 ns。未用新增时序例外屏蔽。复位、真实采样稳定性和实际频率均待证明。独立验证员的范围为 RTL/HWH 和工件、报告复核，布线引脚逐位追踪由集成侧另行执行。

## 同会话正常路径

原 [N2 独验](independent/n2-base-independent.json) 1,384 次交换，N3 观测版本 3,227 次。最终 [n3-normal06](session-328939de.json) 在同一租约下使用蜂巢 N2 工蜂公开入口、C 线协议和 N3 实际板级源文件中的私有读页、逐字传输及等待函数。主机编译的辅助接口仅提供所需类型和读写通道。没有预置作业或返回值。DDR 由仿真台建模，地址、读写和响应经过 RTL，仿真台只在模型条件满足后回复。未运行 ARM 工蜂、Linux 中断或平台授权回调。17 份共同设计源已核对，板级 PS7 和物理互连未纳入 XSim。

| generation | M×K×N、Za | HP0 读字节 | HP2 读字节 | HP0 写字节 | 计数器周期 | 等待可见性周期 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 32×640×192，1 | 81,920 | 61,440 | 24,576 | 70,042 | 22,057 |
| 2 | 32×2432×192，76 | 311,296 | 233,472 | 24,576 | 153,926 | 22,777 |
| 3 | 17×33×17，1 | 1,192 | 544 | 1,224 | 21,145 | 19,529 |
| 4 | 1×9×17，113 | 16 | 288 | 72 | 16,599 | 16,418 |
| 5 | 1×2432×17，131 | 41,344 | 38,912 | 72 | 36,104 | 19,417 |
| 6 | 1×1×17，131 | 8 | 32 | 72 | 21,351 | 21,227 |

读写量均为实际总线字节数，含传输填充，HP0 读量含 A。周期来自 [XSim 原始记录](../../../build/j2-verify/n3-normal06/plane/xsim-console.log)，含测试台反压和诊断采样耗时。不能推算 Linux 或业务时延。FFN3 和 OUT 是同录音主机 ORT 首步投影。最后两片组成 K=2433，私有宽整数归并，列 0 精确值 40,778,627。独立 INT64 参考逐项核对 [12,611 个最终 INT32](independent/n3-normal06-independent-matrix.json)。6 次本地完成、IRQ、同键 ACK 和交接确认，仿真意外回退为 0。真实回退数未知。

[观察回执 07](observer-peer-review-07.json) 对应未打补丁的 `bee_board.c` 328939de，已核到 ARM 构建输入。通过 38/38 组读页、126/126 组逐字握手和 84/84 个首读相位。旧版在新 seen 领先 ONLINE 或 VIS_REQ 的过渡期仅通过 49/84。新版同键等待沿用原期限，不重发。正常会话共 7,312 次交换，4,085 次 GPIO 采样和 19 个快照。另有 [非零队列保持与重采](independent/observer-hold03/result.json) 验证。早期草稿、差异及 `boot-01-fit-03` 等记录仅供追溯。

## 职责与交付边界

按实际配置，GPT-6.3 Astra Max 负责架构约束，GPT-6.2 Sol Medium 做基线、实现与最终配对复核，GPT-6 Luna High 两个独立角色分别实现观察与平台 RTL、建立独立判据并核对矩阵和硬件快照。GPT-6.2 Sol High 复核高风险接口、时序和末帧过渡。主任务负责顶层与构建集成、RTL 接入修订、联合仿真、布线路径和镜像拆包。独验报告中未单独核验的 Linux 配对已由集成侧和 Sol Medium 另行交叉核对。均未签收实板。用户保留验收与部署决定。
