# ALL Topics — 跨论文横向对比矩阵

> 自动生成于 2026-12-17（共 14 篇深度解剖论文）。按 `Score -> Potential -> Rigor` 降序排列。

| ID | 论文标题 | 贡献层级 | 反馈闭环 | 结果严谨 | 潜力 | 总分 | 裁决 | 一句话锐评 |
|---|---|---|---|---:|---:|---:|---|---|
| [2612.13082](../papers/2612.13082.md) | OpticsLab: Can LLM Agents Run Laboratory Experiments? | system_data | static_bench | 5 | 5 | **5** | `STEAL_IDEA` | 通过引入物理世界的噪声和不确定性，戳破了LLM在科学实验中的‘懂理论、不会动手’的假象。 |
| [2612.13193](../papers/2612.13193.md) | Robota-RSI: Toward Unified Harness Pre-Training, Consolidation, and Post-Training for Robot-Use Agents | system_data | static_bench | 5 | 5 | **5** | `STEAL_IDEA` | 通过‘代码化’技能库并自动自我更新，让机器人学会了像程序员一样管理自己的能力。 |
| [2609.24972](../papers/2609.24972.md) | RRSI: Regularized Recursive Self-Improvement of Agent Harnesses | paradigm | static_bench | 5 | 5 | **5** | `STEAL_IDEA` | 让Agent自动改进自己，但别让它‘为了刷分而作弊’。 |
| [2602.16666](../papers/2602.16666.md) | Towards a Science of AI Agent Reliability | paradigm | static_bench | 5 | 5 | **5** | `STEAL_IDEA` | 模型准确率高不代表靠谱：建立一套涵盖一致性、鲁棒性、可预测性和安全性的‘AI工程可靠性’科学标准。 |
| [2612.18226](../papers/2612.18226.md) | CoWISE: Jointly Training LLM Agents and World Models to Express and Use World Information | paradigm | llm_judge | 4 | 5 | **5** | `STEAL_IDEA` | 不要让世界模型只去预测‘下一步长什么样’，要让它预测‘对完成任务最重要那部分’。 |
| [2612.08604](../papers/2612.08604.md) | The Autonomous Research Compiler for Physics-Verified Device Design | paradigm | hard_oracle | 4 | 5 | **4.5** | `TRACK` | 先把 138 万篇论文全文编译成带严格物理约束的器件图，再把唯一拍板权交给 49 个真实物理仿真软件，狠揭裸大模型设计物理器件“零拒答胡说八道”的硬伤；但建库烧了一年集群算力且对比占了专用软件的便宜。 |
| [2612.15967](../papers/2612.15967.md) | Your Research Loop Is Measuring Noise: Accept Rules for Autonomous Experimentation | mechanism | hard_oracle | 5 | 4.5 | **4.5** | `STEAL_IDEA` | 拿真实训练重跑 480 遍拆穿了“改完代码跑一次、涨了就保留”的幻觉：差不多一半没用的改动都会靠运气过关，跑自动实验前必须先测清楚系统本身有多抖。 |
| [2612.18769](../papers/2612.18769.md) | RSI-Compass: An Extensible Framework for Evaluating Autonomous Research, Self-Improvement, and Recursive Self-Improvement | system_data | hard_oracle | 4 | 4.5 | **4.5** | `STEAL_IDEA` | 开源了一套 2~8 小时真实科研隔离考场，揭穿了“让 AI 改代码容易在新题上翻车，反而是总结纯文本经验最稳”的规律；但标题主打的“越学越快”目前一行数据都没跑出来。 |
| [2612.15230](../papers/2612.15230.md) | Rethinking Search Agents Beyond Weights: Harness Evolution via Recursive Self-Improvement | mechanism | surrogate | 3 | 4.5 | **4** | `STEAL_IDEA` | 不改一行模型权重，光靠自动进化外围搜索脚手架就让 27B 小模型打赢 552B 大模型并省一半钱；但隐瞒了外层改代码用的是什么大模型、缺消融且没对比同类自进化方法。 |
| [2612.13254](../papers/2612.13254.md) | Spec2Repo: Benchmarking Coding Agents on Software Generation from Behavioral Specifications | system_data | static_bench | 5 | 4 | **4** | `STEAL_IDEA` | 抛弃基于参考代码的‘抄袭式’测评，回归到‘仅根据需求文档生成代码’的软件工程本质。 |
| [2612.03355](../papers/2612.03355.md) | LatentCommBench: Benchmarking and Diagnosing Latent Communication in Multi-Agent LLM Systems | system_data | static_bench | 5 | 4 | **4** | `TRACK` | latent communication（交换隐含状态）在多智能体系统中不仅不如文本，甚至还会带来污染和巨大的带宽浪费。 |
| [2602.06855](../papers/2602.06855.md) | AIRS-Bench: A Suite of Tasks for Frontier AI Research Science Agents | system_data | static_bench | 5 | 4 | **4** | `TRACK` | 让Agent自主研发AI算法，真正迈向自动化科研。 |
| [2610.23839](../papers/2610.23839.md) | DiscoveryRSI: Recursively Learning to Discover Valuable Hypotheses (incl. DFM-Bench) | mechanism | llm_judge | 3 | 4.5 | **3.8** | `TRACK` | 想让 AI 从自己写研究假设的历史里递归自进化，并提出极好的 5 层过程评测框架（DFM-Bench）；但全程没跑真实验导致越进化越保守（新颖性和重要性反降），且主打的 6.3% 领先数字存在严重时间窗与截断不公。 |
| [2611.40962](../papers/2611.40962.md) | InsightPro: Condensed Domain Knowledge as a First Step toward Autonomous Research | system_data | llm_judge | 3 | 4 | **3.5** | `STEAL_IDEA` | 把 25.6 万篇 AI 论文提前浓缩成“机制+难题”开源大表给 Agent 当选题外脑，思路很实用；但全篇零真实实验验证、近九成论文其实没读全文（大多只看摘要），且预算与对比不够干净。 |
