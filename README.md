# PrintPilot 3MF Converter — Bambu Lab A1 0.4 → 0.6 mm 喷嘴转换工具

[中文](#中文说明) · [English](#english)

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![CI](https://github.com/aiy365/printpilot-3mf-converter/actions/workflows/ci.yml/badge.svg)](https://github.com/aiy365/printpilot-3mf-converter/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/aiy365/printpilot-3mf-converter?display_name=tag)](https://github.com/aiy365/printpilot-3mf-converter/releases/latest)
[![Bambu Lab A1](https://img.shields.io/badge/Bambu%20Lab-A1-00AE42)](https://bambulab.com/)
[![Agent Plugins 1.0.0](https://img.shields.io/badge/Agent%20Plugins-1.0.0-6B5BFF)](https://github.com/agentplugins/agent-plugins-spec)
[![MIT License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

> 先判断 0.6 毫米喷嘴是否真的更合适，再生成方案。大喷嘴不是默认答案。

[下载最新版本](https://github.com/aiy365/printpilot-3mf-converter/releases/latest) · [变更记录](CHANGELOG.md) · [反馈问题](https://github.com/aiy365/printpilot-3mf-converter/issues/new)

## 中文说明

PrintPilot 3MF Converter 是一个开源的 Bambu Lab A1 0.4 → 0.6 毫米喷嘴转换工具，同时提供本地智能体技能（Agent Skill）与命令行工具（CLI）。它读取 Bambu Studio 三维制造格式（3MF）项目，结合用户明确选择的耗材预设（filament profile），生成三套 0.6 毫米候选方案，并调用 Bambu Studio 真实切片比较。

如果你正在寻找“Bambu A1 0.6 喷嘴参数”“0.4 转 0.6 三维制造格式（3MF）”“Bambu Studio 耗材预设迁移”或“换大喷嘴是否更快”，这个工具会用模型级切片证据回答，而不是只给一组通用参数。

它解决的不是“把墙数从 5 改成 3”这么简单的问题，而是判断：

- 原模型的真实墙壳、顶壳和底壳厚度是多少；
- 换成 0.6 毫米后，路径数是否真的减少；
- 最大体积流量（MVS）是否抵消了大喷嘴的速度优势；
- 缝隙填充（gap infill）是否因为线宽不匹配而大量增加；
- 真实切片后的时间、耗材和细节损失是否值得换喷嘴。

最终结论可以是“保持 0.4 毫米”，而不是强行推荐 0.6 毫米。

### 典型使用场景（Use cases）

- 把下载到的 Bambu Lab A1 0.4 毫米三维制造格式（3MF）项目转换为 0.6 毫米候选方案。
- 比较 0.4 与 0.6 毫米喷嘴的真实打印时间、耗材消耗和细节风险。
- 将五道 0.4 毫米墙按真实毫米厚度迁移到三道或四道 0.6 毫米墙。
- 检查聚对苯二甲酸乙二醇酯改性材料（PETG）或聚乳酸（PLA）耗材预设是否兼容 A1 0.6 毫米。
- 诊断大喷嘴因最大体积流量（MVS）或缝隙填充（gap infill）而没有明显提速的原因。

### Bambu Lab A1 0.4 → 0.6 毫米转换能力

- 读取 Bambu Studio 三维制造格式（3MF）项目中的机器、喷嘴、材料和关键工艺设置。
- 按实际挤出线宽计算墙壳毫米厚度，而不是机械复制墙数。
- 按实际层高与显式毫米值迁移顶壳和底壳厚度。
- 生成 0.6 毫米快速、均衡、保守三套候选及原始 0.4 毫米控制组。
- 调用本机 Bambu Studio 完成真实切片，并校验导出的三维制造格式（3MF）。
- 比较打印时间、耗材、关键路径时间、缝隙填充占比与材料流量限制。
- 在厂家只有 0.4 毫米预设时，对比兼容的 Bambu 官方 0.6 毫米预设；关键参数安全时采用官方预设，并保留质量差异说明。
- 输出机器可读的 JavaScript 对象表示法（JSON）报告与人类可读的 Markdown 报告。

### 当前支持边界

- 仅支持 Windows、Bambu Studio、Bambu Lab A1、0.4 → 0.6 毫米喷嘴迁移。
- 目标盘必须是单材料；多盘项目需要逐盘处理。
- 不自动旋转模型、修改计算机辅助设计（CAD）、改变填充策略或发送到打印机。
- 不提供有限元分析（FEA）、额定承载能力或工程认证。
- 输出是候选制造方案；打印前必须在 Bambu Studio 中检查预览。

### 安装要求

- Python 3.11 或更高版本
- 已安装 Bambu Studio；默认目录为 `C:\Program Files\Bambu Studio`
- Bambu Lab A1 的 0.4 毫米三维制造格式（3MF）源项目
- 明确选择且兼容 A1 0.6 毫米的耗材预设

#### 从正式版本安装

命令行用户可直接安装首个正式版本的 Python 轮子包（wheel）：

```powershell
python -m pip install https://github.com/aiy365/printpilot-3mf-converter/releases/latest/download/printpilot-0.1.0-py3-none-any.whl
printpilot --help
```

智能体用户可从 [Releases](https://github.com/aiy365/printpilot-3mf-converter/releases/latest) 下载 `printpilot-agent-plugin-v0.1.0.zip`，按所用智能体客户端的本地插件方式导入。智能体插件规范只定义可移植包结构，不规定统一安装命令。

#### 从源码安装

```powershell
git clone https://github.com/aiy365/printpilot-3mf-converter.git
cd printpilot-3mf-converter
python -m pip install -e .
```

如果 Bambu Studio 安装在其他位置，可传入 `--bambu-home`，或设置环境变量 `BAMBU_STUDIO_HOME`。

### 命令行用法

先检查源项目：

```powershell
printpilot inspect "D:\models\part.3mf"
```

列出 Bambu Studio 内置、声明兼容 A1 0.6 毫米的耗材预设：

```powershell
printpilot filaments --material PETG
```

使用内置耗材预设生成完整比较：

```powershell
printpilot plan "D:\models\part.3mf" `
  --material PETG `
  --filament-profile "Bambu PETG Basic @BBL A1 0.8 nozzle.json" `
  --priority balanced `
  --plate 1
```

预设文件名中的喷嘴尺寸不一定等于兼容范围；工具会读取预设内容，确认其中是否声明兼容 `Bambu Lab A1 0.6 nozzle`。

如果厂家预设本身支持 A1 0.6 毫米：

```powershell
printpilot plan "D:\models\part.3mf" `
  --material PETG `
  --filament-profile-file "D:\profiles\manufacturer-petg.bbsflmt" `
  --priority balanced `
  --plate 1
```

如果厂家只有 0.4 毫米预设，可将它作为参考证据，与所选官方 0.6 毫米预设比较：

```powershell
printpilot plan "D:\models\part.3mf" `
  --material PLA `
  --filament-profile "Bambu PLA Matte @BBL A1.json" `
  --reference-filament-profile-file "D:\profiles\manufacturer-pla-matte-04.json" `
  --priority balanced `
  --plate 1
```

每次运行会创建独立的 `runs/<运行编号>/` 目录，不会覆盖源文件。报告会给出“保持 0.4 毫米”“可以换 0.6 毫米”或“仅为强度换 0.6 毫米”的明确结论。

### 反馈与可复现信息

如需报告问题，请在 [GitHub Issues](https://github.com/aiy365/printpilot-3mf-converter/issues/new) 中附上版本号、完整命令、错误信息及生成的 Markdown/JSON 报告。仅在确认不含私有模型、账号或本地敏感路径后上传 3MF 与耗材预设。

### 智能体插件规范

仓库遵循[智能体插件规范（Agent Plugins Specification）1.0.0](https://github.com/agentplugins/agent-plugins-spec)：

- 根目录 `plugin.json` 使用官方 1.0.0 模式（schema）。
- 智能体技能（Agent Skill）位于 `skills/convert-3mf-to-06/`。
- 核心实现位于 `src/printpilot/`；技能入口只调用同一套实现，避免维护重复逻辑。

规范定义的是可移植打包格式，不规定各智能体客户端的安装命令。请按所用客户端的插件加载方式导入本仓库根目录。

### 安全说明

本项目不会自动启动打印，也不会承诺零件强度。材料状态、机器校准、模型方向、疲劳寿命和实际使用环境仍需用户验证。不要把输出用于人身安全、吊装、医疗或其他失效后可能造成伤害的场景。

<a id="english"></a>

## Bambu Lab A1 3MF Nozzle Converter — English

PrintPilot 3MF Converter is an open-source Windows tool, Agent Skill, and Python CLI for converting Bambu Lab A1 projects from a 0.4 mm to a 0.6 mm nozzle. It inspects a Bambu Studio 3MF, binds an explicitly selected filament profile, generates three 0.6 mm candidates, slices them with the installed Bambu Studio, and compares them against the original 0.4 mm baseline.

The tool does not assume that a larger nozzle is faster. It evaluates physical shell thickness, top/bottom thickness, volumetric-flow limits, gap-infill growth, print time, material use, and detail risk. Keeping the 0.4 mm nozzle is a valid formal recommendation.

### Use cases

- Convert a downloaded Bambu Lab A1 0.4 mm 3MF into validated 0.6 mm candidates.
- Compare actual 0.4 vs 0.6 mm nozzle print time and material use.
- Preserve physical wall and top/bottom thickness instead of copying wall or layer counts.
- Validate PLA and PETG filament-profile compatibility for the A1 0.6 mm nozzle.
- Explain why volumetric-flow limits or gap infill can cancel the expected speed gain.

### Features

- Physical shell migration based on actual outer/inner extrusion widths.
- Physical top and bottom thickness migration across layer-height changes.
- Baseline plus fast, balanced, and conservative 0.6 mm candidates.
- Real Bambu Studio slicing and exported 3MF validation.
- Filament-profile compatibility checks for A1 0.6 mm.
- Manufacturer-to-official profile comparison when only a 0.4 mm manufacturer preset exists.
- JSON and Markdown evidence reports with an explicit nozzle recommendation.

### Scope and requirements

- Windows, Python 3.11+, Bambu Studio, and Bambu Lab A1.
- Source: a 0.4 mm Bambu Studio 3MF.
- Target: a single-material plate using an explicitly selected A1 0.6-compatible filament profile.
- Multi-plate projects are processed one plate at a time.

This project does not modify CAD geometry, perform FEA, certify load capacity, or send jobs to a printer. Always inspect the generated project in Bambu Studio before printing.

### Install

Install the versioned wheel from the latest release:

```powershell
python -m pip install https://github.com/aiy365/printpilot-3mf-converter/releases/latest/download/printpilot-0.1.0-py3-none-any.whl
printpilot --help
```

Agent users can download `printpilot-agent-plugin-v0.1.0.zip` from the [latest release](https://github.com/aiy365/printpilot-3mf-converter/releases/latest) and import it using their client's local-plugin workflow.

For an editable source installation:

```powershell
git clone https://github.com/aiy365/printpilot-3mf-converter.git
cd printpilot-3mf-converter
python -m pip install -e .
```

See the Chinese section above for complete command examples. Run `printpilot --help` for all options.

### Agent Plugins compatibility

The repository follows [Agent Plugins Specification 1.0.0](https://github.com/agentplugins/agent-plugins-spec). The manifest is `plugin.json`, and the skill is stored under `skills/convert-3mf-to-06/`. Installation is client-specific because the specification defines the portable package format, not a universal installation command.

### Safety

Generated plans are engineering candidates, not guarantees or certifications. Validate material condition, calibration, orientation, dimensions, fatigue behavior, and the real operating environment before use.

PrintPilot is an independent open-source project and is not affiliated with or endorsed by Bambu Lab.

### Feedback

Open a [GitHub issue](https://github.com/aiy365/printpilot-3mf-converter/issues/new) with the version, exact command, error output, and generated Markdown/JSON report. Do not upload proprietary 3MF files, account data, or sensitive local paths.

## License

MIT. See [LICENSE](LICENSE).
