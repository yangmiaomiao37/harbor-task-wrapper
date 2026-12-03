<p align="center">
  <img src="assets/banner.svg" alt="Harbor Task Wrapper — 明确规格、独立执行、宿主验收、可审阅补丁" width="100%">
</p>

<p align="center">
  <a href="https://github.com/yangmiaomiao37/harbor-task-wrapper/actions/workflows/tests.yml"><img src="https://github.com/yangmiaomiao37/harbor-task-wrapper/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/backends-Codex%20%7C%20Claude%20Code%20%7C%20Antigravity-6366f1?style=flat-square" alt="支持 Codex / Claude Code / Antigravity">
  <img src="https://img.shields.io/badge/python-3.9%2B-3776ab?style=flat-square" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/dependencies-纯标准库零依赖-10b981?style=flat-square" alt="纯标准库零依赖">
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux-64748b?style=flat-square" alt="macOS 与 Linux">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-0ea5e9?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <strong>把一句开发需求，变成明确规格、可检查的执行过程和可审阅的代码补丁。</strong>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="#实机对比演示">实机演示</a> ·
  <a href="#支持的-cli-后端">支持哪些 CLI</a> ·
  <a href="#三分钟开始">三分钟开始</a> ·
  <a href="docs/TRUST.md">信任边界</a> ·
  <a href="docs/EXAMPLES.md">实跑与示例</a>
</p>

---

这是一个本地 Python CLI 与 Agent Skill：先把需求编译为规格（`SPECIFICATION.md`）与验收脚本，再在独立工作目录与干净配置中调用 **Codex**、**Claude Code (`claude`)** 或 **Antigravity (`agy`)**，最后用宿主保留的检查脚本复验，交付可审阅补丁与完整报告。适用于可复现 Bug、功能开发、有测试的重构，以及具备机器可验收条件的任务。

> **当前版本：`0.1.0-alpha.1`** · 主要支持 Harbor-Lite 流程；容器导出仍属实验功能。项目独立维护，非 OpenAI、Anthropic、Google 或 Harbor 官方产品。

---

## 实机对比演示

同一模型、同一句提示词（生成无外部 CDN 依赖的单文件 `pelican.html`：“鹈鹕骑自行车沿海边前进”——双脚贴合踏板联动屈伸、翅膀摆动、头部轻微晃动、羽毛随风动、云朵与海浪循环、暂停/继续/重播、支持 `prefers-reduced-motion`），对比**默认噪音 `~/.codex`**、**纯净隔离配置**与**完整 `harbor-wrap`（自动编译 Chrome `getScreenCTM()` 几何校验器）**的实机产出：

<p align="center">
  <img src="assets/pelican_comparison.gif" alt="鹈鹕海岸骑行三组实机对比动图" width="100%">
</p>

- 🎬 **1600×900 24fps 高清对比视频（含 2× 脚踏/羽冠推近特写）**：[`assets/pelican_comparison.mp4`](assets/pelican_comparison.mp4)
- 🌐 **三版未修改实机成品（克隆后直接浏览器打开）**：[`1_default_codex.html`](examples/pelican-showdown/1_default_codex.html) · [`2_tier1_astra.html`](examples/pelican-showdown/2_tier1_astra.html) · [`3_tier3_harbor.html`](examples/pelican-showdown/3_tier3_harbor.html)
- 📊 **详细观察记录与耗时权衡**：[`examples/pelican-showdown/README.md`](examples/pelican-showdown/README.md) · [`docs/EXAMPLES.md`](docs/EXAMPLES.md#a-single-file-animation-comparison-pelican-coast-ride)

<details>
<summary><strong>展开查看高清整页并排对比与 4 相位局部特写连拍图</strong></summary>

![整页对比](assets/pelican_anim_hero.png)

![4 相位局部连拍](assets/pelican_anim_filmstrip.png)

</details>

---

## 它解决什么问题

| 日常直接跑 Agent 的痛点 | Harbor Task Wrapper 带来的变化 |
| :--- | :--- |
| 验收标准模糊、全靠事后肉眼兜底 | **执行前有契约**：自动生成 `SPECIFICATION.md`、公开检查 `check.py` 与宿主保留检查 `verify_hidden.py`。 |
| 直接改脏当前工作区、难以回滚 | **先审阅再落盘**：默认 `--apply none` 仅产 `patch.diff`；显式 `apply` 前会核对补丁/快照摘要与目标文件基线。 |
| 默认配置挂载插件/记忆/钩子干扰上下文 | **配置分离**：每次运行使用临时最小 `CODEX_HOME`，不复制个人配置与已安装技能。 |
| 只有一句“已修复”，缺乏过程证据 | **执行后有证据**：保留检查结果、运行轨迹、编译/执行用量计数与防篡改校验。 |
| 验收失败需要人工从头返工 | **失败可有限重试**：可选在同一 Codex 会话中携带失败报告续跑重试（`--auto-retry`）。 |

检查通过代表这些检查通过，不能替代对完整正确性或主观体验的判断。

---

## 支持的 CLI 后端

通过 `--backend codex | claude | agy`（或 `export HARBOR_WRAP_BACKEND=...`）即可切换底层 Agent CLI，还支持用 `--compiler-backend` 混搭“编译规格”与“求解代码”的后端：

| 后端 | 参数 / 命令 | 干净配置隔离 | 结构化编译 | 失败续跑（`--auto-retry`） | 验证状态 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Codex**（默认） | `--backend codex` (`codex`) | 临时最小化 `CODEX_HOME` | `--output-schema` | `codex exec resume --last` | 实机端到端 + Mock CI |
| **Antigravity（反重力）** | `--backend agy` (`agy`) | `--disable-slash-commands --settings "{}"` | `--json-schema <file>` | `--resume <conversation_id>` | 实机端到端（`examples/addition`）+ Mock CI |
| **Claude Code（CC）** | `--backend claude` (`claude`) | `--disable-slash-commands --strict-mcp-config` | `--json-schema <json>` | `--resume <session_id>` | CLI 参数对齐 + Mock CI |

```sh
# 使用 Antigravity（反重力 agy）—— 不传 --model 时自动使用 CLI 默认模型
python3 scripts/harbor_wrap.py solve --backend agy \
  --repo /path/to/repo --work-root /tmp/out-agy \
  "修复 Bug 并补充回归测试"

# 使用 Claude Code（claude）—— 同样无需强制传 --model
python3 scripts/harbor_wrap.py solve --backend claude \
  --repo /path/to/repo --work-root /tmp/out-claude \
  "修复 Bug 并补充回归测试"

# 混搭模式：用 Antigravity 编译规格与测试，用 Claude Code 求解
python3 scripts/harbor_wrap.py solve --compiler-backend agy --backend claude \
  --repo /path/to/repo --work-root /tmp/out-mixed \
  "修复 Bug 并补充回归测试"
```

---

## 三分钟开始

依赖：**Python 3.9+**、**Git**，以及至少一个受支持的 Agent CLI（**Codex**、**Claude Code `claude`** 或 **Antigravity `agy`**，支持 macOS / Linux，**核心脚本零第三方 Python 依赖**）。

```sh
git clone https://github.com/yangmiaomiao37/harbor-task-wrapper.git
cd harbor-task-wrapper
python3 -m unittest discover -s tests -v
```

上述测试使用模拟 `codex` / `claude` / `agy`，不消耗模型额度。接下来可在临时目录试用附带的加法 Bug 示例：

```sh
demo_dir="$(mktemp -d)"
cp -R examples/addition "$demo_dir/repo"

# 仅预览：不调用模型，不验收，不应用。
python3 scripts/harbor_wrap.py solve \
  --repo "$demo_dir/repo" --work-root "$demo_dir/preview" --dry-run \
  "修复 add(a, b)，补充负数回归测试"

# 方式 A：Codex（将这里替换为你的 Codex 账号可用的模型 ID）
export HARBOR_WRAP_MODEL="your-model-id"
python3 scripts/harbor_wrap.py solve \
  --backend codex --repo "$demo_dir/repo" --work-root "$demo_dir/result" --auto-retry 0 \
  "修复 add(a, b)，补充负数回归测试"

# 方式 B：Antigravity（agy）或 Claude Code（claude）—— --model 可选
# python3 scripts/harbor_wrap.py solve \
#   --backend agy --repo "$demo_dir/repo" --work-root "$demo_dir/result-agy" --auto-retry 0 \
#   "修复 add(a, b)，补充负数回归测试"

python3 scripts/harbor_wrap.py inspect "$demo_dir/result/run"
cat "$demo_dir/result/run/patch.diff"
python3 scripts/harbor_wrap.py apply --run-dir "$demo_dir/result/run"
```

> 每次请使用位于目标仓库之外（且不包含目标仓库）的新产物目录。程序会拒绝路径重合与非空产物目录；应用补丁前还会核对目标文件是否在运行期间被修改过。

---

## 两种使用方式

- **终端 CLI**：直接使用 `scripts/harbor_wrap.py`。`solve` 为一键完整流程；`init → 手动微调规格与检查 → run → inspect → apply` 适合先审题再执行。
- **Codex Skill**：
  ```sh
  python3 scripts/install_skill.py
  ```
  安装到 `~/.agents/skills/harbor-task-wrapper`（可用 `--dest` 指定路径，不覆盖已有安装），在 Codex 中用 `$harbor-task-wrapper` 调用。如使用 `agy`，也支持 `agy plugin validate . --strict` 与 `agy plugin install /absolute/path/to/harbor-task-wrapper`。

---

## 状态、模型和成本

- `preview`：仅生成执行计划，不调用模型或验收，不能应用（`--force` 也不例外）。
- `verified`：Lite 实际 Codex 执行与宿主检查全部通过。
- `failed`：执行或验收失败，保留报告供定位。
- 通过 `--model` 或 `HARBOR_WRAP_MODEL` 显式选择模型（不写死账号特有模型 ID）；`--compiler-model` 可单独指定编译模型；默认编译 `medium`、求解 `high`、单次超时 `600s`、默认最多 1 次重试（`--auto-retry 0` 可关闭）。
- 用量报告仅反映观测 token 计数，不等同于费用估算；真实编译、执行与重试均可能产生模型计费。
- 默认仅产出 `patch.diff`；显式传 `--apply inplace` 才会在验收通过后回流，`--apply branch` 会新建并切换 Git 分支。

---

## 使用边界

Lite 提供工作副本与配置分离，但生成的检查脚本在宿主机以当前用户权限运行，**应在可信仓库使用**（不是安全沙箱）。常见凭据文件名会从默认快照与编译上下文中排除，但这不是全面敏感信息检测；请勿直接公开原始运行目录。详见 [docs/TRUST.md](docs/TRUST.md)。

`--mode harbor` 目前仅提供实验性容器导出与 Harbor 命令调用，不含 Lite 的补丁回流，也未解析 Harbor reward；日常开发推荐使用默认 `lite`。我们提供可复现示例并保留验证范围，不承诺通用提分或固定 token 节省率。

---

## 开发与许可

本地测试与 GitHub Actions CI（Ubuntu & macOS）均不调用真实模型。欢迎围绕可复现 Bug、验收质量与可观察性贡献改进，参见 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [CHANGELOG.md](CHANGELOG.md)。本项目采用 [MIT](LICENSE) 许可。
