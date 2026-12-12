# PD-02 W0 独立仿真判据 v0.1

状态：在 RTL 实现/稳定快照通知前建立；本文件定义独立核验依据，不代表验收签收。运行前 runner、TB 与所有 DUT 哈希必须记入证据，运行前后 DUT 与 test source 哈希不变才计为有效。

## 配置与入口

- 采用真实 W0 MMIO→projection→panel reader / M8→private C writer 链路：`--private-c --mmio --sim xsim`。
- 配置位为 `(PREFETCH_B, QUEUE_C)`：00 两项关闭（必须保持旧兼容路径），10 仅 B 预取，01 仅 C 双行队列，11 两项同时开。四配置使用同一固定 OUT/FFN3 输入、同一 address/page 起点、同一读/write backpressure 与 status delay。编译定义关闭时参数必须是 0；只允许 `--prefetch-b`、`--queue-c` 改变相应参数。
- 参数从 MMIO 实例传到其 projection 实例；本轮四组合测试 MMIO 整链。除非实现端改变模块契约，不另测直连 projection-only harness。

## 数值与身份

- OUT：M32/N192/K2432/Za114；A 77,824 bytes，B 466,944 bytes，C 24,576 bytes。FFN3：M32/N192/K640/Za1；A 20,480 bytes，B 122,880 bytes，C 24,576 bytes。
- 四配置共检查 73,728 个 M8 MAC vectors（OUT 58,368、FFN3 15,360）、12,288 个 INT32 输出（每 projection 6,144），全部与独立矩阵参考/归档 Golden bit-exact。每 projection 私有 C 精确 24,576 bytes，无重复/缺失坐标或越界地址。
- 每 projection A 恰一个完整请求，B 恰 12 个 panel 请求。请求身份从 `is_b`、当前 generation、base address 和 byte count 检查：OUT 每 B panel 38,912 bytes、FFN3 每 panel 10,240 bytes，panel base 按此步长覆盖并只覆盖 descriptor B 范围。不要以当前 compute `panel` tag 等同于可能领先的 read request panel。
- 每个 B panel 只有在此前 panel 的全部数据和成功终态 STS 被 reader 接收后才允许推进请求序列。每 panel 两个 M8 m_tile 均须完成退休后才能在 M8 输入侧转用下一 panel；全量 vector 序列和每个计算结果均与 Golden 比较，用以发现过早覆盖。

## 读算重叠与 C 并行接收

- `W0_EVENTS` 统计起点为 START，终点为第一笔本地 job DONE，互斥 bins 的事件 mask 为 `{read_accept, MAC_vector_accept, write_data_accept}`。定义 `read+compute` 重叠为 bins `110+111`（bin6+bin7）；`compute+write` 为 bin3+bin7；三路同时为 bin7。PREFETCH_B=1 时每 projection 必须观察到 `bin6+bin7 > 0`。记录全部 8 bins、read/MAC/write stall、status_wait 与总采样周期。00 应保留关闭实现的旧周期/事件窗口语义。
- `QUEUE_C=1` 必须在上一笔 C 命令/数据/STS 尚未完全退休时接受后续 `result_valid && result_ready`，逐 projection 记录该握手数且要求大于 0。QUEUE_C=0 要维持无此并发接收。C 侧外部 DMA 仍是单在途：新命令不得在前一命令数据/STS 退休前接受。
- 私有 C 区域逐字节记账：每 projection 24,576 bytes、390 个命令/数据终态 STS，12 个页尾短命令；写地址、keep、last、状态码都必须合法。每 7 拍一次的 W-channel backpressure 与延迟 STS 保留。最后一笔状态再额外延迟 32 cycles；写字节/状态未完成前禁止 DONE 或 IRQ。每个 projection 只允许一次终态通知。
- 汇总分离每 job cycles、每条输入/输出 accepted beats、A/B valid-under-backpressure、C output stalls、状态等待、read+compute overlap、result/C-write overlap。不要将端口级仿真周期换算为 DDR/PS/板级时延。

## 兼容、隔离与复现

- 00 与旧路径相比要求数值、载荷/输出顺序、页拆分、请求/状态数和默认参数行为一致；记录 cycle 与事件窗口差异，若不一致应归因并报告。
- 保留原测试已有的 descriptor 范围、generation 隔离、忙提交、abort/cancel、状态异常与终态检查。11 配置额外重点看 C 接收/AXI 写/STS 延迟交叠、取消/状态异常及清理；错误不能提前公布 DONE/IRQ 或释放 output lease。
- 独立输出目录：`build/pd01/verify/pd02-w0-00`、`...-10`、`...-01`、`...-11`。每目录留 vectors、Golden/结果、XSim 编译/展开/运行日志、W0_EVENTS、结构化 manifest/CSV、命令与 source hashes。此前已有 `w0-baseline-run` 不可覆盖。

## 尚待实现快照确认的接口点

TB 将从宏参数化的 MMIO 实例化传 `PREFETCH_B`/`QUEUE_C` 到其 projection 子实例，并从参数验证默认关闭。若 RTL 冻结前改变参数名/层级、读 request 语义或 C 状态端口，应先记录契约差异并更新本判据哈希，再绑定唯一快照运行。