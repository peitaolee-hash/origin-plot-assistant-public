# 配套资源与第三方组件

本项目的 Python 代码、构建脚本及使用说明采用 [MIT 许可证](LICENSE)。下列配套资源经项目维护者确认可随软件公开分发。代码许可证不改变这些资源和第三方组件各自的权利归属。

| 文件 | 来源与用途 |
| --- | --- |
| `assets/app-icon.ico` | 维护者提供的猫咪照片制作的应用图标。 |
| `infrared_atmospheric_window.otp` 和 `ultraviolet_reflectance_am15.otpu` | 维护者提供的 Origin 图形模板，用于红外和太阳光谱绘图。 |
| `infrared_atmospheric_transmittance.csv` | 维护者提供的 8–13 μm 大气窗口参考曲线。未附计算条件和原始出处，仅作绘图背景参考，不能代替实测数据。 |
| `ultraviolet_am15_reference.csv` | 从维护者提供的 ASTM G173-03 参考表提取波长和 Global Tilt 光谱辐照度两列。参见 [Reference Air Mass 1.5 Spectra](https://www.nlr.gov/grid/solar-resource/spectra-am1.5)。 |
| `examples/` | 为演示和测试生成的模拟数据。 |

## Windows 发行包

- Python 3.13 及其发行组件随程序提供，详见 [Python 许可与声明](licenses/Python.txt)。
- 图形界面使用 Tcl/Tk，详见 [Tk 许可](licenses/Tk.txt)。
- `originpro` 与 `OriginExt` 由 OriginLab Corp. 提供，适用 [BSD 三条款许可](licenses/OriginLab.txt)。
- 打包使用 [PyInstaller](licenses/PyInstaller.txt)，发行包包含其引导程序。

Origin 和 OriginPro 为 OriginLab 的产品，需要单独安装和授权。项目不包含 Origin 应用程序。
