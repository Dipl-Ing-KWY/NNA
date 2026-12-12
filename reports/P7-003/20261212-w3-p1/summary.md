# Navigator W3 P1 离线实现记录

2026-12-12 · P7-003 · `xc7z020clg400-2` · Vivado 2025.2 · `deployable=false`

[基线 27840b8](https://github.com/Dipl-Ing-KWY/NNA/commit/27840b84c5abc05e86f1616f97fe3bc1de21c0d3) 已推至 `origin/develop`。板级实现基于本地 `fdc86d5`，冻结 RTL 为 `f57964c`，导出工具为 `0848bb7`。全部 32 个工程输入的原始哈希与构建前快照相同。工程已走完综合、布局、布线、检查点重开与二次检查、位流生成，未访问硬件、未改 PS 软件、Linux 或引导介质。此记录供独立复核，未执行板测和发布验收。

[构建与首测交接](reproduce.md) · [机器可读清单](manifest.json) · [设计规格](../../../docs/spec/implementation/NAVIGATOR_W3_P1.md) · [HP2 复位风险 #27](https://github.com/Dipl-Ing-KWY/NNA/issues/27)

## 范围和实现

领航者顶层 `navigator_audio_mic_top` 包含音频采集与播放。原 W0 构建入口保持默认。仅在 W3 配置下开启 HP0 与 HP2 两路 64 位 MM2S、首批 A/B 并发、双缓冲和私有 C 写回队列。HP0 负责 A、部分 B 和全部 C，HP2 只读 B，HP1 仍归音频使用。每个 B 缓冲按 K/2 拆成两片同步读 RAM，四片各映射为 7 个 RAMB36 和 1 个 RAMB18。两路共用原 INT8 阵列。板级接口只接入 M=32、N=192 的 OUT 与 FFN3。可变形状和 M=1 decode 保留在 [PD-03 局部原型](../../P4-001/20261212-pd03/summary.md)。

初版诊断 R01 在优化后停止。修正读使能声明顺序和半区索引宽度后，R02 的综合估计 WNS 为 −1.804 ns，布局估计为 −2.175 ns。最差路径由 HP2 页地址经过长度和末拍判定，最终驱动高扇出的 DSP 使能。保存检查点后停止该诊断任务，未从 R01 或 R02 导出位流。R03 仅在 W3 读侧开启 `PREDECODE_LAST`，在实际 CMD 握手时锁存段长，以 10 位倒计数预判末拍，保留拒绝边沿和状态退休时序。未放宽 10 ns 约束，未新增时序例外。R03 综合估计建立裕量 +0.198 ns，布局 +0.430 ns。保持时间在布线阶段完成修复。

## 最终工程结果

| 项目 | 结果 |
|---|---|
| FCLK0 约束 | 10.000 ns，100 MHz |
| 建立时间 | WNS +0.113 ns，TNS 0，0 / 69,705 个端点违例 |
| 保持时间 | WHS +0.054 ns，THS 0，0 / 69,642 个端点违例 |
| 脉宽 | WPWS +3.870 ns，0 / 22,300 个端点违例 |
| 完整布线 | 50,731 / 50,731，0 个路由错误 |
| 总线偏斜 | 5 / 5，最小裕量 +9.096 ns |
| LUT / FF | 21,621 / 53,200（40.64%），20,897 / 106,400（19.64%） |
| 块 RAM / DSP | 71 / 140（50.71%），192 / 220（87.27%） |
| 工程 bit | 4,045,699 字节，已核验器件、顶层、同步字和有效载荷长度 |

[布线](evidence/route.rpt) · [时序](evidence/timing.rpt) · [DRC](evidence/drc.rpt) · [CDC](evidence/cdc.rpt) · [偏斜](evidence/bus_skew.rpt) · [时钟](evidence/clocks.rpt) · [约束检查](evidence/check_timing.rpt) · [资源](evidence/utilization.rpt) · [PS7 物理端点](evidence/endpoints.txt) · [平台核验](evidence/handoff.json)

最差建立路径为 `node_reg[27]` 至 `low_words_q_reg[0]/R`，17 级逻辑。最差保持路径在音频 DMA。上述结果来自完整工程，建立和保持裕量较小，后续改动需重跑。三个 HP 口均来自 FCLK0，HP2 的 AWVALID、WVALID 接 GND，IRQ_F2P[2] 来自计算域的 IRQ 寄存器。XSA 中的 GP0、DDR 窗口、复位、IRQ 和 PS 初始化已检查。两类初始化文件的 FCLK0 配置一致，`ps7_init.c` 与已有 100 MHz 参考逐字节相同。上电实际时钟与内存带宽仍待测。

| 工件 | SHA-256 |
|---|---|
| `navigator_w3_p1.bit` | `4ddf144542ba5bdfa251ba91586ad0b6b7e77ff9d6a78d72618bf4f1ad070a7d` |
| `w3_100mhz.xsa`，不含 bit | `29ff9332e5561e1e8ab3d45c145f445d987ae08c724d7906e9eed387744e5d7d` |
| `w3_routed.dcp` | `e8c1f4406c621591ce79d6df08781ea895e73c7c63984d18b81aad6ed28e463c` |

## 仿真与故障边界

各组均从 MMIO START 生效到 IRQ 计时。五组共检查 61,440 个 INT32 结果，与独立 Golden 一致，所有历史周期和传输计数保持一致。表内每拍或隔拍指仿真从口的供数节拍。实际 DDR 仲裁、传输开销和 CPU 调用时间没有纳入这些结果。

| XSim 配置 | OUT 周期 | FFN3 周期 |
|---|---:|---:|
| [单路，每拍](evidence/single-fast-final.log) | 80,022 | 26,221 |
| [P0，每拍](evidence/p0-fast-final.log) | 77,579 | 25,578 |
| [P1，每拍](evidence/p1-fast-final.log) | 75,133 | 24,930 |
| [W3 身份 P1，每拍](evidence/board-p1-fast-final.log) | 75,133 | 24,930 |
| [W3 身份 P1，隔拍](evidence/board-p1-half-final.log) | 84,841 | 27,483 |

- [读口等价检查](evidence/reader.log)逐拍核对 19,226 个周期、52 条命令、4 个异常与 1,265 个停顿，覆盖 8 字节、整页、跨页、早到与迟到 STS。[五项故障检查](evidence/guards.log)覆盖双路在途取消、对端命令保持、拒绝后停写、写失败阻读以及 HP2 KEEP 错误。
- [旧 W0 身份检查](evidence/identity.json)使用原驱动头文件中的身份函数。W0 接受旧标识并拒绝 W3。新的离线冷态文字检查器在合成样本中接受完整空闲态，拒绝 8 组旧标识、异常值、缺项与重复地址。[离线入口负例](evidence/handoff-negative.json)还分别替换三个工件的期望哈希并确认逐一被拒绝。这些是合成的测试输入，未采集板端读数。
- [生成 HP2 IP](evidence/hp2-flow.log)在 24、4,096、40 字节三段中发出 34 个突发，520 拍全部按序返回，三次状态成功。中间段停收 2,000 拍时发出 8 个突发并收到 128 拍，随后 1,723 拍存储器就绪、无在途 R 且无新 AR。恢复后正常完成。在此直连台架上要求观测 `RVALID && !RREADY` 的[严格条件](evidence/hp2-strict.log)仍为 **FAIL**，该条件未覆盖。已单独保留原始失败日志及新的地址节流判据。
- [错误注入](evidence/hp2-error.log)在首段第一拍返回 SLVERR。实际第 27 拍收到错误状态 `0x45`，第 28 拍读侧 offline。64 拍观察期内只接受一条 CMD，未提交。第一轮同时等待全局错误和坏 STS 超时。复核发现 `mm2s_err` 全程为 0，错误由 STS 携带。此前已有两拍临时数据被接收，异常时必须整代作废。该测试只证明读侧隔离。
- [带互连的正常流](evidence/hp2-bridge-flow.log)、[严格反压](evidence/hp2-bridge-strict.log)和[错误注入](evidence/hp2-bridge-error.log)均接入同批工程生成的 `navigator_ps_hp2_axi_0`、coupler、AXI4 到 AXI3 协议转换器和 MM2S。应答器位于 AXI3 侧。全程观测到 4 拍 R 反压，整页窗口内为 1 拍，严格判据通过。注入单拍 SLVERR 时第 29 拍收到 `0x45`，第 30 拍隔离，无提交。该台架未接实体 PS7、DDR，也未模拟跨复位的在途请求。
- 桥接首轮缺少 FIFO 仿真库。补齐后，强制覆盖所有 IP 时间单位的旧命令在首个 AR 后超时。工程生成的 FIFO 仿真模型 `fifo_generator_vlog_beh.v` 声明 1 ps 时间单位，复位、空标志和读写使能的 100 单位延迟被强制覆盖后从 100 ps 变成 100 ns。对照实验仅取消 `--override_timeunit` 和 `--override_timeprecision`，保留未声明时的默认时间单位，原始 8 拍复位与请求次序即可完成。另测 8、32、64 拍复位与不同请求间隔的六种组合均能完成正常传输。未向 RTL 或板级协议添加固定等待。旧失败及临时探针保留在核验包内。XSim 还提示转换器可选 RID 未连接、FIFO 模型内复位信号选择越界，实测仿真结果的范围仅限本工具版本和上述条件。

## 未关闭风险

1. [#27](https://github.com/Dipl-Ing-KWY/NNA/issues/27) 跟踪 HP2 转换器异步复位控制到搬运器内部 FIFO 的 RAM 写使能风险。REQP-1839 和 REQP-1840 各达到 20 条报告上限。HP2 的 PDCN-1569 涉及生成 FIFO 的 LUT 输入，不能凭时序通过消除疑虑。复位期间的物理 RAM 数据保持、异常后的停写及跨代恢复需单独验证。禁止仅凭 pending 计数释放内存。
2. CDC 报告中 253 个规则、等级及目的端组合与既有播放设计一致，包括 2 项音频 CDC-10、2 项 CDC-6、230 项 CDC-15 和 19 项 CDC-3。两处 CDC-10 位于麦克风和播放复位同步器入口。代表源可以变化，这个比对不能证明所有复位路径安全。未发现新增 HP2 跨域目的端。原有音频时钟专用路由例外和 `aud_scl`、`aud_sda` 缺失外部输入输出延时仍在。内部无时钟和无约束端点均为 0。
3. 综合阶段报告 0 个错误、0 个严重警告、1,227 条警告。常见项包括生成模块的悬空端口、位宽、常量和调试保留属性。HP2 使用 6 位 ID 和固定 ARID 0，PS7 不接收可选 ARUSER，未启用 HP2 写通道。DRC 另列 DSP 流水化、LUT、RAM 控制、非专用时钟及无负载网络警告。导出日志中的总线偏斜提醒已有五项报告对应。完整原始报告、失败诊断、仿真日志及脚本输入保留在本地核验包内。
4. 板级冷启动、驱动适配、地址租约、故障恢复和性能未验收。首次上板应从授权的独占环境和只读身份观察开始，参照[交接步骤](reproduce.md)。旧软件、W0 镜像和旧板测结果不能替代 W3 验证。
