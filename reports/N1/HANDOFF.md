# N1 只读交接

本机目录 D:/Github_Project/NNA-J4-N1。候选 0x4a340101，MAI v2 2.0.0-j1.3 + E1，禁止部署。旧 r03 和 G0 均不能作为本次 PL。

- [设备接口](../J4/20261215-normal/interface.json)，SHA-256 `5284cd4c024fd9c99f103a8c9b9fbc1afa618d6aac6f6f116f69750b83aadfad`。
- [PS 预览](../J4/20261215-normal/ps-preview.json)，源 build/j3/n1/ps_only.xsa，SHA-256 `f754d68e6d9325fb97ef2357cf387956a40ead4633241b2e451f6eeab54b56a7`。不含 bit，仅用于提前准备 PS 端和核对初始化。
- 最终 NNA 硬件记录固定为 reports/J4/20261215-normal/hardware.json。交付文件在 artifacts/local/J4/N1/ 下。两边配对记录为 reports/J4/20261215-normal/paired-manifest.json。仅以实际存在的清单与文件校验结果判断状态。只读互核，不在对方目录写文件。

## 正式硬件已就绪，仅用于离线装配

- [硬件记录](../J4/20261215-normal/hardware.json) SHA-256 `e996c7b3d0e78f51c79fa10236ebdf17fd45575d9597dfa6a8ee9266ce17c0a3`。
- `artifacts/local/J4/N1/navigator_mai_j3.xsa` 为原生包含位流的正式 XSA，SHA-256 `d5620571fe173e056b04606d58b8893663758ff36ece39fe9356fd4d8135d2df`。
- `artifacts/local/J4/N1/navigator_mai_j3.bit` 直接取自该 XSA，SHA-256 `e2b83cb68c0309ee98fb1f823c2c47c7b77120f5e12e3bccda1099e9f9e239f1`。不得混用首次时序失败的输出、post 内独立生成的含其他日期头的文件或 r03。
- [PS 预览与硬件关联](../J4/20261215-normal/hardware-preview-pair.json)、[同版 worker 联仿](../J4/20261215-normal/link.md)、[一次会话清单](../../docs/j4/N1_FIRST_MATRIX.md)。100 MHz 约束下复开检查点 WNS +0.003 ns，WHS +0.036 ns，WPWS +3.870 ns。首次布线的负余量保留在原始运行目录。

Linux 端请保留无证明拒绝。首个 ID 读之前仍需 GP0 整链保护。真实提供者启用前还要确认故障与 CONFIRM_HANDOFF 的顺序、双 HP 退休、可见性与 CPU 同步。任何未证路径不提交、不自动恢复。

## 同版组件清单

[联合清单](../J4/20261215-normal/paired-manifest.json) SHA-256 `4dd0eb1857c96a82d1fb2485815d2421cc4704ee2c98108a52b4c982bd3830c8`。绑定 D:/Github_Project/Bienenstock-J4-N1/build/n1/review-01/linux-candidate.json，正式离线包 n1-offline-review.zip SHA-256 `ced00150d04d37793e82b69dd88e79e300a57ca6cb4e44cfb8e19dc64246db98`。与对方 independent-pack 中的组件清单和全部 13 项对应文件相同。仅文件级匹配，保持 HOLD。[本轮报告和复核入口](../J4/20261215-normal/summary.md)。
