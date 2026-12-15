# OBS1 早期工蜂联调提示

> 以下为早期草稿的历史问题。蜂巢 328939de 已通过读页、逐字与相位检查，以 [最终交接](HANDOFF.md) 为准。

本说明绑定 platform-contract.json SHA-256 `b48d7b83e01b8fde89bce52484bea50e0e8e1f6135bad4859890d103a48b2e96`。不修改冻结 ABI 或硬件构建标识。

请核对 Linux 侧 `bee3_obs1_query_word`。首次拿到授权后，若旧 seen=0，新 nonce=1，第一条命令必须为 `0xae7d01ff`（index 255），保持到高 32 位低 21 位回显 `0x1dffc3`，方可发送 `0xae7d0100`。此时只检查低 21 位的 echo 及高 11 位的实时状态。页内有效通道是 0..95，255 仅作预备。当前只读抽查的草稿在 index>95 时返回零，若直接送出会撤权，且第一帧无法被预备。请显式支持预备字或另设同义函数，拒绝无效值且不落到 GPIO 写零。

OBS1 可以回读 `vis_base/vis_bytes/epoch/generation`。这些字段是描述符的本地副本，无法证明下游写回。驱动不得由这些字、延时、IRQ、队列或本页生成可见性许可。两次稳定性比对若要求 flags 相同，应在同一阶段完成，不能跨越 op9、IRQ 或 ACK。正常阶段快照只用于诊断。未放行设备，保持 HOLD。

联合记录在 `build/j2-verify/` 新鲜运行的 `plane/wire.log`，每个 `OBS phase stage` 后面 24 个十六进制小端字。成功快照会在同目录报告中单独封存。
