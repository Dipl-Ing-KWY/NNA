# W3D1 r02 · 缩短作业内的 EMIO 等待

本目录冻结了本次实测的独立 Cortex-A9 诊断程序。保留 [PSMODES 旧版](../psmodes/README.md)作为长等待对照和回退。原 r02 矩阵核心、双 HP、寄存器、EMIO 帧格式及 IRQ63 均未改动。只使用固定 M=32 的 FFN3、OUT，见[规格](contract.txt)、[独立判据](verify/criteria.md)与[实测及边界](../../../../../../reports/P7-003/20261213-w3d-psgap/summary.md)。

## 变化

- [main.c](main.c) 的 `frame_gap` 在 `job_active` 期间使用 700 GT tick。两次计数器标定访问共四帧，按原先 `w3_gap` 执行。其余作业外帧使用 350,000 tick。选择 700 是本次约 2.10 µs 的试验值，未确定最小可靠间隔。接收域没有提供归零确认。
- 保持单帧在途。DATA 归零、屏障和读回后计时，序号按 255 到 1 回绕。低 16 位和操作码 0x7f 对应的高 16 位仍逐帧请求，同一个序号的两次稳定应答和操作码均须匹配。作业内先读身份和状态再写描述符。START、ACK 各一次，EOI 使用原 IAR 令牌。
- FULL 保留 73 次操作、146 帧，以及初检、反码填充复核、ACK 前和 EOI 后四次全量校验。空隙内按 256 个字分块，`scan_finish` 负责余下部分。LIGHT 的 64 次操作、128 帧内保留两次各 108 个字的抽查。FAST 的 50 次操作、100 帧内不扫内存。两种精简模式在调用之外保留反码预填复核和两项之间的 FFN3 全量检查。所有模式均保留程序首尾与主机回读全量检查。
- 使用独立地址，RX `0x09400000`、RW `0x09420000`、报告 `0x09440000`，报告与中断状态标识为 `0x35514749`。选择字仍为报告第 448–450 字的魔数、模式及反码。模式仅在本组运行前设置，组内保持不变。入口拒绝非法选择，失败即停，不重试。现有长等待程序仍在 `0x09300000`，须在单独核对状态后才能重新运行。

| 位置，按 32 位字计 | 含义 |
|---|---|
| 报告 423、424 | 所有 GT 定时帧的最小等待与总帧数 |
| 报告 458–463 | GAP1 标识、作业内及作业外下限、作业外最小观测、作业内帧数、作业外帧数 |
| 作业基址 160、288 | FFN3、OUT |
| 作业偏移 44、46、48、57 | 作业检查开始、描述符开始、START 写入前、调用结束 |
| 作业偏移 64、65 | 等待累计和其中的扫描时间，单位 GT tick |
| 作业偏移 69、70、72、73 | 两阶段实际检查字数、该项最小等待和下限 |

## 仅离线复现

在 D 盘隔离项目根目录执行。使用本机 Python、`build/w3-matrix/emulator` 中的 Unicorn、Xilinx ARM GCC 和 Vivado 2025.2 XSim。以下脚本不访问硬件，不执行归档中的程序。构建脚本只从 [inputs.json](inputs.json) 锁定的本地 PSMODES 或 PSBATCH 包读取九个夹具，也可用 `--fixtures` 指定文件。每次创建新的 `build/pg-*`。

```powershell
$src = 'tests/dma/board/w3_standalone/diag/psgap'
D:/Python/python.exe -I -B "$src/reproduce.py" --part core
D:/Python/python.exe -I -B "$src/reproduce.py" --part independent
```

两种入口均重建 ELF、校验三个加载段及模式输入。`core` 运行 ARM 行为台架、XSim 矩阵回放和主机回执检查。`independent` 使用另一个基于真实 ELF 的 Unicorn 台架。仅复现构建可用 `--part build`。模拟时钟和 IRQ 注入只用于功能验证。

## 从两份实板归档复算

```powershell
$src = 'tests/dma/board/w3_standalone/diag/psgap'
$old = 'artifacts/local/W3D1-PSMODES-BOARD-9d3dcf4b/W3D1-PSMODES-BOARD-9d3dcf4b.zip'
$new = 'artifacts/local/W3D1-PSGAP-94d04f23/W3D1-PSGAP-94d04f23.zip'
$sha = 'ee3684af71917c882b32cc67495ccd1b4f68fdd4e8be5ef1175b9d03162b655f'
D:/Python/python.exe -I -B "$src/compare.py" $old $new $sha build/psgap-replay
D:/Python/python.exe -I -B "$src/mutations.py" $old $new $sha
```

[compare.py](compare.py) 同时检查两份 ZIP、清单、会话与旧停点绑定、软件镜像、模式选择、轨迹、GT、IRQ、操作数、保护区和输出。使用 [PSMODES 点积参考](../psmodes/verify/replay_board.py)独立计算每个 INT32 输出，导出逐项与逐组 CSV、原始证据摘要和中位数。[mutations.py](mutations.py) 在内存中更新副本及清单，核对破坏语义的输入能否被拒绝。

原始 JTAG 入口和限定的一次性授权只用于追溯本机证据。上一会话的 CPU0 停点已改变。禁止以旧停点或模拟结果替代后续实机核对。没有修改正式硬件后端。
