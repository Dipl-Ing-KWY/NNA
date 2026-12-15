# NNA × 蜂巢 COLD1 · candidate-02 同版交接

唯一设备契约保持 [platform-contract.json](platform-contract.json) 的 `e73b78dc29f7b921203891a9f0057a96ed22333fbfa57b2a444e1c2f9becf802`。本次 [NNA 逐字节回执](n4-candidate-02.json) 的 SHA-256 为 `e48adcff83d25b542515a380f0ad7c5d3453ff308679ef16c6b74707096189d0`。供首轮正常矩阵测试评审，未授权部署或现场操作。此配对取代试算的 boot-01 / fit-01。

## 已逐字节读取的三件包

目录 `D:/Github_Project/Bienenstock-J4-N4/build/n4/candidate-02/`，驱动组 05、工蜂 03、boot/fit/loader 03。NNA 复用已核对的 `0x4a340301`。本次未改 ABI、RTL、XSA 或 bit。

| 文件 | SHA-256 |
| --- | --- |
| pair.json | `afd4a343cd77839f2a201464041932840b064110d4dd9f2792daae54ea25ee1b` |
| Bienenstock-N4-COLD1.zip | `f9a01161d53498b02be9bdf395c32845e6d6a286ca12305cdf643bd4a612d62c` |
| BOOT.BIN | `ca34c91be914770b6567584d388bce2b14385a9d903469cdde25294b1e9fd81f` |
| boot.scr | `468b289af0c0e61a9fd552f6c6a174c5b5d80cf0115b6ab8d56686b5576695b6` |
| image.ub | `f98e9dc7b01d63f9122c74bcc724062ea36475338c597c07962cb8560675db8c` |
| 内嵌系统 DT | `41421c41979237aaa091623ce264ffed22030c8fa1ed6519070604df8b883527` |
| 内嵌 bee_matrix2_n3.ko | `4a9ddbb21fb9718717a6849d042bd7c0fef6166cc2d8fe4a243d0e162203c260` |
| 内嵌 bee-matrix-worker | `2e375d07e75ea999f7b6d91e45bcdd7f61e02ec085198d1381d935d5aa9e7ca5` |
| 内嵌 n4-run | `1b494d66ab19d158c1d30cc106d53e9be93205a5aead099e23afb7b59ea2df5a` |

ZIP 仅含上述三个根文件。复查了 BOOT 四分区及 bit 变换、脚本头和载荷 CRC、长度加一的限制读取与精确长度检查、CRC32 字节序、FIT 默认选择及三项 SHA-256、系统 DT、CPIO 中实际模块、工蜂、脚本与矩阵数据。构建清单中 9 份回执和 45 个不重复的实时源码/生成头文件字节吻合。单独复算了回退归档的三个文件。脚本的 CRC 仅用于传输差错筛查。U-Boot 命令、所用存储内容和设备状态待实测。

## 06 是新版传输函数的证据

对方 pair.json 直接引用 05 和当时的 [NNA 记录](n4-review.json)。新增的本地回执将同一 pair 绑定到 [06 原始结果](n4-peer-session.json) `5cda0db861ab0deb5d804087d5e0e3d2b299ce72453e65694b8d6b4d5134c518`。ARM 构建记录中 `bee_board.c` 为 `5c558ef6361f3574ffdcf397ae2a4dac6c9a14bb1529ce33ff876a72192ce67d`，另两份头文件也与 06 一致。无须更改原 pair 或 05。见 [06 取数、GPIO 与最终状态](n4-peer-session.md) 及 [精确 FIT 复核](n4-boot-03-fit-03.json)。

05、06 使用同版 PL，独立检查均核对 12,611 个最终 INT32、6 份物理结果、双 HP 每笔读写、26 页 OBS1 及 E1 后一次撤权。两个入口分别沿用前版和新版传输函数。真实 Linux 模块和完整 ARM 工蜂均未在 XSim 中运行。

## 首轮边界

- 冷启动一次，专有 4 MiB DDR 试验池，CPU 和两路 HP 同址无冲突，GPIO 54–85 发、86–117 收，MMIO 0x43c00000 + 4 KiB，中断 0/31/4 对应 INTID 63。真实映射、时钟、复位、GPIO 所有权、每作业一次实际中断和 CPU 所有权交回都要留板上证据。
- 首轮六个物理作业，最后一片 E1 确认后关闭工蜂文件描述符。内核线程 session_end 先核对退休、同次启动的键、GIC、MMIO 和缓冲所有权，再执行唯一一次撤权。其后禁止 GP0。脚本中的 sysfs stop 必须得到成功回执，不能只看工蜂退出码。检查失败立即停止并保留隔离和日志，禁止重试、热重入和回退伪成功。时钟、复位策略、专池和 GPIO 等资源保留至整板断电。
- 台架等 host 工蜂退出后发送撤权。实际驱动在关闭过程中执行撤权，sysfs 再确认。两者共同验证目标是所有交接和退休先于撤权。真实 close、内核中断和缓存路径只能由实板补证。
- 本包强制 6 片，短 ASR 无同次启动入口。首轮实际完成后才讨论独立的后续放行。生产级异常留 NNA #27、#28 和 Bienenstock #6。保留 GP0 挂起时软件截止无法中断访问的风险。
