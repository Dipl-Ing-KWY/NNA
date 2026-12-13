# 领航者实板连接摸底 · 2026-12-13

**已实测一条 JTAG 链，识别到两个器件。** 这是同一次上电下的连接记录。六关仍为 0/6，矩阵作业 0 项。此次上电前已选择 JTAG、原 SD 仍在槽内，来源为现场操作人说明。未通过寄存器确认启动锁存。

| 观测 | 现场结果 |
|---|---|
| 主机和连接 | WUJIE14，Digilent JTAG-HS1，线缆 `210512180081`，一次本机连接 |
| ARM 调试端口 | `arm_dap`，IDCODE `0x4BA00477`，IR 长度 4 |
| FPGA | `xc7z020`，IDCODE `0x23727093`，IR 长度 6。与历史[器件枚举](../../P1-003/20261121-board-link/summary.md)和预期芯片一致 |
| 目标串口 | CH340 COM3，115200 8N1，无流控，DTR/RTS 关闭，上电后被动接收 15.023 秒，发送 0 字节，收到 0 字节。没有取得从上电起的串口记录，不能由静默判断启动、处理器状态或串口故障 |
| 会话清理 | 客户端输出 DISCONNECTED，XSDB 和 hw_server 均退出 0。仅监听 127.0.0.1，15 秒无连接后临时服务退出，3121 无残留监听 |

## 可核查的操作范围

本次用设备列表核对同一链路上的两个 TAP。XSDB 2025.2 使用 `-no-ini`，脚本只做连接、一次 [jtag targets -target-properties](https://docs.amd.com/r/2025.2-English/ug1725-xsdb-reference-guide/jtag-targets) 和断开。服务按[AMD UG908](https://docs.amd.com/r/2025.2-English/ug908-vivado-programming-debugging/Advanced-Options)限定线缆，`processor-debug-claim=7`，处理器调试轮询关闭，GDB 端口关闭。未发出停核、复位、PS 寄存器或内存访问、加载、配置 PL、DMA 或介质命令。服务日志只记录空闲退出，不能作为全部底层 JTAG 电气活动的记录。原始会话中的 `watchdog_active=false` 仅表示本次台架未启用保护功能，未测板上看门狗状态。

SD 在位，未用需要无卡冷启动声明的 [W3 身份入口](../../../docs/spec/implementation/NAVIGATOR_W3_PS_SCOPE.md)。本次未验证 CPU0/CPU1 状态、实际启动锁存、PL 是否已配置、W3 版本、DDR、实测时钟、HP0/HP2、IRQ 或矩阵正确性。实物版本、DDR 容量也无法由芯片 ID 确认。未启用六关模拟镜像或旧 FSBL。

## 后续安排

无需为本次连接测试再次上电。若仍以一次冷启动完成六关为目标，先补齐[独立时基、执行器和受控载荷来源](../20261213-w3-ps-containment/checklist.md)，再安排断电移卡后的无卡 JTAG 冷启动。保留原卡原内容。实机 NNA 的 FFN3、OUT 另需位流、测频、GP0、IRQ、双 HP 复位和真实 DMA 放行。

[原始 JTAG 列表](tap.txt) · [串口记录](uart.json) · [证据摘要](receipt.json)。原始字节归档在 `artifacts/local/W3-LINK-b74fcc19/W3-LINK-b74fcc19.zip`。归档包括主机工具说明、模拟拒绝测试、实际连接记录和零字节接收文件。脚本按文本保存，不提供现场启动入口。
