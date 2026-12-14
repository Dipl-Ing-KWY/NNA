# J2 首个离线 RTL 切片 · 2026-12-14

**交付范围为单时钟 RTL 仿真，供联合评审。** 已从 AXI-Lite 实际写入描述符，经原 PD-03 动态 GEMM/GEMV、HP0 和 HP2 共享 DDR 模型、HP0 行主序写回，直到带标签的终态、IRQ 与匹配 ACK。独立运行和复跑的 13 个物理分片、3 类总线错误、18 个完整描述符、13 组定向探针结果一致。保持 `deployable=false`，未启动 J3/J4，最终验收归用户。

- 用户在 2026-12-14 16:59（Europe/Berlin）通过 Komma 批准冻结 J1 并启动离线 J2。[冻结记录](freeze.json)固定版本 MAI v2 2.0.0-j1.3 + E1 和本地父提交 `c1ca43ffdb18b22a1b57797d225c7460b0be5e5b`。四项摘要和 binding.json 均匹配。原 ZIP 的 489 个成员逐一与工作副本比对。
- 源码提交为 `b365db54d07f378284d6844de90646241f02bc2d`，树为 `82d49452ae66977dd9a23649f5a3aa9a27b89147`。本机按 Git 检出规则还原的 23 个运行输入均与仿真摘要逐字节一致。只在 D 盘隔离副本操作，原工程、J1、蜂巢、W3-P1、WR4.5、板级构建及默认后端未改。未推送或合并。
- 蜂巢从[设备说明](device-profile.json)与[接口规格](../../../docs/spec/implementation/MAI_V2_J2_RTL.md)进入。寄存器、尺寸、操作码、错误码和测试向量继续取自[唯一 schema](../../../contracts/mai_v2_j13/schema.json)、[C 头](../../../contracts/mai_v2_j13/generated/mai_v2.h)、[SV 包](../../../contracts/mai_v2_j13/generated/mai_v2_pkg.sv)及 [E1](../../J1/20261214-j13-errata/MAI-v2-J1.3-E1.md)。`BUILD_ID=0x4a320001` 仅限仿真，无生产物理地址、兼容串、IRQ 号和允许名单。
- GPT-6.3 Astra Max 审定规格和首错边界。GPT-6.2 Sol Medium 复核实施范围与验证门槛，主线程负责实际分派、数据通路、集成及交叉复跑。两名 GPT-6 Luna High 分别实现控制面和独立验证。GPT-6.2 Sol High 审查首错时序、握手、复位与隔离，并复核修正。独立验证者先建[判据](../../../tests/mai_j2/criteria.md)，单独编写宽整数参考和共享 DDR 台架并运行完整入口。主线程追加的 Icarus 定向探针单独计数。

## 本次实测范围

[独立运行结果](run.json)记录完整命令、逐例回执和源文件摘要。[原始证据索引](evidence.json)绑定两次输出及回归。下表均为 XSim 2025.2 行为仿真。每行从写入本代描述符前开始计数，到读取匹配 ACK 后的 READY 为止，包含测试台架的等待、反压、错标签试验、寄存器复查和 ACK。AR 为读突发笔数，B 为成功写响应数，均按本代增量。台架对两条读通路分别插入确定性等待，AW/W 各有独立反压并延迟 B。10 ns 只是激励周期，不能折算成实际 Linux 调用延迟、板级吞吐或时序余量。

| 代号 | 冻结样例 | OP | M × K × N | HP0 读字节 | HP2 读字节 | C 写字节 | 两路 AR | 写响应 | 仿真周期 |
| ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | min | GEMV | 1 × 1 × 1 | 8 | 16 | 8 | 1 / 1 | 1 | 326 |
| 2 | one_mm | GEMM | 1 × 9 × 17 | 16 | 288 | 72 | 1 / 3 | 9 | 448 |
| 3 | one_mv | GEMV | 1 × 9 × 17 | 16 | 288 | 72 | 1 / 3 | 9 | 447 |
| 4 | m02 | GEMM | 2 × 7 × 3 | 16 | 112 | 32 | 1 / 2 | 4 | 396 |
| 5 | m15 | GEMM | 15 × 15 × 15 | 240 | 240 | 960 | 2 / 3 | 120 | 1420 |
| 6 | m16 | GEMM | 16 × 16 × 16 | 256 | 256 | 1024 | 2 / 3 | 128 | 1494 |
| 7 | m17 | GEMM | 17 × 33 × 17 | 1192 | 544 | 1224 | 10 / 6 | 153 | 1886 |
| 8 | m31 | GEMM | 31 × 41 × 191 | 5264 | 4096 | 23808 | 42 / 34 | 2976 | 25756 |
| 9 | m32 | GEMM | 32 × 1 × 2 | 256 | 16 | 256 | 2 / 1 | 32 | 678 |
| 10 | p2 | GEMM | 32 × 640 × 192 | 81920 | 61440 | 24576 | 640 / 510 | 3072 | 48240 |
| 11 | p1 | GEMM | 32 × 2432 × 192 | 311296 | 233472 | 24576 | 2432 / 1938 | 3072 | 131382 |
| 12 | seam | GEMV | 1 × 2432 × 17 | 41344 | 38912 | 72 | 323 / 323 | 9 | 16955 |
| 13 | seam | GEMV | 1 × 1 × 17 | 8 | 32 | 72 | 1 / 1 | 9 | 395 |

13 个分片合计读取 781,544 字节，写回 76,752 字节。所有 19,118 个物理 INT32 元素及 280 个填充字节均逐字节匹配。p2 与 p1 分别使用历史 FFN3、OUT 输入，映射见[原参考入口](../../../scripts/verification/run_m8_prefill_decode.py)。这些名字只标记测试数据。

- **计算覆盖**包括 M 为 1、2、15、16、17、31、32 的请求，以及 K、N 和 Za 的上下界。单行 GEMM 与 GEMV 结果一致。A 按无符号字节减 Za，B 使用有符号 Bpanel-v1。seam 两个真实 RTL 输出片由台架私有 INT64 归并并检查全部 17 列，列 0、15、16 为 40,778,627、−1,280、892。PL 每次只处理物理描述符。
- **地址与退休**检查将 B 起始地址设为 `0x30fc0`，首条纹离 4 KiB 页边界仅 64 字节。逐突发核对 HP0、HP2 的地址、路由、页边界与长度。分别校验 W0 命令和状态数量、每路实读字节、C 写入唯一性、对齐、行尾填零、两侧保护区与最终 B。B 早于 AW 返回时等待原地址握手，期间发生故障的快照仍为零退休。
- **控制与隔离**检查覆盖 ID、ABI、CAPS、8 个哈希字、16 个 LIMIT、HWM、终态标签和错误阶段。可见性证明延迟、错键或长期拉高不能提前成功。错 ACK 不清除 IRQ，匹配 ACK 后返回 READY。RD0、RD2、WRITE 注错分别得到错误 14、15、16 和 QUARANTINED。三次故障台架整套复位时递增 epoch，传入前一代上界，未验证平台持久化。
- **Icarus 额外探针**回放 18 条可形成完整 D 的冻结描述符，4 条接受到正确发出 AR 为止，14 条按预期拒绝。63 字节短记录和用户句柄样例仅由解析器层检验。13 组定向检查覆盖缺证明、非法访问使暂存失效、半写并发读、错误 ID/LAST、同拍首错、跨错误持有 AR/AW/W、旧应答、共同复位及跨终态半写。Icarus 提示部分模块无显式时间单位，且对 always_* 常量选择按全位敏感处理。没有运行专门的组合环 lint、形式验证或 CDC 工具。
- **原 PD 错误出口滞后一拍**。仅关闭 J2 的 `EARLY_FAULT` 即可在 PD 报错与仍有余量的 RLAST 同拍时复现错误续发 AR。启用后保留已有 AR，计入该拍并冻结 HP2 的 128 字节，随后迟到错误不改写 CORE。此处在验证环境强制 PD 的 `core_error`，证明范围从 PD 已判定的 `fail_now` 起。核内部原始 `bad_input` 的更早一拍没有同样保证。旧入口默认关闭该参数，单路 edges 12/12、P1 双路 smoke 13/13 通过，日志中的 early 指旧 OVERLAP_A。
- **回放审计**只使用修正了字节统计和台架初始 floor 作用域的版本。源文件、向量、用例顺序、分片、计算结果和时序记录一致。[11 项反向检查](audit.txt)均拒绝损坏的结果，包含漏片、重复片、分路字节错、代号回退、漏故障以及把 40,778,627 改成 40,778,628。
- [冻结包冷读](frozen-consumers.json)通过 C/SV 消费端、17 个逻辑算例、134 个参考片、32 个控制样例、22 条物理轨迹、37 条逻辑请求轨迹。[E1 表](e1.txt)与原 20 行裁决逐字节一致。完整参考包的数量不能作为 RTL 覆盖。

## 复现及交接

在 `D:/Github_Project/NNA-J2` 执行。下面保留实际运行目录名，复跑须换用新目录，审计命令指向对应的两份结果。完整入口默认包含 Icarus 定向台架、XSim 独立台架和输入稳定性检查。旧入口使用自带 NumPy 的 D 盘解释器。

```powershell
D:/Python/python.exe -I -B scripts/verification/run_mai_j2.py --pins-only
D:/Python/python.exe -I -B scripts/verification/run_mai_j2.py --out build/j2-verify/luna-final-04
D:/Python/python.exe -I -B scripts/verification/run_mai_j2.py --out build/j2-verify/j2-bound-03
D:/Python/python.exe -I -B tests/mai_j2/audit_run.py build/j2-verify/luna-final-04 build/j2-verify/j2-bound-03
D:/anaconda3/python.exe -B scripts/verification/run_m8_pd_hp.py --config single --suite edges --out build/pd03/j2-single-edges
D:/anaconda3/python.exe -B scripts/verification/run_m8_pd_hp.py --config p1 --suite smoke --out build/pd03/j2-p1-smoke
D:/Python/python.exe -I -B tests/mai_v2_j13/cold_read.py --zip artifacts/local/MAI-v2-J1-6e51f022/MAI-v2-2.0.0-j1.3-6e51f022.zip --sha256 6b3ab0fbd9c9feed673ddfb4d514321b452eabffc9cbcbc531c16848f6cfac4e --schema 6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e --manifest cad54c7c6846bb4b4d61e3232734ee6c09dad45e8572e0fd4390528c4147f016
D:/Python/python.exe -I -B reports/J1/20261214-j13-errata/check_handoff.py
```

[本地证据 ZIP](../../../artifacts/local/MAI-v2-J2-b365db54/J2-offline-evidence.zip)含 157 个成员。SHA-256 为 `a79494393cebd0f624dbdd3ccf66ecc5eed6e0eac877415d31caacc70cc62d7a`。其中有两份原始日志、输入及向量、旧 PD 回归、关闭 EARLY_FAULT 的反例与逐文件清单。原 J1 ZIP 独立保留，四项 SHA-256 及 binding.json 摘要见 [freeze.json](freeze.json)。

## 仍待解决

1. **J2 后续**，补齐其余物理分片、多种合法背压与首错竞争、流内断言和覆盖统计。当前只接入单槽、每读口一笔在途、单拍 C 写的参考结构。仍缺生产 GP0 映射及响应上界、真实 HP0/HP2 地址翻译和池授权、复位与迟到事务隔离、真实可见性证明源和跨钟握手方案。HP2 复位风险 #27 不因本轮共同复位仿真而关闭。
2. **软件边界**，ARM 使用外部 `arm_proven`，可见性使用带标签的台架回执。可信启动、持久 epoch 和 generation、外部截止时间、GP0 和双 HP 下游围堵、GIC 同步及 DMA 缓存归还均未实证。即使 T 成功，软件也必须完成相应证明后才可发布 TILE_CPU_READY。CONFIRM_HANDOFF 属 Linux 语义。DMA 退休或隔离不明时保留风险页，拒绝新作业，不能据超时、idle 或局部复位回收。
3. **后续阶段**，未更改蜂巢或内核，未启动 VM、硬件服务、综合、布线、位流构建或板测。未运行 ASR/TTS 或重测 CPU。生产时钟、CDC、资源、时序、实际 DDR/IRQ 和端到端性能待后续授权。未发现需要改写冻结契约的冲突。
