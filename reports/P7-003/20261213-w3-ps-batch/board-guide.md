# NNA W3-P1｜单次上电检查单

**目前未授权现场操作。** 可以提请一次确认，覆盖一次无 SD 冷启动、同一 JTAG 会话的 **3 组只读检查**。若以减少上电为首要目标，建议先等 FSBL 失联保护有证据，再把这 3 组并入六关，一次提请即可。无需先跑身份轮。

## 本轮可申请的全部动作

Komma 记录本次明确批准、操作人和新会话号。人工核正点原子领航者 Zynq-7020 实物版本、xc7z020clg400-2、DDR3 1 GiB，拍存原卡及开关位置。确认已断电，移卡、选 JTAG，仅一次无卡冷上电。全程独占原板、线缆和已获准的本机服务。不得有其他客户端、残留调试状态、钩子或自动重连。条件不足就不启动。

| 顺序 | 身份专包 `W3-IDENTITY` 仅允许下列操作 |
|---|---|
| 1 | 单次连接 `tcp:localhost:3121`。核线缆 `210512180081`、唯一 `23727093` 及同缆唯一 CPU0、APU、xc7z020。只读查询 `force-mem-accesses=0`。 |
| 2 | 选择 xc7z020，`fpga -state` 须返回 `FPGA is not configured`。 |
| 3 | 选择 APU，仅以 AP0 读 `0xf800025c` 一次、一个 32 位字，地址须匹配、BOOT_MODE 全字为 0。随后断开。 |

先核另附 ZIP 收据及 `SHA256SUMS`，仅在未使用的解压目录运行离线检查 `D:/Python/python.exe -I -B ./check.py`。现场只认首行 `IDENTITY_ONLY`。下行为**获批后**使用的 XSDB 脚本参数，末参为 32 位非全零小写十六进制新号。不得复用模拟会话、跨包换入口或从中间接续。

```text
PS-only/observe.tcl --identify-ps --owner-approved-identity-only-cold-jtag-no-sd <session>
```

总预算 120 秒。全量保留 stdout、stderr、退出码和 `w3-ps-custody/`。须有 `0.started`、完整 `batch.jsonl`、断开成功后的 `identify.complete` 和退出 0。异常、迟到、记录不全或失联即停，状态按未知处理，不重试、不补写、不重连。超时无法取消在途操作。**回退**需另获断电许可，整板断电，确认易失状态清除，断电恢复原开关和原卡，按 `evidence/reference-check.json` 区分历史副本与实卡。未批准不得再上电。

## 后续合并条件

- `W3-PS-BATCH` **仅供离线**。固定 FSBL 首次运行若失联，尚不能保证停在 `0xe34c`。BootROM 可能置 PCFG_DONE，CPU0 可走入 post_config。补齐失联保护、重新复核并获批后，可串行核冷启、FSBL 分支、CPU1 隔离、退出尾段、三段 DDR 写入与回读、PS 观察。时钟配置推算 99,999,999 Hz，实频未测。
- 矩阵本轮 **0 项**。实测 100 MHz、GP0 上界和失钟保护、受保护访存及 IRQ、HP0 #3 / HP2 #27 复位和在途隔离、音频 CDC/I/O 与双作业交接均须先解决。另获位流及真实 DMA 授权才可计划同轮 FFN3 后接 OUT。只复用算术答案，每项 M=32、6,144 个 INT32。首项异常不得继续。

| `PS-only/observe.tcl` | SHA-256 |
|---|---|
| 身份专包 | `bd29d23ff98421ac7ee43b3544ae1311bb8e605c4c449d022afccca9c9ad5b70` |
| 六关离线包 | `417b6235093c3b6f9727f4dcce21bea0f9297b8864c7256af0c1c01f07b1d5ee` |

两包均无板测结果，最终放行及验收归用户。
