# -*- coding: utf-8 -*-
"""
plot_styles.py —— 可复用的 Origin 图形样式和模板函数库。

使用外部 originpro 包驱动本机 Origin。

官方参考：
  * originpro API 参考:  https://www.originlab.com/python/doc/originpro/annotated.html
  * 外部 Python 示例:   https://docs.originlab.com/externalpython/external-python-code-samples/
  * 绘图示例:           https://docs.originlab.com/python/examples/graphing/
  * 图类型 ID 表:       https://www.originlab.com/doc/LabTalk/ref/Plot-Type-IDs
"""
import os
import sys
import math
import statistics
import logging

import originpro as op


# ---- 常用 plot type ID（对应 LabTalk 图类型表）----
LINE        = 201   # 折线（仅线）
SCATTER     = 200   # 散点（仅符号）
LINE_SYMBOL = 202   # 折线 + 符号

_LIBRARY_DIR = os.path.dirname(os.path.abspath(__file__))
INFRARED_TEMPLATE = os.path.join(_LIBRARY_DIR, 'infrared_atmospheric_window.otp')
INFRARED_FIXED_DATA = os.path.join(_LIBRARY_DIR, 'infrared_atmospheric_transmittance.csv')
# ASTM G173-03：波长（nm）与 Global tilt（W·m⁻²·nm⁻¹）原始值。
ULTRAVIOLET_FIXED_DATA = os.path.join(_LIBRARY_DIR, 'ultraviolet_am15_reference.csv')
ULTRAVIOLET_TEMPLATE = os.path.join(_LIBRARY_DIR, 'ultraviolet_reflectance_am15.otpu')
# Origin GUI 中显示为 Q13 Color4Line；LabTalk 的 color() 使用 Color4Line。
ORIGIN_COLOR4LINE = 'Color4Line'
ORIGIN_COLOR4LINE_COUNT = 13


# ---- 可由入口程序按名称选择、也可直接修改的成套绘图样式 ----
# 在这里维护图形类型、配色、网格和默认 PNG 宽度；入口程序只选择名称。
PLOT_STYLES = {
    'fiber_diameter_distribution': {
        'label': '纤维直径分布图',
        'description': '读取 Nano Measurer 直径报告，每个样品绘制直方图和正态分布曲线',
        'kind': 'fiber_diameter_distribution',
        'template': 'hist',
        'colors': [],
        'multiple_files': True,
        'output_suffix': '_纤维直径分布图',
        'width': 1200,
        'x_limits': (0, 2.5, 0.2),
        'y_percent_limits': (0, 40, 10),
        'bin_width': None,
        'fill_color': '#ffffff',
        'hatch_color': '#ffcc33',
        'border_color': '#ffebac',
        'hatch_pattern': 3,
        'border_width': 3,
        'curve_color': '#ff0000',
        'curve_width': 3,
        'axis_width': 3,
        'tick_font_size': 18,
        'x_title_size': 20,
        'y_title_size': 22,
        'legend_size': 22,
        'layer_rect': (14.92, 11.57, 75.51, 73.33),
        'page_size': (6402, 4900),
    },
    'ultraviolet_reflectance_am15': {
        'label': '太阳光谱反射',
        'description': '多个样品文件叠加，并加入固定的 AM1.5 光谱填充区域',
        'kind': 'ultraviolet_reflectance_am15',
        'template': ULTRAVIOLET_TEMPLATE,
        'plot_type': 'l',
        'colors': [],
        'color_list': ORIGIN_COLOR4LINE,
        'am15_color': '#ffff57',
        'fixed_data': ULTRAVIOLET_FIXED_DATA,
        'multiple_files': True,
        'output_suffix': '_太阳光谱反射',
        'sample_x_range': (250, 2500),
        'grid': False,
        'width': 1200,
        'x_limits': (220, 2500, 500),
        'y_limits': (0, 100, 20),
        'y2_limits': (0, 2.0, 0.5),
        'y2_title': 'Spectral irradiance (W·m⁻²·nm⁻¹)',
    },
    'infrared_atmospheric_window': {
        'label': '红外发射+大气窗口透过',
        'description': '可直接添加波数和反射率（%）原始文件。按样品透过率为零换算发射率，并叠加大气透过曲线。',
        'template': INFRARED_TEMPLATE,
        'plot_type': 'l',
        'colors': ['#f47575', '#6fd09a'],
        'atmosphere_color': '#b9e6ec',
        'fixed_data': INFRARED_FIXED_DATA,
        'x_limits': (7, 14, 1),
        'multiple_files': True,
        'grid': False,
        'width': 1200,
    },
}
DEFAULT_PLOT_STYLE = 'infrared_atmospheric_window'


def list_plot_styles():
    """返回可选择的样式名称及其说明，保持 PLOT_STYLES 中的排列顺序。"""
    return [(name, style['label'], style['description'])
            for name, style in PLOT_STYLES.items()]


def get_plot_style(name):
    """按名称取得一套样式的副本，避免调用方意外修改库中的配色列表。"""
    if name not in PLOT_STYLES:
        available = ', '.join(PLOT_STYLES)
        raise ValueError(f'未知绘图样式 {name!r}；可选项：{available}')
    style = dict(PLOT_STYLES[name])
    style['colors'] = list(style.get('colors', []))
    return style


def setup(show=True):
    """外部模式下初始化：显示 Origin 并注册退出钩子。每个脚本开头调用一次。"""
    if op and op.oext:
        if not getattr(setup, '_hooked', False):
            def _hook(t, v, tb):
                try:
                    op.exit()
                except Exception:
                    logging.exception("Origin 清理失败")
                sys.__excepthook__(t, v, tb)
            sys.excepthook = _hook
            setup._hooked = True
        op.set_show(show)


def new_xy_sheet(x, y, xname='X', yname='Y'):
    """把 X/Y 两列写入新工作表，返回 worksheet。"""
    wks = op.new_sheet('w')
    wks.from_list(0, x, lname=xname, axis='X')
    wks.from_list(1, y, lname=yname, axis='Y')
    return wks


def _new_result_sheet(long_name):
    """优先使用 Origin 启动时已有的空白工作簿，避免多出空 Book。"""
    for book in op.pages('w'):
        if len(book) != 1:
            continue
        wks = book[0]
        if any(wks.to_list(column) for column in range(wks.cols)):
            continue
        try:
            if any(str(label).strip() for label in wks.get_labels('L')):
                continue
        except Exception:
            pass
        book.lname = long_name
        return wks
    return op.new_sheet('w', long_name)


def _decorate(gl, xlabel=None, ylabel=None, grid=True):
    """设置轴标题与网格线。"""
    if xlabel is not None:
        gl.axis('x').title = xlabel
    if ylabel is not None:
        gl.axis('y').title = ylabel
    gl.set_int('x.showgrids', int(bool(grid)))
    gl.set_int('y.showgrids', int(bool(grid)))


def _style_axis_titles():
    """只修改 Origin 已有轴标题的字体样式，不覆盖标题文字。"""
    op.lt_exec(
        'xb.font=font(Times New Roman); xb.bold=1; '
        'xt.font=font(Times New Roman); xt.bold=1; '
        'yl.font=font(Times New Roman); yl.bold=1; '
        'yr.font=font(Times New Roman); yr.bold=1;'
    )


def _style_axis_tick_labels():
    """统一底部/顶部 X 轴与左右 Y 轴刻度标签的字体。"""
    op.lt_exec(
        'layer.x.label.font=font(Times New Roman); layer.x.label.bold=1; '
        'layer.x2.label.font=font(Times New Roman); layer.x2.label.bold=1; '
        'layer.y.label.font=font(Times New Roman); layer.y.label.bold=1; '
        'layer.y2.label.font=font(Times New Roman); layer.y2.label.bold=1;'
    )


def plot_line(x, y, xlabel='', ylabel='', color='#335eff', grid=True):
    """折线图。返回 (graph, layer, worksheet)。"""
    wks = new_xy_sheet(x, y, xname=xlabel or 'X', yname=ylabel or 'Y')
    gp = op.new_graph(template='line')
    gl = gp[0]
    p = gl.add_plot(wks, coly=1, colx=0)
    p.color = color
    _decorate(gl, xlabel, ylabel, grid)
    gl.rescale()
    _style_axis_titles()
    set_legend(gl)
    return gp, gl, wks


def plot_scatter(x, y, xlabel='', ylabel='', color='#335eff', grid=True):
    """散点图。返回 (graph, layer, worksheet)。"""
    wks = new_xy_sheet(x, y, xname=xlabel or 'X', yname=ylabel or 'Y')
    gp = op.new_graph(template='scatter')
    gl = gp[0]
    p = gl.add_plot(wks, coly=1, colx=0)
    p.color = color
    _decorate(gl, xlabel, ylabel, grid)
    gl.rescale()
    _style_axis_titles()
    set_legend(gl)
    return gp, gl, wks


def plot_line_symbol(x, y, xlabel='', ylabel='', color='#335eff', grid=True):
    """折线 + 符号图（plot type 202）。返回 (graph, layer, worksheet)。"""
    wks = new_xy_sheet(x, y, xname=xlabel or 'X', yname=ylabel or 'Y')
    gp = op.new_graph(template='line')
    gl = gp[0]
    p = gl.add_plot(wks, coly=1, colx=0, type=LINE_SYMBOL)
    p.color = color
    _decorate(gl, xlabel, ylabel, grid)
    gl.rescale()
    _style_axis_titles()
    set_legend(gl)
    return gp, gl, wks


def plot_multiline(x, series, xlabel='', ylabel='', colors=None, grid=True, plot_type=None, template='line'):
    """
    多组 Y 画在同一张图。series: {'系列名': [y...], ...}，共享一个 X。
    系列名会作为各列的长名称（图例默认显示）。返回 (graph, layer, worksheet)。
    plot_type: None=用 line 模板默认；200=散点 201=折线 202=折线+符号。
    template: 图模板名（如 'line'/'scatter'）或 .otp 文件完整路径。
    """
    wks = op.new_sheet('w')
    wks.from_list(0, x, lname=xlabel or 'X', axis='X')
    names = list(series.keys())
    for i, name in enumerate(names, start=1):
        wks.from_list(i, series[name], lname=name, axis='Y')
    gp = op.new_graph(template=template)
    gl = gp[0]
    for i in range(len(names)):
        if plot_type is None:
            p = gl.add_plot(wks, coly=i + 1, colx=0)
        else:
            p = gl.add_plot(wks, coly=i + 1, colx=0, type=plot_type)
        if colors and i < len(colors):
            p.color = colors[i]
    _decorate(gl, xlabel, ylabel, grid)
    gl.rescale()
    _style_axis_titles()
    set_legend(gl)
    return gp, gl, wks


def plot_sheet(wks, xcol=0, template=None, colors=None, grid=None, xlabel=None,
               ylabel=None, plot_type=None, style=None):
    """
    从一张「已经填好数据」的工作表直接建图：第 xcol 列当 X，其余各列各是一条 Y 曲线。
    适合配合 wks.from_file()（CSV/Excel 原生导入）使用。返回 (graph, layer)。
    template: 图模板名或 .otp 完整路径。
    plot_type: None=跟随模板；200=散点 201=折线 202=折线+符号。
    style: get_plot_style() 返回的样式，统一提供图类型、配色和网格设置。
    """
    if isinstance(style, str):
        style = get_plot_style(style)
    if style:
        template = template or style.get('template')
        if colors is None:
            colors = style.get('colors')
        if grid is None:
            grid = style.get('grid', True)
        if plot_type is None:
            plot_type = style.get('plot_type')
    if template is None:
        template = 'line'
    if grid is None:
        grid = True

    ncols = wks.cols
    gp = op.new_graph(template=template)
    gl = gp[0]
    k = 0
    for i in range(ncols):
        if i == xcol:
            continue
        if plot_type is None:
            p = gl.add_plot(wks, coly=i, colx=xcol)
        else:
            p = gl.add_plot(wks, coly=i, colx=xcol, type=plot_type)
        if colors and k < len(colors):
            p.color = colors[k]
        k += 1
    _decorate(gl, xlabel, ylabel, grid)
    gl.rescale()
    _style_axis_titles()
    set_legend(gl)
    return gp, gl


def _use_origin_color4line(plot, color_index,
                           color_list=ORIGIN_COLOR4LINE):
    """从 Origin 的 Color4Line 列表取一个固定颜色，赋给整条曲线。"""
    if not 1 <= color_index <= ORIGIN_COLOR4LINE_COUNT:
        raise ValueError(
            f'{color_list} 只有 {ORIGIN_COLOR4LINE_COUNT} 个颜色索引；'
            '请减少曲线数量。'
        )
    color_code = op.lt_int(f'color("{color_list}",{color_index})')
    if color_code <= 0:
        raise RuntimeError(f'Origin 中找不到颜色列表：{color_list}')
    plot.color = color_code


def plot_fiber_diameter_distribution(diameters, sample_name, numbers=None,
                                     template=None, style=None):
    """用有效直径绘制计数直方图，Y 轴以 N/100 为除以因子显示百分比。"""
    if isinstance(style, str):
        style = get_plot_style(style)
    if style is None:
        style = get_plot_style('fiber_diameter_distribution')
    diameters = [float(value) for value in diameters]
    if not diameters or any(not math.isfinite(value) or value <= 0 for value in diameters):
        raise ValueError('纤维直径必须为大于零的有效数值。')
    count = len(diameters)
    if numbers is None:
        numbers = list(range(1, count + 1))
    if len(numbers) != count:
        raise ValueError('测量编号和纤维直径的数量必须一致。')
    divisor = count / 100.0

    # 数据准备：保留原编号，样本量按有效测量行数统计。
    wks = _new_result_sheet(f'{sample_name}_纤维直径数据')
    wks.from_list(0, numbers, lname='No.', axis='X')
    wks.from_list(1, diameters, lname=sample_name, units='μm', axis='Y',
                  comments=f'有效测量个数 N={count}；Y 轴除以因子={divisor:g}')

    # 建图：使用 Origin 自带直方图；样式参数均由本函数和样式字典设置。
    gp = op.new_graph(template=template or style['template'])
    gp.lname = f'{sample_name}_纤维直径分布图'
    gl = gp[0]
    histogram = gl.add_plot(wks, coly=1, type=219)
    if histogram is None:
        raise RuntimeError('Origin 未能创建纤维直径直方图。')
    if style.get('bin_width') is not None:
        width = float(style['bin_width'])
        if not math.isfinite(width) or width <= 0:
            raise ValueError('直方图分箱宽度必须大于零。')
        histogram.set_cmd(f'-hbs {width:.15g}')
    gl.rescale()
    op.lt_exec(f'get {histogram.name} -hbs fiberBinWidth; '
               f'get {histogram.name} -hbe fiberBinEnd;')
    bin_width = op.lt_float('fiberBinWidth')
    bin_end = op.lt_float('fiberBinEnd')
    if not math.isfinite(bin_width) or bin_width <= 0:
        raise RuntimeError('无法读取 Origin 直方图的分箱宽度。')

    x_begin, x_end, x_step = style['x_limits']
    if max(diameters) > x_end or bin_end > x_end:
        x_end = math.ceil(max(max(diameters), bin_end) / x_step - 1e-10) * x_step
    # 与参考图相同，正态曲线由样本均值和标准差确定，并换算为分箱计数。
    sd = statistics.stdev(diameters) if count > 1 else 0.0
    if sd > 0:
        mean = statistics.mean(diameters)
        curve_x = [x_begin + (x_end - x_begin) * index / 600 for index in range(601)]
        curve_y = [count * bin_width / (sd * math.sqrt(2 * math.pi))
                   * math.exp(-0.5 * ((value - mean) / sd) ** 2) for value in curve_x]
        wks.from_list(2, curve_x, lname='Normal curve X', units='μm', axis='X')
        wks.from_list(3, curve_y, lname='Normal distribution', axis='Y')
        curve = gl.add_plot(wks, coly=3, colx=2, type='l')
        curve.color = style['curve_color']
        curve.set_cmd(f'-w {style["curve_width"] * 500:g}')

    # 美化：白底金色斜线填充、浅金边框、红色分布曲线和四边黑框。
    for command in [f'-pfb {op.ocolor(style["fill_color"])}',
                    f'-pfc {op.ocolor(style["hatch_color"])}',
                    f'-pfp {style["hatch_pattern"]}',
                    f'-pbc {op.ocolor(style["border_color"])}',
                    f'-pbw {style["border_width"]}']:
        histogram.set_cmd(command)
    gp.activate()
    gl.activate()
    for key, value in zip(('width', 'height'), style['page_size']):
        gp.set_float(key, value)
    for key, value in zip(('left', 'top', 'width', 'height'), style['layer_rect']):
        gl.set_float(key, value)
    gl.rescale()
    y_begin, y_end, y_step = style['y_percent_limits']
    y_end = max(y_end, math.ceil(gl.axis('y').sto / divisor / y_step) * y_step)
    gl.set_xlim(x_begin, x_end, x_step)
    gl.set_ylim(y_begin * divisor, y_end * divisor, y_step * divisor)
    gl.set_float('y.label.divideBy', divisor)
    for axis in ('x', 'y'):
        gl.set_int(f'{axis}.showAxes', 3)
        gl.set_int(f'{axis}.showLabels', 1)
        gl.set_int(f'{axis}.showgrids', 0)
        gl.set_int(f'{axis}.ticks', 10)
        gl.set_int(f'{axis}.minorTicks', 1)
        gl.set_int(f'{axis}.color', 1)
        gl.set_float(f'{axis}.thickness', style['axis_width'])
        gl.set_float(f'{axis}.tickthickness', style['axis_width'])
        gl.set_float(f'{axis}.label.pt', style['tick_font_size'])
        gl.set_int(f'{axis}2.ticks', 0)
        gl.set_int(f'{axis}2.showlabel', 0)
        gl.set_float(f'{axis}2.thickness', style['axis_width'])
    gl.set_int('x.label.decPlaces', 1)
    gl.set_int('y.label.decPlaces', 0)
    gl.axis('x').title = r'\f:Times New Roman(\b(Fiber Diameter))'
    gl.axis('y').title = r'\f:Times New Roman(\b(Proportion %))'
    _style_axis_titles()
    _style_axis_tick_labels()
    for name in ('xt', 'yr'):
        label = gl.label(name)
        if label:
            label.remove()
    xb, yl = gl.label('xb'), gl.label('yl')
    xb.set_int('fsize', style['x_title_size'])
    yl.set_int('fsize', style['y_title_size'])
    xb.set_float('x', (x_begin + x_end) / 2)
    xb.set_float('y', -0.115 * y_end * divisor)
    yl.set_float('x', x_begin - 0.077 * (x_end - x_begin))
    yl.set_float('y', (y_begin + y_end) * divisor / 2)
    op.lt_exec('legend -av; xb.background=0; yl.background=0;')
    legend = set_legend(gl, show_frame=False, font_size=style['legend_size'])
    legend.text = r'\l(1) \f:Times New Roman(\b(%(1,@L)))'
    legend.set_float('y', y_end * divisor * 0.925)
    legend.set_float('x', x_end - 0.03 * (x_end - x_begin) - legend.get_float('dx') / 2)
    print(f'[信息] {sample_name}：{count} 个有效测量值，Y 轴除以因子={divisor:g}')
    return gp, gl, wks


def plot_ultraviolet_reflectance_am15(x, samples, am15_x, am15_y,
                                      template=None, style=None,
                                      xlabel=None):
    """绘制多条样品反射曲线和固定 AM1.5 填充区域。"""
    if isinstance(style, str):
        style = get_plot_style(style)
    if style is None:
        style = get_plot_style('ultraviolet_reflectance_am15')
    if not samples:
        raise ValueError('至少需要一条样品反射曲线。')
    if len(samples) > ORIGIN_COLOR4LINE_COUNT:
        raise ValueError(
            f'样品曲线有 {len(samples)} 条，但 Origin 的 {ORIGIN_COLOR4LINE} '
            f'只有 {ORIGIN_COLOR4LINE_COUNT} 种颜色；为避免重复，请减少曲线数量。'
        )
    if len(x) == 0 or any(len(y) != len(x) for _, y in samples):
        raise ValueError('每条样品曲线的 X1 和 Y 数据长度必须一致。')
    if len(am15_x) != len(am15_y):
        raise ValueError('固定 AM1.5 数据的 X2 和 Y2 长度不一致。')

    wks = _new_result_sheet('太阳光谱反射数据')
    x_units = 'nm' if 'nm' not in (xlabel or '').lower() else ''
    wks.from_list(
        0, x, lname=xlabel or 'Wavelength(nm)', units=x_units, axis='X',
    )
    for index, (name, ydata) in enumerate(samples, start=1):
        wks.from_list(
            index, ydata, lname=name, units='%', comments=name, axis='Y',
        )
    x2_col = len(samples) + 1
    wks.from_list(
        x2_col, am15_x, lname='Wavelength(nm)', axis='X',
    )
    wks.from_list(
        x2_col + 1, am15_y, lname='AM 1.5', units='W m^-2 nm^-1',
        comments='AM 1.5', axis='Y',
    )

    gp = op.new_graph(template=template or style['template'])
    gl = gp[0]

    # 先绘制固定的 AM1.5 区域，再绘制样品曲线，避免填充遮挡曲线。
    am15 = gl.add_plot(
        wks, coly=x2_col + 1, colx=x2_col,
        type=style.get('plot_type', 'l'),
    )
    am15.set_cmd('-ay 2')
    fill_color = op.ocolor(style['am15_color'])
    am15.color = style['am15_color']
    am15.set_fill_area(fill_color, 7, fill_color)

    for color_index, _sample in enumerate(samples, start=1):
        plot = gl.add_plot(
            wks, coly=color_index, colx=0,
            type=style.get('plot_type', 'l'),
        )
        plot.set_cmd('-ay 1')
        _use_origin_color4line(
            plot, color_index,
            color_list=style.get('color_list', ORIGIN_COLOR4LINE),
        )

    gl.set_int('x.showgrids', int(bool(style.get('grid', False))))
    gl.set_int('y.showgrids', int(bool(style.get('grid', False))))
    gl.rescale()
    gl.axis('x').limits = style.get('x_limits', (220, 2500, 500))
    gl.axis('y').limits = style.get('y_limits', (0, 100, 20))
    gl.axis('y2').limits = style.get('y2_limits', (0, 2.0, 0.5))
    gl.axis('y2').title = style.get(
        'y2_title', 'Spectral irradiance (W·m⁻²·nm⁻¹)',
    )
    # 对标题文本显式指定字体和粗体，保证 R 和单位的格式一致。
    gl.axis('y').title = r'\f:Times New Roman(\b(R (%)))'
    # 图例按样品输入顺序排列，固定 AM1.5 项始终放在最后。
    # 每个文本项都显式指定字体和粗体，避免模板中逐项格式覆盖图例对象格式。
    legend_entries = [
        rf'\l({plot_index}) \f:Times New Roman(\b(%({plot_index},@LA)))'
        for plot_index in range(2, len(samples) + 2)
    ]
    legend_entries.append(r'\l(1) \f:Times New Roman(\b(%(1,@LA)))')
    lgnd = gl.label('Legend')
    op.lt_exec('legend -av;')
    lgnd.text = '\n'.join(legend_entries)
    _style_axis_titles()
    _style_axis_tick_labels()
    op.lt_exec('xb.background=0; yl.background=0; yr.background=0;')
    set_legend(gl, show_frame=False)
    return gp, gl, wks


def _infrared_y_limits(x, samples, x_limits):
    """只按显示波段内的数据扩展左轴，保留默认 0–100% 和大气透过右轴。"""
    begin, end = x_limits[:2]
    low, high = 0, 100
    for i, wavelength in enumerate(x):
        if begin <= wavelength <= end:
            for _, values in samples:
                low = min(low, values[i])
                high = max(high, values[i])
    step = max(20, 5 * math.ceil((high - low) / 40))
    return 5 * math.floor(low / 5), 5 * math.ceil(high / 5), step


def plot_infrared_atmospheric_window(x, samples, atmosphere_x, atmosphere_y,
                                     template=None, style=None,
                                     xlabel=None, sample_comments=None):
    """用多份样品数据和库内固定大气透过数据绘制双 Y 轴图。

    samples 是 [(样品名, y数据), ...]；样品曲线共用 X1，固定透过曲线使用 X2/Y2。
    返回 (graph, layer, worksheet)。
    """
    if isinstance(style, str):
        style = get_plot_style(style)
    if style is None:
        style = get_plot_style('infrared_atmospheric_window')
    if not samples:
        raise ValueError('至少需要一个样品文件。')
    if len(x) == 0 or any(len(y) != len(x) for _, y in samples):
        raise ValueError('每个样品的 X1 和 Y 数据长度必须一致。')
    if len(atmosphere_x) != len(atmosphere_y):
        raise ValueError('固定的大气透过 X2/Y2 数据长度不一致。')

    if len(samples) > ORIGIN_COLOR4LINE_COUNT:
        raise ValueError(
            f'样品曲线有 {len(samples)} 条，但 Origin 的 {ORIGIN_COLOR4LINE} '
            f'只有 {ORIGIN_COLOR4LINE_COUNT} 种颜色；为避免重复，请减少样品数。'
        )

    wks = _new_result_sheet('红外发射+大气窗口透过数据')
    wks.from_list(0, x, lname=xlabel or 'Wavelength', units='μm', axis='X')
    for index, (name, ydata) in enumerate(samples, start=1):
        wks.from_list(index, ydata, lname=name, units='%', axis='Y',
                      comments=sample_comments[index - 1] if sample_comments else '')
    x2_col = len(samples) + 1
    wks.from_list(x2_col, atmosphere_x, lname='X2', units='μm', axis='X')
    wks.from_list(x2_col + 1, atmosphere_y, lname='大气透过', axis='Y')

    gp = op.new_graph(template=template or style['template'])
    gl = gp[0]

    # 先画填充曲线，随后绘制样品线，确保样品曲线显示在填充层上方。
    atmosphere = gl.add_plot(wks, coly=x2_col + 1, colx=x2_col, type='l')
    fill_color = op.ocolor(style['atmosphere_color'])
    atmosphere.color = style['atmosphere_color']
    atmosphere.set_cmd('-ay 2')
    atmosphere.set_fill_area(fill_color, 7, fill_color)

    for index, _ in enumerate(samples, start=1):
        plot = gl.add_plot(wks, coly=index, colx=0, type='l')
        if len(samples) > 2:
            _use_origin_color4line(plot, index)
        else:
            plot.color = style['colors'][index - 1]

    # 图例统一按样品输入顺序排列，大气透过排最后；不依赖样品数量分支。
    legend_entries = [
        rf'\l({plot_index}) \f:Times New Roman(\b(%({plot_index},@LA)))'
        for plot_index in range(2, len(samples) + 2)
    ]
    legend_entries.append(r'\l(1) \f:Times New Roman(\b(%(1,@LA)))')
    lgnd = gl.label('Legend')
    op.lt_exec('legend -av;')
    lgnd.text = '\n'.join(legend_entries)

    grid = int(bool(style.get('grid', False)))
    gl.set_int('x.showgrids', grid)
    gl.set_int('y.showgrids', grid)

    gl.rescale()
    # 只限定图的显示范围，工作簿保留完整样品和大气透过数据。
    x_limits = style.get('x_limits', (7, 14, 1))
    gl.axis('x').limits = x_limits
    gl.axis('y').limits = _infrared_y_limits(x, samples, x_limits)
    gl.axis('y2').limits = (0, 1, 0.2)
    # 保留模板的加粗、单位和自定义标题，仅修正原模板中的两处拼写。
    for axis, typo, word in [('x', 'Wavelengh', 'Wavelength'),
                             ('y2', 'Transmittence', 'Transmittance')]:
        title = gl.axis(axis).title
        if typo in title:
            gl.axis(axis).title = title.replace(typo, word)
    _style_axis_titles()
    _style_axis_tick_labels()

    # 在图例重排、缩放及轴范围设置完成后清除边框，避免后续操作重置对象格式。
    op.lt_exec('xb.background=0; yl.background=0; yr.background=0;')
    set_legend(gl, show_frame=False)
    return gp, gl, wks


def set_legend(gl, show_frame=False, font_size=None):
    """图例微调（图例对象通过 gl.label('Legend') 获取）。"""
    lgnd = gl.label('Legend')
    lgnd.set_int('font', op.lt_int('font(Times New Roman)'))
    lgnd.set_int('bold', 1)
    if font_size:
        lgnd.set_int('fsize', font_size)
    if not show_frame:
        lgnd.set_int('showframe', 0)
    return lgnd


def save(fig, path, width=800):
    """导出图片并返回路径。"""
    return fig.save_fig(path, width=width)


def finish():
    """脚本结束：退出外部模式启动的 Origin 实例。"""
    if op and op.oext:
        op.exit()


def detach():
    """脚本结束：把 Origin 从进程上脱离、保持打开，供用户继续交互编辑。"""
    if op and op.oext:
        op.detach()


if __name__ == '__main__':
    # 演示：一张「折线+符号」图
    import math
    setup()
    x = [i / 10 for i in range(0, 63)]
    y = [math.sin(v) for v in x]
    gp, gl, wks = plot_line_symbol(x, y, xlabel='Time (s)', ylabel='Amplitude')
    set_legend(gl, show_frame=False)
    out = save(gp, op.path('u') + 'demo_line_symbol.png')
    print(f'[OK] 模板演示图已导出: {out}')
    finish()
