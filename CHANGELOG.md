# 变更记录 / Changelog

本项目遵循[语义化版本（Semantic Versioning）](https://semver.org/lang/zh-CN/)。

## [0.1.0] - 2026-08-10

首个正式公开版本。

### 新增 / Added

- 读取 Bambu Studio 3MF 中的机器、喷嘴、材料与关键工艺设置。
- 以实际线宽和层高迁移墙壳、顶壳与底壳的物理厚度。
- 生成快速、均衡、保守三套 0.6 mm 候选方案，并保留原始 0.4 mm 控制组。
- 绑定明确选择且兼容 A1 0.6 mm 的耗材预设；支持厂家 0.4 mm 参考预设与 Bambu 官方 0.6 mm 预设比较。
- 调用本机 Bambu Studio 真实切片，比较时间、耗材、最大体积流量限制、缝隙填充和细节风险。
- 输出 JSON 与 Markdown 证据报告，并允许正式建议继续使用 0.4 mm 喷嘴。
- 提供 Python 命令行工具、本地智能体技能（Agent Skill）和符合 Agent Plugins Specification 1.0.0 的插件清单。
- 增加自动化测试、安装包构建与 GitHub 持续集成。

### 已知边界 / Known limitations

- 仅支持 Windows、Bambu Studio、Bambu Lab A1 和 0.4 → 0.6 mm 喷嘴迁移。
- 每次处理一个单材料盘；不修改 CAD、不执行有限元分析、不发送打印任务。
- 输出属于候选制造方案，必须在 Bambu Studio 中检查预览并通过实物验证。

[0.1.0]: https://github.com/aiy365/printpilot-3mf-converter/releases/tag/v0.1.0
