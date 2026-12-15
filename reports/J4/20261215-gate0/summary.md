# NNA J4 第 0 关离线审查

**结论为 HOLD。** 原 r03/post 有一拍撤权空档。新 RTL 在台架上封住了已同步撤权后的消费沿。两个版本都不能靠现有复位链处理停钟，也不能用本地 GP0 等待计数证明 CPU 访问有界。继续禁止 MMIO 实机探测、DMA、加载和部署。此结论供联合复核，最终验收归用户。

## 版本和复核范围

- 领航者 Zynq-7020，1 GiB DDR3，xc7z020clg400-2。D 盘独立副本 `D:/Github_Project/NNA-J4-G0` 从 `0e123bc340ee57b7cd3509a3cc8d45f20f333497` 分离。原 J3 清单 [paired-manifest.json](../../J3/20261214-navigator/paired-manifest.json) SHA-256 `de2edd7cb1740d3d6c5f4aa301078510d73b121861b40b4e211bb5b19eef161c`，35 个引用和 187 项归档复核通过。原文件均在相邻 NNA-J3，J3 的路径解析以原目录为准。
- J1.3+E1 原 489 项和 [冻结记录](../../J2/20261214-pd03-rtl/freeze.json) 校验通过。保留 MAI v2、单槽和完整 generation、零 epoch 且未授权的 STALE_TAG / NO_PROOF 拒绝差异。无新 PL 寄存器。CONFIRM_HANDOFF 仍归受信 Linux 运行时及驱动。无模型名或节点 ID 进入硬件。
- r03/post 的 `navigator_mai_j3.bit` SHA-256 `acb87ba3b28daa1c3c478690c2fd6c243f432972a1ea19001513c0b9f554077d`，`navigator_mai_j3.xsa` 为 `5501eee46a9c4cdba4a4aea81faf3d92d65d208a41a1d6c7c3a726d1793b8a5b`。仍为 MATCHED_DISABLED_OFFLINE。生产允许列表为空，DT 为 QEMU 禁用夹具，驱动 NO_PROOF，缺专用 DMA 池和 BOOT.BIN。原双核 GE_PS / SSH、W3-P1、WR4.5 分开保留。
- [G0.1 规格](../../../docs/j4/G0_SPEC.md)。仅在模拟实例显式开启 G0_SYNC_GUARD，ID 为 0x4a340001。生产顶层保持默认关闭，ID 为 0x4a330003。本轮未做新的综合、布局布线或位流，未改变任何 XDC。任何新硬件必须重新定版、实现、检查时序并与软件整组配对。
- 分工为 GPT-6.3 Astra Max 架构复核，GPT-6.2 Sol Medium 主管复核，两个独立 GPT-6 Luna High 分别负责 RTL 和独立 Icarus 台架，GPT-6.2 Sol High 审控制、时序和 CDC 风险。主线程负责规格落盘、集成、网表核查、混合仿真与证据。实现自测未用来代替独立测试。

## 观察与风险矩阵

原始路径简写 J3 为 `D:/Github_Project/NNA-J3`，P 为 `J3/build/j3/r03/post`，C 为 `J3/build/j3/r03/clock_review`，B 为本副本 `build`。下表均为离线证据。

| 范围 | 已核到的事实和原始证据 | 未闭合项与下一道门 |
|---|---|---|
| 100 MHz 与时钟源 | P/clocks.rpt、C/reopened_timing.rpt，10 ns，输入抖动 0.300 ns，50,134 个建立与保持端点各自最差 +0.023 / +0.036 ns，12,938 个脉宽端点最差 +3.870 ns。P/route.rpt 的 38,659 条可布通网络全部完成，路由错误 0。仅原 r03 同域 STA 有此证据 | 建立裕量 23 ps。独立基准量测 FCLK0、锁相和掉钟检测仍缺。G0 新增 72 位二级比较到 trip/stop 的组合路径，须重新评估扇出、建立、保持、脉宽和物理 CDC |
| 时钟树与告警 | P/vivado.log 的 Physopt 32-703 调整 a_high 第 0 行。C/clock_tree.tsv 中 FCLK0 经 X0Y17，直接负载只有该行 RAM 的 CLKARDCLK 与 X0Y16/I。X0Y16 再驱动 12,938 个负载，含 GP0、HP0 和 HP2 时钟。P/drc.rpt 和 C/reopened_drc.rpt 同为 DPIP-1 ×6、DPOP-1 ×2、DPOP-2 ×195、PLBUFGOPT-1 ×1。P/methodology.rpt 另有 SYNTH-6 ×64 | 203 项 DSP 输入或输出流水告警、1 项串联 BUFG 告警、64 项 RAM 输出寄存器方法学告警。保留偏斜优化及警告。专查该 RAM 两方向叶端时序、偏斜、脉宽与两个缓冲段。不得移除 BUFG 或加宽例外以消除告警 |
| EMIO 与返回 | [结构清单](r03-structure.json) 绑定 DCP `9eb6eee0abbfd54db18c8d4d66f9f65c6c72922d025a8165ec569bb0610dadc9`。32 个 O、64 个 TN 经逐位核对，TN 各经独立反相 LUT1。首级和二级均标 ASYNC_REG，首级 Q 只驱动对应二级 D，二级覆盖到样本。返回高 32 位逐位由寄存器接 PS，低 32 位接地 | max/min 各报同一组 96 个首级无时钟端点。报告仅展示 TN[19] 3.260 ns 和 O[8] 0.154 ns 两个不同路径示例，不能相减得到总线偏斜。单时钟 CDC 摘要及 check_timing 零项不覆盖 PS 采样窗口、MTBF 和方向切换。缺逐位时延及组内偏斜、二级解析时间、PS 端稳定捕获、静态 AE 令牌失联处置 |
| 复位例外 | DCP late XDC 有两条各作用于首级的生成例外。AUX 首级接地，EXT 经 LUT1 反相接 FCLKRESETN[0]，四级 XPM。实际 max/min 各一条例外，数据路径 2.525 / 1.276 ns。原生成 IP 为低有效、四采样滤波，dcm_locked 固定高，peripheral_aresetn 同时驱动 GP0 转换器与 PL | 原 IP 模拟冷释放 55 拍，1–3 拍低脉冲均未传递，4 拍引起 48 个低样本。空载停钟期间完整 1 µs 低脉冲被漏过，恢复后 online=1、isolated=0。低保持到恢复后第 11 拍才断言。须独立封锁、确认复位已到达、重新证明清空和新 epoch，不能凭共同复位推定外部已静默 |
| GP0 | 原生成 AXI3→Lite 转换器接真实 plane 与模拟读主端。未准入读返回 SLVERR，准入后读出 MAI_MAGIC 及各自 BUILD_ID。第三次读有 RVALID，主端让 RREADY 低 40 拍，Lite 已收 3 个响应、上游仅 2 个，isolated=0，之后第 3 个响应正常交付。两版 B/g0-boundary/r05/guard*/xsim.log 一致 | [本地 16 拍计数](../../../pl/rtl/integration/mai_j2_fenced_top.sv) 只看已接收半写或 Lite 上 R/B 背压。40 拍为举例，不提供 CPU 访问上限。未投递、转换器内部等待、停钟和迟到写需独立时基、上游阻断与响应归属证明。无此证明前连只读身份也不放行 |
| 双 HP 与 #27 | EDIF 核到 HP0 读写、HP2 读请求及返回直达 accelerator 端，HP2 写有效接地。每路读 ID 0、一次一突发，本地逐拍检查地址、长度、RID、RRESP 和 RLAST。HP0 写另核 AW、W、B。B/g0-retirement/r01/guard*/vvp-console.log 逐项延迟 HP2 尾拍、HP0 B、可见性提供者，各观察 256 拍，无自动隔离或成功 | 人工撤 HP2 GPIO 后才隔离，原因 1。晚到的 RLAST/B 仍可握手，计数已冻结，T_VALID=0、IRQ=0、状态 BUSY。不能用冻结计数回收。旧 W3-P1 [#27](../../P7-003/20261212-w3-p1/summary.md) 涉及转换器及 DataMover FIFO 复位，r03 不含同一条 IP 链。未验证真实 HP2 独立故障、PS 内部队列或新 epoch 同 ID 迟到响应。保持 #27 开放 |
| DDR、IRQ 与缓存 | 双路本地读债务清零、写响应匹配、总字节和计算完成才能等待见证。引脚 op9 只核 epoch/gen，基址和长度没有经该握手返回。IRQF2P[2] 对应预期 GIC 63。真实工蜂 C 入口只在仿真中使用见证模型 | 必须有可信外部提供者将地址、长度、租约和代号与全链退休及 DDR 可见性绑定。不能由 B、idle、等待超时或 op9 自证。成功 T/IRQ 后仍须 ACK、GIC 同步、CPU cache sync。任一证据缺失则冻结租约并阻止下一单 |

## 启动链与失联隔离

对 [配对清单](../../J3/20261214-navigator/paired-manifest.json)中的 FSBL `5875f5c5b55bc7b8c1aa777250b2f4c182195077658c76eac664696994c6e972` 做 ARM ELF 反汇编。板型按项目记录，未读取现场硬件。相邻 Bienenstock-J3 的 `build/j3/fsbl-ps-01/app/ps7_init.c` 与 XSA 内同名文件 SHA-256 均为 `773475d7c3f4e327117e70d346288998369dea981ca29babe484a586c598f5c4`。HWH 表示 33.333333 MHz × 30 ÷ 5 ÷ 2，名义 100 MHz。ELF 可加载段三套表各有 IO PLL 倍频、锁定轮询、FCLK0 分频及后配置复位项。原表中的 F8000108、F800010C、F8000170、F8000240 在 [核验索引](evidence.json)按文件偏移绑定。

本地只读反汇编 B/g0-evidence/fsbl-disassembly.txt，SHA-256 `b588372d2a60cdfc35df8a842ac9cebf0fbaf52a700211e4c5b41a81b36c539d`。main 在 0xe0c8 调 ps7_init 并检查返回。FsblHandoff 在 0x126c 根据 BitstreamFlag 条件跳转到 0x12d8。另一条 JTAG 分支在 0xe350 检查配置完成位，0xe354 条件跳到 0xe3b0。两处才调用 ps7_post_config，调用后继续解锁，没有用其返回值建立独立的复位到达证明。以上只说明编入了条件路径。未执行启动介质及后续 Linux 接管，未证明分支实际命中、频率没有被改、PS 内部队列空闲或全链有界。

先确定独立时基、GP0 上游超时与迟到事务封锁、失钟仍能维持的 HP0/HP2 隔离。需要覆盖准入前、在途和复位后，且不能依赖正在检查的 GP0 或同一 FCLK。然后验证可信持久 epoch、独占缓冲池和 DDR 见证者。对无法证明退休或隔离的 DMA，拒绝新作业，保留缓冲、首错和代号，停止自动恢复。真实平台不具备这些条件时，保持禁用。

## 开关对照和交接

- 台架在消费沿之前让二级同步端失效。原始 GPIO 激励提前送入流水，未从异步管脚或第一级直接判断。op8 在旧版先锁存 online 后隔离，候选 online=0 且隔离。op9 在同一授权头或方向撤销激励下，旧版可锁存成功 T 并置 IRQ，随后隔离。候选未产生 T、IRQ 或可见性成功。原准入记录 online 也可在故障后保持 1。传输 seen、online、旧 T 或 IRQ 单独均不能用来发布。
- 受信单一发送者必须固定正确方向，从无令牌和 neutral 开始。在旧 seen 下保持整字，等完整的 prepared、op、payload 稳定回显，只翻 O[23]，其他字段继续保持，核验新 seen 和阶段状态。真实 PS 两次读相同不能代替物理稳定时间与跨位偏斜证明。G0 仅检查已到达二级的失效，持续静态 AE 无法检出对端失联。
- 允许已呈现 VALID 维持至握手。撤权前已接收描述符仍可能触发内部计算；禁止新 AXI、写提交或可见性成功。原有 T 可读，旧的中断延迟一拍出现仍可能与撤权同沿。读全 T 与代号，联核当前外部状态、ACK、IRQ 和缓存交接，再按 E1 单次私有复制、消费和确认。发布前用户取消仍有效。

## 工蜂 C 到 PL 的真实离线入口

两版均用原工蜂调度器、XSim 板级 plane、模拟 PS/DDR/可见性提供者，每版 4 个正常请求、12 个物理片，共 18,674 个最终 INT32，与冻结或交接的 C 及独立宽整数参考逐元素一致。每版 234 项绑定全部相符，三种负向判据均能拒绝。单元为模拟周期，自 PL start 起算。表中 ACK 为模拟 MMIO 事件。

| 输入 M×K×N、Za | 片数 | HP0 读 / HP2 读 / HP0 写字节 | 计算结束 / 最后 B / 请求见证 / IRQ / ACK |
|---|---:|---|---|
| FFN3 32×640×192，1 | 1 | 81,920 / 61,440 / 24,576 | 47,981 / 47,987 / 47,989 / 48,119 / 48,387 |
| OUT 32×2432×192，76 | 1 | 311,296 / 233,472 / 24,576 | 131,136 / 131,142 / 131,144 / 131,274 / 131,542 |
| seam 1×2433×17，131 | 2 | 逐片见原 result.json | 最终列 0、15、16 分别 40,778,627、−1,280、892 |
| split_all 33×2433×193，129 | 8 | 逐片见原 result.json | 8 次确认、1 次发布 |
| 同上，末片 HP2 SLVERR | 8 | 末片 8 / 8 / 0 | error 15、cause 7、proof 0、错误 IRQ、有 7 次确认、末片无 ACK、0 发布 |

FFN3 和 OUT 的全部单片轨迹在该两次运行中相同。分片作业后续片的模拟 IRQ 相差 −2 到 +3 拍，背压与模拟全局拍有关，不承诺恒周期。所有逐片终态、输出摘要与工蜂处置一致。两种实际输入来自固定录音的主机 ORT 首编码步，不能换算成实板吞吐、应用延迟或业务加速。原 J2 外壳另有 12 项边界、18 行轨迹、取消后不发布及尾片故障回归。未跑 ASR、TTS 或板端 CPU 测试。

## 独立验证边界

[独立判据](../../../tests/mai_j4/criteria.md)与[核验记录](../../../tests/mai_j4/independent-verification.md)分开保存。最终 op8 运行目录为 B/j4-verify/g0-consumer/run-20261215T002125Z，op9 和 HP0 运行目录为 B/j4-verify/g0-op9/run-20261215T001748Z。首组头部和方向各跑两版，共 4 次；后组分别对 op9 与已呈现的 HP0 AR 做两类撤销，共 8 次。主管对这 12 次独立运行完成复核。集成方另在 run-20261215T002428Z 和 run-20261215T002434Z 用同一入口复跑，12 次可观察结果逐项一致，覆盖数仍按原 12 次计算。

- op8 同时覆盖首字准备后撤销再恢复、共同复位后重新准入。r03 在稳定恢复 8 拍后允许相同 payload 再准备并接受新翻转。不能据此推断重放了旧寄存数据。G0 在撤权时锁存失败，恢复后 seen 不变。混合 IP 台架另从实际模拟 GP0 读出 ID。
- op9 采用冻结 min 的 M=K=N=1 GEMV。早期台架误要求撤权产生错误终态，实际可保持未退休且无 T；新判据保留严格禁止成功与禁止重放。旧版在隔离后仍可读此前 T、proof 和 IRQ，写入 ACK 不能假定成功。正常时的 op9 由独立整数复核过的工蜂联测覆盖。HP0 AR 在背压下第 12 拍核对 VALID、地址、长度和 ID，未逐拍断言或测后续握手。
- 未单独遍历 G0 下全部同拍 MMIO 写竞争、HP2 和 HP0 写通道各自所有 VALID 组合、每种旧 T/IRQ 与同步故障的相位。J2 共用外壳只作为补充。没有穷举 CDC 相位，未实测板级重入、音频 CDC 或 I/O。早期调试与最终证据分离，未改已配对镜像或 #27 状态。

[复跑说明](../../../docs/j4/REPLAY.md) · [一次上电前置清单](../../../docs/j4/POWER_PLAN.md) · [逐项索引](evidence.json)
