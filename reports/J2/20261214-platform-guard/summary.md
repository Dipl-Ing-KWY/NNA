# NNA × Bienenstock 离线 J2 交接

2026-12-14，wujie14，D 盘独立副本 `NNA-J2-Guard`。基线 `814f00bfc0c57d6d4f3880d208049ccf66f84bef`，本轮实现 `71631c9011c88254c13f431a04c24780215c308d`。**只供工程评审，生产仍为 NO_PROOF。** 未操作板卡、介质、运行服务或 VM，未综合、实现、生成位流、推送或合并。无 J3/J4 授权，不替代用户验收。

## 给蜂巢的结论

NNA 在工蜂原有 `--backend sim run` CLI 下重新编译蜂巢 C 调度核心、ioctl 分派、私有复制与 E1 交接，使用新增的 [NNA 侧适配入口](../../../scripts/verification/run_mai_j2_link.py) 和 XSim。数值通过新顶层发出的双 HP 读和 HP0 写产生，C 参考只在仿真外评分。四个成功逻辑作业合计 **18,674 个 INT32 逐元素吻合**。第五个作业在第八片注入 HP2 错误，前七片已交接，整单零发布。生产设备身份、操作系统及外设接口仍未接通。

- [设备描述](device-profile.json) SHA-256 `ff525f1bf8ae0c22a01879a149d89c597489979a828ca948f7e2fd97c80a145f`。[设备与内存顺序](../../../docs/spec/implementation/MAI_V2_J2_FENCED.md)给出寄存器来源、每个新增端口、错误优先、恢复前提及测试入口。build `0x4a320002` 只用于仿真。生产基址、IRQ、compatible 未分配，允许列表为空。
- [原始冻结记录](../20261214-pd03-rtl/freeze.json)指向 J1 `c1ca43f`。复核 489 个包内项、schema `6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e`、manifest、原 ZIP、E1 和 binding。未改变 `deployable=false`、寄存器、描述符、Golden 或硬件 OP。W3-P1、WR4.5、CPU-only 入口均保留。
- 同级 `Bienenstock-J2` 的离线 C 源由 `build/drivers/rtl-split_all-17lgp5je/evidence.json` SHA-256 `73b286e6fd432ed9fa9e1d4d1154e3564c95a3546cc495dd8192f772acae39a7` 绑定。`Bienenstock-J2-Link` 仅作为工作负载与收据提供者。原始蜂巢入口对 `NNA-J2` HEAD 的锁定未变。增加的回读和计时位于 NNA 的临时仿真台架，未改动蜂巢源码。工蜂的 17 字文件回执仅用于双方离线联跑。
- 同级 `Bienenstock-J2-Link/docs/j2/link/HANDOFF.md` SHA-256 `fc92d43e2b0499c7fc16fd672ad4ef340e7e34bf073e212f3a26637b0ac33052`，`workload.json` SHA-256 `344f0fd162a0a8b0f6e9db1b4778388ea08d668ab8f146047ba929ebd6a7eca3`。首步输入取自同录音主机 ORT 原图，未在 ARM 捕捉激活。两个主机引擎为 sherpa-onnx 1.12.40 与 Python ORT 1.23.2，既有实板 CPU 记录为 ORT 1.24.4。首步 Za 仅为本次输入，未写入 RTL。17 步全过程、加速后转写、实际硬件缓存和中断尚未验证。

## 联跑实数

| 校验项 | OUT 首步 | FFN3 首步 |
|---|---:|---:|
| 物理 OP，M × K × N，Za | GEMM 1，32 × 2432 × 192，76 | GEMM 1，32 × 640 × 192，1 |
| A / Bpanel / C 字节 | 77,824 / 466,944 / 24,576 | 20,480 / 122,880 / 24,576 |
| HP0 / HP2 读字节 | 311,296 / 233,472 | 81,920 / 61,440 |
| W0 读命令 HP0 / HP2，均已退休 | 475 / 570 | 125 / 150 |
| 线端 AR 突发 HP0 / HP2 | 2,432 / 1,938 | 640 / 510 |
| 线端 R 拍 HP0 / HP2 | 38,912 / 29,184 | 10,240 / 7,680 |
| HP0 的 AW / W / B | 3,072 / 3,072 / 3,072 | 3,072 / 3,072 / 3,072 |
| 首 AR / 末 R / 首 AW / 末 B | 3 / 126,584 / 38,289 / 131,109 | 3 / 43,109 / 10,103 / 47,967 |
| PD done / 请求可见性 / 成功 T | 131,103 / 131,111 / **131,119** | 47,962 / 47,969 / **47,977** |
| 观察 IRQ / 带键 ACK 脉冲 | 131,121 / 131,389 | 47,979 / 48,247 |
| 驱动台架总拍数，含故意错 ACK | 131,521 | 48,379 |
| AR 背压拍 HP0 / HP2 | 76 / 569 | 2 / 134 |
| R 背压拍 HP0 / HP2 | 2,349 / 30,030 | 10,472 / 17,718 |
| AW / W / B 背压拍 | 256 / 771 / 0 | 264 / 744 / 0 |
| 有效 MAC / 成功 T 计数拍 | 113.96 | 81.96 |
| INT32 与独立宽整数基准一致 | 6,144 / 6,144 | 6,144 / 6,144 |

时点从引擎 start 计，之前的描述符写入、读回和门铃共 105 拍。成功 T 为 `obs_cycles`，可见性请求有效 9 拍，含模拟错误键拒绝和新边沿等待。总拍数取 `BEE2_RTL cycles`，含台架控制读写、协议负测与末状态读取，不含进程等待、真实 ARM 开销、缓存或 GIC。各通道可重叠，背压计数不可相加。HP2 的 RVALID 等待说明下游多次未准备好，单凭此数不能断定 DDR 饱和。末 B 晚于计算完成 6 拍和 5 拍。目标 100 MHz 未经测量，未将模拟换算成业务耗时。

| 同版输入或结果 | SHA-256 |
|---|---|
| OUT case.json | `531bea6b6bad94203a4ea22f0fdbf2e6ce6517aaec45696c1fa9448e79e57224` |
| OUT C | `403342e41d62688a826ac35a8ae7a6c4579ea93bed38fdfda53e502631484046` |
| FFN3 case.json | `d602a20ed00eb196cb34288202508879ed63a520e863d32d73a9cddaf600651d` |
| FFN3 C | `3f81a8f3f48cbf27a87723ac88b57718b415e271d87c2f0d44ac3dfe33a639c0` |
| seam C | `c9154c969d389810c17aedcba2012c5173b0a490967cb286724e5a4576d221a3` |
| split_all C | `d6e3fa3d0bef39338c7649426138d604793a1d2dda9aa904113a0b8b81de9f06` |

- `seam` 为 GEMV 2，1 × 2433 × 17，Za 131。按 2432+1 拆 K，16,691 与 131 拍，整型合并得到列 0、15、16 分别为 40,778,627、−1,280、892。所有 17 个元素逐一核对。FP32 会舍入第一列。
- `split_all` 为 GEMM 1，33 × 2433 × 193，Za 129。八片完成且仅发布一次，6,369 个元素吻合。8 次上传 B，打包 4 次，不代表 B 跨代常驻。`last_hp2` 同一计划第八片 HP2 RRESP 出错，保留 epoch 1、generation 8、RD2 15、proof 0、IRQ 1、平台原因 7。该片 AW/W/B 均 0，无可见性请求或 ACK，未导出故障 C，最终文件保留 `unpublished`。七片已确认并私有归并不授权部分发布。
- 两轮联跑命令、各片返回的状态字、所有有效传输计数、私本摘要、终态及逻辑输出均一致。OUT、FFN3 和 seam 周期一致。工蜂文件投递每 128 拍轮询，后续片启动可能相对模拟背压改变相位。正常八片 `obs_cycles` 合计 305,122 与 305,126，失败序列中单片差值绝对值最大 3 拍。两个版本的时间差和阻塞计数已保留。失败终态中的计数只反映首错，排空不能据此签收。

## 故障与覆盖层级

独立 Luna High 在 [判据](../../../tests/mai_j2_fenced/criteria.md)后实现并执行 Icarus + XSim 验证。12 组冻结逻辑用例、13 个物理片、19,118 个物理输出元素和 RD0、RD2、BRESP 故障通过。覆盖 M=1 两种 OP、2、15、16、17、31、32，非整齐 K/N，跨 4 KiB 与 Bpanel、符号、填充、连续提交和背压。另有取消后丢弃首片并停止后续的测试台策略示例，以及独立新 epoch 的 seam 尾片 RD2 故障。取消示例不证明生产 DISCARD 或竞态。旧入口 `compat02` 的描述符、保护标记、矩阵轨迹含周期及向量清单与原 `814f00b` 记录一致。

Icarus 的 12 项顶层探针覆盖未准入、授权高半失配、AW 与 W 各缺一半、B/R 持有、HP2 停在 AR、HP0 停在写出、B 不完整与迟到、早 B 仍需 AW、错键高保持、完成后多余响应、撤权或非法响应与见证同拍及共同复位重入。首次复现隔离后两拍合法 R 被误作 RLAST 错误，已修复为隔离当沿结束逻辑计数、保留排空责任，原反例 `hp2_held_ar` 通过。

**联合待确认项**　冻结 `mmio.arm` 要求非零 epoch，`admission_order` 规定陈旧标签顺序，未单列新增平台授权失配与零值并发时的优先级。最小反例为 DISARMED，`arm_proven=1`，新侧带 epoch `0x100000001`、floor `0x200000000`，完整四字 ARM 使用同 floor 但 epoch 0，key 正确。实际旧入口报 STALE_TAG 11，保护入口先报 NO_PROOF 2。都保持 DISARMED、DIRTY/HWM/T/IRQ 为零、无总线发起，随后合法授权可用。建议双方确认是否统一将本征非法零值判为 STALE_TAG。未自行更改 ABI，不得把任一错误当成提交成功或可重试的证据。

## CPU 原始收据和业务目标

[CPU 收据](cpu-receipts.json)在原 `Bienenstock-J2` 的 `4a8f573` 工作区按文件摘要复核，包括当时尚未跟踪的流式代码与记录。`bee-stream` SHA-256 `0b61a318af8fe43d65ba983f7859a0d10f374ac098cb325a8772c638d8df395e`。固定 FLEURS 录音 `a72c0b59fdba80850552af7991de07f9f4940846d2d70f0890eeb153c40f164b`，16 kHz、166,080 样本、10.38 秒。两份模型与每个实际录音窗口的输入字节均核验。CPU 0–1、双线程、同一常驻进程。三个首轮转写与整句 CPU 参考完全相同，首轮 CER 为 0。TTS 回读 CER 分别为 0.7、0.3、0.3。15 个调度任务均记录 15 秒 TTL 且最终成功释放，无模型重载。状态回执缺接受至退休的完整时间戳，不能据此计算 TTL 全程余量，更不能将它用作整句或闭环上限。

| 窗口 ms | ASR ms | RTF | 需净省 ms | TTS ms | 回读 ms | 常驻闭环 ms | 另计 SSH ms | 仅加速主 ASR 时闭环 2× 需主 ASR 倍速 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3600 | 15,532.545 | 1.496 | 5,152.545 | 6,862.746 | 2,875.490 | 25,375 | 485 | 5.460× |
| 5200 | 15,459.174 | 1.489 | 5,079.174 | 7,283.051 | 3,707.470 | 26,531 | 453 | 7.047× |
| 2800 | 15,526.381 | 1.496 | 5,146.381 | 6,617.328 | 2,855.859 | 25,093 | 438 | 5.210× |

按每个会话成对计算。ASR 从第一窗开始到最后一窗结束，含窗间调度。闭环含复用、TTS、回读及事件外开销，未含常驻预加载与 SSH 建连。表内采用事件跨度，嵌套 worker 时间不二次累加。各配置只跑过一次。流式冷启动尚无配对数据，旧非流式首次加载及历史 89,784 样本 profile 不能替代本组基线。没有重跑 CPU、ASR 或 TTS。

若可替换的非重叠 CPU 段为 P，局部倍速为 s，新增净开销为 H，则 T′ = T − P + P/s + H。RTF ≤ 1 对应 ASR ≤ 10,380 ms。当前实板双核录音尚无两节点独占串行时间 P。即使假设整个主 ASR 都能加速、H=0，其余各段不变，三组闭环的主 ASR 时间预算也只剩 2,845.045、2,193.674、2,979.881 ms。矩阵每拍 MAC 无法推出上述目标已达成。需另测同录音配对的 CPU 量化/后处理、打包或重绑、传输、提交、等待、缓存、私有交接及未替换段。

## 复核与边界

[独立工蜂联跑核验](independent-audit.json) SHA-256 `883273676b808688d193a9f6c6fa9ed69fa7dc29595c0f3bda077bf03c117326`。独立验证代码从 A、B 做整数计算，对照 C，抽取并比对两轮命令、状态和实际握手计数。独立核验与主入口的五份结果相符。[零 epoch 对照](arm-zero.json)保留单独测试的两个返回值及复核日志摘要，不在 14 份基本运行内。Icarus 的组合逻辑常数位选告警表示将全部相关位纳入敏感列表，另有部分模块未显式给出时间单位的告警。未作 lint 清零或静态时序签署。

[合并收据](evidence.json) SHA-256 `2d16fe4e7b4e7bea87a91222479e824e7798026a9180e3fd7bde2d3101132320`，包含工作区逐文件摘要、最终运行的每片指令、T 状态、平台侧带、计时及原始日志 SHA。`artifacts/local/MAI-v2-J2-71631c9/J2-71631c9-offline-evidence.zip` SHA-256 `89f09f0a2756c107c643664ffc832df614df8a817fffdb1e94b8e0a2b71b8ccf`，14 份运行记录、219 个文本项。保留在本地，未加入语音、模型、原始张量、可执行程序或镜像。`tests/mai_j2_fenced/bind_evidence.py` 默认只读校验这套留存目录。新跑请选新名称，旧目录不可覆盖。

```powershell
D:/Python/python.exe -I -B scripts/verification/run_mai_j2.py --out build/j2-verify/compat02
D:/Python/python.exe -I -B scripts/verification/run_mai_j2_fenced.py --out build/j2-verify/final-guard
D:/Python/python.exe -I -B scripts/verification/run_mai_j2_link.py --out build/j2-verify/final-orders --cases out ffn3 seam
D:/Python/python.exe -I -B scripts/verification/run_mai_j2_link.py --out build/j2-verify/final-split --cases split_all last_hp2
D:/Python/python.exe -I -B tests/mai_j2_fenced/arm_differential.py --out build/j2-verify/arm-zero
D:/Python/python.exe -I -B tests/mai_j2_fenced/cpu_receipts.py
D:/Python/python.exe -I -B tests/mai_j2_fenced/bind_evidence.py
D:/Python/python.exe -I -B tests/mai_j2_fenced/independent_audit.py
```

- 独立分工为 GPT-6 Luna High 实现控制与兼容封装，另一名 Luna High 编写独立判据和 DDR 评分台架并运行入口。主控负责总线观察、集成、校正停机计数、定向引脚测试、工蜂联跑和证据绑定。Sol 6.2 High 复核接口与失联反例，Sol 6.2 Medium 主管复核后交 GPT-6.3 Astra Max 做规格及架构裁定。独立判据版与提交版的顶层测试台只有 19 处 CRLF 和一个空白行尾差异。旧版来自 `j2g-independent`，另有 `j2g-bound` 复跑，最终版 `final-guard` 的完整轨迹一致。XSim 2025.2，Icarus 保护探针，均为同钟域。
- 开发期的临时编译曾混入仅用于向量的任务，已将复用区间限定到 reset_and_arm。运行中判据摘要有变化的试跑被拒收，未纳入 14 份记录。一次辅助收据试跑误将摘要写到 `D:/reports/J2/20261214-platform-guard`，另一次验证临时目录误设在原工作树 `build/j2g-tmp`。摘要已删除，核实六个目录为本轮同时新建、无其他内容后逐层非递归清除。摘要写入前没有目标文件清单，创建时间与目录结构支持属于本轮新建。未改动主工作树的源码和用户变更。收据脚本现要求从本仓指定文件运行，已有结果逐字节复核，不覆盖。
- 离线侧带为驱动集成条件。生产仍缺可信侧带采集、身份链与独占池、持久 epoch 和 floor、真实 GP0 受限时响应与迟到写封锁、独立停钟保护、HP0/HP2 至 DDR 全链隔离、真实 CPU 可见性、GIC 屏蔽和回调同步、DMA cache 所有权交还。#27 的异步 FIFO 复位和 CDC 风险仍未关闭。既有音频 CDC 和 I/O 问题亦无新增证据。本轮未改远端 Issue。未测 Linux 驱动实机、错误恢复后持久性、取消竞态、确认回包丢失和同一 B 驻留复用。
- 下一步在 J2 内确认零代错误顺序，选定可独立撤销的访问守卫与内存见证来源，再核对旧响应落入下一笔同 ID 窗口、故障跨最终交接边界和回调晚到。现有可见性应答只来自模拟存储，不能按生产身份探测设备。硬件部署和实测需另行放行。
