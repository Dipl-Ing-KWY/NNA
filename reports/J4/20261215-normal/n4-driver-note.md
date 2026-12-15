# N4 COLD1 驱动联调补充

同版契约 `e73b78dc…fcf802`，布线复核 `c7959ee0…e892e`，无 ABI 变更。已收到蜂巢试验池 0x18000000–0x183fffff、no-map、shared-dma-pool、bank2 TX 54–85 / bank3 RX 86–117。离线矩阵地址采用 A 0x18010000、B 0x18030fc0、C 0x180b0000，B 故意在页尾 64 字节处开始。实际驱动应按真实 DMA 地址重新预测条带及页切分，无固定物理地址要求。仿真页序为冷态两页，随后每代 11/11/19/3，六代后等最后 E1 和工蜂退出，整字一次撤权及两次高字回读。

## 请在本轮正式驱动集成时核对

1. 前序 `n2_linux.c` 在 `of_reserved_mem_device_init_by_idx` 后用 `dma_alloc_noncoherent`，不能因此推断分配来自 no-map 专池。请从实际内核分配路径确认每次映射来自该池，专用 DMA 一致分配可采用 `dma_alloc_coherent` 配套释放和顺序屏障，禁止在已切换分配模型后继续套用 streaming 同步。这里的 API 一致映射不表示 HP 硬件 snoop，设备树不应误标 dma-coherent。分配失败或落到池外要拒绝，不能退回其他页。入口前排除 FSBL、U-Boot、FIT、内核及其解压/搬移对该池的冲突。
2. 前序 stop 资源路径有 `clk_disable_unprepare`，请保持独立平台引用、GPIO 双 bank 及撤权字直到整板断电。正常清退确认先于终态隔离，不得靠终态隔离反推无债。禁止 GP0 复查、热重入和重试。
3. PS7 的 EMIOGPIOTN 经 64 个反相 LUT 后成为 GPIO_T。低 32 位输出、高 32 位输入，避免驱动 GPIO 逐位切换产生中间命令。准备第一条 0xae 前缀之前，应先设置中性值、方向和 OEN，再确认中性状态。核对专属 bank 不与当前 Linux GPIO 驱动或其他消费者竞争。IRQ_F2P[2] 对应 GIC 63，三元组 0/31/4。
4. 旧 U-Boot 无 hash 命令。CRC32 可作传输差错筛查，不能替代包外 SHA-256、实际 FIT 默认配置及组件校验。须在核对过的专用 DT 与受控启动链下才允许触发测试。生产级后移项另见 NNA #28、#27 与 Bienenstock #6。
