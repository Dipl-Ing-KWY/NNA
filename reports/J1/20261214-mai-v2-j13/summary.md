# MAI v2 J1.3 候选交付记录

2026-12-14 · 基线 `79e33d2d05c1956fb5d36f802d020742c3aed700` · `J1_CANDIDATE` · `deployable=false`

**已实现单片交付与整单发布的候选契约，并在离线模型里回放。** M=33、K=2433、N=193 时，八片全部成功只发布一份结果。若最后一片已受理并发生 HP2 故障，可信工蜂已读的七片全部作废，模型调用者取得零份结果，受影响的物理资源保持隔离。

[蜂巢冷读步骤](../../../contracts/mai_v2_j13/README.md) · [J1.3 唯一机器源](../../../contracts/mai_v2_j13/schema.json) · [清单](../../../contracts/mai_v2_j13/manifest.json) · [前版评审意见](../20261214-mai-v2-candidate/j13-review.md)

| 交接对象 | SHA-256 |
| --- | --- |
| schema | `6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e` |
| manifest | `cad54c7c6846bb4b4d61e3232734ee6c09dad45e8572e0fd4390528c4147f016` |
| ZIP | `6b3ab0fbd9c9feed673ddfb4d514321b452eabffc9cbcbc531c16848f6cfac4e` |

归档位于 `artifacts/local/MAI-v2-J1-6e51f022/MAI-v2-2.0.0-j1.3-6e51f022.zip`，共 1,254,557 字节。ZIP 包含 489 个机器文件。[对照记录](bundle.json)和[冷读回执](cold-read.json)给出文件数和内容摘要。从[工作树](archive.txt)和[新目录](rebuild.txt)独立打包后字节完全一致。将三项期望摘要分别换成全零，冷读入口逐项拒绝。从开启 Windows 自动换行转换的 [Git 暂存导出](checkout.json)再次逐文件核对、执行两版生成入口、重建 ZIP 并运行冷读和负测。归档哈希复现环境为 Python 3.12.3 和 zlib 1.3.1。

## 独立验证覆盖

| 检查 | 结果 | 适用范围 |
| --- | --- | --- |
| [判据](../../../tests/mai_v2_j13/criteria.md)与[独立宽整数验证](independent.txt) | 17 个逻辑算例，134 片。15 个成功，正负两例预期溢出，均无最终 C | 逐字节复算输入、面板、零尾、各片和最终结果。原 FFN3、OUT 另核 P7 摘要 |
| [篡改测试](independent.txt) | 10 类预期拒绝，包括刷新清单后的 FP32 舍入、Bpanel 错位和 OP 错误 | 独立程序校验内容，不根据生成器的计算结果判定数值 |
| [C/SV 消费端](consumers.json) | GCC 编译执行 C，Icarus 和 vvp 编译执行 SV，读取同一份描述符并返回新摘要 | 验证常量和字节解析。未实现生产寄存器 |
| [软件协议模型](protocol.json) | 32 条控制样例、22 条物理轨迹、37 条逻辑请求匹配，未发生自动重新提交 | 16 条发布、7 条取消、8 条隔离、3 条失败、2 条最终溢出、1 条保留 UNREAD。失败和隔离均为预期结果 |
| [定向缺证检查](integrity.json) | 逐一拿掉计算、两路读、写、终态、ACK、IRQ 同步、CPU 同步共 8 项，均不交付。另查过早 ACK、水位耗尽及读取和回执冲突 | 证据事件由测试注入，未验证实际设备、总线、内核或并发调度 |

### 交付账目

`ready` 计入首次 TILE_CPU_READY。`consumed` 计入单次消费生效，回执尚未查明时，工蜂仍不能推进。`merged` 计入工蜂私有归并，`published` 计入模型可读的完整 C。下列数字直接来自 [protocol.json](protocol.json) 的各个请求。

| 请求 | ready | consumed | merged | published | 处置 |
| --- | ---: | ---: | ---: | ---: | --- |
| `split_all`、`split_tail` 各自运行 | 8 | 8 | 8 | 1 | 全 GEMM 和后四片 GEMV 的结果逐字节一致 |
| `last_hp2` | 7 | 7 | 7 | 0 | 第八片出错，隔离 |
| `partial_abort` | 1 | 1 | 1 | 0 | 后继块明确被拒，终止整单 |
| `prefix_cancel` | 29 | 29 | 29 | 1 | 部分和 2,222,653,440，最终 2,143,893,120 |
| `pos_over`、`neg_over` 各自运行 | 28 | 28 | 28 | 0 | 最终越界，无须隔离已安全交还的页 |
| `seam` | 2 | 2 | 2 | 1 | 两片精确归并 |
| `reader_pinned` | 1 | 1 | 1 | 1 | 第二次读引用释放后才允许消费 |
| `lost_record` | 1 | 1 | 0 | 0 | 消费已生效但记录丢失，保留资源并隔离 |
| `cancel_posted` | 1 | 0 | 0 | 0 | 门铃已发，确认接纳后完成同步并安全丢弃一次 |
| `cancel_rejected` / `cancel_unknown` | 0 | 0 | 0 | 0 | 明确拒绝则结束，不确定则隔离 |
| `wait_resume` / `deadline_tie` | 1 / 0 | 1 / 0 | 1 / 0 | 1 / 0 | 调用方等待到期可查询原单，设备期限同刻竞争则隔离 |

协议模型初版在消费回执不明时拒绝提交，却允许重绑或复用 B。Sol High 只读复现后，已把重绑、复用和关闭纳入同一限制，并验证原 C 查询确认后可以继续。另测读引用未退出时拒绝重复读、消费、丢弃、重绑、复用、关闭和提交，正常关闭后拒绝旧句柄。Sol High 对修正版独立复跑，整包结果与归档一致。这里采用串行事件和读者占用标记，未启动真实的多线程内核调用。

### 跨 K、跨面板精度

[seam](../../../contracts/mai_v2_j13/golden/seam/c.i32le) 是本版第 17 例。M=1、K=2433、N=17、Za=131，分 2432+1。第 0、15、16 列两片依次为 `[40778625, -1289, 903]` 与 `[2, 9, -11]`，合计 `[40778627, -1280, 892]`，其余列为 0。九份输入输出文件均与原提案一致。紧凑 C 为 68 字节，SHA-256 `c9154c969d389810c17aedcba2012c5173b0a490967cb286724e5a4576d221a3`。FP32 会把首片和最终首元素分别变为 40,778,624 和 40,778,628，两个变体均被拒绝。

## 旧包未改的证据

- [原提交和文件对照](integrity.json)记录 J1.2 的 Git 子树 `10dbeae2395c0aa98e73e6bd75c7a8ac3ee2aef5`。原始 480 个机器文件与原 ZIP 逐字节相同，蜂巢此前列出的 22 条摘要仍全部匹配。新包沿用的 474 个二进制载荷也与原版一致。
- J1.2 schema `0d9af9717a1dda8f95576d53a1ab289d64a137c766fa86fb0d516dbf79fcd4be`，manifest `88eb88a582cc4f36f4dbef8b4298e61591f2a9cec66c036f238a7187cb9a1331`，ZIP `a44c269b91a71cd6d5b0d5899c1f54f746e7d769e648ee50c9bdde47b39f1c94`。复查本次提交时运行 `git diff --exit-code 79e33d2 HEAD -- contracts/mai_v2 tests/mai_v2 scripts/model_preparation/generate_mai_v2.py scripts/model_preparation/mai_golden.py reports/J1/20261214-mai-v2-candidate`，预期退出 0。
- 原 80 个寄存器、常量表、USER/D 字段及 64 字节记录布局保持一致。生命周期和回执语义已变更，双方必须使用新的完整摘要。复用代码限原生成器的通用函数、原算术用例、控制解析辅助和编译入口。
- 实现者的[局部检查](arithmetic-unit.txt)后只将新 Golden 扩展文件末行 CRLF 统一为 LF，前后源摘要见 [integrity.json](integrity.json)。独立验证首份日志误录上一轮开发基线，已另起日志按实际 `79e33d2` 重跑。正式证据只引用最终候选与最终脚本的运行结果。独立原始日志 SHA-256 为 `b01e15127339fbf87e6696946075d75cf5baa0934fba5bdbda0c59c524bdbca7`，入库副本换行统一为 LF。

## 评审和未验证事项

GPT-6.3 Astra Max 裁定架构边界，GPT-6.2 Sol Medium 给出主管分工与入口复用方案。主线程调度、集成 schema、生成入口、协议事件模型及冷读入口。两名 Luna High 分别负责新增 Golden 和独立整数、格式及负测。GPT-6.2 Sol High 复核高风险约束，并重查上述修正。

**仍需蜂巢冷读并答复**可信执行域与 FD 隔离、控制传输与消费记录保存期、B 槽预算、平台账本与重启前保留机制。独立窗口、build 身份、AXI-Lite 半写及未回 B 的复位竞争、GP0 上界、实测时钟、HP0/HP2 至 DDR 全链路授权与退休、IRQ 和缓存同步均无新增硬件证明。既有 HP2 复位风险 [#27](https://github.com/Dipl-Ing-KWY/NNA/issues/27) 和音频 CDC/I/O 缺口仍在。

本轮没有修改 PL 生产 RTL、驱动、设备树、Bee 或原工作树。未上板、未启动 VM、未跑新综合布线、ASR 或 CPU 基准，未推送或合并。没有把 W3D1 诊断结果用于本轮硬件放行。J2 仍需双方对齐和用户验收 J1。
