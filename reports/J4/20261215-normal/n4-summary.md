# N4 COLD1 · 领航者 Zynq-7020 首轮矩阵联调

**结论**　以蜂巢 candidate-02 为唯一审核对象。NNA 离线复核通过，现场保持待批准。生产允许列表为空，`deployable=false`。本轮没有上电、操作开发板、SD、Flash、串口、JTAG、SSH、VM 或远端。未更改原项目、N1/N2/N3 封存和蜂巢文件。

## 交付与范围

- 在 D 盘独立仓库从 `0e5c8d1ed408dca5bd8daef3f840629c0c084afc` 开发，MAI v2 2.0.0-j1.3 + E1 不变。唯一的 [平台契约](platform-contract.json) 为 `e73b78dc29f7b921203891a9f0057a96ed22333fbfa57b2a444e1c2f9becf802`。目录内既有 N1 文件不适用于 N4。
- [同版三件包交接](n4-candidate-02.md)、[逐项绑定](n4-candidate-02.json) 和 [独立复核摘要](n4-independent.json) 分别给出文件名、组件、完整 SHA-256 和覆盖。蜂巢 `candidate-02/pair.json` 为 `afd4a343cd77839f2a201464041932840b064110d4dd9f2792daae54ea25ee1b`，ZIP 为 `f9a01161d53498b02be9bdf395c32845e6d6a286ca12305cdf643bd4a612d62c`。对照构建 candidate-03 的 ZIP 逐字节相同。未经审核不要换用其他包。
- 领航者 Zynq-7020，1 GiB DDR3，`xc7z020clg400-2`。复用 N3 `0x4a340301`。bit SHA-256 `23b50a304f5cd9cda123835861116c7b81b42b001cf5f6a6e49e8d25c14f68cb`，XSA 为 `9c43f833df09479e5e5335d68fba99220a40f73fef2fd2ddad6e006b740815e6`。已从原封存检查 XSA 中的 bit、HWH、27 份源、DCP、PS7 实例及 BOOT 中实际配置数据。未改 RTL、未重新综合布线。既有 10 ns 布线 WNS +0.193 ns、WHS +0.036 ns、WPWS +3.870 ns。实测频率尚无结果。
- [布线证据](n4-route.json) 确认 HP0 写路径的 110 个动态位，PS7 的 BVALID 直达写入模块及独立监测，HP2 无写入口。[旁带证据](n4-sideband.json) 确认 EMIO 的 32 位发送、32 位接收、64 位方向反相、IRQ_F2P[2] 和 GP0/HP0/HP2 共用 FCLK0。地址 0x43c00000 + 4 KiB，GIC 63 高电平。已按 [实际 DT](n4-boot-03-fit-03.json) 核对 bank2 54–85、bank3 86–117，复位索引 512，4 MiB no-map 独占池。
- 依据 [UG585 的 AXI_HP 写响应顺序](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Performance-Optimization-Summary)，在正常时钟、复位、真实目标 DDR 和一致地址视图成立时，PS7 目标端正确响应后发起的后续访问受到顺序保证。[DDRI 属性限制](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/AXI-Feature-Support-and-Limitations) 说明不能以 AWCACHE=0000 证明退休。每一笔响应、本代地址和计数、双 VIS 页、独占和后续 CPU 交接须共同成立。单凭 VIS、FIFO 空、计时、无关读或预置布尔值都不足够。PS 侧一致映射仍须遵循 [Linux DMA 顺序要求](https://docs.kernel.org/core-api/dma-api-howto.html)。

## 实际运行的离线检查

[05](n4-session.md) 用前序传输函数。[06](n4-peer-session.md) 用本次 ARM 记录相同的 `bee_board.c` 及两份头文件。主机调用 N2 公共工蜂矩阵入口和寄存器 C 接口，通过该传输函数连到 XSim N3 plane 及模型 DDR。用测试回调提供 GPIO 传输和模拟所有权，不在主机上启用内核设备。联测依次覆盖 GP0 提交、双 HP 读、HP0 回写、同键 OBS1/单次 op9、IRQ、ACK、交接、撤权。两个入口都从空的请求目录启动，未预放 DUT 的命令或返回结果。

| 同一会话顺序 | M × K × N | Za | 物理代 | 逻辑 INT32 元素 |
| --- | --- | ---: | --- | ---: |
| FFN3 代表矩阵 | 32 × 640 × 192 | 1 | 1 | 6,144 |
| OUT 代表矩阵 | 32 × 2432 × 192 | 76 | 2 | 6,144 |
| 非齐次 GEMM | 17 × 33 × 17 | 1 | 3 | 289 |
| GEMV | 1 × 9 × 17 | 113 | 4 | 17 |
| GEMV 跨 K 及列边界 | 1 × 2433 × 17 | 131 | 5、6 | 17 |

每轮独立复算 12,611 个最终 INT32、6 份物理结果、121,468 个 AXI 握手、26 页快照、6 次 ACK 与交接，模拟回退为 0。拆 K 为 2432 + 1，精确值 40,778,627 不经 FP32。核验器按每个写地址映射行主序 C，检查 Bpanel、4 KiB 拆分、部分尾拍和每个 R/W/B。曾发现核验器将 panel 发射次序当作行连续，并误读原始 WID 和撤权字段。修正解析后原始数据保持不变，两个快照重跑均通过。周期含仿真交换及观测等待，不换算板级吞吐或 ASR 时延。

### 复现

在独立副本根目录使用 D 盘 Python 与 Vivado 2025.2，临时目录选 `build/n4-temp`。保留本机既有同级 N3、双方 N2/J2 依赖、冻结 Golden 和蜂巢 N4。以下命令均已运行成功。前两条 XSim 命令为原始运行记录，目录必须新建；复跑可换 `n4-normal-` 后缀，封存目录不得覆盖。

~~~powershell
D:/Python/python.exe -I -B scripts/verification/review_mai_n4_release.py --prepare-inputs
D:/Python/python.exe -I -B scripts/verification/run_mai_n4_joint.py --out build/j2-verify/n4-normal-05
D:/Python/python.exe -I -B scripts/verification/run_mai_n4_peer.py --out build/j2-verify/n4-normal-06
~~~

第三方可直接核对上述留档。若要重跑独立检查，另选空白的 `--out`，比较生成报告与以下固定 SHA-256。原始报告及验证账本随本地审核包交付。

~~~powershell
D:/Python/python.exe -I -B tests/mai_j4_n4/independent_n4_normal.py --run-root build/j2-verify/n4-normal-05 --out build/n4-verify/lf/n4-normal-05-independent.json
D:/Python/python.exe -I -B tests/mai_j4_n4/independent_n4_normal.py --run-root build/j2-verify/n4-normal-06 --out build/n4-verify/lf/n4-normal-06-independent.json
D:/Python/python.exe -I -B scripts/verification/review_mai_n4_fit.py --check-old-exclusion
D:/Python/python.exe -I -B scripts/verification/review_mai_n4_fit.py --fit fit-03 --boot boot-03 --module module-driver-05
D:/Python/python.exe -I -B scripts/verification/review_mai_n4_candidate.py
D:/Python/python.exe -I -B scripts/verification/recheck_mai_n4_evidence.py
~~~

| 证据 | SHA-256 |
| --- | --- |
| 05 独立原始报告 | `6400672d6676e733d7f2b14e0149ec97b40beb532d1164131577174373d2a4b3` |
| 06 独立原始报告 | `37542d2a7f35e6ce3099fa416313ae832952f729ec8c551c4890449bb9ee2917` |
| [06 原始结果](n4-peer-session.json) | `5cda0db861ab0deb5d804087d5e0e3d2b299ce72453e65694b8d6b4d5134c518` |
| [candidate-02 回执](n4-candidate-02.json) | `e48adcff83d25b542515a380f0ad7c5d3453ff308679ef16c6b74707096189d0` |
| [跨包和独验摘要](n4-independent.json) | `144e2e148599da1375a93fdf014252a7af8a15e22ac80b9e4376b3e9d74b6884` |

## 现场前提与回退

1. **等待明确放行。** 先确认三件包、原板、GE_PS 双核 CPU/SSH 回退、介质选择及排他环境。确认可接受 GP0 真挂起时软件截止无法打断总线、HP2 异常复位仍待实证。只在一次完整冷启动中运行一个会话，单作业在途。不允许热重启重入、重试、卸载、重新授权或自动回退伪成功。
2. **上电后先观察。** 保留完整启动日志，核对实际加载顺序、默认 FIT/DT、双核、boot ID、DDR、时钟、复位与 GPIO 所有权。正式入口为蜂巢手动 `/n4-run`。核对配置、独立 PS 时基的两次冷态 OBS1 tick 范围和误差。配置在 100 MHz 附近、区间包含目标并有进展才继续，记录区间和未校准参考。一次 op8 后核对 MAI 身份及 epoch。异常即停。
3. **执行矩阵。** 以驱动真实 DMA 地址核查范围、双 HP 同址和无别名。按每代核对命令数、AR/R、AW/W/B、旧 IRQ 基数、双 VIS、单次 op9、真实 ISR、T、ACK 和 GIC 清排。核对一致 DMA 分配与屏障、工蜂私有复制、每片 E1 确认、整单范围检查和 5 个结果哈希。保留 boot ID、IRQ 前后、内核日志、6 个物理和 5 个逻辑回执及输出。逐作业证实零意外回退。
4. **关停。** `session_end` 在最后关闭时先核对 CPU 所有权、同代退休、GIC 和 MMIO 清洁，再执行一次撤权。确认两次稳定高字及脚本 stop 成功回执。保持 GPIO、复位策略、时钟和专池至整板断电。任何不确定性留下隔离及首个错误，禁止再发 GP0 或复用缓冲。当前候选限六片，短 ASR 另议。
5. **恢复需另获现场授权。** 断电后使用原 GE_PS 回退介质或从已核验的 `Bienenstock-J4-G0/build/j4/cold-final-02/geps-recovery-evidence.zip` 恢复三件原件。boot_bin、boot_scr、image_ub 分别映射 BOOT.BIN、boot.scr、image.ub。按 [回退 SHA-256](n4-candidate-02.json) 逐项回读。重新冷启动后先确认双核、CPU 后端与原 SSH 路径。本轮未操作介质或执行回退。

NNA #27、#28 和 Bienenstock #6 保留异常隔离、生产级恢复与长稳跟踪，登记归蜂巢协调。实际板端 DDR/缓存/GIC、GP0 上界、失钟、真实停止与回退均未签收。

## 分工

架构与契约由 GPT-6.3 Astra Max 专项复核，GPT-6.2 Sol Medium 做主管范围和交接审查。GPT-6 Luna High 的实施与独验分开，实施负责初版 C 适配及台架，独验负责独立判据、整数模型、逐笔 AXI 和停止检查。主任务完成契约落盘、布线审计、适配修正、两轮联合仿真和包核验。GPT-6.2 Sol High 独立复核接口、停止、ARM 源与 FIT 风险。用户保留最终验收。
