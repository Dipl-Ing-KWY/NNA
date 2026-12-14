# J1 联合接口候选与现有硬件核查

2026-12-14 · NNA · `2.0.0-j1.2` · `deployable=false` · 仅供双方评审

**PD-03 动态计算目前不能直接接入生产 MMIO、DMA、DDR 和 IRQ。** 它验证了双路读和可变形状计算。板级 W3-P1 接的是固定几何引擎。两者之间还缺动态写回、作业身份、完成与隔离机制，Linux 也没有能启用这套接口的证据。本轮只交 J1 候选，保留原有硬件、驱动和 CPU 路径。

**联合评审发现一处冻结阻断。** 蜂巢计算库需要逐片消费，但 J1.2 把未读状态与整单发布放在一起，可能让首片阻塞下一片。建议将单片交付给原租约的可信执行者，模型端只接收完整逻辑结果。详见[对蜂巢 r0.1 的逐项回复及十组拟议判据](j13-review.md)。双方同版评审记录列出的 22 项 NNA 文件均[逐字节匹配](peer-comparison.json)。

[双方评审入口及复现命令](../../../contracts/mai_v2/README.md) · [唯一 schema](../../../contracts/mai_v2/schema.json) · [交付清单](../../../contracts/mai_v2/manifest.json) · [基线及逐文件 SHA-256](baselines.json)

| 审阅对象 | SHA-256 |
| --- | --- |
| 共同 schema | `0d9af9717a1dda8f95576d53a1ab289d64a137c766fa86fb0d516dbf79fcd4be` |
| 机器文件清单 | `88eb88a582cc4f36f4dbef8b4298e61591f2a9cec66c036f238a7187cb9a1331` |
| 本地 ZIP，1,245,326 字节 | `a44c269b91a71cd6d5b0d5899c1f54f746e7d769e648ee50c9bdde47b39f1c94` |

NNA 的 `develop` 和本地所见 `origin/develop` 同为 `bd2334bb37870d9af237bbb138f402863557ffc2`。本轮在 `D:\Github_Project\NNA-J1` 从该提交分离工作树。ZIP 相对路径为 `artifacts/local/MAI-v2-J1-0d9af971/MAI-v2-2.0.0-j1.2-0d9af971.zip`。未改原工作树、NNA-PD 或 Bienenstock，未启动 VM、访问板卡或更新远端。未冻结接口、签收交付或进入 J2。

## 现有证据的适用范围

| 对象 | 可复核事实 | 距离生产接口的缺口 |
| --- | --- | --- |
| [PD-03 动态入口](../../../pl/rtl/integration/m8_pd_hp_top.sv) · [原仿真](../../P4-001/20261212-pd03/summary.md) | `cmd_mode`、M/K/N/Za、A/B 地址和双路 64 位读响应。mode 2 要求 M=1，mode 1 接 M=2–32。C 是局部 ready/valid 流。`irq=done\|\|error` | 没有 C 地址、动态 S2MM、通用 MMIO 或带标签终态。不能将局部 done 解释为 DDR 完成。故障后局部隔离还可能撤销私有流，不能直接当作对外 AXI 的 VALID 保持保证 |
| [输出协议](../../../docs/spec/implementation/M8_PREFILL_DECODE_V01.md) · [原写回](../../../pl/rtl/dataflow/matrix_private_c_writer.sv) | 原型按 panel、tile、行、列输出。奇数尾列 `KEEP=0x0f`，W0 无 DRE | 每块内按行重排、末拍补零、按 4 KiB 分段、按实际地址与角色核对覆盖。最后一拍、最后一条命令或状态计数均不足以独立证明写回结束 |
| [实际顶层](../../../pl/rtl/integration/navigator_audio_mic_top.v) · [旧寄存器](../../../pl/rtl/integration/matrix_w0_mmio.sv) · [W3-P1 R03](../../P7-003/20261212-w3-p1/summary.md) | `9eddeb9` 记录的工程用固定 NODE 1/2 和固定字节跨度，已有 64 位 generation。旧窗口 `0x43c40000`。仿真身份 `4d4a5631/f6060003/f6064301/1`。原 10 ns 约束，布线 WNS +0.113 ns、WHS +0.054 ns | 没有 MAI2 身份、能力发现和新快照协议。旧地址、ID、时序及位流只适用于原工程。不得沿用 NODE 到新协议 |
| [W3D1 r02 诊断记录](../../P7-003/20261213-w3d-psgap/summary.md) · [历史故障仿真](../../P7-003/20261213-w3d-matrix/summary.md) | 旧裸机 EMIO 固定投影 9 组共 18 项，IRQ63，110,592 个 INT32 相符。按 U18 标称参考换算中位 99.99172 MHz。CROSS 有跨通道多接收一条命令的窗口，STALL 超时后仍可有在途读 | 不能据此签署 Linux、GP0 访问上界、动态 GEMV、真实生产频率或超时回收能力。历史测频无外部绝对校准 |
| Bienenstock WR4.5 离线镜像 | `ports/zynq/matrix/` 的 ABI 1，用 u32 weight_id，驱动按 K 选旧 NODE。`build/wr4/05/image-01/report.md` 记录 `6.12.40-xilinx-bee-matrix1`、1 MiB 池、内建 `/dev/bee-matrix0`。既有 QEMU 查询成功，no-proof 下绑定、运行及写入均 ENODEV | 只读核对历史构建物。FIT SHA-256 为 `c209265114a521047620245f2de00801cc8b1eb54ed0f60c3040546222a0edac`。当前缺少动态协议、三类句柄和生产路径证据 |
| Bienenstock 现场历史记录 | `build/wr4/05/board-01/report.md` 用 `6.12.40-xilinx-bee-w3-observe1`，256 KiB 专属区、双核在线、矩阵设备未绑定，未提交 PL 作业 | 保留独立 ONNX 双核 CPU 对照。不能把不同内核、不同池、另一份模拟记录拼成一次硬件运行 |

Bienenstock 当时的 HEAD 为 `c9a818f1166bfc685a4acda3f2e95377e9a3d9d0`，WR4.5 矩阵目录在检查时为未跟踪文件，构建证据也在本地。以 [baselines.json](baselines.json) 的各自原始字节哈希识别，不把它们归入该提交。最大单片 A/B/C 分别为 77,824、466,944、24,576 字节，合计 569,344 字节，已超过 256 KiB。1 MiB 在容量上能容纳一套净数据，尚需核对缓存行、额外保留、别名、两端口授权与隔离。此计算不授予 DMA 使用权。

## 可执行检查和版本边界

| 层次 | 实际运行与结果 | 核验边界 |
| --- | --- | --- |
| 同源生成 | [工作树](generate.txt)、[新目录](rebuild.txt)、[从 Git 暂存内容导出](checkout.json)得到相同 ZIP。共 480 个机器文件，逐字节比对 | [C 头文件](../../../contracts/mai_v2/generated/mai_v2.h)和 [SV 包](../../../contracts/mai_v2/generated/mai_v2_pkg.sv)均从同一摘要生成。80 项寄存器为候选偏移 |
| 独立整数参考 | [先行判据](../../../tests/mai_v2/criteria.md) · [独立运行](independent.txt) · [解包后复核](verify-zip.txt)。16 个逻辑用例，132 个物理分片，14 个成功，正负两例预期溢出且无最终 C。7 类篡改均被拒绝 | 验证器独立重建输入、分块、Bpanel 和 INT32，检查 INT64 归并。两份原投影还核对已保存的 P7 输出哈希。未执行新 RTL |
| 控制记录和软件模型 | [输出](protocol.json)覆盖 32 个用户或描述符样例和 20 条轨迹，另检查 16 处漏写、跨 32 位进位、耗尽、缺少退休条件、迟到 IRQ、背压、故障、复位、重绑和复用 | 用户记录限单片，模拟地址和句柄。外部隔离事件由测试显式给入，无法证明物理排空。没有 ioctl、内核或总线实现 |
| C 和 SV 消费者 | [编译与执行](consumers.json)通过。GCC C99 和 Icarus/vvp 读取同一份 M=1、K=9、N=17 的 64 字节 GEMV 描述符，校验同一摘要。C 同时读用户记录 | A/B/C 用户长度为 9/288/68，DMA 为 16/288/72。只检查生成接口和样例 |
| 现有 RTL 回归 | XSim 2025.2 [PD-03](pd03.json) P1 smoke 13 例通过，含 M=1、K=640、N=192 的局部 done=8,394 拍。[W3-P1](w3-p1.json) 两投影 12,288 个 INT32 相符，OUT/FFN3 分别 75,133/24,930 拍，历史计数一致。[仿真原文摘录](legacy.txt) | 使用各自原生测试入口和行为响应器，计时起止不同。没有拿通用候选包驱动生产 RTL，也没有比较板上吞吐 |

算术覆盖 M=1/2/15/16/17/31/32、非整齐 K/N、Za 边界、负权重与两个固定历史投影。`split_all` 的 33×2433×193 产生 8 片。`prefix_cancel` 在 K 前 68,096 项的部分和为 2,222,653,440，最终为 2,143,893,120。提前截断、饱和或拒绝会丢失正确答案。离线 Golden 保留私有片数据供验证者比较，不授予应用读取中间结果的权限。

所有候选检查命令见[入口说明](../../../contracts/mai_v2/README.md)。工作树的独立首轮日志及两份 XSim 结果归档时统一为 LF，源字节摘要见 [baselines.json](baselines.json)。为保持两端核对过的原始字节，恢复并保留验证脚本与判据各自末行的 CRLF，以及 Golden 构建器末尾的空行。Git 对这三处有格式提示，已与蜂巢原始摘要逐项核对。按最终暂存快照重新执行的命令和源码摘要见 [checkout.json](checkout.json)。解包检查使用 `build/j1/from-zip`。后续复现请选空目录。

### 原 RTL 复现

旧 W3 runner 第一次因全新工作树缺少被忽略的 `build/pd03/board04/criteria.md` 停止。已从 NNA-PD 只读取回原文并核对 SHA-256，保留[原判据副本](w3-criteria.md)。下面在新的隔离副本中执行，不覆盖已有判据。两个 XSim 入口均未改动。

```powershell
$from = 'reports/J1/20261214-mai-v2-candidate/w3-criteria.md'
$to = 'build/pd03/board04/criteria.md'
$sha = 'b3659a3571d178a99fc5e3b821e8c0a05012fc3145a8d5aeca33fe50f226c0ff'
if ((Get-FileHash $from).Hash -ne $sha) { throw 'criteria digest' }
if (!(Test-Path $to)) {
    New-Item -ItemType Directory -Force build/pd03/board04 | Out-Null
    Copy-Item -LiteralPath $from -Destination $to
}
if ((Get-FileHash $to).Hash -ne $sha) { throw 'existing criteria differ' }
D:/anaconda3/python.exe -B scripts/verification/run_m8_pd_hp.py --config p1 --suite smoke --out build/pd03/j1-existing-smoke
if ($LASTEXITCODE) { throw 'PD simulation' }
D:/anaconda3/python.exe -B scripts/verification/run_matrix_w3_engine.py --config p1 --board-p1 --out build/pd03/j1-w3-r2
if ($LASTEXITCODE) { throw 'W3 simulation' }
```

## J1.3 待审差异

**J1.2 的机器文件、ZIP 和摘要保持原样。以下提案不计入 16 例。** `split_all` 共有 6,369 个最终元素，最大绝对值为 575,936，全部可由 FP32 精确往返。它不足以发现把分片或最终 INT32 转成浮点数的问题。

新增的[评审脚本](../../../tests/mai_v2/proposed_seam.py)独立于生成入口。运行 `D:/Python/python.exe -I -B tests/mai_v2/proposed_seam.py` 可得到[逐文件长度、哈希和数值](seam-proposal.json)。加 `--out` 指定一个新的包外空路径可重建九份二进制，现有样本在 `artifacts/local/J1-review-only/seam/`。[另一份独立整数复核](seam-independent.txt)得出相同的紧凑 C 摘要。

M=1、K=2433、N=17、Za=131。零基 A 仅末两项为 255、132。B 第 0 列依次为 −127、连续 2,430 个 −128、127、2。在 K 索引 0、2431、2432 上，第 15 列为 7、−3、9，第 16 列为 −5、2、−11。其余为 0。用 2432+1 强制跨 K，两个 16 列面板在最后一列处交界。

| 结果 | 第 0 列 | 第 15 列 | 第 16 列 | 第 0 列经 FP32 往返 |
| --- | ---: | ---: | ---: | ---: |
| 第一片 | 40,778,625 | −1,289 | 903 | 40,778,624 |
| 第二片 | 2 | 9 | −11 | 2 |
| INT64 归并后的最终 INT32 | 40,778,627 | −1,280 | 892 | 40,778,628 |

紧凑 C 为 68 字节，SHA-256 `c9154c969d389810c17aedcba2012c5173b0a490967cb286724e5a4576d221a3`。每片 DMA C 含 4 字节零尾。旧 CPU 工蜂的 FP32 外部接口不能承担通用整数位精确判据，仍保留其独立推理基准。蜂巢已提出在受信工蜂中归并。NNA 建议沿用单片 USER 和两层交付，仍需明确 FD、共享地址空间与执行者隔离，再决定是否纳入共同向量并重算版本摘要。

## 冻结前的决策与证据缺口

- [联合问题清单](../../../contracts/mai_v2/README.md#需要-bienenstock-和-nna-对齐的事项)优先确认受信归并边界和句柄兼容性。旧版必须保持自身身份校验。新入口缺少任一设备、映射、时钟、复位或 IRQ 证明时保持不可提交。
- AXI-Lite 同拍复位或终态与 AW/W 半接收、B 反压的精确响应、CONTROL_RC 及恢复次序待定。必须证明发出的 GP0 读写有完成上界且旧写不会在恢复后生效。缺少前提时连身份寄存器也不试读。
- 要证明逐段 HP0/HP2 无重复和遗漏、所有读返回与写响应退休、缓冲到 CPU 可见、无遗留 VALID 或下游写入、GIC 电平清除和回调同步。持久 epoch、generation 高水位和固定隔离页须有平台持有者。无证明则保留页、隔离作业、拒绝继续，禁止用 IDLE、复位或超时解除。
- [已有 #27](https://github.com/Dipl-Ing-KWY/NNA/issues/27) 涉及 HP2 异步复位至 FIFO RAM 写使能，旧工程 REQP-1839/1840 各达到 20 条报告上限。原音频 CDC 和 `aud_scl/aud_sda` 外部延时缺口仍在。本次没有清除上述风险，未新增远端登记。
- 生产动态 RTL、内核驱动、设备树、新综合与实现、CDC/复位验证、板上时钟、双 HP 真实带宽及端到端作业仍待后续授权。先做独立矩阵，再按阶段测量，未重跑 ASR、TTS 或 CPU 基准。

分工按项目并行上限分阶段进行。GPT-6.3 Astra Max 负责架构与规格裁定，GPT-6.2 Sol Medium 给出主管分工和证据边界，主线程调度、集成 schema、生成入口及协议检查。两名 Luna High 分别实现 Golden 及建立独立判据并验证。GPT-6.2 Sol High 已审查 J1.1 和 J1.2 的原子提交、IRQ、DMA 与复位隔离。评审结论限于候选可交双方核对，最终验收归用户。
