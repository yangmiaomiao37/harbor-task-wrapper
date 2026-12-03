# Harbor Task Wrapper

**把一句开发需求，变成明确规格、可检查的执行过程和可审阅的代码补丁。**

[English](README.md) · [信任边界](docs/TRUST.md) · [实跑与示例](docs/EXAMPLES.md)

这是一个本地 Python CLI 和 Agent Skill。它先把需求编译为规格与验收脚本，再在独立工作目录调用 Codex，最后用宿主保留的检查脚本复验，交付补丁及报告。适用于可复现 Bug、功能开发、有测试的重构，以及具备结构验收条件的出题任务。

当前版本为 **`0.1.0-alpha.1`**。主要支持 Harbor-Lite 流程；容器导出仍属实验功能。项目独立维护，不是 OpenAI 或 Harbor 官方产品，也未上架官方插件市场。

## 它解决什么问题

- **执行前有契约**：需求被写成 `SPECIFICATION.md`，公开检查与宿主保留检查同时生成。
- **执行后有证据**：留下检查结果、运行轨迹、编译与执行两阶段用量，以及实际补丁。
- **先审阅再落盘**：默认 `--apply none`，原仓库不自动接收补丁；需要时显式应用。
- **配置分开**：临时最小 `CODEX_HOME` 不复制个人配置与已安装技能。宿主策略和运行时要求仍然生效。
- **失败可定位**：检查失败可在同一 Codex 会话中有限重试，避免无限运行。

检查通过代表这些检查通过，不能替代对完整正确性、题目质量或实际难度的判断。

## 三分钟开始

依赖：Python 3.9+、Git，以及支持 `codex exec`、JSON 输出、JSON Schema 和 `unified_exec` 的 Codex CLI。真实运行还需要可用的 Codex 登录与模型权限。支持 macOS、Linux；核心脚本没有第三方 Python 依赖。

```sh
git clone https://github.com/yangmiaomiao37/harbor-task-wrapper.git
cd harbor-task-wrapper
python3 -m unittest discover -s tests -v
```

上述测试使用模拟 Codex，不消耗模型额度。先在临时目录试用附带的加法 Bug：

```sh
demo_dir="$(mktemp -d)"
cp -R examples/addition "$demo_dir/repo"

# 仅预览：不调用模型，不验收，不应用。
python3 scripts/harbor_wrap.py solve \
  --repo "$demo_dir/repo" --work-root "$demo_dir/preview" --dry-run \
  "修复 add(a, b)，补充负数回归测试"

# 将这里替换为你的 Codex 账号可用的模型 ID。
export HARBOR_WRAP_MODEL="your-model-id"

# 真实运行：编译和求解都会消耗模型用量。
python3 scripts/harbor_wrap.py solve \
  --repo "$demo_dir/repo" --work-root "$demo_dir/result" --auto-retry 0 \
  "修复 add(a, b)，补充负数回归测试"

python3 scripts/harbor_wrap.py inspect "$demo_dir/result/run"
cat "$demo_dir/result/run/patch.diff"
python3 scripts/harbor_wrap.py apply --run-dir "$demo_dir/result/run"
```

每次使用新的产物目录。产物目录必须位于目标仓库之外，且不能包含目标仓库。程序会拒绝路径重合与非空产物目录，避免清理时损坏源码。应用补丁前还会核对目标文件是否在运行期间被用户改过。

## 两种使用方式

**终端**：直接使用 `scripts/harbor_wrap.py`。`solve` 为完整流程；`init → 编辑规格与检查 → run → inspect → apply` 适合先审题再执行。`init` 生成的是需编辑的脚手架。

**Codex Skill**：

```sh
python3 scripts/install_skill.py
```

安装到 `~/.agents/skills/harbor-task-wrapper`，同时包含独立可运行的脚本；已有安装不会被覆盖。在 Codex 中用 `$harbor-task-wrapper` 调用。也可以用 `--dest` 指定安装位置。插件可由模型按技能描述选择，但不会通过 hook 劫持所有请求。

如果你使用 agy，可执行 `agy plugin validate . --strict` 和 `agy plugin install /absolute/path/to/harbor-task-wrapper`。agy 不是终端运行的必要依赖。

## 状态、模型和成本

- `preview`：没有执行模型或验收，不能作为通过结果应用，`--force` 也不例外。
- `verified`：Lite 的实际 Codex 执行与宿主检查成功。
- `failed`：执行或验收失败，保留报告供定位。
- `--model` 或 `HARBOR_WRAP_MODEL` 选择模型；不再写死账号特有的默认型号。
- 编译模型可用 `--compiler-model` 单独选择；默认编译 `medium`、执行 `high`。
- 编译和单次执行默认各 600 秒，默认最多一次重试。`--auto-retry 0` 禁用重试；超时按每次尝试计算。
- 用量报告不等于费用估算。真实编译、执行及重试均可能收费。

默认只产补丁。指定 `--apply inplace` 才会在验收通过后回流；`--apply branch` 会新建并切换 Git 分支。

## 使用边界

Lite 提供工作副本与配置分离。生成的检查脚本在宿主机以当前用户权限运行，应在可信仓库使用。常见凭据文件名会从默认快照和编译上下文中排除，但这不是全面的敏感信息检测；不要直接公开原始运行目录。自定义模型供应商配置不会自动带入临时 Codex home。

`--mode harbor` 目前只提供实验性容器导出和 Harbor 命令调用，没有 Lite 的补丁回流，也未解析 Harbor reward。容器端到端与跨版本兼容性尚未认证；推荐先使用默认 `lite`。

我们提供真实示例并保留验证范围，不承诺通用提分、固定 token 节省率，或一次运行就能证明 benchmark 难度。

## 开发与许可

本地测试和 CI 不调用真实模型。欢迎围绕可复现 Bug、验收质量和运行可观察性贡献改进，参见 [CONTRIBUTING.md](CONTRIBUTING.md)。采用 [MIT](LICENSE) 许可。
