# W3D1 r02 由 CPU0 连续提交 FFN3 和 OUT 并测量分段时间

PSTIME v0.2 属于领航者 Zynq-7020 的易失裸机诊断。冻结基线为 [PSIRQ](../psirq/README.md) 提交 `2fd7fc5`，上电条件及记录见[三组实测](../../../../../../reports/P7-003/20261213-w3d-pstime/summary.md)。本目录提供离线回放与重建。现场专用入口、原始 DDR 数据和工具日志只保存在本机核验包内。现场入口已消耗，不能直接重放。

## 执行契约

- 复用已配置的 W3D1 r02，CPU0 在已知停点，CPU1 保持复位并供钟。系统模式、ARM 指令集、低向量，MMU、L1 和 PL310 关闭。只允许在独占裸机 DDR 上运行，不具备 Linux DMA 内存所有权。
- C1、C2 查线缆、上次会话和执行边界，逐项核对旧程序、数据、GIC、PL 身份、终态及测频。C3 在分离的 DDR 区装入并双读比对。首组写六块，后两组只重置可写区与报告的四块。C4 只在前次空闲与所有检查匹配后脉冲 PL 逻辑复位 bit 0，一组一次。C5 从向量表入口继续 CPU0 一次。C6 检查终态、A/B/C、保护区、旧程序、PL 计数及中断恢复，再允许进入下一组。任一步失败即停，主机不得补发 START、ACK、EOI 或读取 IAR。
- [链接脚本](irq.ld)将向量表设在 `0x09100000`，可写区从 `0x09120000` 开始，审计缓冲从 `0x09120018` 起占 8192 字节，报告从 `0x09140000` 起占 2048 字节。[启动代码](start.S)分配独立栈并在异常入口保存调用者寄存器。[构建](build.py)核验原始样本、装载边界及 ELF。不得把该程序当成 FSBL 或 Linux 应用。
- [主流程](main.c)先核 PS、PL、GT 和旧 DDR 内容。每项先读回反码预填，再写固定七字描述符，回读并核验。A 是带零点的 8 位激活，B 是每 16 列打包的有符号 INT8，C 为小端 INT32，采用[原矩阵契约](../../../../../../docs/spec/implementation/NAVIGATOR_W3_MATRIX_STANDALONE.md)。每个缓冲区前后各保留 4096 字节保护区。仅 FFN3 成功返回后可启动 OUT。
- [GIC 流程](gic.c)在两项 START 前均检查 pending=0、HPPIR=1023 并开放 IRQ，低帧写入前复查 enable、active、pending 和当前作业。入口保存寄存器后取 GT 样本，原始 IAR 只读一次，保留其值，屏蔽 IRQ 后返回主线。核验完成状态、计数和结果后才给 PL ACK，确认 READY 和源撤销后用原令牌 EOI，检查 active、pending、HPPIR，复查 DDR。两项均完成才恢复 GIC。提前中断拒绝覆盖提交前检查点，检查到实际 GPIO 写之间仍有指令窗口。
- 失败保留首个错误与阶段。有限轮询与主机超时只覆盖能继续执行的路径。访问不返回、时钟停滞、失联或 DMA 未静止时没有独立硬件兜底证明，不可据软件停点推断总线已空闲。

## 计时与判读

使用 [UG585 全局计时器控制寄存器](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-mpcore-Global_Timer_Control_Register)。只接受 0、1、8、9。必要时只置 bit 0，正常退出恢复原值，禁止改写计数、比较器或预分频。实板三组 CTRL 始终为 1。首尾高低高读最多尝试 8 次，要求整段短于低字一圈，内部差值按无符号 32 位计算。

先保留原始等待循环完成两次 op 34 快照，共四帧。按写前与同帧稳定应答的 GT 时刻夹住 PL 采样点，只有 GT/PL 比值范围在 3.30–3.37 内才启用计时等待。之后每帧先确认 DATA 为零，等待至少 350,000 GT 拍。每个 op 对应两个帧。U18 独立参考给出 FCLK 估算，GT/PL 比值用于换算 CPU0 时标。参考晶振精度未另行标定。

报告按 32 位字编号，`j=0/1` 依次为 FFN3、OUT。

| 字偏移 | 内容 |
|---|---|
| 0、1、5、6、7 | 魔数 0x32514749、状态、返回码、首错阶段、当前阶段 |
| 13–15、30–31 | 完成、START、ACK 次数，审计项数和地址 |
| 96+32j 起 | IRQ 次数、令牌、SPSR、CPSR、CPU、active、EOI 及前后状态，偏移 16、17 为 ISR 首样本和读 IAR 后样本 |
| 160+128j 起 | 作业报告，偏移 16–35 为计数，36–42 为描述符，43 为 EOI 后复核个数 |
| 作业内 44–47 | 进入、反码复核结束、描述符开始、IRQ 已开放 |
| 作业内 48–51 | START 低帧写前、低帧稳定应答、完整两帧结束、等待 IRQ 返回 |
| 作业内 52–57 | 状态合格、数据核完、ACK 前、READY、EOI 复核完、最终数据复核完 |
| 416–426、428–433 | GT 控制三态、首尾高低字、最短间隔、计时帧数、校准样本数、退出码，两组三元快照 |

[回放程序](replay.py)对每项按 `sum((A-Za)*B)` 重算 6144 个 INT32，核对硬件轨迹、读写量、完整 DDR 和两次旧会话数据。START 低帧写前和应答后的 GT 构成接受窗口。对 PL 耗时放宽一拍，以校准比值上下界及 GT 量化余量估计 IRQ 源到向量首样本的范围。该范围依赖计数口径和稳定时钟，不能直接给出中断线传播时间或硬实时上界。

## 只在主机上复现

在隔离工程根目录执行，使用本机 Python 3.11、Tk、`build/w3-matrix/emulator` 内的 Unicorn 2.1.4 及 Xilinx 2025.2 的 ARM GCC 13.3。第一条仅需 Python 标准库和本地 ZIP。

```powershell
D:/Python/python.exe -I -B tests/dma/board/w3_standalone/diag/pstime/replay.py artifacts/local/W3D1-PSTIME-0f4b3c87/W3D1-PSTIME-0f4b3c87.zip
D:/Python/python.exe -I -B tests/dma/board/w3_standalone/diag/pstime/reproduce.py
```

[复现程序](reproduce.py)按已提交的清单校验 ZIP，在 `build/pstime-recheck-*` 新建目录。分别用 Git 的 LF 源码和归档的现场原件重建，逐字节比对 ELF，再运行时间注入、Tcl 模拟入口和独立 ARM 验证。只在模拟接口下解释 Tcl，不启动硬件服务。归档保留现场脚本的原始换行。另有 `start.S` 与 `gic.c` 局部混用 CRLF 和 LF，Git 采用 LF，两份源文件各自的原始哈希可在清单中查询。
