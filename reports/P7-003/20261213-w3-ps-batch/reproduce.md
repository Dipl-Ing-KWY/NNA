# 双包复核与离线复跑

本次只使用 wujie14 的 `D:/Github_Project/NNA-PD`。复跑前确认到达与交付匹配的本地提交和磁盘字节快照，注意 Git 自动换行。目录中的历史收据、ZIP 和黄金文件不能用相似文件替代。运行无须连接任何板卡或启动调试器。

## 核验交付包

用另行交接的收据核 ZIP、`SHA256SUMS` 和 `check.py` 的 SHA-256。进入全新解压的包根，执行 `D:/Python/python.exe -I -B ./check.py`。两包分别显示 `IDENTITY_ONLY` 与 `OFFLINE_SIX_GATES_ONLY`。检查器拒绝多余文件、旧会话目录和哈希错配，不能据此推断实物身份或现场授权。

仅身份包不携带 ELF、DDR 镜像或六关入口。其 Tcl 只保留身份路径、准确的只读参数白名单与日志。授权范围以 `NAVIGATOR_W3_PS_SCOPE.md` 为准。同一包根的独占文件不防跨目录复制或多人操作。未使用包和会话记录须由同一操作人持续保管，不能通过重解压绕过失败。入口文件旁的摘要防止偶发变化，整包真实性依赖单独传递的 ZIP 收据。

## 从本地快照复跑

使用 Windows PowerShell，当前目录为上述隔离副本。禁止 Python 优化模式。测试依赖本机 Python 3.12.3 和 Tcl 8.6.13、`build/w3-matrix/emulator` 内的 Unicorn 2.1.4。历史归档位置为 `artifacts/local/W3-MATRIX-0bf72cb/`。需要上轮固定 `build/w3-asr/inputs/golden/`、`build/w3-asr/sd-w3/rollback/` 和上轮报告列出的工具文件供只读摘要核对。P4-006 旧日志默认从原项目只读取证，也可用 `--historical-log` 指定同摘要离线副本。

```powershell
& D:/Python/python.exe -B scripts/verification/run_w3_ps_batch.py
if ($LASTEXITCODE) {throw 'HOST checks incomplete'}
```

脚本创建本次专用 `build/w3-matrix/batch-run-*` 和 `batch-archive-*`。输出应含 `HOST_PS_BATCH_OK`。若需验证封装实物，在命令后同时追加 `--from-package <本地W3-PS-BATCH目录> --identity-package <本地W3-IDENTITY目录>`，结果写入新的 `batch-package-*`。测试通过快照副本进入与交付一致的 Tcl，所有连接、寄存器、断点和存储访问均由本机替身处理。身份序列回放保留真实 Python 摘要调用。禁止用 XSDB 直接执行离线候选。

1. 生成器从封存的五个二进制、固定旧助手定义和新模板生成两版脚本。现场版按白名单保留共享过程，去掉执行和写入过程。生成器不调用调试器。
2. 独立台架 `test_w3_ps_batch.py` 核完整六关、身份子集和各类拒绝。旧 `test_w3_matrix_ps.py` 分别跑归档副本、新版旧式三参。两套脚本的输入、工具和结果见 `binding.json`、`batch-check.json`。
3. `replay_w3_ps_identity.py` 以独立命令表核两版的身份路径、回放、错误模式和变更脚本。其解释器无网络和调试器命令。详见 `identity-check.json`。
4. `check_w3_ps_limits.py` 逐一注入身份路径命令错误和迟到，另测 AP0 畸形响应、日志缺损、断点及单步超时、总预算、回拨、无补锁与断开复合故障。旧高位 PCFG_DONE 的时序另行对照。
5. `replay_w3_ps_batch.py` 解析实际 ELF 装载段，对照 27 次写、54 次回读，以写入字节和模拟 PS 采样启动 Cortex-A9 指令模拟。只映射镜像和所需 PS 页。ARM 报告由入口读取，再与原收据比对。时钟和载荷异常都在第二轮回读后注入。FSBL、DDR 通道、JTAG 与硬件时序均未实测。
6. 归档的 `simulated-logs.json` 把原 stdout、stderr、退出码、事件行和 ARM 报告十六进制放入数据文件。严禁将其当作现场收据。实物包不内置任何可复用的会话标志。时间戳、工作目录与临时标识可变化，比较应以入口、输入、命令顺序、处置、报告和测试判据为准。

## 封装与追溯

本地提交完成后从干净的隔离工作区执行 `D:/Python/python.exe -B scripts/verification/package_w3_ps_batch.py <与本次报告吻合的batch-run目录>`。封装要求与报告一致的原始收据，不接受将另一轮测试时间戳冒充本次证据。封装器拒绝覆盖同一提交的原输出。它用私有索引将相对 `0bf72cb` 的补丁应用至基线，核完整树对象，再逐字核 ZIP、两包离线检查器及差错注入。收据保留在 `artifacts/local/W3-PS-<commit>/receipts.json`，不提交二进制和重放现场。
