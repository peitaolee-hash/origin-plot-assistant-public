# Origin 绘图助手

在 Windows 上批量导入红外光谱、太阳光谱和纤维直径数据，生成可在 Origin 中继续编辑的工作簿和图形。

**[下载 Windows 64 位版](https://github.com/peitaolee-hash/origin-plot-assistant-public/releases/latest/download/OriginPlotAssistant-Windows-x64.zip)** · [查看发布记录](https://github.com/peitaolee-hash/origin-plot-assistant-public/releases) · [报告问题](https://github.com/peitaolee-hash/origin-plot-assistant-public/issues)

## 第一次使用

1. 在 Windows 64 位电脑上安装并激活 Origin，至少手动启动一次。已验证的环境为 OriginPro 2024 SR1（64 位）。下载包包含 Python 运行环境，Origin 需自行安装。
2. 完整解压 `OriginPlotAssistant-Windows-x64.zip`，双击 `OriginPlotAssistant.exe`。请保留同目录下的 `_internal` 文件夹。
3. 选择“红外发射+大气窗口透过”，点击“添加样品文件”，选择 `examples/红外原始模拟.csv`。
4. 选好保存文件夹和新项目名，点击“绘图并保存 Origin 项目”。完成后在 Origin 打开生成的 `.opju`，即可检查数据、编辑图形或导出图片。

程序不会覆盖已有项目。可以多次从不同文件夹添加样品，重复路径会自动跳过。绘图结束后会关闭本次任务启动的 Origin 实例。

## 在客户端更新

从 v1.2.0 起，主窗口右上角显示当前版本。点击“检查更新”查询 GitHub 最新正式版。发现更高版本时会显示版本号和下载大小，确认后开始下载。检查和下载期间可以取消。安装前请先保存当前工作，重启会清空本次文件选择。

- 程序启动和绘图时不会自动检查更新。检查和下载无需登录，不会上传样品、项目文件或保存历史。绘图期间更新按钮暂时不可用。
- 打包版会核对下载大小、SHA-256 和程序版本，校验通过后原地安装并重启。若替换失败或新进程在显示窗口前退出，助手会尝试恢复原版本。请将程序解压到可写目录，保留原文件名，并先关闭其他助手窗口。请把个人文件放在程序组件目录（如 `_internal`、`licenses`）之外。
- v1.1.3 及更早版本需要先[手动下载一次 Windows 版](https://github.com/peitaolee-hash/origin-plot-assistant-public/releases/latest/download/OriginPlotAssistant-Windows-x64.zip)，完整解压至新文件夹并打开。网络连接失败或目录不可写时也可以这样升级。源码运行时只检查版本，需手动更新代码。

## 可用模板

| 模板 | 数据格式 | 输出 |
| --- | --- | --- |
| 红外发射+大气窗口透过 | 波数（cm⁻¹）和反射率（%），或波长（μm）和发射率（%） | 多条发射率曲线和大气窗口透过曲线 |
| 太阳光谱反射 | 第一列为波长（nm），后续数值列为反射率（%） | 250–2500 nm 内的反射率曲线和 AM1.5 参考光谱 |
| 纤维直径分布图 | Nano Measurer 报告中 `No.` 与 `Particle size/um` 下的测量值 | 每份报告生成一张带正态拟合曲线的直方图，共用一个项目 |

光谱模板支持 CSV、TXT 和 Excel 文件，最多叠加 13 条样品曲线。红外模板每个文件对应一条曲线。所有示例均为模拟数据。

## 红外数据如何换算

仪器输出的双列 CSV 可以没有表头，第一行数值会保留。第一列有“波数”、`Wavenumber` 或 `cm⁻¹` 等标记时按波数处理。无表头的双列数据按量级判断，第一列最大值在 100–10000 之间时按波数处理，第二列默认是百分数反射率。

- **波长（μm）= 10000 ÷ 波数（cm⁻¹）**。换算后按波长升序成对排列，工作簿保留全波段数据。图中默认显示 7–14 μm，可在界面调整。
- **发射率（%）≈ 100 − 反射率（%）**。只适用于样品自身透过率可以忽略的情况。波数 1000 cm⁻¹、反射率 35% 对应波长 10 μm、发射率约 65%。请将 35% 写为 `35`。
- 如果样品有明显透射，需先结合样品透过率计算发射率，再导入波长和发射率。图中的大气透过曲线仅供参考。[测量原理见 NIST SP 250-94](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.250-94.pdf#page=8)。
- 已处理的波长和发射率直接读取。如果第一列为波数，第二列表头明确标注“发射率”或 `Emissivity`，只换算第一列。
- 若前三列是波长、波数和样品值，程序会逐行核对前两列的换算关系，再读取第三列。第三列默认按反射率处理。若发射率位于其他列，请先整理为“波长、发射率”双列文件。
- 可读取科学计数法（E、D、×10ⁿ）、括号负数、全角数字及百分号。使用小数逗号时，建议用分号或制表符分列。无表头时 `0.35` 表示 0.35%，若其含义是 35%，请将列名写成“反射率(0-1)”。
- 超出 0–100% 的有限读数仍会参与换算。保存后请检查窗口提示和工作簿中的样品列注释，确认测量值是否合理。左轴会根据可见波段扩展范围。

## 多条红外曲线如何对齐

叠加的样品须有相同点数。程序优先选用不同波长数最多的实测网格，保留样品添加顺序。常规逐点波长差上限为 **0.0005 μm**。

如果波数经过舍入，一些相邻点会共用同一个坐标，曲线可能出现阶梯。程序会检查同批精细网格按同一规则舍入后能否逐行复现这些坐标。只有全部吻合时，才按采样顺序使用精细网格，并在样品列注释里记录来源。纵坐标不做插值、平滑或平均。

可先添加 `examples/红外舍入模拟.csv`，再添加 `examples/红外原始模拟.csv`，生成项目后检查工作簿。两个文件各有 201 个点，其中第一份只有 136 个不同波数。匹配成功后两条曲线共用 201 个不同波长。

## 常见问题

- **双击后提示组件缺失**。检查是否完整解压，确认 Origin 能单独启动，并已注册自动化组件。
- **提示网格不一致或缺少精细网格**。检查各样品的波段、点数和步长。若所有文件都已舍入，程序会保留原坐标并提示。请添加同批、相同扫描设置的高精度文件，或从仪器重新导出全精度数据。
- **绘图失败**。查看 `%LOCALAPPDATA%\OriginPlotAssistant\assistant.log`。反馈问题前请隐去个人路径，优先提供能复现问题的模拟数据。最近使用的保存文件夹也只记录在本机。

## 从源码运行

使用 Windows 64 位和 Python 3.13（64 位）。在项目目录下打开 PowerShell，执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe launcher.py
```

也可以从命令行绘图。

```powershell
.\.venv\Scripts\python.exe plot_data.py "examples\红外原始模拟.csv" --style infrared_atmospheric_window --out "demo.opju"
```

运行回归测试和构建 Windows 压缩包时，使用以下命令。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m unittest -v test_workflow
.\build.ps1 -PythonExe .\.venv\Scripts\python.exe
```

程序包生成在 `dist/OriginPlotAssistant-Windows-x64.zip`。构建使用独立的临时目录，不清空已有的程序目录。

## 许可

项目代码采用 [MIT 许可证](LICENSE)。图标、绘图模板、参考光谱及第三方组件的来源和许可说明见 [NOTICE.md](NOTICE.md)。本项目独立开发，使用 Origin 的外部 Python 接口。
