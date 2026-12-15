# COLD1 正常业务联调快照 · n4-normal-05

唯一平台契约 `platform-contract.json` SHA-256 `e73b78dc29f7b921203891a9f0057a96ed22333fbfa57b2a444e1c2f9becf802`。不修改 N3 硬件或 ABI。以下为离线核验，不授予现场权限。

| 证据 | SHA-256 |
| --- | --- |
| [本轮六作业 XSim](n4-session.json) | `6835095706cdf16195d2c2f2d569263518dac42a64e01055ab35f2becf628f3d` |
| [布线后 HP0 直连 110 位、HP2 写绑低](n4-route.json) | `c7959ee044a6816f21d5c916645e7e4815cf3bd41160442378277372bb3e892e` |
| [同版 GPIO、IRQ、FCLK 与蜂巢试验池头文件](n4-sideband.json) | `23bdd0d55f307f134538f130b04ae47354872d96f1e75c8a2051133dc6b38b36` |
| [逐笔双 HP 交易](../../../build/j2-verify/n4-normal-05/plane/axi.log) | `0af4ce7adb27edbaf709e12d866c0e040eebc2e4b113b97b0cb2d097d1c65b4f` |
| [GPIO、寄存器及 E1 顺序](../../../build/j2-verify/n4-normal-05/plane/wire.log) | `0d9034843a110050328ea82da732628fc3dabfafcf43e48233265d943ce0e585` |

在 `D:/Github_Project/NNA-J4-N4/build/j2-verify/n4-normal-05/` 核对原始结果。COLD1 仿真使用同一试验池地址范围 0x18000000+0x00400000，A、B、C 分别为 0x18010000、0x18030fc0、0x180b0000。地址应按板端实际 DMA 分配验证，B 的低 12 位刻意覆盖 4 KiB 切分。入参 5 例与蜂巢 batch-01 的 10 份 A/B 输入同哈希。模拟 PS 端实际编译 328939de 的 bee3_legacy_arm、bee3_legacy_op9、bee3_obs1_capture；独立 DDR 模型逐条检查。无真实 ARM 内核、板上 DDR、缓存/GIC 或 ASR 证据。

26 页 = 冷态两页 + 6 × (VIS两页、IRQ一页、ACK后一页)。5,466 次整字 GPIO 读，2,648 次准备、提交和读页写入，再单独撤权一次。最后工蜂确认六代且进程成功退出后，TX 9370 送 0xaf800000，9371/9372 两次读回 0xe0f20000，高 11 位为预期的终止状态。低 21 位是历史回显，不要整 32 位硬编码或假设 seen 永远是 1。9373 仅结束模拟台架。其后无 MMIO/DMA。未发生意外 CPU 回退，实板数目未知。对端请另核对 [驱动说明](n4-driver-note.md)。
