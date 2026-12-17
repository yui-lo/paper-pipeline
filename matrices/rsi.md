# Topic: rsi — 跨论文横向对比矩阵

> 自动生成于 2026-12-17（共 3 篇深度解剖论文）。按 `Score -> Potential -> Rigor` 降序排列。

| ID | 论文标题 | 贡献层级 | 反馈闭环 | 结果严谨 | 潜力 | 总分 | 裁决 | 一句话锐评 |
|---|---|---|---|---:|---:|---:|---|---|
| [2612.18769](../papers/2612.18769.md) | RSI-Compass: An Extensible Framework for Evaluating Autonomous Research, Self-Improvement, and Recursive Self-Improvement | system_data | hard_oracle | 4 | 4.5 | **4.5** | `STEAL_IDEA` | 开源了一套 2~8 小时真实科研隔离考场，揭穿了“让 AI 改代码容易在新题上翻车，反而是总结纯文本经验最稳”的规律；但标题主打的“越学越快”目前一行数据都没跑出来。 |
| [2612.15230](../papers/2612.15230.md) | Rethinking Search Agents Beyond Weights: Harness Evolution via Recursive Self-Improvement | mechanism | surrogate | 3 | 4.5 | **4** | `STEAL_IDEA` | 不改一行模型权重，光靠自动进化外围搜索脚手架就让 27B 小模型打赢 552B 大模型并省一半钱；但隐瞒了外层改代码用的是什么大模型、缺消融且没对比同类自进化方法。 |
| [2610.23839](../papers/2610.23839.md) | DiscoveryRSI: Recursively Learning to Discover Valuable Hypotheses (incl. DFM-Bench) | mechanism | llm_judge | 3 | 4.5 | **3.8** | `TRACK` | 想让 AI 从自己写研究假设的历史里递归自进化，并提出极好的 5 层过程评测框架（DFM-Bench）；但全程没跑真实验导致越进化越保守（新颖性和重要性反降），且主打的 6.3% 领先数字存在严重时间窗与截断不公。 |
