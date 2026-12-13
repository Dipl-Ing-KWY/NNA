# 领航者上电初态与 W3 六关核验 · 2026-12-13

**实板 D1 完成 13 次只读访问，六关 0/6，矩阵 0 项。** 会话 `67eb8e2865664becbb7aa80e6110cd69`，主机 WUJIE14，仓库基线 `54bcd27`。在用户确认的原板、无卡 JTAG 整板断电重启、独占前提下，依据直接排查和继续验证指示执行。Windows 仍见同一线缆和 COM3。USB 接入记录无法单独证明板端供电连续性。

## 实板读数

[固定顺序与限制](D1.md) · [XSDB 原文](xsdb.txt) · [13 个读数及分频对照](snapshot.json) · [命令、时间与摘要](receipt.json)

Vivado 2025.2，轮询开启，一次独占连接。核指定线缆 `210512180081`、ARM DAP `4ba00477`、xc7z020 `23727093`。全表与原三个过滤器的上下文和目标编号匹配。按已核验编号选择 PL 和 APU。强制访问关闭，EOS 显示 PL 未配置。仅在 APU AP0 逐字读取 SLCR，距脚本起点 808 ms 收到断开结果。客户端和服务均已退出，3121 无残留监听。主机用时不代表硬件访问上界。

| 观测 | 原始值 | 本次判读 |
|---|---|---|
| BOOT_MODE / REBOOT_STATUS | `00000000 / 00400002` | 启动锁存符合 JTAG，复位来源为 POR。低 16 位 `0002` 是 JTAG 启动成功的 BootROM 状态码。[AMD 复位来源](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-REBOOT_STATUS-Details) · [BootROM 状态码](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Lockdown-Types) |
| FPGA_RST_CTRL / LVL_SHFTR_EN | `01F33F0F / 00000000` | 四路复位控制均置位，电平转换器均关闭。只证明取样点的控制状态。[AMD 复位位定义](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-FPGA_RST_CTRL-Details) · [电平转换器](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-LVL_SHFTR_EN-Details) |
| A9_CPU_RST_CTRL / SLCR_LOCKSTA / OCM_CFG | `00000000 / 00000001 / 00000018` | 双核均显示 Running，未请求 CPU1 复位或停钟，无法确认 CPU1 一直在 BootROM 等待。SLCR 写保护开启。仅查看 OCM 映射配置，未读取 OCM 数据。[双核控制](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-A9_CPU_RST_CTRL-Details) · [OCM 映射](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-OCM_CFG-Details) |
| IO_PLL_CTRL / PLL_STATUS / FPGA0_CLK_CTRL | `0001A008 / 0000003F / 00101800` | I/O PLL 锁定，反馈倍数 26，FCLK0 选 I/O PLL，级联分频 24 和 1。[PLL 控制](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-IO_PLL_CTRL-Details) · [锁定状态](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-PLL_STATUS-Details) · [分频](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-FPGA0_CLK_CTRL-Details) |
| FPGA0_THR_CTRL / FPGA0_THR_CNT / PCAP_CLK_CTRL | `00000000 / 00000000 / 00000F01` | `0x174` 是[节流控制](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-slcr-FPGA0_THR_CTRL)，`0x178` 是[调试计数设置](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-slcr-FPGA0_THR_CNT)。旧模型只查后者。PCAP 仅取 SLCR 时钟配置，未访问 DEVCFG。 |

按 XSA 标称输入 33,333,333 Hz 计算，当前分频对应 36,111,110.75 Hz。三版封存初始化表对采样字进行掩码写的静态推算均得到倍频 54、分频 6 和 3，对应 99,999,999 Hz。未在板上应用这些表，未实测时钟、DDR 训练、实际门控或 W3 性能。

## 模拟六关与真实采样的差异

独立台架原型的参数长度、高地址转换和嵌套字典有误。修正台架副本，再用单侧变异验证全表与筛选结果不一致。实板执行前，绑定了修正副本 75/75 和前次身份响应加模拟寄存器的 49/49 项，包括 24 个返回点各一次瞬时回拨和迟到。实板脚本 SHA-256 为 `e65e66c7eeb13e846ce0c42392666bf2f071c5ae6db3f15b862458445c505b3e`。独立验证者在实板诊断后完成同一摘要的 76/76 项复核。三组有重叠，不能相加当覆盖率。现场只有本次 13 个采样字。

**旧模型会拒绝本次初值。** 将 13 个原始字作为起始条件，其余设备、CPU1、执行器、独立参考时钟和反馈仍由模型提供。保持原判据，三个模拟芯片版本的 CPU0 都到达 `0x080000cc`，主机对报告、逐字采样和两个寄存器视图的核对均因一个字段拒绝第六关。另有三次主机断链、一次粘滞位高和一次读取不返回。[原判据 8 项](old-profile.json)

[观察程序](../../../tests/dma/board/w3_standalone/platform.c)把原始字保存在报告偏移 168，安全条件检查低四位。旧夹具固定了全字 `0x0000000f`，而实板值的高保留位非零，符合[器件复位默认值](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Register-slcr-FPGA_RST_CTRL)。本次在首次代入模拟之前，已从旧 464 字节报告和实板读数独立计算[新的完整预期](expected.json)。只替换该 32 位字，字节偏移 169 到 171 变化，其余全部不变。三版本都与预先冻结的 `dfda7e9fb2199120030ff140f74c605090551275113df0c07b43c9c2b44a19ce` 一致。

**本次采样专用离线判据**同时严格检查原始全字、29 个采样、两个模型视图、完整报告、每关轨迹和写入顺序。原有入口及基线原件未改。另测 [11 项](d1-profile.json)，其中三版正常模拟分别验证 295、299、297 次初始化操作、两遍各 27 块核对、六关和终态。7 个故障在模拟中进入已确认的隔离状态，包括第 1、4、6 关断链，PCFG_DONE 高，保留位变化，释放一位复位和报告损坏。仅翻转复位保留位在第六关被拒，释放低位在第一关以 `0x10008` 拒绝。第 11 项设备读取不返回，保留 `UNKNOWN`。没有据此推断板上能自主隔离。此次未实读 DEVCFG，PCFG_DONE 和实际硅版本仍未知。

## 下一步与回退

[六关第一步](../../../docs/spec/implementation/NAVIGATOR_W3_PS_BATCH.md)要停 CPU0、装载并执行 FSBL。当前 PL 未配置，原 XSA 没有从首次取指前就已运行、独立于 PS 的超时监督和隔离回执。资料盘核心板 2V5 原理图第 4 页的 HX811T、KEY1 和底板 V3.9 第 1 页的 JTAG 接口只支持判断原理图上的连接。未见能在主机和 CPU 都失联后主动封锁访问、处置在途事务并反馈终态的硬件链。两份本地 PDF 的 SHA-256 分别为 `1c8cf8105e91d762d29ad604e82b629b3921fa474d5a0311ed6c04237db107ea` 和 `ec8b68eeb07e0743e6c60528444f6aeb457dc60e897ddf9eb86d5a56c1ab6a69`。按[失联隔离检查表](../20261213-w3-ps-containment/checklist.md)先证明硬件执行器、独立时基、状态反馈和受控装载，不可把本次记录作为恢复六关的许可。

未停核、复位、写寄存器、访问 DDR/GP0、加载程序或位流，未打开串口或读写介质，现场无需软件回滚。未做硬件超时注入、测频、真实 IRQ、DMA 或矩阵；HP0 [#3](https://github.com/Dipl-Ing-KWY/NNA/issues/3)、HP2 [#27](https://github.com/Dipl-Ing-KWY/NNA/issues/27) 和音频 CDC/I/O 缺口仍在。后续独立 FFN3、OUT 仍需各自的放行条件。

## 本地复跑

证据包 `artifacts/local/W3-D1-67eb8e28/W3-D1-67eb8e28.zip` 的 SHA-256 为 `fc9debc1e5184674524c06420e65b7a023e143beb46498a3b657677f0ee83358`。证据包仅供离线复核，禁止对实物执行归档 Tcl。报告附录使用 LF，摘要对应包内原始字节。已从新目录重跑解析与两组联合模拟，快照、对照结果及 19 份场景 JSON 均逐字节相同。

在本机隔离副本根目录复跑，依赖原有 `build/w3-ps-contain` 的 `1797161853134867600` 构建和运行目录、本地 W3-P1 XSA 与[固定工具](../20261213-w3-ps-containment/reproduce.md)。从已核摘要的 ZIP 提取至 `build/w3-board-survey` 下的全新子目录，只取 `D1.md`、`single-attempt`、`tap-session.json`、`tap.stdout`、`tap.stderr`、`server.stderr`、`secondary.json`、`expected.json`、`slcr.tcl`、`decode.py`、`project.py`、`shadow.py`。其中 Tcl 只核摘要。依次以 `D:/Python/python.exe -I -B` 调用提取的三个 Python 文件，顺序为 decode、project、shadow。比较新目录中的 `snapshot.json`、`model/compare.json` 和 `d1-only/checks.json` 与归档原件。不要覆盖已封存目录。
