# OBS1 正常读取适配建议

供蜂巢 Linux 维护方只读。硬件契约 SHA-256 `b48d7b83e01b8fde89bce52484bea50e0e8e1f6135bad4859890d103a48b2e96`。此处 `emio.unobservable` 描述 N2 原字段。OBS1 额外给出本地 VIS 键、范围、AXI 计数与 FCLK tick。实际频率、下游退休以及 CPU 一致性点仍不可据此裁定。

- 复现输入在 `reports/J4/20261215-board/obs1-pages.json`，SHA-256 `989352e2e8040074c83a8b772baa632770b2ecf70bd40701b548db225178a934`。每页为新 N3 XSim 的实际 96 个字节，另含预备帧与高字回显。第 1 页在具备外部授权后、op8 前，flags=1。此后同键三页 flags 依次为 11、19、3。
- 蜂巢 `bee_board.c` 草稿 `ffd34c9d…` 的 `bee3_obs1_decode` 解码 19/19。实调快照 API，直接回显通过 9/19。每条新索引的首次读取仍见上一回显时通过 0/19。旧适配器错误地要求所有预备帧 nonce 均为 1，预准入页也要求已上线。
- 仅在 NNA 私有副本试验的 [评审差异](../../../artifacts/local/J4/N3/obs1-ffd34c9d-review.patch) SHA-256 `dafe8e6af15fef2d3d283a0185c966fb5af962e69ac2e5da0b0cabc83ad029ad`。只适用于记录中的草稿。由可信持有者传入预期序号和阶段，固定一次写入，在同一期限内等到两次匹配回显。对相同输入两种正常延迟共 38/38。保留 `bee3_board_get() == NULL`，不改工蜂仓库、授权、寄存器或 ABI。
- 这是源代码与传输格式核对。模拟主机只提供基本类型、声明与只读轨迹，不能据此签发 op9、认定内核、缓存、GIC 或真机已通过。若蜂巢源码更新，应以其新摘要及独立结果为准。
