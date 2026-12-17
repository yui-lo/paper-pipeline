# Paper Pipeline

一个自动化的 AI 论文筛选与审计工作流。

## 主要功能
* **自动筛选**：从 HuggingFace Trending 等来源自动拉取论文 RAW 列表。
* **AI 审计**：基于费曼/Karpathy 标准，自动生成简洁、人话的审计报告。
* **一键同步**：自动生成研究总表、对比矩阵与脑图。

## 快速安装
1. **克隆项目**:
   ```bash
   git clone https://github.com/yui-lo/paper-pipeline.git
   cd paper-pipeline
   ```
2. **配置赛道**: 
   将 `config.json.example` 重命名为 `config.json`，并填入你关注的研究领域。
3. **设置自动化**: 
   运行 `./setup.sh`，将管线注册为定时任务。

## ⚠️ 安全提示
**请务必确保 `config.json` 包含在 `.gitignore` 中，切勿将其提交到公开仓库，以防隐私泄露！**
