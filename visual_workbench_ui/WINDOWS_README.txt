电商视觉工作台 Windows 交付包

第一次构建需要：
1. Windows 电脑安装 Python 3.12，并确保命令 py 可用。
2. 构建时可以联网下载 Python 依赖。

使用方法：
1. 将整个文件夹复制到 Windows 电脑。
2. 双击 BUILD_WINDOWS.cmd。
3. 等待构建完成。
4. 双击 dist\电商视觉工作台.exe 启动程序。
5. 第一次启动后，选择文件库根目录，例如 E:\电商视觉工作台。

程序只读取你选择的根目录及其子文件夹，不会扫描桌面，也不会移动、改名或删除原文件。

如果脚本被系统阻止，可以在 PowerShell 中运行：
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
