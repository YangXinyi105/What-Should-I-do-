# FreeHour 中文说明（v4.2.0）

> 本文是 `README.md` 的中文简要说明，方便组内同学快速上手。若与英文文档有出入，以英文文档为准。

## 1. 项目简介

FreeHour（"What should I do?"）是 Thematic Project 1CWK100 第 8 组的大作业：一个**情境感知、可解释的空闲时间活动推荐系统**。
用户输入**空闲时长、预算、和谁一起、精力状态、天气**等情况，系统从武汉周边 180 个休闲活动中推荐最多 6 个，并说明每一条推荐的理由。

| 项目 | 内容 |
|---|---|
| 数据 | 180 个武汉周边活动，10 个类别，61 个兴趣标签（团队自建数据集） |
| 算法 | 置信度加权的混合推荐：基于内容（TF-IDF）+ 基于物品的协同过滤 + 热度，配合情境过滤、MMR 多样性重排和自然语言解释 |
| 技术栈 | Python 3.10+、Flask、SQLite、NumPy、scikit-learn；前端为原生 HTML/CSS/JavaScript，无需构建 |
| 质量 | 220 个 pytest 用例、Playwright 浏览器回归测试、ruff 检查、覆盖率 ≥ 75%、依赖安全审计；GitHub Actions 在 Ubuntu 和 Windows 上运行 |
| 隐私 | 设置时选择是否个性化、个性化开关、可编辑兴趣标签、数据导出、注销账号 |

## 2. 快速开始

**Windows：** 双击 `双击启动FreeHour.bat`。第一次运行会自动创建 `.venv` 并安装固定版本的依赖，然后在浏览器中打开 FreeHour。

**命令行（任意系统）：**

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux：. .venv/bin/activate
python -m pip install -r requirements.txt
python run.py                     # 打开 http://127.0.0.1:5000
```

演示账号：`demo` / `freehour-demo`（共享账号，不能删除；想保存自己的数据请注册个人账号）。

| 命令 / 文件 | 作用 |
|---|---|
| `python run.py --port 5050` | 5000 端口被占用时换端口 |
| `python run.py --open-browser` | 启动后自动打开浏览器 |
| `python run.py --reset` / `重置数据并启动.bat` | 重建数据库（会删除所有账号和评分，先停止其他服务器并备份 `instance/`） |
| `python -m pytest -q` / `运行测试.bat` | 运行全部测试，应显示 `220 passed` |
| `python -m freehour.catalogue` | 校验活动数据表 `activities.csv` |
| `python -m evaluation.evaluate --verify` | 校验已发布的离线评估结果 |
| `python -m evaluation.benchmark` | 响应时间测试 |

Python 3.12 支持全部流程；Python 3.10 可以运行程序、测试和数值评估；重新生成评估图表需要 Python 3.11 及以上。

## 3. 主要功能

1. **登录 / 注册**：也可以点 "Try the demo account" 使用共享演示账号。连续输错 5 次密码会锁定 5 分钟（重启也不会解除）。
2. **首次设置（4 步）**：是否同意个性化 → （可选）最多选择 15 个兴趣标签，也可以一个都不选 → 填写精力、室内外、预算偏好 → （可选）给几个熟悉的活动打分。
   选择 "No thanks" 会直接完成设置，不保存任何兴趣、偏好或评分。
3. **Discover（推荐页）**：设置时长、预算、同伴、精力、天气、时段以及"低碳优先 / 少看屏幕 / 无障碍 / 包含做过的"开关，
   点击 "Find something to do" 得到最多 6 条推荐。每张卡片有匹配分、推荐理由和 "Why this?" 详情，
   详情里会显示这张卡片实际使用的协同过滤权重及其依据（相似邻居数量、覆盖率、平均相似度）。
4. **反馈**：喜欢 ♥、收藏 🔖、不感兴趣 👎、做过并打分 ✓，全部可以撤销，撤销后画像完全恢复。
5. **Explore**：浏览、搜索、筛选、排序全部 180 个活动。
6. **Profile**：个性化开关、兴趣标签管理、收藏、评分、隐藏列表、导出 JSON 数据、永久删除个人账号。
7. **How it works / Insights**：算法说明页和数据 / 评估结果页（无需登录）。

详细操作见 `docs/USER_GUIDE.md`，每个页面的截图和说明见 `docs/PRODUCT_TOUR.md`。

![Discover 推荐页：左侧填写当前情况，右侧是 6 条带理由的推荐](../images/screens/06-discover-recommendations.jpg)

*Discover 推荐页。左侧面板填写"现在的情况"（时长 2 小时、预算 ¥50、和朋友一起、精力中等、晴天下午、低碳优先），
右侧是推荐结果：每张卡片有匹配分（满分 100）、属性标签、最多 3 条推荐理由和 "Why this?" 详情。
顶部提示说明这 6 条是从 34 个符合条件的活动中选出来的。*

![User journey 功能地图：登录、4 步设置向导和登录后的 5 个页面](../images/diagrams/user-journey.png)

*整个应用的功能地图。新账号先完成 4 步设置向导（左），登录后顶部导航有 5 个页面（右）。每张卡片都可以喜欢、收藏、
不感兴趣、做过并打分，所有操作都会在 Profile 里列出并可以撤销。"How it works" 和 "Insights" 不需要登录。*

## 4. 推荐算法简述

```
n = 用户评过分或有过反馈的活动数
有效邻居 = 与候选活动 i 的 ItemCF 相似度 >= 0.15 的已评活动
alpha[i] = 0.30 × n/(n+8) × 有效邻居平均相似度 × 覆盖率（有效邻居数 / n）
口味分[i] = (1 - alpha[i]) × 内容分[i] + alpha[i] × 协同过滤分[i]
相关度[i] = 0.90 × 口味分[i] + 0.10 × 热度[i]
最终排序 = 相关度 × (0.75 + 0.25 × 情境契合度) → MMR 多样性重排 → 生成解释
```

- **预算、天气安全、季节、无障碍**是硬性规则，永远不放宽；**时段、时长、同伴、室内外**在可推荐的新活动不足 6 个时依次放宽，并告诉用户实际放宽了什么。
- 新用户或没有相似邻居时，协同过滤权重为 0，完全依靠内容推荐；v4.2.0 改为对每个候选活动单独计算权重（旧版对所有候选统一用一个权重）。
- 公式细节见 `docs/ALGORITHM.md`，评估方法见 `evaluation/PROTOCOL.md`。

![推荐流程图：从一次 POST 请求到最多 6 张带解释的卡片](../images/diagrams/recommendation-pipeline.png)

*推荐流程（图中常数与代码一致）。第 1–4 步生成候选集：去掉已展示、不感兴趣和已评分的活动，应用硬性规则，
不足 6 个时依次放宽软性规则。第 5–7 步给每个候选活动打分：内容分、协同过滤分、热度分各自缩放到 0–1，
协同过滤权重 alpha_i 按每个候选活动单独计算。第 8–10 步乘以情境契合度，用 MMR 做多样性重排，
可选加入一张"探索"卡片，最后生成推荐理由和 "Why this?" 依据。*

### 演示账号上的协同过滤依据

![演示账号 "Why this?"：协同过滤占比 1.08%，12 个活动中有 2 个相似邻居](../images/screens/19-demo-cf-evidence.jpg)

| 页面显示 | 数值 | 含义 |
|---|---|---|
| 历史系数 n/(n+8) | 0.600 | 演示账号评过分或有反馈的活动 n = 12，12 / 20 = 0.6 |
| 有效邻居 | 2 / 12 | 其中 2 个活动与这张卡片的相似度 ≥ 0.15 |
| 覆盖率 | 16.67% | 2 / 12 |
| 平均相似度 | 0.360 | 这 2 个邻居的平均相似度 |
| **协同过滤占比** | **1.08%** | 0.30 × 0.600 × 0.360 × 0.1667 = 0.0108 |

占比很小是有意设计的：协同过滤模型是用模拟评分训练的，所以只有在用户有足够相关历史时才给它权重。
在离线评估的全部"用户–未看过活动"组合上，新规则的平均协同过滤权重约 0.8%，旧规则（统一 30%）约 29.5%，
而排序准确率基本相同。详见 `docs/EVALUATION_RESULTS.md`。

## 5. 目录结构

```
freehour/
  app.py            Flask 应用和全部 REST API
  auth.py           密码哈希（PBKDF2）、会话、登录限流
  db.py             SQLite 表结构、文件识别与版本检查、初始化数据、演示账号
  catalogue.py      读取并校验活动数据
  synthetic.py      生成模拟用户和评分
  recommender/      推荐算法：features、content、collaborative、context、hybrid、metrics
  data/             activities.csv（180 条）、tags.json（61 个标签）
  static/           前端页面：index.html、css/、js/
evaluation/         离线评估、性能测试、结果发布与校验
docs/               架构、API、算法、测试、数据说明、安全测试计划、发布说明等
tests/              pytest 测试和 browser_smoke.cjs 浏览器测试
```

## 6. 团队分工

| 成员 | 负责内容 |
|---|---|
| Hongkai Zeng | 组长兼 Scrum Master；REST API、认证、情境引擎、混合排序、CI |
| Qing Haoxiang | 质量与评估；测试、评估方案、安全测试计划、性能测试、发布管理 |
| Zhang Yinghe | 数据与数据库；活动数据、校验器、表结构、版本检查、模拟用户、内容特征、问卷分析、数据说明 |
| Yang Xinyi | UX/UI 与前端；v3.0 界面改版 |
| Zhao Xuan | 伦理与隐私；隐私相关页面、README、交接文档、致谢；演示视频 |
| Wang Zijun | 基于物品的协同过滤和矩阵分解对比模型 |

协作流程见 `CONTRIBUTING.md`：从最新 `main` 建分支 → 提交 → 用模板开 PR 并关联 Trello 卡片 → 非作者成员审阅 → CI 全部通过后合并。

## 7. 常见问题

| 问题 | 解决办法 |
|---|---|
| `pip install` 很慢或失败 | 换国内镜像：`python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple` |
| 启动提示 "Database version ... cannot be opened" 或 "Cannot identify a complete FreeHour database" | 数据库不是 v4 或已损坏，程序没有改动它。先备份，再用 `python run.py --reset` 新建 |
| `--reset` 提示 "SQLite has active or unrecovered files" | 还有服务器在使用数据库，先关闭所有 FreeHour 窗口再重试 |
| 5000 端口被占用 | `python run.py --port 5050`，然后打开 http://127.0.0.1:5050 |
| 页面提示 "The account changed in another tab" | 在别的标签页切换了账号，刷新页面即可 |
| 页面提示 "The database is busy" | 稍等一秒重试 |
| 背景视频不显示 | 默认是本地粒子动画；视频场景需要在页脚 Scene 菜单中手动选择并联网 |
| 登录提示 "Too many attempts" | 该账号连续输错 5 次，等 5 分钟 |

## 8. 文档索引

| 文档 | 内容 |
|---|---|
| `README.md` | 英文总说明、评估结果 |
| `docs/USER_GUIDE.md` | 用户使用指南 |
| `docs/PRODUCT_TOUR.md` | 图文导览：每个页面的截图和详细说明 |
| `docs/EVALUATION_RESULTS.md` | 评估结果详解：三个种子的对比、冷启动、多样性、协同过滤权重、响应时间 |
| `docs/PROJECT_PROCESS.md` | 项目过程：需求简报、用户画像、MoSCoW 用户故事、需求追溯、PR 历史、经验教训、后续计划 |
| `docs/ARCHITECTURE.md` | 系统架构、启动流程、数据表、可调参数 |
| `docs/API.md` | REST API 接口说明 |
| `docs/ALGORITHM.md` | 推荐算法公式 |
| `docs/TESTING.md` | 测试、质量检查、CI、评估和性能测试 |
| `docs/DATASHEET.md` | 数据集说明 |
| `docs/SECURITY_TEST_PLAN.md` | 安全测试计划 |
| `docs/RELEASE_NOTES_v4.2.0.md`、`docs/RELEASE_CHECKLIST.md` | 发布说明和发布检查清单 |
| `HANDOVER.md` | 交接指南：常见改动、已知问题、后续计划 |
| `CONTRIBUTING.md` | 团队协作规范 |
| `CHANGELOG.md` | 版本更新记录 |
