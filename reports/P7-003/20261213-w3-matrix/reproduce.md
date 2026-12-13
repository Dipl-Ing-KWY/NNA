# 在 wujie14 复跑本地矩阵核验

在 `D:/Github_Project/NNA-PD` 的同一提交和原始字节快照进行。仅使用本地文件，不启动调试器。USB、串口和 JTAG 不在离线核验范围。若更换工作区，先恢复上次独立交接的固定输入与历史回退副本，保留记录的换行格式和文件 SHA。不要让 Git 自动换行后假定哈希仍相同。

## 依赖和快照

- 本机 `D:/anaconda3/python.exe`、NumPy、tkinter、MinGW GCC 6.3.0、Vivado 2025.2 的 xvlog、xelab、xsim 和裸机 GCC 13.3.0。未运行 Vivado 综合或实现。编译路径见 `build.json` 和两个 ARM 输出目录里的 `commands.json`。
- `build/w3-asr/inputs/golden/` 两组 a.u8、b.i8、bpanel.i8、c.i32le，原始摘要见 `reports/P7-003/20261212-w3-asr/reference.json`。只读取固定投影，不调用识别程序或基准。离线文件还包括 `artifacts/local/W3-P1-9eddeb9/` 原交付、`build/w3-asr/sd-w3/inputs/fsbl.elf`、`build/w3-asr/sd-w3/rollback/` 的三个历史文件。
- ARM 指令模拟使用独立目录 `build/w3-matrix/emulator` 内的 Unicorn 2.1.4。本轮为验证下载了 Windows 二进制 wheel，SHA-256 为 `d7107500c64ce5c168fbff6bef9485b5db1350050036f4cea568650cf8bdbdf5`，存于 `build/w3-matrix/wheels/`。未改系统 Python。若需另外恢复此目录，可在核对 wheel 后执行 `python -B -m pip install --no-index --no-deps --no-compile --find-links build/w3-matrix/wheels --target build/w3-matrix/emulator unicorn==2.1.4`。板侧不包含该依赖。

## 各自独立的命令

以下为 PowerShell。每一条须检查退出码，失败即停止。使用脚本输出的本次新目录，不以历史 PASS 补齐新收据。

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:TEMP = (Resolve-Path build/w3-matrix/tmp).Path
$env:TMP = $env:TEMP
python -B scripts/verification/check_navigator_w3.py artifacts/local/W3-P1-9eddeb9/w3_100mhz.xsa --manifest reports/P7-003/20261212-w3-p1/manifest.json
python -B tests/dma/board/w3_standalone/verify/reference_check.py
python -B scripts/verification/run_w3_matrix_rtl.py
```

为第 3 条产生的唯一目录设置 `$sim`。下例使用已绑定证据。故障台架的目录必须是 `build/pd03/` 下未使用过的名字。

```powershell
$sim = 'build/w3-matrix/xsim-1797121654191842000'
python -B tests/dma/board/w3_standalone/verify/run_host.py --xsim $sim
python -B -c "from pathlib import Path; import time; from scripts.benchmark.m8_dual_hp import run_guards; run_guards(Path('build/pd03') / ('w3-matrix-guard-'+str(time.time_ns())))"
python -B scripts/build/build_w3_matrix.py
```

`$arm` 取刚生成的 ARM 目录。下面的 Tcl 检查只调用本机无图形界面的解释器替身，不启动 XSDB。将构建和以下三条完整运行两次，核两次产物一致。

```powershell
$arm = 'build/w3-matrix/arm-1797123087085182300'
python -B scripts/verification/check_w3_matrix_arm.py $arm
python -B scripts/verification/stage_w3_matrix_ps.py $arm
python -B scripts/verification/test_w3_matrix_ps.py $arm
```

## 交付绑定

[追溯清单](traceability.json)列出本轮的具体目录、工具、PS-only 文件与摘要。[主机快照](host-binding.json)绑定控制器、替身、XSim 文件和测试程序。[脚本检查](tcl-check.json)使用真实生成的脚本文本。历史 `w0_*tcl` 仅按被冻结的内容提取指定辅助函数，未执行其历史主入口。已核安装版调试器命令来源与 FSBL 指令，反汇编留存于 `build/w3-matrix/fsbl-tail.txt`。

下列命令仅封装这次归档的本地快照。需要工作区干净、同名交付目录尚不存在、编译和核验记录与当前提交一致。它在私有临时 Git 索引中将候选补丁应用到 `3fda6fb`，核对结果与本地提交的树对象相同。脚本同时验证被修改的装载段、入口脚本或位流不能通过清单。生成的目录含补丁、ZIP、离线核验器和校验清单。新运行应以独立报告目录和相应快照归档，不覆盖本轮数据。

```powershell
python -B scripts/verification/package_w3_matrix.py --arm build/w3-matrix/arm-1797123087085182300 --repeat build/w3-matrix/arm-1797123079943859400 --sim build/w3-matrix/xsim-1797121654191842000 --guard build/pd03/w3-matrix-guard-20261213 --host build/w3-matrix/verify/20261213-014804-host
```
