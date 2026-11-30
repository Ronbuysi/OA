# OA v1.5 Audit Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 修复已确认的 14 项缺陷，完成小窗口 UI 改进与可重复测试，交付修复版 ZIP。
**Architecture:** 原 ZIP 的独立副本；以职责明确的小模块承载文件操作与运行状态。使用合成数据验证，原始文件不变。
**Tech Stack:** Python 3.14/PySide6/Pillow/openpyxl/psd-tools/SQLite/pytest/JSX。

基线路径：../OA-main/visual_workbench_ui；实施路径：本目录。Python 为 C:/Users/86135/AppData/Local/Python/pythoncore-3.14-64/python.exe。
测试命令：设置 QT_QPA_PLATFORM=offscreen，PYTHONPATH 指向 ../../review_deps_psd，再运行 python -m pytest -q。
本任务交付源码而非合并旧仓库，使用原/新目录对比替代与不相干 Git HEAD 的差异。

### Task 1：归档与撤销（独立实施者，父代理并行处理无共享文件的 UI/产品任务）
Files: visual_workbench/organizer.py, ui/organizer_view.py, tests/test_organizer.py
- [ ] 把审查的保护目录、过期计划、日志失败、既有空目录复现改为 pytest 断言：protected.exists()；undo 后 historic.exists()；preexisting_empty.exists()。
- [ ] 在修复前运行这些测试并记录预期失败。
- [ ] 执行时验证当前保护及归档目标，拒绝失效计划；后处理不重排历史目录，仅汇总本次涉及月份。
- [ ] 为移动和目录创建维护可持久化恢复记录，异常明确报告。撤销只清理本次创建目录，旧记录保守兼容。
- [ ] 测试成功/部分失败/跨月份/重复撤销，并分别做需求符合性与代码质量复核。

### Task 2：清洗与索引（Task 1 完成后交给新实施者）
Files: visual_workbench/cleaner_core.py, scanner.py, repository.py, tests/test_data_integrity.py
- [ ] 先测试清洗前后 data_type == 's'、字面 _x0041_ 不变、父目录改子目录后 relative_path 更新且旧库不混入。
- [ ] 运行失败用例，保存失败原因。
- [ ] 清洗保持类型、限制控制字符解码；减少正常路径重复加载并保留宏/原子替换校验。
- [ ] 根目录改变后更新相对路径，当前库查询有明确范围，增量扫描维持现有可用性语义。
- [ ] 完整验证并复核兼容已有数据库。

### Task 3：PSD 状态与正确性（Task 2 完成后交给新实施者）
Files: psd_text.py, psd_export.py, psd_groups.py, ui/psd_text_view.py, ui/psd_tool_view.py, ui/group_builder_view.py, tests/test_psd*.py
- [ ] 复现并断言运行期间追加文件/删除规则后不能二次启动；manual callback 被调用；A/B 的单次映射通过验证；空组 groups_empty == 1。
- [ ] 原代码确认失败后实现单一 busy 状态、启动槽防重入、冻结输入和 finished 清理。
- [ ] 贯穿手动选择，逐层期望校验，检查空组自身内容并使用独立运行目录。
- [ ] 保持结果细分，压缩重复空态入口、窄屏状态换行；保存说明明确。
- [ ] 实际 psd-tools 合成文件和 DOM 替身验证，需求与质量复核。

### Task 4：关闭、产品入库与布局（父代理）
Files: ui/main_window.py, ui/product_view.py, ui/layout.py, ui/settings_view.py, ui/home_view.py, preview.py, product_import.py, tests/test_ui_safety.py, tests/test_product_import.py
- [ ] 回归断言：活动线程关闭时 event.isAccepted() == False；长路径页面宽度不超过视口；不同完整哈希的图片均导入；'..' 被拒绝。
- [ ] 先运行失败用例，然后实现异步安全退出并检查活跃线程池。
- [ ] 分离产品导入 IO 和 UI 完成处理；后台进度/错误汇总；全量比对重复和路径边界；尺寸缓存。
- [ ] UI 居中依据视口，路径换行；小窗指标与工作流重排；系列栏可折叠；指标和最近文件空态纠正。
- [ ] 验证关键路径并与其他实施者接口整合。

### Task 5：交付与验证
Files: pyproject.toml, README.md, CHANGELOG.md, tools/capture_ui.py, qa/current, delivery manifest
- [ ] 补齐依赖与启动/测试说明，不声称未执行的真实 Photoshop 测试已通过。
- [ ] 全量 pytest 与语法解析；12 页三种尺寸/主题截图，检查文字裁切、空态、按钮可见。
- [ ] 独立需求复核后进行代码质量复核，修复所有重要遗漏。
- [ ] 更新逐项修复记录；打包源码/测试/说明，排除缓存、运行数据、第三方依赖和旧 QA 图片。
- [ ] 解压交付包复检关键文件，确认原 ZIP 所有文件仍未修改。

