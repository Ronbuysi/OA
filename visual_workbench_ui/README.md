# 电商视觉工作台

当前版本：**v1.6**（Python 包版本 `1.6.0`）。

这是一个本地运行的 Windows 桌面工作台，第一版优先解决 PSD 源文件、输出图片和工单文件混在多个文件夹中难以查找的问题。

## 使用方式

1. 双击 `电商视觉工作台.exe`。
2. 点击“更改文件夹”，选择一个专门的文件库根目录，例如 `E:\电商视觉工作台`。
3. 程序只读取这个根目录及其子文件夹，不扫描桌面或其他磁盘。
4. 使用“PSD源文件”“输出图片”“工单文件”筛选，或直接搜索文件名。
5. 选中文件后可以查看预览、打开文件，或在资源管理器中定位。

程序不会自动移动、改名或删除原文件。索引和预览缓存保存在本机应用数据目录中。

## 本地开发

```text
python -m venv .venv
.venv\Scripts\activate
python -m pip install -e ".[test]"
python -m pytest -q
python -m visual_workbench
```

macOS/Linux 可以把激活命令替换为 `.venv/bin/activate`。

## 按月度计划自动写绩效

在“数据周报”的月度页面点击“按计划写绩效”。工作台自动读取选中月份的已完成工单和带日期的周清记录；上传或粘贴 OA 重点工作截图，识别后核对八项计划，再生成完成情况草稿。可以编辑草稿，确认后填入月报；不会自动提交 OA。

“模型设置”提供以下方式：

- **本机 WorkBuddy（自动调用）**：未填写开放平台令牌时，自动检测已安装客户端的内置命令行入口，或使用 PATH 中的 CodeBuddy CLI。截图和记录直接传入，结果自动接收，无需复制指令、切换聊天窗口或手动保存结果文件。
- **OpenAI 兼容 API**：填写 API 地址、支持图片输入的模型 ID 和 API Key，保留原有直接生成方式。
- **WorkBuddy 开放平台**：已有授权令牌时仍可填写，沿用自动发送到本地助理的方式。关联的电脑必须是运行工作台的这台电脑，才能访问该临时任务文件。

WorkBuddy 的命令行入口需要有效登录和可用模型额度；桌面客户端已登录不保证命令行共享登录。首次提示未登录时，先按所使用 CLI 的登录指引完成登录，再回工作台重试。没有可用入口时，可以更新客户端，或在“命令行路径”填写实际 `codebuddy.exe` / CLI 脚本的完整路径；独立 JavaScript 脚本需要 Node.js，不接受 `.cmd` / `.bat` 启动器。

自动调用使用临时目录，通过标准输入传入文字和截图。CLI 使用空工具列表和空 MCP 配置，当前生成任务的会话保存在内存中。停止或关闭窗口会结束本次进程。登录过期、失败或超时会保留输入，方便重试或切换 API。工作台中的 API Key 和授权令牌在本次运行期间有效。

Windows 上如果内置入口提示未登录，可以按官方指南登录独立版 CodeBuddy，再在工作台的「命令行路径」填写已登录的 `codebuddy.exe`。使用 npm 版时，选择实际 CLI 脚本路径并确保 Node.js 已加入 PATH。[官方安装与登录指南](https://www.codebuddy.cn/docs/cli/quickstart) · [命令行协议](https://www.workbuddy.cn/docs/cli/headless)

## Windows 打包

在 Windows 环境打开 PowerShell，运行：

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

构建脚本会使用 Python 3.12 或更高版本，安装测试和打包依赖，运行测试并自检新生成的 Windows EXE。默认产物为 `dist\电商视觉工作台.exe`。如已有包含项目依赖、pytest 和 PyInstaller 的环境，可以传入解释器路径复用它。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Python C:\venvs\workbench\Scripts\python.exe -UseExistingDependencies
```
