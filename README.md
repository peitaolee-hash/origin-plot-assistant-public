# Origin 绘图助手

在 Windows 上批量导入红外光谱、太阳光谱和纤维直径数据，生成可在 Origin 中继续编辑的工作簿和图形。

**[下载 Windows 64 位版](https://github.com/peitaolee-hash/origin-plot-assistant-public/releases/latest/download/OriginPlotAssistant-Windows-x64.zip)** · [查看发布记录](https://github.com/peitaolee-hash/origin-plot-assistant-public/releases) · [报告问题](https://github.com/peitaolee-hash/origin-plot-assistant-public/issues)

## 第一次使用

1. 在 Windows 64 位电脑上安装并激活 Origin，至少手动启动一次。已验证的环境为 OriginPro 2024 SR1（64 位）。下载包包含 Python 运行环境，Origin 需自行安装。
2. 完整解压 `OriginPlotAssistant-Windows-x64.zip`，双击 `OriginPlotAssistant.exe`。请保留同目录下的 `_internal` 文件夹。
3. 选择“红外发射+大气窗口透过”，点击“添加样品文件”，选择 `examples/红外原始模拟.csv`。
4. 选好保存文件夹和新项目名，点击“绘图并保存 Origin 项目”。完成后在 Origin 打开生成的 `.opju`，即可检查数据、编辑图形或导出图片。

程序不会覆盖已有项目。可以多次从不同文件夹添加样品，重复路径会自动跳过。绘图结束后会关闭本次任务启动的 Origin 实例。

## 可用模板

| 模板 | 数据格式 | 输出 |
| --- | --- | --- |
| 红外发射+大气窗口透过 | 波数（cm⁻¹）和反射率（%），或波长（μm）和发射率（%） | 多条发射率曲线和大气窗口透过曲线 |
| 太阳光谱反射 | 第一列为波长（nm），后续数值列为反射率（%） | 250–2500 nm 内的反射率曲线和 AM1.5 参考光谱 |
| 纤维直径分布图 | Nano Measurer 报告中 `No.` 与 `Particle size/um` 下的测量值 | 每份报告生成一张带正态拟合曲线的直方图，共用一个项目 |

光谱模板支持 CSV、TXT 和 Excel 文件，最多叠加 13 条样品曲线。样品需共用相同的波长网格，程序不做插值。每个红外文件读取前两列。所有示例均为模拟数据。

## 红外数据如何换算

仪器输出的双列 CSV 可以没有表头，第一行数值会保留。第一列有“波数”、`Wavenumber` 或 `cm⁻¹` 等标记时按波数处理。无表头的双列数据按量级判断，第一列最大值在 100–10000 之间时按波数处理，第二列默认是百分数反射率。

- **波长（μm）= 10000 ÷ 波数（cm⁻¹）**。换算后按波长升序成对排列，工作簿保留全波段数据。图中默认显示 7–14 μm，可在界面调整。
- **发射率（%）≈ 100 − 反射率（%）**。只适用于样品自身透过率可以忽略的情况。波数 1000 cm⁻¹、反射率 35% 对应波长 10 μm、发射率约 65%。请将 35% 写为 `35`。
- 如果样品有明显透射，需先结合样品透过率计算发射率，再导入波长和发射率。图中的大气透过曲线仅供参考。[测量原理见 NIST SP 250-94](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.250-94.pdf#page=8)。
- 已处理的波长和发射率直接读取。如果第一列为波数，第二列表头明确标注“发射率”或 `Emissivity`，只换算第一列。多文件叠加时核对换算后的网格，波长差不得超过 0.0005 μm。

## 常见问题

- **双击后提示组件缺失**。检查是否完整解压，确认 Origin 能单独启动，并已注册自动化组件。
- **提示网格不一致**。检查各样品的波段、点数和步长。改变坐标轴显示范围不会改变工作簿中的采样点。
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
