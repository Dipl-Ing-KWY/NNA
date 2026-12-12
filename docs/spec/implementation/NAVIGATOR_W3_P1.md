# Navigator W3 P1 板级候选 v0.4

基线 `27840b8`。本候选沿用 [PD-03](M8_DUAL_HP_V03.md) 的 W3 固定投影时序、Bpanel-v1、私有写回及错误退休语义。仅供离线生成、后续隔离上板验证，deployable=false。原 W0 构建和 PD 局部描述符入口不变，M=1 保留在局部仿真。

## 构建与身份

`W3_ROUTE_ONLY` 与 `W3_PS_HANDOFF` 选择 `NAVIGATOR_PLAYBACK`、`NAVIGATOR_W0_EXPERIMENT`、`NAVIGATOR_W3_P1`。引擎静态开启 PREFETCH_B、QUEUE_C、DUAL_HP、OVERLAP_A、W3_BOARD。只有此板级配置在 GP0 基址 0x43c40000 的 +0x00、+0x04、+0x08、+0x0c 返回 0x4d4a5631、0xf6060003、0xf6064301、1。其他入口默认 W3_BOARD=0，原 BUILD/CONFIG 仍为 0xf6060002/0xf6064001。未修改白名单、原控制字、计数定义或 IRQ_F2P[2]。旧 W0 软件必须拒绝新身份。不得用 W0 软件身份或旧证据授权本图像。

## 数据流

- xc7z020clg400-2，PS7 FCLK0 100 MHz。HP0 原专属 DataMover 保留读写，HP2 使用同版本的独立只读 DataMover 和 AXI interconnect。HP1 保留音频。两路 MM2S 均为 Full、32 位地址、64 位数据、无 DRE、23 位 BTT、16 拍 burst 配置。映射各口 DDR_LOWOCM 的既有 1 GiB 窗口，作业地址必须由既有受控内存池授权。
- 每个通道 CMD、DATA、STS 分别连接。打包顺序为 {HP2,HP0}。HP2 无写引擎。任一路 mover error 汇入相同隔离逻辑。使用既有外设复位及互连复位，未增加计算时钟域。隔离后不得依据 pending 释放租约，须联合排空或复位。
- 每个 B bank 按 K/2 拆成独立单写同步读的前半与后半，读选择按 issue 对齐，受阻保持。HP2 在 B0 依次填两半，B1..11 两路各写一半。容量按 K 最大 2432，K=640 使用实际分界。保留 PD-03 的周期与数值判据。

## 核验与交接

板级身份在独立 XSim 配置下检查。单口、P0、P1 的 OUT/FFN3 输出和周期对比 PD-03。检查真实 BD 的连接、时钟、复位、PS IRQ、HP2 只读路径、完整工程资源、布线、setup/hold、脉宽、内部无约束路径、DRC、CDC 以及总线偏斜。未达时序的 checkpoint 不作为上板候选。保留 XSA、PS 初始化差异、bit、DCP 及哈希。未改 Linux、驱动或引导介质。上板前需另行确认匹配 PS 初始化、时钟、内存所有权、人员授权与恢复条件。
