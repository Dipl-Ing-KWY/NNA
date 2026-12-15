# N4 COLD1 交接 · 2026-12-15

唯一平台契约 [platform-contract.json](platform-contract.json)，SHA-256 `e73b78dc29f7b921203891a9f0057a96ed22333fbfa57b2a444e1c2f9becf802`。当前路径 `D:/Github_Project/NNA-J4-N4/reports/J4/20261215-normal`。此目录内原有 N1 文件含 summary、paired-manifest、hardware 等，均为旧版本，请勿用其构建 N4。新文件带 n4 前缀，唯一平台契约依约使用标准文件名。

- 复用 N3 `0x4a340301`、[原硬件清单](../../../../NNA-J4-N3/reports/J4/20261215-board/hardware.json)、原 bit 和 XSA。N4 单独试验配置只允许该标识，字段为 `normal_candidate_build_ids`。生产允许列表仍空。测试配置须另行绑定新 DT、专池、核验过的启动包、模块和工蜂，明确选择且经放行才可现场执行。
- [AMD UG585 AXI_HP HP 写响应保证](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/Performance-Optimization-Summary) 与 [DDRI 属性限制](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/AXI-Feature-Support-and-Limitations) 联合使用。HP0 直连且目标确为 DDR 时，B 来自从端，后发事务在目标端排在该写入之后。DDRI 忽略 AWCACHE。要结合每笔正确响应及同作业证据，禁止以属性、静态白名单、时间、空队列或仅 VIS 代替。
- op8 之前核实冷启动、独占、时钟、复位与 OBS。op9 回调内读连续两张 VIS 页，flags 11，核对准确键、地址、长度、每通道计数、旧 IRQ 基数及外部状态。页后恢复 legacy 需先送保持 seen 的首帧，再核对完整回显和 prepared。任意逐 pin 改写可能触发保护，必须整 bank 写入。IRQ 及 ACK 后页 flags 19 和 3。交接由受信工蜂完成。
- 正常停止先停收、证实最后交接和无债、清排 GIC、停止 GP0，再以原 seen 发一次 `0xaf000000 | seen<<23`。保持 GPIO 方向/所有权与时钟，不通过 OBS 再查询。核对 legacy 高字持续 ONLINE=1、ISOLATED=1、cause=1、FAILED=1、NEUTRAL=1、IRQ=VIS=0。该撤权仅用于最终退出，不能在两作业中间执行。先前无债及 CPU 所有权未证明则保持隔离和映射。禁止热复位重入或盲重试。
- 没有现场授权，N4 同版验证与新启动包交叉核对分开记录。生产级后移项由蜂巢协调登记，保留 NNA #27 与 Bienenstock #6。
