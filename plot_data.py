# -*- coding: utf-8 -*-
"""
plot_data.py —— 可复用的「数据文件 → Origin 图」入口脚本。

支持格式（按扩展名自动识别）：
  - 文本类：.csv / .tsv / .tab / .txt / .dat（自动嗅探分隔符；UTF-8 / GBK 自动识别）
  - Excel 类：.xls / .xlsx / .xlsm（走 Origin 原生导入，无需 pandas / openpyxl）

用法（换数据不改代码，推荐）：
    python plot_data.py                         # 打开图形界面
    python plot_data.py "数据文件.csv"
    python plot_data.py "数据.csv" --style infrared_atmospheric_window

命令行参数：
    数据文件              数据文件路径；省略或找不到时会交互式询问。
    --style NAME         绘图样式名称；省略时运行中显示选择菜单。
    --otp TEMPLATE       可选的 Origin .otp 文件，用它覆盖所选样式的基础图模板。
    --out PROJECT.opju   项目保存路径（默认：数据文件同目录、同名 .opju）。
    --xlabel TEXT        覆盖 X 轴标题；默认读取数据表头。
    --ylabel TEXT        设置 Y 轴标题；默认不设置。
    --exit               保存后关闭 Origin（默认行为）。
    --keep-open          保存后保持 Origin 打开，供你继续编辑。

图形界面支持选择模板和文件、绘图并保存 Origin 项目。
加 --cli 可使用命令行交互；程序不自动导出图片。

数据约定：跳过开头的单列说明行。红外模板还可读取无表头的波数、反射率（%）双列数据。
"""
import argparse
import csv
import os
import sys
import math
import re
import logging
import tempfile
import multiprocessing
import json
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import originpro as op


def _hook(t, v, tb):
    try:
        op.exit()
    except Exception:
        logging.exception("Origin 清理失败")
    sys.__excepthook__(t, v, tb)


if op and op.oext:
    sys.excepthook = _hook
    # 此处只注册异常退出钩子；点击绘图后由 setup() 启动并显示 Origin。


from plot_styles import (
    setup, plot_sheet, detach, finish,
    list_plot_styles, get_plot_style, DEFAULT_PLOT_STYLE,
    plot_infrared_atmospheric_window, plot_ultraviolet_reflectance_am15,
    plot_fiber_diameter_distribution,
)

# ========================= 数据参数（按需改） =========================
X_COL = 0                                  # 第几列当 X（从 0 数起，默认第 1 列）
INFRARED_GRID_TOLERANCE_UM = 0.0005        # 红外样品与参考网格的逐点波长差上限（μm）

# ======================= 文本类解析（一般不用改） =======================
TEXT_EXTS = {'.csv', '.tsv', '.tab', '.txt', '.dat', '.text'}
EXCEL_EXTS = {'.xls', '.xlsx', '.xlsm'}


def _merge_selected_paths(existing, incoming):
    """按添加顺序累计文件，以规范化路径去重，同名不同目录的文件分别保留。"""
    result = list(existing)
    keys = {os.path.normcase(os.path.realpath(path)) for path in existing}
    for path in incoming:
        path = os.path.abspath(os.path.expanduser(os.fspath(path)))
        key = os.path.normcase(os.path.realpath(path))
        if key not in keys:
            result.append(path)
            keys.add(key)
    return result


def _preferences_file():
    return Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'OriginPlotAssistant' / 'preferences.json'


def _read_preferences():
    try:
        data = json.loads(_preferences_file().read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, UnicodeError):
        logging.warning('无法读取保存位置历史，将使用默认设置。')
        return {}


def _load_output_history():
    values = _read_preferences().get('project_directories', [])
    if not isinstance(values, list):
        return []
    valid = [value for value in values if isinstance(value, str)
             and value.strip() and os.path.isabs(value)]
    return _merge_selected_paths([], valid)[:15]


def _remember_output_directory(directory):
    directory = os.path.abspath(os.path.expanduser(directory.strip()))
    if not os.path.isdir(directory):
        raise ValueError('保存文件夹不存在，未记录历史。')
    data = _read_preferences()
    history = _merge_selected_paths([directory], _load_output_history())[:15]
    data['project_directories'] = history
    path = _preferences_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                          suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return history


def _detect_delimiter(lines):
    """从样本行嗅探分隔符；识别不出就按空白分隔。"""
    # 使用小数逗号的仪器通常以分号或制表符分列，不能把小数点当成分隔符。
    sample_lines = lines[:20]
    for delim in ('\t', ';', '|'):
        if sum(delim in ln for ln in sample_lines) > len(sample_lines) / 2:
            return delim
    sample = '\n'.join(lines[:20])
    try:
        return csv.Sniffer().sniff(sample, delimiters=',;\t|').delimiter
    except csv.Error:
        pass
    counts = {',': 0, '\t': 0, ';': 0, '|': 0}
    for ln in lines[:20]:
        for d in counts:
            counts[d] += ln.count(d)
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ' '


def _spectral_number(value, *, decimal_comma=False):
    """解析仪器数值。百分号表示百分数单位，不能因单点很小就自动放大。"""
    if value is None or isinstance(value, (float, int)):
        return value
    s = str(value).strip()
    try:
        return float(s)
    except ValueError:
        pass
    s = unicodedata.normalize('NFKC', s).replace('−', '-').strip()
    s = s.removesuffix('%').strip()
    if s.startswith('(') and s.endswith(')'):
        s = '-' + s[1:-1].strip().removesuffix('%').strip()
    s = re.sub(r'(?<=\d)\s*[×x*]\s*10\s*\^?\s*([+-]?\d+)$', r'e\1', s)
    s = re.sub(r'(?<=[\d.])\s*[EeDd]\s*([+-]?)\s*(\d+)$', r'e\1\2', s)
    if ',' in s:
        if (decimal_comma or re.match(r'^[+-]?0,', s)) and '.' not in s and s.count(',') == 1:
            s = s.replace(',', '.')
        elif re.fullmatch(r'[+-]?\d{1,3}(,\d{3})+(\.\d*)?([eE][+-]?\d+)?', s):
            s = s.replace(',', '')
        elif s.count(',') == 1 and '.' not in s:
            s = s.replace(',', '.')
    try:
        return float(s)
    except ValueError:
        return None


def read_text_file(path, preserve_rows=False, allow_headerless=False):
    """读文本数据，可保留空值所在行，并为无表头的仪器数据保留首行。"""
    raw = None
    for enc in ('utf-8-sig', 'utf-16', 'gb18030'):
        try:
            with open(path, 'r', encoding=enc) as f:
                raw = f.read()
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    if raw is None:
        raise RuntimeError(f'读不了这个文件（编码不认识）: {path}')

    lines = [ln.replace('，', ',').replace('；', ';') for ln in raw.splitlines() if ln.strip()]
    if not lines:
        raise RuntimeError(f'文件是空的: {path}')

    delim = _detect_delimiter(lines)
    if delim == ' ':   # ' ' 代表「按任意空白分隔」
        rows = [ln.split() for ln in lines]
    else:
        rows = [r for r in csv.reader(lines, delimiter=delim, skipinitialspace=True)
                if any(c.strip() for c in r)]
    if not rows:
        raise ValueError(f'文件中没有可用的数据：{path}')
    decimal_comma = delim in (';', '\t', '|')

    # 仪器导出的 TXT 可能先写一行样品说明，再写真正的 X/Y 表头。
    header_index = next(
        (index for index, row in enumerate(rows) if len(row) >= 2), 0,
    )
    header = rows[header_index]
    ncol = len(header)
    data_start = header_index + 1
    if (allow_headerless and ncol >= 2 and
            _spectral_number(header[0].strip() or header[1], decimal_comma=decimal_comma) is not None):
        header = [''] * ncol
        data_start = header_index
    cols = [[] for _ in range(ncol)]
    for r in rows[data_start:]:
        for j in range(ncol):
            value = _spectral_number(r[j], decimal_comma=decimal_comma) if j < len(r) else None
            if value is not None or preserve_rows:
                cols[j].append(value)
    return header, cols


def ask_path():
    """交互式询问数据文件路径（找不到就反复问，留空退出）。"""
    path = input('请输入数据文件路径（csv/txt/xls/xlsx，留空退出）: ').strip().strip('"').strip("'")
    while path and not os.path.isfile(path):
        print(f'[错误] 找不到文件: {path}')
        path = input('请输入有效的数据文件路径（留空退出）: ').strip().strip('"').strip("'")
    return path or None


def _append_opju_extension(path):
    """展开用户目录并确保项目路径以 .opju 结尾。"""
    path = os.path.expanduser(path.strip())
    if not path.lower().endswith('.opju'):
        path += '.opju'
    return path


def _gui_project_output_path(paths, style_name, output_path=''):
    """返回 GUI 实际使用的项目路径；未手动填写时沿用系统建议路径。"""
    if output_path and output_path.strip():
        out = os.path.expanduser(output_path.strip())
        if not out.lower().endswith('.opju'):
            out = os.path.splitext(out)[0] + '.opju'
        return out
    if not paths:
        return ''
    style = get_plot_style(style_name)
    suffix = style.get('output_suffix')
    if suffix is None:
        suffix = (
            '_红外发射+大气窗口透过'
            if style.get('multiple_files')
            else '_plot'
        )
    return os.path.splitext(paths[0])[0] + suffix + '.opju'


def _prompt_for_unused_project_path(path):
    """项目路径已存在时，在启动 Origin 前反复询问新路径。"""
    out = _append_opju_extension(path)
    while os.path.exists(out):
        print(f'[提示] 项目保存路径已存在：{out}')
        replacement = input('请输入新的项目保存路径（留空取消绘图）: ')
        replacement = replacement.strip().strip('"').strip("'")
        if not replacement:
            print('[取消] 未更改保存路径，未开始绘图。')
            return None
        out = _append_opju_extension(replacement)
    return out


def ask_style():
    """列出函数库中的命名样式，交互选择；直接回车使用库中设定的默认样式。"""
    styles = list_plot_styles()
    default_name = DEFAULT_PLOT_STYLE
    print('\n可用绘图模板：')
    for index, (name, label, description) in enumerate(styles, start=1):
        default_mark = '（默认）' if name == default_name else ''
        print(f'  {index}. {label} [{name}]：{description}{default_mark}')

    by_number = {str(i): name for i, (name, _, _) in enumerate(styles, start=1)}
    by_name = {name: name for name, _, _ in styles}
    while True:
        answer = input(f'请选择模板编号或名称（回车默认 {default_name}）: ').strip()
        if not answer:
            return default_name
        if answer in by_number:
            return by_number[answer]
        if answer in by_name:
            return by_name[answer]
        print('无效选项，请输入列表中的编号或名称。')


def _infrared_columns(path):
    """保留缺失值的位置，最多取前三列。Excel 导入用的临时工作簿读完即关闭。"""
    if os.path.splitext(path)[1].lower() not in EXCEL_EXTS:
        return read_text_file(path, preserve_rows=True, allow_headerless=True)
    wks = op.new_sheet('w')
    try:
        wks.from_file(path, keep_DC=False)
        indices = range(min(wks.cols, 3))
        header = [str(wks.get_label(i, 'L') or '').strip() for i in indices]
        cols = [[_spectral_number(v) for v in wks.to_list(i)] for i in indices]
        return header, cols
    finally:
        book = wks.get_book()
        if book:
            book.destroy()


def _is_wavenumber_label(label):
    key = ''.join(label.lower().split()).replace('−', '-')
    return bool(re.search(r'波数|wavenumber|cm\^?-1|cm⁻¹|1/cm', key))


@dataclass
class _ScanAxis:
    """记录仪器实际导出的坐标类型及扫描方向，用于核对舍入后的波数。"""
    wavenumber: bool = False
    monotone: bool = False


def _read_sample_xy(path, progress=None, *, notice=None, x_limits=None, scan_axis=None):
    """读取红外样品，统一返回波长（μm）、发射率（%）及文件名。"""
    header, cols = _infrared_columns(path)
    if len(cols) < 2:
        raise RuntimeError(f'样品文件至少需要两列 X、Y 数据：{path}')
    if not cols[0]:
        raise RuntimeError(f'样品文件没有可用的 X、Y 数值：{path}')

    def checked_column(index):
        values = cols[index]
        if len(values) != len(cols[0]):
            raise ValueError(f'红外样品第 {index + 1} 列与第一列的点数不一致：{path}')
        for i, value in enumerate(values, 1):
            if value is None or not math.isfinite(value):
                raise ValueError(f'红外样品第 {i} 个数据点、第 {index + 1} 列缺失或无效：{path}')
        return values

    first, second = checked_column(0), checked_column(1)
    xname = header[0].strip()
    is_wavenumber = _is_wavenumber_label(xname)
    if xname.lower() in ('', 'x', 'x1'):
        is_wavenumber = 100 <= max(first) <= 10000
    if min(first) <= 0:
        raise ValueError(f'红外波数或波长必须大于 0：{path}')

    # 部分文件在原始波数前插入了波长列。按逐行倒数关系确认，保留精度更高的波长。
    has_third = len(cols) >= 3 and any(v is not None for v in cols[2])
    redundant_axis = _is_wavenumber_label(header[1])
    if not is_wavenumber and not header[1].strip() and max(second) >= 100:
        matches = sum(abs(x * nu - 10000) <= 0.1 for x, nu in zip(first, second))
        redundant_axis = matches > 0 and matches * 2 >= len(first)
    if redundant_axis:
        if not has_third or is_wavenumber:
            raise ValueError(f'第二列是波数，需要波长、波数和样品值三列数据：{path}')
        for i, (x, nu) in enumerate(zip(first, second), 1):
            if abs(x * nu - 10000) > 0.1:
                raise ValueError(f'第 {i} 个数据点的波长和波数不对应：{path}')
        ydata = checked_column(2)
        yname = header[2].strip()
    else:
        ydata, yname = second, header[1].strip()

    if re.search(r'透过率|透射率|吸光度|transmittance|absorbance|^%?T\b', yname, re.I):
        raise ValueError(f'红外样品值应为反射率或发射率，检测到“{yname}”：{path}')
    measured_r = bool(re.search(r'反射率|reflectance|reflectivity|^%?R\b', yname, re.I))
    if is_wavenumber or redundant_axis:
        measured_r = not re.search(r'发射率|emissiv|emittance', yname, re.I)
    # 只依据明确的单位标注放大比例值，避免把低反射率误放大 100 倍。
    if re.search(r'0\s*[-–~～至]\s*1\b|fraction', yname, re.I) and not re.search('[%％]', yname):
        ydata = [v * 100 for v in ydata]
        if not all(math.isfinite(v) for v in ydata):
            raise ValueError(f'比例值换算后超过数值范围：{path}')

    sample_name = os.path.splitext(os.path.basename(path))[0]
    xdata = [10000.0 / x for x in first] if is_wavenumber else first
    if not all(math.isfinite(x) for x in xdata):
        raise ValueError(f'波数换算后的波长超出数值范围：{path}')
    # 仪器可能记录负值或超过 100% 的读数。保留原始测量对应的换算结果，不裁剪。
    outside = [x for x, y in zip(xdata, ydata) if y < 0 or y > 100]
    if outside:
        quantity = '反射率' if measured_r else '发射率'
        detail = f'{sample_name}：{quantity} {len(outside)}/{len(ydata)} 点超出 0–100%，范围 {min(ydata):.7g}% 至 {max(ydata):.7g}%'
        if x_limits:
            lo, hi = x_limits[:2]
            detail += f'，其中 {sum(lo <= x <= hi for x in outside)} 点在 {lo:g}–{hi:g} μm 内'
        logging.warning('%s，所有数据点均已保留。', detail)
        if notice:
            notice(detail)

    if measured_r:
        ydata = [100.0 - value for value in ydata]
    descending = xdata[0] > xdata[-1]
    if scan_axis is not None:
        scan_axis.wavenumber = is_wavenumber
        scan_axis.monotone = all(a >= b if descending else a <= b
                                 for a, b in zip(xdata, xdata[1:]))
    if is_wavenumber or redundant_axis or measured_r:
        # 先反转整个扫描序列，包括舍入造成的等值段。只做稳定排序会反转段内的采样顺序。
        if descending:
            xdata.reverse()
            ydata.reverse()
        if any(a > b for a, b in zip(xdata, xdata[1:])):
            pairs = sorted(zip(xdata, ydata), key=lambda pair: pair[0])
            xdata, ydata = map(list, zip(*pairs))
        source = '已核对波长和波数，使用第三列' if redundant_axis else ('波数' if is_wavenumber else '波长')
        note = '按透过率为零换算发射率' if measured_r else '保留发射率'
        message = f'{sample_name}：{source}，{note}（{len(xdata)} 点）'
        print(message)
        if progress:
            progress(message)
    return 'Wavelength' if is_wavenumber or not xname else xname, xdata, ydata, sample_name


def _read_sample_curves(path):
    """读取太阳光谱反射样品文件的 X 和全部 Y 曲线，并按模板筛选波长范围。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in EXCEL_EXTS:
        wks = op.new_sheet('w')
        try:
            wks.from_file(path, keep_DC=False)
            if wks.cols < 2:
                raise RuntimeError(f'样品文件至少需要两列 X、Y 数据: {path}')
            # 保留空值所在行，先按波长筛选，再读取对应行的反射率。
            xdata = wks.to_list(0)
            try:
                xname = str(wks.get_label(0, 'L')).strip()
            except Exception:
                xname = ''
            y_columns = []
            for column in range(1, wks.cols):
                ydata = wks.to_list(column)
                if not any(value is not None and str(value).strip() for value in ydata):
                    continue
                try:
                    label = (
                        str(wks.get_label(column, 'C')).strip()
                        or str(wks.get_label(column, 'L')).strip()
                    )
                except Exception:
                    label = ''
                y_columns.append((label, ydata))
        finally:
            # Excel import creates a temporary Origin workbook. The data is
            # copied into Python lists above, so close that workbook before
            # the final consolidated plotting workbook is created.
            book = wks.get_book()
            if book:
                book.destroy()
    else:
        header, columns = read_text_file(path, preserve_rows=True, allow_headerless=True)
        if len(columns) < 2:
            raise RuntimeError(f'样品文件至少需要两列 X、Y 数据: {path}')
        xdata = columns[0]
        xname = header[0].strip() if header else ''
        y_columns = [
            (header[index].strip() if index < len(header) else '', values)
            for index, values in enumerate(columns[1:], start=1)
            if any(value is not None for value in values)
        ]

    if not xdata or not y_columns:
        raise RuntimeError(f'样品文件没有可用的 X、Y 数值: {path}')

    lower, upper = get_plot_style('ultraviolet_reflectance_am15')['sample_x_range']
    keep = []
    filtered_x = []
    for index, value in enumerate(xdata):
        try:
            wavelength = float(value)
        except (TypeError, ValueError):
            continue
        if lower <= wavelength <= upper:
            keep.append(index)
            filtered_x.append(wavelength)
    if not keep:
        raise RuntimeError(f'样品文件在 {lower}–{upper} nm 内没有可用数据: {path}')

    stem = os.path.splitext(os.path.basename(path))[0]
    curves = []
    for index, (column_label, ydata) in enumerate(y_columns, start=1):
        try:
            filtered_y = [_spectral_number(ydata[row]) for row in keep]
            if any(v is None or not math.isfinite(v) for v in filtered_y):
                raise ValueError
        except (IndexError, TypeError, ValueError):
            raise RuntimeError(
                f'样品文件在 {lower}–{upper} nm 内存在缺失或非数值反射率: '
                f'{path}（第 {index + 1} 列）'
            ) from None
        if len(y_columns) == 1:
            name = stem
        else:
            name = f'{stem} - {column_label or f"曲线{index}"}'
        curves.append((name, filtered_y))
    return xname, filtered_x, curves


def _read_fiber_diameters(path):
    """只读取 Nano Measurer 报告 No./Particle size 数据段，不混入报告摘要和频数表。"""
    if os.path.splitext(path)[1].lower() not in TEXT_EXTS:
        raise ValueError(f'纤维直径模板需要 TXT 等文本统计报告: {path}')
    text = None
    for encoding in ('utf-8-sig', 'utf-8', 'gb18030'):
        try:
            with open(path, encoding=encoding) as handle:
                text = handle.read()
            break
        except UnicodeError:
            continue
    if text is None:
        raise RuntimeError(f'无法识别统计报告的文本编码: {path}')
    numbers, diameters = [], []
    in_measurements = False
    for line_number, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        if not in_measurements:
            if re.match(r'^no\.?\s', line, re.IGNORECASE) and 'particle size' in line.lower():
                in_measurements = True
            continue
        if line.startswith(('=', '*')):
            break
        fields = re.split(r'[\s,;]+', line)
        try:
            number = int(fields[0])
            diameter = float(fields[1])
        except (IndexError, ValueError):
            raise ValueError(f'测量数据格式无效: {path}（第 {line_number} 行）') from None
        if number <= 0 or not math.isfinite(diameter) or diameter <= 0:
            raise ValueError(f'测量编号和直径必须为正数: {path}（第 {line_number} 行）')
        numbers.append(number)
        diameters.append(diameter)
    if not diameters:
        raise RuntimeError(f'未找到 No. 和 Particle size/um 表头下的直径数据: {path}')
    sample_name = os.path.splitext(os.path.basename(path))[0]
    sample_name = sample_name.replace('纤维直径统计报告', '').strip('-_ ') or sample_name
    return numbers, diameters, sample_name


def _load_fixed_xy(path):
    """读取模板库中的固定双列参考数据 CSV。"""
    if not os.path.isfile(path):
        raise RuntimeError(f'找不到模板固定参考数据文件: {path}')
    _, cols = read_text_file(path, preserve_rows=True)
    if len(cols) < 2 or not cols[0] or not cols[1]:
        raise RuntimeError(f'模板固定参考数据需要包含两列有效数值: {path}')
    if any(v is None or not math.isfinite(v) for col in cols[:2] for v in col):
        raise ValueError(f'固定参考数据存在空值或无效值：{path}')
    return cols[0], cols[1]


def _validate_project_output(paths, out):
    """绘图前检查项目位置，不覆盖已有文件或输入数据。"""
    targets = [out]
    inputs = {os.path.normcase(os.path.abspath(path)) for path in paths}
    for target in targets:
        if os.path.normcase(os.path.abspath(target)) in inputs:
            raise ValueError(f'输出路径不能与输入文件相同：{target}')
        if os.path.exists(target):
            raise FileExistsError(f'输出文件已存在，请更改项目名称：{target}')
        folder = os.path.dirname(os.path.abspath(target))
        if not os.path.isdir(folder):
            raise ValueError(f'输出文件夹不存在：{folder}')
        try:
            with tempfile.TemporaryFile(dir=folder):
                pass
        except OSError as exc:
            raise ValueError(f'输出文件夹不可写：{folder}') from exc
    return out


def _parse_infrared_x_limits(values):
    try:
        begin, end, step = map(float, values)
    except (TypeError, ValueError):
        raise ValueError('X 轴起点、终点和主刻度间隔必须填写数字。') from None
    if not all(math.isfinite(value) for value in (begin, end, step)):
        raise ValueError('X 轴设置必须是有限数字。')
    if begin >= end:
        raise ValueError('X 轴终点必须大于起点。')
    if step <= 0 or step > end - begin:
        raise ValueError('主刻度间隔必须大于 0，且不能超过 X 轴范围。')
    return begin, end, step


class _InfraredScan(NamedTuple):
    xname: str
    x: list
    y: list
    name: str
    axis: _ScanAxis
    notes: list


def _rounded_axis_match(reference, measured, axis):
    """仅在整段单向扫描逐行符合同一个舍入规则时，才允许复用精细坐标。"""
    if (not axis.monotone or len(reference) != len(measured)
            or len(set(reference)) != len(reference)
            or not 1 < len(set(measured)) < len(measured)):
        return ''
    if axis.wavenumber:
        original = [10000.0 / x for x in measured]
        precise = [10000.0 / x for x in reference]
        unit = '波数'
    else:
        original, precise, unit = measured, reference, '波长'

    # 微小的相对误差只用于抵消波数与波长两次取倒数时的浮点尾差。
    for digits in range(2, 10):
        if all(math.isclose(float(format(v, f'.{digits}g')), raw, rel_tol=1e-12)
               for v, raw in zip(precise, original)):
            return f'{unit}保留 {digits} 位有效数字'
    for places in range(9):
        if all(math.isclose(round(v, places), raw, rel_tol=1e-12)
               for v, raw in zip(precise, original)):
            return f'{unit}保留 {places} 位小数'
    return ''


def _plot_infrared_samples(paths, style, template, progress=None, xlabel='', ylabel='', notice=None):
    """先选无重复的参考网格，再按添加顺序写入样品。只核对坐标，不插值或平滑样品值。"""
    if not paths:
        raise ValueError('请先选择数据文件。')
    if len(paths) > 13:
        raise ValueError('红外模板最多接收 13 个样品文件，以保证每条曲线颜色不重复。')
    scans = []
    for path in paths:
        notes, axis = [], _ScanAxis()
        xname, file_x, ydata, name = _read_sample_xy(
            path, progress, notice=notes.append, x_limits=style['x_limits'], scan_axis=axis)
        if notes and notice:
            notice(notes[0])
        scans.append(_InfraredScan(xname, file_x, ydata, name, axis, notes))

    # 优先选不同波长数最多的实测网格。精度相当时，优先选多份样品共同使用的网格。
    counts = Counter(tuple(scan.x) for scan in scans)

    def grid_quality(scan):
        return len(set(scan.x)), counts[tuple(scan.x)], scan.axis.wavenumber

    reference = max(scans, key=grid_quality)
    xdata, ref_name = reference.x, reference.name
    if len(set(xdata)) < len(xdata):
        detail = (f'{ref_name}：{len(xdata)} 个点只有 {len(set(xdata))} 个不同波长。'
                  '缺少完整精度的参考网格，保留原坐标。建议添加同批未舍入的文件。')
        reference.notes.append(detail)
        if notice:
            notice(detail)
        logging.warning(detail)

    samples, comments = [], []
    for _, file_x, ydata, name, axis, notes in scans:
        if len(file_x) != len(xdata):
            raise ValueError(f'波长网格不一致：{ref_name} 有 {len(xdata)} 点，{name} 有 {len(file_x)} 点。')
        if (file_x[0] > file_x[-1]) != (xdata[0] > xdata[-1]):
            file_x.reverse()
            ydata.reverse()
        if file_x is not xdata:
            rule = _rounded_axis_match(xdata, file_x, axis)
            if rule:
                detail = (f'{name}：{rule}后与“{ref_name}”逐点吻合，'
                          '使用该样品的波长列，纵坐标未插值。')
                notes.append(detail)
                if progress:
                    progress(detail)
                logging.info(detail)
            else:
                for i, (a, b) in enumerate(zip(xdata, file_x), 1):
                    delta = abs(a - b)
                    if round(delta, 12) > INFRARED_GRID_TOLERANCE_UM:
                        raise ValueError(f'波长网格不一致，允许差异 {INFRARED_GRID_TOLERANCE_UM:g} μm。'
                                         f'第 {i} 点相差 {delta:.9g} μm：'
                                         f'{ref_name} 为 {a:.10g} μm，{name} 为 {b:.10g} μm。'
                                         '请核对扫描范围、步长和原始精度。')
        samples.append((name, ydata))
        comments.append('\n'.join(notes))
    atmosphere_x, atmosphere_y = _load_fixed_xy(style['fixed_data'])
    gp, gl, wks = plot_infrared_atmospheric_window(
        xdata, samples, atmosphere_x, atmosphere_y,
        template=template, style=style, xlabel=xlabel or reference.xname, sample_comments=comments,
    )
    if xlabel:
        gl.axis('x').title = xlabel
    if ylabel:
        gl.axis('y').title = ylabel
    return gp, gl, wks


def _make_gui_plot(paths, style_name, output_path=None,
                   infrared_x_limits=None, progress=None, notice=None):
    """从图形界面选择的文件生成图，并返回项目保存路径。"""
    style = get_plot_style(style_name)
    if style_name == 'infrared_atmospheric_window' and infrared_x_limits is not None:
        style['x_limits'] = _parse_infrared_x_limits(infrared_x_limits)
    template = style['template']
    if not paths:
        raise ValueError('请先选择数据文件。')
    out = _gui_project_output_path(paths, style_name, output_path or '')
    if os.path.exists(out):
        raise FileExistsError(f'项目保存路径已存在，请重新选择：{out}')

    _validate_project_output(paths, out)
    if progress:
        progress('正在启动 Origin 并绘图……')
    setup()
    if style.get('kind') == 'fiber_diameter_distribution':
        sample_data = [_read_fiber_diameters(path) for path in paths]
        for numbers, diameters, sample_name in sample_data:
            gp, _gl, _wks = plot_fiber_diameter_distribution(
                diameters, sample_name, numbers=numbers, template=template, style=style,
            )
    elif style.get('kind') == 'ultraviolet_reflectance_am15':
        sample_data = [_read_sample_curves(path) for path in paths]
        xlabel, xdata = sample_data[0][0:2]
        samples = []
        for _file_xname, file_x, file_curves in sample_data:
            first_name = file_curves[0][0]
            if len(file_x) != len(xdata) or any(
                    abs(a - b) > 0.0005 for a, b in zip(file_x, xdata)):
                raise ValueError(
                    f'样品文件的 X1 网格不一致（允许差异 0.0005）：{first_name}'
                )
            samples.extend(file_curves)
        if len(samples) > 13:
            raise ValueError(
                '太阳光谱反射模板最多接收 13 条样品曲线，以保证 Q13 Color4Line 颜色不重复。'
            )
        am15_x, am15_y = _load_fixed_xy(style['fixed_data'])
        gp, _gl, _wks = plot_ultraviolet_reflectance_am15(
            xdata, samples, am15_x, am15_y,
            template=template, style=style,
            xlabel=xlabel or None,
        )
    elif style_name == 'infrared_atmospheric_window':
        gp, _gl, _wks = _plot_infrared_samples(paths, style, template, progress, notice=notice)
    else:
        if len(paths) != 1:
            raise ValueError('当前绘图模板一次只接收一个数据文件，请重新选择。')
        path = paths[0]
        ext = os.path.splitext(path)[1].lower()
        if ext in EXCEL_EXTS:
            wks = op.new_sheet('w')
            wks.from_file(path, keep_DC=False)
            xlabel = ''
            try:
                xlabel = str(wks.get_label(X_COL, 'L')).strip()
            except Exception:
                pass
            gp, _gl = plot_sheet(
                wks, xcol=X_COL, template=template, style=style,
                xlabel=xlabel or None,
            )
        else:
            header, cols = read_text_file(path)
            valid = [j for j in range(len(header)) if len(cols[j]) > 0]
            if not valid:
                raise RuntimeError('文件里没有可用数字列。')
            n = min(len(cols[j]) for j in valid)
            xlabel = header[X_COL].strip() if X_COL < len(header) else 'X'
            xdata = cols[X_COL][:n] if X_COL in valid else list(range(n))
            wks = op.new_sheet('w')
            wks.from_list(0, xdata, lname=xlabel, axis='X')
            yi = 1
            for j in valid:
                if j == X_COL:
                    continue
                name = header[j].strip() or f'列{j + 1}'
                wks.from_list(yi, cols[j][:n], lname=name, axis='Y')
                yi += 1
            gp, _gl = plot_sheet(
                wks, xcol=0, template=template, style=style,
                xlabel=xlabel,
            )

    if progress:
        progress('正在保存 Origin 项目……')
    if not op.save(out):
        raise RuntimeError(f'Origin 项目保存失败: {out}')
    print(f'[OK] 项目已保存: {out}')

    finish()
    return out


def _plot_worker(connection, request):
    """Origin 只在该进程中运行；窗口主进程不进行阻塞的 COM 调用。"""
    from launcher import configure_logging
    try:
        configure_logging()
        out = _make_gui_plot(**request,
                             progress=lambda text: connection.send(('progress', text)),
                             notice=lambda text: connection.send(('notice', text)))
        connection.send(('success', out))
    except Exception as exc:
        logging.exception('绘图任务失败')
        try:
            finish()
        except Exception:
            logging.exception('Origin 清理失败')
        connection.send(('error', str(exc)))
    finally:
        connection.close()


def launch_gui():
    """启动 Tk 文件选择界面；后台绘图并保存 Origin 项目。"""
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    import launcher as updater
    from launcher import enable_dpi_awareness, configure_app_identity, set_window_icon
    enable_dpi_awareness()
    configure_app_identity()
    root = tk.Tk()
    set_window_icon(root)
    scale = max(1.0, root.winfo_fpixels('1i') / 96.0)

    def dp(value):
        if isinstance(value, (tuple, list)):
            return tuple(dp(part) for part in value)
        return round(value * scale)

    root.title('Origin 绘图助手')
    root.geometry(f'{dp(920)}x{dp(760)}')
    root.minsize(dp(820), dp(760))
    root.configure(background='#eef3f7')
    font = 'Microsoft YaHei UI'
    root.option_add('*Font', (font, 10))
    root.option_add('*TCombobox*Listbox.font', (font, 10))
    theme = ttk.Style(root)
    theme.theme_use('clam')
    theme.configure('.', font=(font, 10), foreground='#243746')
    theme.configure('TFrame', background='#ffffff')
    theme.configure('Shell.TFrame', background='#eef3f7')
    theme.configure('Card.TFrame', background='#ffffff', borderwidth=dp(1),
                    relief='solid', bordercolor='#dde5ec')
    theme.configure('TLabel', background='#ffffff', foreground='#243746')
    theme.configure('Section.TLabel', font=(font, 12, 'bold'), foreground='#173446')
    theme.configure('Muted.TLabel', foreground='#718393', font=(font, 9))
    theme.configure('Status.TLabel', background='#eef3f7', foreground='#526879')
    theme.configure('TEntry', padding=dp(8), fieldbackground='#ffffff',
                    bordercolor='#d6e0e8', lightcolor='#d6e0e8', darkcolor='#d6e0e8')
    theme.map('TEntry', bordercolor=[('focus', '#149b87')])
    theme.configure('TCombobox', padding=dp(8), arrowsize=dp(14), bordercolor='#d6e0e8')
    theme.map('TCombobox', fieldbackground=[('readonly', '#ffffff'), ('disabled', '#f1f5f8')],
              selectbackground=[('readonly', '#ffffff')],
              selectforeground=[('readonly', '#243746')])
    theme.configure('TScrollbar', arrowsize=dp(14))
    theme.configure('TButton', padding=dp((12, 8)), background='#f0f5f8',
                    bordercolor='#dce5ed', borderwidth=dp(1), focusthickness=0)
    theme.map('TButton', background=[('disabled', '#f0f3f6'), ('active', '#e1ecf2')],
              foreground=[('disabled', '#9aa9b5')])
    theme.configure('Primary.TButton', font=(font, 11, 'bold'), padding=dp((20, 12)),
                    background='#108c7b', foreground='#ffffff', bordercolor='#108c7b')
    theme.map('Primary.TButton', background=[('disabled', '#bbd6d1'), ('active', '#087768')],
              foreground=[('disabled', '#f5faf9'), ('!disabled', '#ffffff')],
              bordercolor=[('disabled', '#bbd6d1'), ('!disabled', '#108c7b')])
    theme.configure('Run.Horizontal.TProgressbar', background='#108c7b',
                    troughcolor='#dce7ec', borderwidth=dp(0), thickness=dp(4))
    ttk.Label(root, text='李老板和他的付费codex的智慧结晶',
              font=(font, 12, 'bold'), foreground='#526b7c',
              background='#eef3f7').pack(side='bottom', pady=dp((0, 18)))

    header = tk.Frame(root, background='#142f40', padx=dp(26), pady=dp(20))
    header.pack(fill='x')
    mark = tk.Canvas(header, width=dp(46), height=dp(46), background='#142f40',
                     highlightthickness=dp(0))
    mark.pack(side='left', padx=dp((0, 14)))
    mark.create_rectangle(*dp((2, 2, 44, 44)), fill='#1c4855', outline='')
    mark.create_line(*dp((10, 12, 10, 36, 37, 36)), fill='#83b6bb', width=dp(2))
    mark.create_line(*dp((12, 30, 19, 21, 26, 26, 36, 12)), fill='#61e0c6', width=dp(3))
    heading = tk.Frame(header, background='#142f40')
    heading.pack(side='left')
    tk.Label(heading, text='Origin 绘图助手', font=(font, 21, 'bold'),
             background='#142f40', foreground='#ffffff').pack(anchor='w')
    tk.Label(heading, text='选好模板与数据，让科研绘图更从容。', font=(font, 10),
             background='#142f40', foreground='#b1c6d3').pack(anchor='w', pady=dp((4, 0)))
    theme.configure('Update.TButton', font=(font, 10), padding=dp((13, 7)),
                    background='#20485a', foreground='#e1f8f3', bordercolor='#38707a')
    theme.map('Update.TButton', background=[('disabled', '#1c3c4c'), ('active', '#296374')],
              foreground=[('disabled', '#94adb6'), ('!disabled', '#e1f8f3')])
    update_button = ttk.Button(header, text='检查更新', style='Update.TButton')
    update_button.pack(side='right')
    tk.Label(header, text=f'v{updater.VERSION}', font=(font, 10),
             background='#142f40', foreground='#8edacb').pack(side='right', padx=dp(12))

    styles = list_plot_styles()
    label_to_name = {label: name for name, label, _ in styles}
    name_to_label = {name: label for name, label, _ in styles}
    selected_style = tk.StringVar(value=name_to_label[DEFAULT_PLOT_STYLE])
    selected_paths = []
    open_folder = tk.BooleanVar(value=True)
    project_path = tk.StringVar()
    output_history = _load_output_history()
    recent_directory = next((path for path in output_history if os.path.isdir(path)), '')
    project_directory = tk.StringVar(value=recent_directory)
    project_filename = tk.StringVar()
    template_description = tk.StringVar()
    file_count = tk.StringVar(value='尚未添加样品')
    infrared_x_values = [tk.StringVar(value=f'{value:g}') for value in
                         get_plot_style('infrared_atmospheric_window')['x_limits']]
    directory_custom = [bool(recent_directory)]
    filename_custom = [False]
    updating_output_path = [False]

    def sync_project_path():
        name = project_filename.get().strip()
        project_path.set(os.path.join(project_directory.get().strip(), name) if name else '')

    def edit_output_directory(*_args):
        if not updating_output_path[0]:
            directory_custom[0] = True
            sync_project_path()

    def edit_output_filename(*_args):
        if not updating_output_path[0]:
            filename_custom[0] = True
            sync_project_path()

    project_directory.trace_add('write', edit_output_directory)
    project_filename.trace_add('write', edit_output_filename)

    frame = ttk.Frame(root, padding=dp((24, 18, 24, 14)), style='Shell.TFrame')
    frame.pack(fill='both', expand=True)
    top_area = ttk.Frame(frame, style='Shell.TFrame')
    top_area.pack(fill='both', expand=True, pady=dp((0, 16)))
    template_card = ttk.Frame(top_area, padding=dp(18), style='Card.TFrame', width=dp(280))
    template_card.pack(side='left', fill='y', padx=dp((0, 16)))
    template_card.pack_propagate(False)
    ttk.Label(template_card, text='01  绘图模板', style='Section.TLabel').pack(anchor='w')
    ttk.Label(template_card, text='选择适合数据的图形样式', style='Muted.TLabel').pack(
        anchor='w', pady=dp((5, 16)))
    style_box = ttk.Combobox(
        template_card, textvariable=selected_style,
        values=[label for _, label, _ in styles], state='readonly',
    )
    style_box.pack(fill='x')
    ttk.Label(template_card, textvariable=template_description, wraplength=dp(238),
              style='Muted.TLabel').pack(fill='x', pady=dp((12, 0)))

    infrared_axis_frame = ttk.Frame(template_card)
    ttk.Label(infrared_axis_frame, text='X 轴范围（μm）', font=(font, 10, 'bold')).grid(
        row=0, column=0, columnspan=3, sticky='w', pady=dp((0, 8)))
    for column, (label, variable) in enumerate(zip(
            ('起点', '终点', '主刻度'), infrared_x_values)):
        ttk.Label(infrared_axis_frame, text=label, style='Muted.TLabel').grid(
            row=1, column=column, sticky='w', pady=dp((0, 5)))
        ttk.Entry(infrared_axis_frame, textvariable=variable, width=6,
                  justify='right').grid(row=2, column=column, sticky='ew',
                                        padx=dp((0, 6 if column < 2 else 0)))
        infrared_axis_frame.columnconfigure(column, weight=1)

    data_card = ttk.Frame(top_area, padding=dp(18), style='Card.TFrame')
    data_card.pack(side='left', fill='both', expand=True)
    data_heading = ttk.Frame(data_card)
    data_heading.pack(fill='x')
    ttk.Label(data_heading, text='02  样品数据', style='Section.TLabel').pack(side='left')
    ttk.Label(data_heading, textvariable=file_count, style='Muted.TLabel').pack(side='right')
    ttk.Label(data_card, text='可多次添加不同文件夹的数据，重复文件自动忽略', style='Muted.TLabel').pack(
        anchor='w', pady=dp((5, 12)))
    list_frame = ttk.Frame(data_card)
    list_frame.pack(fill='both', expand=True, pady=dp((0, 12)))
    file_list = tk.Listbox(list_frame, selectmode='extended', height=6,
                           font=(font, 10), background='#f7f9fc', foreground='#344b5d',
                           selectbackground='#108c7b', selectforeground='#ffffff',
                           relief='flat', highlightthickness=dp(1), highlightbackground='#e1e8ef',
                           borderwidth=dp(8), activestyle='none', exportselection=False)
    horizontal = ttk.Scrollbar(list_frame, orient='horizontal', command=file_list.xview)
    horizontal.pack(side='bottom', fill='x')
    scrollbar = ttk.Scrollbar(list_frame, orient='vertical', command=file_list.yview)
    file_list.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal.set)
    file_list.pack(side='left', fill='both', expand=True)
    scrollbar.pack(side='right', fill='y')
    empty_hint = ttk.Label(list_frame, text='尚未选择数据\n\n点击下方按钮添加样品文件',
                           justify='center', foreground='#8799a9', background='#f7f9fc')
    empty_hint.place(relx=0.5, rely=0.42, anchor='center')

    button_row = ttk.Frame(data_card)
    button_row.pack(fill='x')
    select_button = ttk.Button(button_row)
    select_button.pack(side='left')

    output_card = ttk.Frame(frame, padding=dp((18, 14)), style='Card.TFrame')
    output_card.pack(fill='x')
    ttk.Label(output_card, text='03  保存项目', style='Section.TLabel').pack(anchor='w')
    output_row = ttk.Frame(output_card)
    output_row.pack(fill='x', pady=dp((8, 8)))
    output_row.columnconfigure(0, weight=1)
    ttk.Label(output_row, text='保存文件夹 · 支持历史选择', style='Muted.TLabel').grid(
        row=0, column=0, sticky='w', pady=dp((0, 5)))
    ttk.Label(output_row, text='项目文件名', style='Muted.TLabel').grid(
        row=0, column=2, sticky='w', padx=dp((12, 0)), pady=dp((0, 5)))
    output_entry = ttk.Combobox(output_row, textvariable=project_directory,
                                values=output_history, state='normal')
    output_entry.grid(row=1, column=0, sticky='ew')
    output_browse_button = ttk.Button(output_row, text='浏览…')
    output_browse_button.grid(row=1, column=1, padx=dp((6, 0)))
    output_name_entry = ttk.Entry(output_row, textvariable=project_filename, width=24)
    output_name_entry.grid(row=1, column=2, padx=dp((12, 0)))

    def update_suggested_output():
        style_name = label_to_name[selected_style.get()]
        suggested = _gui_project_output_path(selected_paths, style_name)
        updating_output_path[0] = True
        if not directory_custom[0]:
            project_directory.set(os.path.dirname(suggested))
        if not filename_custom[0]:
            project_filename.set(os.path.basename(suggested))
        sync_project_path()
        updating_output_path[0] = False

    def remember_output_directory(_event=None):
        directory = os.path.expanduser(project_directory.get().strip())
        if not directory or not os.path.isdir(directory):
            return
        try:
            history = _remember_output_directory(directory)
        except (OSError, ValueError):
            logging.exception('保存位置历史写入失败')
            status.set('保存位置历史未能记录，本次绘图仍可继续。')
        else:
            output_entry.configure(values=history)

    output_entry.bind('<<ComboboxSelected>>', remember_output_directory)
    output_entry.bind('<FocusOut>', remember_output_directory)

    def choose_output_path():
        style_name = label_to_name[selected_style.get()]
        current = project_path.get().strip() or _gui_project_output_path(
            selected_paths, style_name,
        )
        initial_dir = project_directory.get().strip() or os.path.dirname(current) or os.getcwd()
        initial_file = os.path.basename(current) or 'plot.opju'
        chosen = filedialog.asksaveasfilename(
            title='选择 Origin 项目保存位置',
            initialdir=initial_dir,
            initialfile=initial_file,
            defaultextension='.opju',
            filetypes=[('Origin 项目', '*.opju'), ('所有文件', '*.*')],
        )
        if chosen:
            updating_output_path[0] = True
            project_directory.set(os.path.dirname(chosen))
            project_filename.set(os.path.basename(chosen))
            sync_project_path()
            updating_output_path[0] = False
            directory_custom[0] = filename_custom[0] = True
            remember_output_directory()

    output_browse_button.configure(command=choose_output_path)

    def refresh_files():
        file_list.delete(0, tk.END)
        for path in selected_paths:
            file_list.insert(tk.END, path)
        file_count.set(f'已选择 {len(selected_paths)} 个文件' if selected_paths else '尚未添加样品')
        if selected_paths:
            empty_hint.place_forget()
        else:
            empty_hint.place(relx=0.5, rely=0.42, anchor='center')

    def choose_files():
        style_name = label_to_name[selected_style.get()]
        style = get_plot_style(style_name)
        multiple = bool(style.get('multiple_files'))
        filetypes = [
            ('数据文件', '*.csv *.tsv *.tab *.txt *.dat *.xls *.xlsx *.xlsm'),
            ('所有文件', '*.*'),
        ]
        if style.get('kind') == 'fiber_diameter_distribution':
            filetypes = [('纤维直径统计报告', '*.txt'), ('所有文件', '*.*')]
        if multiple:
            paths = filedialog.askopenfilenames(
                title='添加样品文件（可重复添加其他文件夹中的文件）', filetypes=filetypes,
            )
            if paths:
                selected_paths[:] = _merge_selected_paths(selected_paths, paths)
        else:
            path = filedialog.askopenfilename(title='选择数据文件', filetypes=filetypes)
            if path:
                selected_paths[:] = [path]
        refresh_files()
        update_suggested_output()

    def remove_selected():
        indices = list(file_list.curselection())
        for index in reversed(indices):
            del selected_paths[index]
        refresh_files()
        update_suggested_output()

    def clear_files():
        selected_paths.clear()
        refresh_files()
        update_suggested_output()

    def update_select_button(_event=None):
        style_name = label_to_name[selected_style.get()]
        template_description.set(get_plot_style(style_name)['description'])
        if style_name == 'infrared_atmospheric_window':
            infrared_axis_frame.pack(fill='x', pady=dp((16, 0)))
        else:
            infrared_axis_frame.pack_forget()
        if get_plot_style(style_name).get('multiple_files'):
            select_button.configure(text='添加样品文件')
        else:
            select_button.configure(text='选择数据文件（单个）')
        update_suggested_output()

    select_button.configure(command=choose_files)
    ttk.Button(button_row, text='移除所选', command=remove_selected).pack(side='left', padx=dp(6))
    ttk.Button(button_row, text='清空列表', command=clear_files).pack(side='left')
    style_box.bind('<<ComboboxSelected>>', update_select_button)
    update_select_button()

    class ToggleSwitch(tk.Canvas):
        """大尺寸原生绘制开关，支持鼠标、键盘和任务期间禁用。"""
        def __init__(self, master, variable):
            self.variable = variable
            self.switch_width, self.switch_height = dp(88), dp(36)
            super().__init__(master, width=self.switch_width, height=self.switch_height,
                             background='#ffffff', borderwidth=0, takefocus=True,
                             highlightthickness=dp(1), highlightbackground='#ffffff',
                             highlightcolor='#108c7b', cursor='hand2')
            self._trace = variable.trace_add('write', self.redraw)
            self.bind('<Button-1>', self.click)
            self.bind('<space>', self.click)
            self.bind('<Return>', self.click)
            self.redraw()

        def invoke(self):
            if str(self.cget('state')) != 'disabled':
                self.variable.set(not self.variable.get())

        def click(self, _event):
            if str(self.cget('state')) != 'disabled':
                self.focus_set()
                self.invoke()
            return 'break'

        def configure(self, cnf=None, **kwargs):
            result = super().configure(cnf, **kwargs)
            if 'state' in kwargs and hasattr(self, '_trace'):
                super().configure(cursor='arrow' if kwargs['state'] == 'disabled' else 'hand2')
                self.redraw()
            return result

        def redraw(self, *_args):
            self.delete('all')
            enabled = str(self.cget('state')) != 'disabled'
            on = self.variable.get()
            width, height = self.switch_width, self.switch_height
            track = ('#108c7b' if on else '#dbe4eb') if enabled else '#dce4e9'
            ink = ('#ffffff' if on else '#536b7c') if enabled else '#899ba8'
            knob = '#ffffff' if enabled else '#f1f5f8'
            self.create_oval(0, 0, height, height, fill=track, outline='')
            self.create_oval(width - height, 0, width, height, fill=track, outline='')
            self.create_rectangle(height / 2, 0, width - height / 2, height,
                                  fill=track, outline='')
            center = width - height / 2 if on else height / 2
            radius = height / 2 - dp(4)
            self.create_oval(center - radius, height / 2 - radius,
                             center + radius, height / 2 + radius,
                             fill=knob, outline='')
            self.create_text(dp(27) if on else width - dp(27), height / 2,
                             text='ON' if on else 'OFF', fill=ink, font=(font, 10, 'bold'))

        def destroy(self):
            self.variable.trace_remove('write', self._trace)
            super().destroy()

    folder_row = ttk.Frame(output_card)
    folder_row.pack(fill='x', pady=dp((2, 5)))
    folder_switch = ToggleSwitch(folder_row, open_folder)
    folder_switch.pack(side='left')
    folder_label = ttk.Label(folder_row, text='完成后打开输出文件夹')
    folder_label.pack(side='left', padx=dp((10, 0)))
    folder_label.bind('<Button-1>', lambda _event: folder_switch.invoke())

    ttk.Label(
        output_card, text='保存为可编辑的 .opju 项目，原始数据完整保留。',
        style='Muted.TLabel',
    ).pack(anchor='w', pady=dp((3, 0)))

    action_bar = ttk.Frame(frame, style='Shell.TFrame', padding=dp((0, 16, 0, 0)))
    action_bar.pack(fill='x')
    action_row = ttk.Frame(action_bar, style='Shell.TFrame')
    action_row.pack(fill='x')
    progress_bar = ttk.Progressbar(action_bar, mode='indeterminate',
                                    style='Run.Horizontal.TProgressbar')

    task = {'process': None, 'connection': None, 'result': None, 'open_folder': False}
    disabled_controls = []

    def set_busy(busy):
        update_button.configure(state='disabled' if busy else 'normal')
        if busy:
            def disable_children(widget):
                for child in widget.winfo_children():
                    if isinstance(child, (ttk.Button, ttk.Entry, ttk.Combobox,
                                          ToggleSwitch, tk.Listbox)):
                        disabled_controls.append((child, child.cget('state')))
                        child.configure(state='disabled')
                    disable_children(child)
            disable_children(frame)
            progress_bar.pack(side='bottom', fill='x', pady=dp((12, 0)))
            progress_bar.start(12)
        else:
            progress_bar.stop()
            progress_bar.pack_forget()
            for widget, state in disabled_controls:
                widget.configure(state=state)
            disabled_controls.clear()

    def close_window():
        if task.get('updating'):
            messagebox.showinfo('更新进行中', '请等待本次检查或下载结束后关闭窗口。', parent=root)
        elif task['process'] is not None:
            messagebox.showinfo('绘图进行中', '请等待绘图和保存完成后关闭窗口；可以先最小化。', parent=root)
        else:
            root.destroy()

    root.protocol('WM_DELETE_WINDOW', close_window)

    def ask_release_page(message):
        if messagebox.askyesno('检查更新', message + '\n\n是否打开 GitHub 发布页？', parent=root):
            try:
                os.startfile(updater.RELEASES + '/latest')
            except OSError:
                messagebox.showinfo('发布页', updater.RELEASES + '/latest', parent=root)

    def check_updates():
        import queue
        import threading
        from concurrent.futures import CancelledError
        from urllib.error import HTTPError, URLError
        if task['process'] is not None or task.get('updating'):
            return
        messages = queue.Queue()
        cancelled = threading.Event()
        installing = threading.Event()
        previous_status = status.get()
        task['updating'] = True
        set_busy(True)
        status.set('正在从 GitHub 检查正式版……')

        def cancel():
            if not installing.is_set():
                cancelled.set()
                update_button.configure(state='disabled')
                status.set('正在取消……')

        def report(text):
            if cancelled.is_set():
                raise CancelledError
            messages.put(('progress', text))

        def before_install():
            installing.set()
            report('校验完成，正在准备安装……')

        def worker(release):
            try:
                if release is None:
                    messages.put(('release', updater.latest_release()))
                else:
                    stage = updater.prepare_update(release, report, before_install)
                    messages.put(('ready', stage))
            except CancelledError:
                messages.put(('cancelled', None))
            except Exception as exc:
                logging.exception('检查或下载更新失败')
                if isinstance(exc, updater.UpdateError):
                    reason = str(exc)
                elif isinstance(exc, HTTPError):
                    reason = f'GitHub 暂时无法提供更新（HTTP {exc.code}），请稍后重试。'
                elif isinstance(exc, (URLError, TimeoutError, ConnectionError)):
                    reason = '无法连接 GitHub，请检查网络后重试。'
                elif isinstance(exc, PermissionError):
                    reason = '无法写入程序文件夹。请将助手解压到有写入权限的位置。'
                else:
                    reason = '暂时无法完成更新，请检查网络、磁盘空间或故障日志。'
                messages.put(('error', reason))

        def run(release=None):
            update_button.configure(text='取消下载' if release else '取消检查',
                                    command=cancel, state='normal')
            threading.Thread(target=worker, args=(release,), daemon=True).start()
            root.after(100, poll)

        def poll():
            while True:
                try:
                    kind, value = messages.get_nowait()
                except queue.Empty:
                    root.after(100, poll)
                    return
                if kind != 'progress':
                    break
                if not cancelled.is_set():
                    status.set(value)
                if installing.is_set():
                    update_button.configure(state='disabled', text='准备安装')
            update_button.configure(command=check_updates, text='检查更新', state='disabled')
            if cancelled.is_set() and kind != 'ready':
                pass
            elif kind == 'ready':
                try:
                    (value / 'go').touch()
                except OSError:
                    logging.exception('更新交接失败')
                    ask_release_page('无法启动安装，当前版本未更改。')
                else:
                    root.destroy()
                    return
            elif kind == 'error':
                ask_release_page(value)
            elif updater.version_key(value.version) <= updater.version_key(updater.VERSION):
                messagebox.showinfo('检查更新', f'当前版本 v{updater.VERSION}\n'
                                    f'GitHub 正式版 v{value.version}\n\n无需更新。', parent=root)
            elif not getattr(sys, 'frozen', False):
                ask_release_page(f'发现新版 v{value.version}。源码运行时请手动更新。')
            elif messagebox.askyesno(
                    '发现新版本', f'当前版本 v{updater.VERSION}  →  新版 v{value.version}\n'
                    f'下载大小约 {value.size / 1024**2:.1f} MB。\n\n'
                    '校验通过后将自动重启助手，当前未保存的文件选择会清空。'
                    '已保存的项目和原始数据会保留。\n\n现在下载并重启吗？',
                    default='no', parent=root):
                status.set('正在连接 GitHub 下载程序包……')
                run(value)
                return
            task['updating'] = False
            set_busy(False)
            status.set(previous_status)

        run()

    update_button.configure(command=check_updates)

    def show_update_result():
        result = updater.confirm_startup()
        if result == 'updated':
            status.set(f'已成功更新至 v{updater.VERSION}。')
        elif result == 'rollback':
            messagebox.showwarning('更新未完成', '已恢复原版本。请关闭其他助手窗口后重试。', parent=root)

    root.after_idle(show_update_result)

    def poll_plot():
        process, connection = task['process'], task['connection']
        # 先判断进程，再收取消息，避免最后一次轮询与进程退出之间漏掉保存结果。
        running = process.is_alive()
        try:
            while connection.poll():
                kind, text = connection.recv()
                if kind == 'progress':
                    status.set(text)
                elif kind == 'notice':
                    task['notices'].append(text)
                else:
                    task['result'] = (kind, text)
        except (EOFError, OSError):
            pass
        if running:
            root.after(100, poll_plot)
            return
        process.join(timeout=0)
        result = task['result'] or ('error', f'绘图进程意外退出（退出码 {process.exitcode}）。')
        connection.close()
        process.close()
        task['process'] = task['connection'] = None
        set_busy(False)
        kind, text = result
        if kind == 'error':
            status.set('绘图未完成。')
            log_path = Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'OriginPlotAssistant' / 'assistant.log'
            messagebox.showerror('绘图失败', f'{text}\n\n如果项目已保存，可直接打开查看；重试请使用新的输出名称。\n故障日志：{log_path}', parent=root)
        else:
            status.set(f'已保存：{text}')
            if task['notices']:
                summary = '\n'.join(task['notices'][:4])
                if len(task['notices']) > 4:
                    summary += f"\n另有 {len(task['notices']) - 4} 条提示，详见工作簿。"
                messagebox.showwarning('项目已保存，请核对测量值',
                                       f'项目已保存：\n{text}\n\n{summary}\n\n'
                                       '未删除或截断数据。请检查原始读数，详情见工作簿样品列的注释。', parent=root)
            else:
                messagebox.showinfo('绘图完成', f'项目已保存：\n{text}\n\n可以继续选择文件绘图。', parent=root)
            if task['open_folder']:
                try:
                    os.startfile(os.path.dirname(os.path.abspath(text)))
                except OSError:
                    messagebox.showwarning('无法打开文件夹', f'请手动打开：{os.path.dirname(text)}', parent=root)

    def create_and_save():
        if task['process'] is not None:
            return
        if not selected_paths:
            messagebox.showwarning('尚未选择文件', '请先选择样品数据文件。', parent=root)
            return
        style_name = label_to_name[selected_style.get()]
        infrared_x_limits = None
        if style_name == 'infrared_atmospheric_window':
            try:
                infrared_x_limits = _parse_infrared_x_limits(
                    [value.get() for value in infrared_x_values])
            except ValueError as exc:
                messagebox.showwarning('X 轴范围不合适', str(exc), parent=root)
                return
        if not get_plot_style(style_name).get('multiple_files') and len(selected_paths) != 1:
            messagebox.showwarning(
                '文件数量不合适', '当前模板一次只接收一个文件，请重新选择。', parent=root,
            )
            return

        name = project_filename.get().strip()
        if not project_directory.get().strip() or not name:
            messagebox.showwarning('保存位置不完整', '请填写保存文件夹和项目文件名。', parent=root)
            return
        if '/' in name or '\\' in name or name in ('.', '..'):
            messagebox.showwarning('项目文件名不合适', '项目文件名中不能包含文件夹路径。', parent=root)
            return
        out = _gui_project_output_path(
            selected_paths, style_name, project_path.get(),
        )
        if os.path.exists(out):
            updating_output_path[0] = True
            project_filename.set(os.path.basename(out))
            sync_project_path()
            updating_output_path[0] = False
            status.set('保存路径已存在，请修改路径后再绘图。')
            messagebox.showwarning(
                '项目保存路径已存在',
                f'以下路径已经有文件，请修改保存路径后重试：\n{out}',
                parent=root,
            )
            output_name_entry.focus_set()
            output_name_entry.selection_range(0, tk.END)
            return

        try:
            _validate_project_output(selected_paths, out)
        except (OSError, ValueError) as exc:
            messagebox.showwarning('输出位置不合适', str(exc), parent=root)
            return
        if directory_custom[0]:
            remember_output_directory()
        context = multiprocessing.get_context('spawn')
        receiver, sender = context.Pipe(duplex=False)
        request = dict(paths=list(selected_paths), style_name=style_name,
                       output_path=out,
                       infrared_x_limits=infrared_x_limits)
        process = context.Process(target=_plot_worker, args=(sender, request))
        try:
            process.start()
        except Exception as exc:
            receiver.close()
            sender.close()
            process.close()
            logging.exception('绘图进程启动失败')
            messagebox.showerror('无法启动绘图', str(exc), parent=root)
            return
        sender.close()
        task.update(process=process, connection=receiver, result=None, notices=[],
                    open_folder=open_folder.get())
        set_busy(True)
        status.set('正在启动绘图任务……')
        root.after(100, poll_plot)

    create_button = ttk.Button(
        action_row, text='绘图并保存 Origin 项目', command=create_and_save,
        style='Primary.TButton',
    )
    create_button.pack(side='right')
    status = tk.StringVar(value='请选择绘图模板和数据文件。')
    ttk.Label(action_row, textvariable=status, wraplength=dp(470),
              style='Status.TLabel').pack(side='left', padx=dp((0, 12)))
    root.mainloop()


def main(argv=None):
    parser = argparse.ArgumentParser(description='数据文件 → Origin 图（csv/txt/xls/xlsx）')
    parser.add_argument('data_file', nargs='?', default='', help='数据文件路径（省略则交互式询问）')
    style_names = [name for name, _, _ in list_plot_styles()]
    parser.add_argument('--style', choices=style_names, default='',
                        help='绘图样式名称；省略时运行中显示选择菜单')
    parser.add_argument('--otp', default='', help='可选的 Origin .otp 文件，覆盖样式的基础图模板')
    parser.add_argument('--out', default='', help='.opju 项目保存路径（默认与数据文件同名同目录）')
    parser.add_argument('--xlabel', default='', help='X 轴标题（默认读取数据表头）')
    parser.add_argument('--ylabel', default='', help='Y 轴标题（默认不设置）')
    lifecycle = parser.add_mutually_exclusive_group()
    lifecycle.add_argument('--exit', action='store_true', help='保存后关闭 Origin（默认行为）')
    lifecycle.add_argument('--keep-open', action='store_true', help='保存后保持 Origin 打开，供继续编辑')
    parser.add_argument('--gui', action='store_true', help='打开图形界面')
    parser.add_argument('--cli', action='store_true', help='使用命令行交互模式')
    input_args = sys.argv[1:] if argv is None else list(argv)
    args = parser.parse_args(input_args)

    if args.gui or (not input_args and not args.cli):
        launch_gui()
        return

    path = args.data_file
    if path and not os.path.isfile(path):
        print(f'[错误] 找不到文件: {path}，请重新输入。')
        path = ask_path()
    elif not path:
        path = ask_path()
    if not path:
        print('[取消] 未提供数据文件，退出。')
        return

    style_name = args.style or ask_style()
    style = get_plot_style(style_name)
    template = style['template']
    if args.otp:
        if not os.path.isfile(args.otp):
            print(f'[错误] 找不到 .otp 模板: {args.otp}')
            return
        template = args.otp
    out = args.out or (os.path.splitext(path)[0] + '.opju')
    out = _prompt_for_unused_project_path(out)
    if out is None:
        return

    setup()
    print(f'[信息] 读取数据: {path}')
    print(f'[信息] 使用绘图模板: {style["label"]} ({style_name})')
    ext = os.path.splitext(path)[1].lower()

    if style.get('kind') == 'fiber_diameter_distribution':
        numbers, diameters, sample_name = _read_fiber_diameters(path)
        gp, gl, _wks = plot_fiber_diameter_distribution(
            diameters, sample_name, numbers=numbers, template=template, style=style,
        )
    elif style.get('kind') == 'ultraviolet_reflectance_am15':
        xlabel, xdata, samples = _read_sample_curves(path)
        if args.xlabel.strip():
            xlabel = args.xlabel.strip()
        am15_x, am15_y = _load_fixed_xy(style['fixed_data'])
        gp, gl, _wks = plot_ultraviolet_reflectance_am15(
            xdata, samples, am15_x, am15_y,
            template=template, style=style, xlabel=xlabel or None,
        )
    elif style_name == 'infrared_atmospheric_window':
        gp, gl, _wks = _plot_infrared_samples(
            [path], style, template, xlabel=args.xlabel.strip(), ylabel=args.ylabel.strip(),
        )
    elif ext in EXCEL_EXTS:
        # Excel：走 Origin 原生导入（无需 pandas / openpyxl）
        wks = op.new_sheet('w')
        wks.from_file(path, keep_DC=False)
        xlabel = args.xlabel.strip()
        if not xlabel:
            try:
                xlabel = str(wks.get_label(X_COL, 'L')).strip() or None
            except Exception:
                xlabel = None
        gp, gl = plot_sheet(
            wks, xcol=X_COL, template=template, style=style,
            xlabel=xlabel, ylabel=args.ylabel.strip() or None,
        )
    else:
        # 文本类：Python 解析（含 GBK + 分隔符嗅探）
        header, cols = read_text_file(path)
        valid = [j for j in range(len(header)) if len(cols[j]) > 0]
        if not valid:
            print('[错误] 文件里没有可用数字列')
            return
        n = min(len(cols[j]) for j in valid)
        xlabel = args.xlabel.strip() or (header[X_COL].strip() if X_COL < len(header) else 'X')
        xdata = cols[X_COL][:n] if X_COL in valid else list(range(n))

        wks = op.new_sheet('w')
        wks.from_list(0, xdata, lname=xlabel, axis='X')
        yi = 1
        for j in valid:
            if j == X_COL:
                continue
            name = header[j].strip() or f'列{j + 1}'
            wks.from_list(yi, cols[j][:n], lname=name, axis='Y')
            yi += 1
        gp, gl = plot_sheet(
            wks, xcol=0, template=template, style=style,
            xlabel=xlabel, ylabel=args.ylabel.strip() or None,
        )

    # 保存可继续编辑的 Origin 项目。
    if not op.save(out):
        raise RuntimeError(f'Origin 项目保存失败：{out}')
    print(f'[OK] 项目已保存: {out}')

    if args.keep_open:
        detach()   # 保持 Origin 打开，供继续编辑
        print('[完成] 项目已保存，Origin 保持打开。')
    else:
        finish()
        print('[完成] 项目已保存，Origin 已关闭。')


if __name__ == '__main__':
    multiprocessing.freeze_support()
    main()
