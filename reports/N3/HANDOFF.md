# NNA J4 N3 离线交接

**HOLD，仅供离线复核。** 冻结 MAI v2 2.0.0-j1.3+E1。NNA `6df0d1b` 之后的 OBS1 候选标识为 `0x4a340301`。共用根目录 `D:/Github_Project/NNA-J4-N3/`，从 [硬件清单](../J4/20261215-board/hardware.json) 读取交接件。保留 N1 与 N2 作为对照。

| 文件 | SHA-256 |
| --- | --- |
| [接口清单](../J4/20261215-board/platform-contract.json) | `b48d7b83e01b8fde89bce52484bea50e0e8e1f6135bad4859890d103a48b2e96` |
| [PS 预览](../J4/20261215-board/ps-preview.json) | `91f9853e2504622725a8bf1038bf12bf62c252237c8f86fa5b5b65615d34f4d9` |
| [布线后硬件清单](../J4/20261215-board/hardware.json) | `e77ad017bd9c029008dc0d138aa3bb0f68fadc48072927b3b4bc5a3f1033dd55` |
| [候选 bit](../../artifacts/local/J4/N3/navigator_mai_n3.bit) | `23b50a304f5cd9cda123835861116c7b81b42b001cf5f6a6e49e8d25c14f68cb` |
| [候选 XSA](../../artifacts/local/J4/N3/navigator_mai_n3.xsa) | `9c43f833df09479e5e5335d68fba99220a40f73fef2fd2ddad6e006b740815e6` |

原生导出自 `build/j3/n3b/routed.dcp`，XSA 唯一 bit 与外置 bit 逐字节一致。100 MHz 约束下 WNS、WHS、WPWS 为 +0.193、+0.036、+3.870 ns。6 份 PS7 初始化文件与原 N1 相同。禁用所有未配对件，包括 n3a、ps_only.xsa 和原 N1 bit。

## 最终交叉核对

请选择同一套 `boot-05`、`fit-05`、`module-driver-05`。对应 [镜像拆包记录](../J4/20261215-board/boot-05-fit-05.json) SHA-256 `a3e002d040aa4eab22f8e9c61dee654120d5d7aa17266f853729108949d45a1d`。已逐字节复核 PL 配置流、启动镜像分区、内核、设备树、initramfs 中的模块和工蜂。DT 节点禁用，仅有审查用脚本，不部署。不得用此前 01、03 或 04 的组合替代此组。

蜂巢板级文件 `bee_board.c` SHA-256 `328939de6e8c175fe6259984e91e0adcc944035dce3d4c4f73d264616b7021c0`。与 ARM 构建记录中的两个头文件及源文件同版。对应 [回执 07](../J4/20261215-board/observer-peer-review-07.json) SHA-256 `d5c7bdaa4fe419405e038e63132b061531e69d7c5207546f63d1ed873816fd7e`，未加本地补丁，稳定读页 38/38，单字握手 126/126，末帧首次采样相位 84/84。旧版 `74297233` 在 49/84 个相位成功的原因见 [逐拍证据](../J4/20261215-board/observer-peer-review-05.json)。旧评审补丁留作追溯，勿再套用。

[同会话仿真](../J4/20261215-board/session-328939de.json) 使用蜂巢 N2 工蜂公开入口和线协议，编入 N3 私有读页与单字传输函数。六个物理作业均按代返回，五个逻辑结果共 12,611 个 INT32 一致，19 个快照、4,085 次 GPIO 采样详见 [传输记录](../J4/20261215-board/transport-328939de.json)。仿真端只提供内存模型，未安装板级授权回调，没有物理设备访问。ARM 模块和镜像内的工蜂未运行。

仅由独占可信平台使用观察页，禁止用户态写入证据。接口清单中 `emio.unobservable` 仅描述旧回显，OBS1 可读本地 VIS 键与范围。设备允许清单为空。GP0 首次访问全链上界、独立双 HP 退休及到 CPU 一致性点的可见性仍缺。真实缓存同步、GIC、冷启动与矩阵后短 ASR 均未执行。[双方同版清单](../J4/20261215-board/joint-review.json) SHA-256 `c8562ec6d748aa78760311639d4c1a7f7676c1b10d688e801b36f7af6a1bb14b`，完整边界见 [交付说明](../J4/20261215-board/summary.md)。
