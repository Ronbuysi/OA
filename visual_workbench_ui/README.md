# 电商视觉工作台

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

## Windows 打包

在 Windows 环境打开 PowerShell，运行：

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

构建结果为 `dist\电商视觉工作台.exe`。Windows 构建会同时执行测试。
