"""无需启动 Origin：数据兼容性、项目保护与多样品保存的回归检查。"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock
import plot_data as p
from plot_styles import _infrared_y_limits
import launcher


class WorkflowTests(unittest.TestCase):
    def test_cross_folder_append_keeps_order_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as folder:
            first = str(Path(folder)/'first'/'sample.csv')
            second = str(Path(folder)/'second'/'sample.csv')
            paths = p._merge_selected_paths([first], [first, second, second.upper()])
            self.assertEqual(paths, [first, second])
            self.assertEqual(p._merge_selected_paths(paths, []), paths)

    def test_output_history_persists_most_recent_and_preserves_other_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            preferences = Path(folder)/'settings'/'preferences.json'
            directories = [Path(folder)/f'folder{index}' for index in range(17)]
            for directory in directories:
                directory.mkdir()
            with patch.object(p, '_preferences_file', return_value=preferences):
                self.assertEqual(p._load_output_history(), [])
                for directory in directories:
                    p._remember_output_directory(str(directory))
                history = p._load_output_history()
                self.assertEqual(len(history), 15)
                self.assertEqual(history[0], str(directories[-1]))
                history = p._remember_output_directory(str(directories[4]))
                self.assertEqual(history[0], str(directories[4]))
                self.assertEqual(history.count(str(directories[4])), 1)
                data = p._read_preferences()
                data['other_setting'] = True
                preferences.write_text(p.json.dumps(data), encoding='utf-8')
                p._remember_output_directory(str(directories[1]))
                self.assertTrue(p._read_preferences()['other_setting'])

    def test_corrupt_history_does_not_prevent_startup(self):
        with tempfile.TemporaryDirectory() as folder:
            preferences = Path(folder)/'preferences.json'
            preferences.write_text('invalid json', encoding='utf-8')
            with patch.object(p, '_preferences_file', return_value=preferences):
                self.assertEqual(p._load_output_history(), [])

    def test_examples_parse(self):
        root = Path(__file__).parent / 'examples'
        xlabel, x, y, _ = p._read_sample_xy(root / '红外示例.csv')
        self.assertEqual((xlabel, len(x), x[0], y[0]), ('Wavelength(um)', 301, 5, 85))
        numbers, values, _ = p._read_fiber_diameters(str(root / '纤维直径示例.txt'))
        self.assertEqual(len(values), 100)
        self.assertEqual(numbers[-1], 100)
        _, x, curves = p._read_sample_curves(str(root / '太阳光谱示例.csv'))
        self.assertEqual(len(curves), 2)
        self.assertTrue(all(250 <= v <= 2500 for v in x))

    def test_infrared_instrument_csv_preserves_first_point_and_pairs(self):
        raw = ('6.250000e+002,3.700000e+001\n'
               '1.000000e+003,2.000000e+001\n'
               '4.000000e+003,4.500000e+001\n\n')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / '模拟样品A.CSV'
            path.write_text(raw, encoding='utf-8-sig')
            before = path.read_bytes()
            xlabel, x, y, name = p._read_sample_xy(path)
            self.assertEqual((xlabel, name), ('Wavelength', '模拟样品A'))
            self.assertEqual(x, [10000 / 4000, 10, 10000 / 625])
            for actual, expected in zip(y, [55, 80, 63], strict=True):
                self.assertAlmostEqual(actual, expected)
            self.assertEqual(path.read_bytes(), before)

    def test_infrared_headers_and_preconverted_files(self):
        cases = [
            ('说明\n波数(cm⁻¹),反射率(%)\n2000,25\n1000,40', [5, 10], [75, 60]),
            ('Wavenumber,Emissivity (%)\n2000,75\n1000,60', [5, 10], [75, 60]),
            ('波长(μm),发射率(%)\n5,75\n10,60', [5, 10], [75, 60]),
            ('5,75\n10,60', [5, 10], [75, 60]),
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample.csv'
            for raw, expected_x, expected_y in cases:
                with self.subTest(raw=raw):
                    path.write_text(raw, encoding='utf-8')
                    _, x, y, _ = p._read_sample_xy(path)
                    self.assertEqual((x, y), (expected_x, expected_y))

    def test_infrared_rejects_invalid_points_without_shifting_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample.csv'
            for raw in ('1000,20\n0,30', '1000,\n,30', ',20\n1200,30', '1000,20\n1200,nan',
                        '1000,inf\n1200,30', '波数,透过率\n1000,30', '1000,错误\n1200,30'):
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    path.write_text(raw, encoding='utf-8')
                    p._read_sample_xy(path)

    def test_infrared_keeps_outliers_and_reports_visible_count(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'raw.CSV'
            path.write_text('1.00e+003,-3.500e-001\n2.00e+003,1.205E+002\n1.25E+03,0.25\n',
                            encoding='utf-8')
            notes = []
            with self.assertLogs(level='WARNING'):
                _, x, y, _ = p._read_sample_xy(path, notice=notes.append, x_limits=(7, 14, 1))
            self.assertEqual((x, y), ([5, 8, 10], [-20.5, 99.75, 100.35]))
            self.assertEqual(len(notes), 1)
            self.assertIn('2/3', notes[0])
            self.assertIn('其中 1 点', notes[0])
            self.assertIn('120.5%', notes[0])
            self.assertEqual(_infrared_y_limits(x, [('sample', y)], (7, 14, 1)), (0, 105, 20))
            self.assertEqual(_infrared_y_limits(x, [('sample', y)], (7, 9, 1)), (0, 100, 20))
            self.assertEqual(_infrared_y_limits(x, [('sample', y)], (4, 14, 1)), (-25, 105, 20))

    def test_infrared_numeric_notation_and_units(self):
        examples = [
            ('1.00D+003,3.50d+001%\n2.0E+003,2.5E+01', 'utf-8'),
            ('1,00E+003;35,0%\n2,00E+003;25,0%', 'utf-8-sig'),
            ('１．０×１０³，３５％\n2000，２５', 'utf-8'),
            ('"1,000.0","35%"\n"2,000","25.0"', 'utf-8'),
            ('波数\t反射率（%）\n1000\t35.0%\n2000\t25.0', 'utf-16'),
            ('波数,反射率(0-1)\n1000,0.35\n2000,0.25', 'gbk'),
            ('波长(μm),反射率(%)\n10,35\n5,25', 'utf-8'),
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'spectrum.csv'
            for raw, encoding in examples:
                with self.subTest(raw=raw):
                    path.write_text(raw, encoding=encoding)
                    _, x, y, _ = p._read_sample_xy(path)
                    self.assertEqual((x, y), ([5, 10], [75, 65]))
        self.assertEqual(p._spectral_number('−2.5×10⁻²'), -0.025)
        self.assertEqual(p._spectral_number('(0.03)'), -0.03)
        self.assertIsNone(p._spectral_number('4,3,2'))

    def test_infrared_wavelength_wavenumber_and_reading(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'three.csv'
            path.write_text('10,1000,(0.03)\n8,1250,25\n5,2000,30', encoding='utf-8')
            with self.assertLogs(level='WARNING'):
                _, x, y, _ = p._read_sample_xy(path)
            self.assertEqual((x, y), ([5, 8, 10], [70, 75, 100.03]))
            path.write_text('波长,波数,发射率\n10,1000,35\n5,2000,40', encoding='utf-8')
            self.assertEqual(p._read_sample_xy(path)[1:3], ([5, 10], [40, 35]))
            path.write_text('10,1000,15\n8,1250,25\n5,2100,30', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '第 3 个数据点'):
                p._read_sample_xy(path)
            path.write_text('10,1000,15\n8,1250,\n5,2000,30', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '第 3 列'):
                p._read_sample_xy(path)

    def test_solar_headerless_first_row_and_bad_reading(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'solar.csv'
            path.write_text('250,3.5E1%\n500,43\n2501,', encoding='utf-8')
            _, x, curves = p._read_sample_curves(path)
            self.assertEqual((x, curves), ([250, 500], [('solar', [35, 43])]))
            path.write_text('250,NaN\n500,43', encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, '非数值'):
                p._read_sample_curves(path)

    def test_infrared_excel_temporary_book_is_closed(self):
        with patch.object(p.op, 'new_sheet') as factory:
            sheet = factory.return_value
            sheet.cols = 2
            sheet.get_label.side_effect = ['波数', '反射率']
            sheet.to_list.side_effect = [[1000, 2000], ['3.5E1%', '25%']]
            self.assertEqual(p._read_sample_xy('sample.xlsx')[1:3], ([5, 10], [75, 65]))
            sheet.get_book.return_value.destroy.assert_called_once()

    def test_worker_returns_notice_and_success_for_outliers(self):
        with tempfile.TemporaryDirectory() as folder:
            raw = Path(folder) / 'raw.csv'
            raw.write_text('1000,101\n2000,25', encoding='utf-8')
            out = str(Path(folder) / 'result.opju')
            pipe = MagicMock()
            with patch.object(launcher, 'configure_logging'), patch.object(p, 'setup'), \
                 patch.object(p, 'finish'), patch.object(p.op, 'save', return_value=True), \
                 patch.object(p, 'plot_infrared_atmospheric_window', return_value=(None, None, None)) as plot, \
                 self.assertLogs(level='WARNING'):
                p._plot_worker(pipe, dict(paths=[str(raw)], style_name='infrared_atmospheric_window',
                                          output_path=out))
            sent = [call.args[0] for call in pipe.send.call_args_list]
            self.assertEqual(sent[-1], ('success', out))
            notices = [msg for kind, msg in sent if kind == 'notice']
            self.assertEqual(len(notices), 1)
            self.assertEqual(notices, plot.call_args.kwargs['sample_comments'])
            self.assertEqual(plot.call_args.args[1], [('raw', [75, -1])])

    def test_infrared_gui_mixes_raw_and_preconverted_on_same_grid(self):
        with tempfile.TemporaryDirectory() as folder:
            raw = Path(folder) / 'raw.csv'
            raw.write_text('1000,15\n2000,25', encoding='utf-8')
            ready = Path(folder) / 'ready.csv'
            ready.write_text('Wavelength,Emissivity\n10,70\n5,60', encoding='utf-8')
            out = str(Path(folder) / 'result.opju')
            with patch.object(p, 'setup'), patch.object(p, 'finish'), \
                 patch.object(p, 'plot_infrared_atmospheric_window', return_value=(None, None, None)) as plot, \
                 patch.object(p.op, 'save', return_value=True):
                p._make_gui_plot([raw, ready], 'infrared_atmospheric_window', out)
                x, samples, atm_x, atm_y = plot.call_args.args
                self.assertEqual(x, [5, 10])
                self.assertEqual(samples, [('raw', [75, 85]), ('ready', [60, 70])])
                self.assertEqual((atm_x[0], atm_y[0]), (8, 0.29932))
                ready.write_text('Wavelength,Emissivity\n10,70\n6,60', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, '网格不一致'):
                    p._make_gui_plot([raw, ready], 'infrared_atmospheric_window', out)
                plot.assert_called_once()

    def test_infrared_grid_includes_00005_um_without_resampling(self):
        style = p.get_plot_style('infrared_atmospheric_window')
        with tempfile.TemporaryDirectory() as folder:
            ref = Path(folder) / 'reference.csv'
            ref.write_text('Wavelength,Emissivity\n7,70\n10,75\n14,80', encoding='utf-8')
            other = Path(folder) / 'other.csv'
            other.write_text('Wavelength,Emissivity\n13.9995,61\n10.0005,62\n7.00042,63', encoding='utf-8')
            with patch.object(p, '_load_fixed_xy', return_value=([8], [0.3])), \
                 patch.object(p, 'plot_infrared_atmospheric_window', return_value=(None, None, None)) as plot:
                p._plot_infrared_samples([ref, other], style, style['template'])
                self.assertEqual(plot.call_args.args[:2], (
                    [7, 10, 14], [('reference', [70, 75, 80]), ('other', [63, 62, 61])]))
                other.write_text('7,60\n10.000501,61\n14,62', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, r'允许差异 0\.0005 μm.*第 2 点.*0\.000501'):
                    p._plot_infrared_samples([ref, other], style, style['template'])
                other.write_text('7,60\n10,61', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, '3 点.*2 点'):
                    p._plot_infrared_samples([ref, other], style, style['template'])
                plot.assert_called_once()

    def test_rounded_scan_finds_precise_grid_preserving_legend_and_row_order(self):
        style = p.get_plot_style('infrared_atmospheric_window')
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(p, '_load_fixed_xy', return_value=([8], [0.3])), \
             patch.object(p, 'plot_infrared_atmospheric_window', return_value=(None, None, None)) as plot:
            coarse, fine = [Path(folder) / f'{name}.csv' for name in ('coarse', 'fine')]
            fine.write_text('650.1,10\n650.4,20\n650.8,30\n651.1,40', encoding='utf-8')
            expected_x = [10000 / v for v in (651.1, 650.8, 650.4, 650.1)]
            for raw in ['650,11\n650,12\n651,13\n651,14', '651,14\n651,13\n650,12\n650,11']:
                coarse.write_text(raw, encoding='utf-8')
                for paths in ([coarse, fine], [fine, coarse]):
                    with self.subTest(raw=raw, first=paths[0].stem):
                        p._plot_infrared_samples(paths, style, style['template'])
                        x, samples = plot.call_args.args[:2]
                        self.assertEqual(x, expected_x)
                        self.assertEqual([name for name, _ in samples], [f.stem for f in paths])
                        self.assertEqual(dict(samples)['coarse'], [86, 87, 88, 89])
                        self.assertEqual(dict(samples)['fine'], [60, 70, 80, 90])
                        notes = plot.call_args.kwargs['sample_comments']
                        self.assertIn('逐点吻合', notes[paths.index(coarse)])
                        self.assertEqual(notes[paths.index(fine)], '')

    def test_one_inconsistent_duplicate_must_not_borrow_an_axis(self):
        style = p.get_plot_style('infrared_atmospheric_window')
        with tempfile.TemporaryDirectory() as folder, patch.object(p, 'plot_infrared_atmospheric_window') as plot:
            coarse, fine = [Path(folder) / f'{name}.csv' for name in ('coarse', 'fine')]
            fine.write_text('650.1,10\n650.4,20\n650.8,30\n651.1,40', encoding='utf-8')
            coarse.write_text('650,11\n651,12\n651,13\n651,14', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, r'允许差异 0\.0005 μm'):
                p._plot_infrared_samples([coarse, fine], style, style['template'])
            plot.assert_not_called()

    def test_only_rounded_file_keeps_measured_points_and_warns(self):
        style = p.get_plot_style('infrared_atmospheric_window')
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(p, '_load_fixed_xy', return_value=([8], [0.3])), \
             patch.object(p, 'plot_infrared_atmospheric_window', return_value=(None, None, None)) as plot:
            coarse = Path(folder) / 'coarse.csv'
            coarse.write_text('650,11\n650,12\n651,13\n651,14', encoding='utf-8')
            notes = []
            with self.assertLogs(level='WARNING'):
                p._plot_infrared_samples([coarse], style, style['template'], notice=notes.append)
            self.assertIn('保留原坐标', notes[0])
            x, samples = plot.call_args.args[:2]
            self.assertEqual(x, [10000 / 651] * 2 + [10000 / 650] * 2)
            self.assertEqual(samples, [('coarse', [86, 87, 88, 89])])

    def test_solar_grid_keeps_original_nm_tolerance(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(p, 'setup'):
            samples = [('nm', [500.0], [('a', [20])]), ('nm', [500.001], [('b', [30])])]
            with patch.object(p, '_read_sample_curves', side_effect=samples), \
                 self.assertRaisesRegex(ValueError, r'0\.0005'):
                p._make_gui_plot(['a.csv', 'b.csv'], 'ultraviolet_reflectance_am15',
                                 str(Path(folder) / 'test.opju'))

    def test_infrared_cli_uses_conversion_and_keeps_axis_overrides(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample.csv'
            path.write_text('1000,15\n2000,25', encoding='utf-8')
            layer = MagicMock()
            with patch.object(p, 'setup'), patch.object(p, 'finish'), \
                 patch.object(p, 'plot_infrared_atmospheric_window', return_value=(None, layer, None)) as plot, \
                 patch.object(p.op, 'save', return_value=True):
                p.main([str(path), '--style', 'infrared_atmospheric_window', '--ylabel', 'E (%)'])
                self.assertEqual(plot.call_args.args[:2], ([5, 10], [('sample', [75, 85])]))
                self.assertEqual(layer.axis('y').title, 'E (%)')

    def test_existing_project_blocks_before_origin_starts(self):
        with tempfile.TemporaryDirectory() as folder:
            out = str(Path(folder) / 'result.opju')
            Path(out).touch()
            with patch.object(p, 'setup') as setup:
                with self.assertRaises(FileExistsError):
                    p._make_gui_plot(['sample.txt'], 'fiber_diameter_distribution', out)
                setup.assert_not_called()

    def test_missing_folder_and_input_collision(self):
        with tempfile.TemporaryDirectory() as folder:
            out = str(Path(folder) / 'result.opju')
            with self.assertRaises(ValueError):
                p._validate_project_output([out], out)
            with self.assertRaises(ValueError):
                p._validate_project_output([], str(Path(folder)/'missing'/'x.opju'))

    def test_multiple_fiber_reports_save_once_without_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            out = str(Path(folder) / 'result.opju')
            with patch.object(p, 'setup') as setup, patch.object(p, 'finish') as finish, \
                 patch.object(p, '_read_fiber_diameters', return_value=([1, 2], [0.5, 0.8], 'demo')), \
                 patch.object(p, 'plot_fiber_diameter_distribution', return_value=(MagicMock(), None, None)) as plot, \
                 patch.object(p.op, 'save', return_value=True) as save_project, \
                 patch.object(p.op, 'open') as reopen:
                p._make_gui_plot(['a.txt', 'b.txt'], 'fiber_diameter_distribution', out)
                self.assertEqual(plot.call_count, 2)
                setup.assert_called_once()
                finish.assert_called_once()
                save_project.assert_called_once_with(out)
                reopen.assert_not_called()

    def test_existing_images_do_not_block_project_save(self):
        with tempfile.TemporaryDirectory() as folder:
            out = str(Path(folder) / 'result.opju')
            Path(folder, 'result.png').write_bytes(b'existing image')
            self.assertEqual(p._validate_project_output([], out), out)
            self.assertEqual(Path(folder, 'result.png').read_bytes(), b'existing image')

    def test_missing_resources_are_reported(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(launcher, 'ROOT', Path(folder)):
            errors = launcher.check_environment()
            self.assertEqual(sum('缺少绘图资源' in e for e in errors), len(launcher.RESOURCES))


class ClientUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = Path(temp.name).resolve()
        self.stage = self.app / '.opa-update-abcdefgh'
        self.incoming = self.stage / 'new'
        self.incoming.mkdir(parents=True)

    def test_compare_numeric_versions_and_prevent_downgrade(self):
        self.assertGreater(launcher.version_key('1.10.0'), launcher.version_key('1.9.9'))
        for invalid in ['1.3.0-rc1', 'main', 'v1.2.0', '../1.2.0', None]:
            with self.assertRaises(launcher.UpdateError):
                launcher.version_key(invalid)
        with patch.object(launcher.sys, 'frozen', True, create=True):
            for version in ['0.9.1', launcher.VERSION]:
                with self.assertRaises(launcher.UpdateError):
                    launcher.prepare_update(launcher.Release(version, 1, 'a' * 64), print, lambda: None)

    def test_check_only_stable_windows_asset_with_digest(self):
        import io
        import json
        asset = dict(name=launcher.PACKAGE, state='uploaded', size=1234, digest='sha256:' + 'a' * 64)
        meta = dict(tag_name='v1.10.0', assets=[dict(name='source.zip'), asset])

        def get():
            with patch.object(launcher, '_github', return_value=io.BytesIO(json.dumps(meta).encode())):
                return launcher.latest_release()
        self.assertEqual(get(), launcher.Release('1.10.0', 1234, 'a' * 64))
        for field in ['draft', 'prerelease']:
            meta[field] = True
            with self.assertRaises(launcher.UpdateError):
                get()
            meta[field] = False
        for key, value in [('name', 'other.zip'), ('size', 0), ('size', launcher.MAX_DOWNLOAD + 1),
                           ('digest', None), ('digest', 'sha256:123')]:
            with patch.dict(asset, {key: value}), self.assertRaises(launcher.UpdateError):
                get()

    def test_redirects_restricted_to_github_https(self):
        redirect = launcher._GitHubRedirect()
        for bad in ['https://example.org/file', 'http://github.com/file', 'https://github.com@other.org']:
            with self.assertRaises(launcher.UpdateError):
                redirect.redirect_request(None, None, 302, '', {}, bad)

    def test_verify_download_and_reject_changed_or_incomplete_zip(self):
        import hashlib
        import io
        data = b'sample'
        release = launcher.Release('1.10.0', len(data), hashlib.sha256(data).hexdigest())
        for i, payload in enumerate([data, b'sampl', b'samplX', data + b'!']):
            path = self.app / str(i)
            with patch.object(launcher, '_github', return_value=io.BytesIO(payload)) as github:
                if i:
                    with self.assertRaises(launcher.UpdateError):
                        launcher._download(release, path, lambda text: None)
                else:
                    launcher._download(release, path, lambda text: None)
                    self.assertEqual(path.read_bytes(), data)
                    github.assert_called_once_with(launcher.RELEASES + '/download/v1.10.0/' + launcher.PACKAGE)

    def archive(self, *extra):
        import zipfile
        archive = self.app / 'package.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('VERSION', '1.10.0\n')
            z.writestr('_internal/VERSION', '1.10.0\n')
            z.writestr(launcher.EXE, 'new')
            for name in ('python313.dll', *launcher.RESOURCES):
                z.writestr('_internal/' + name, 'content')
            for name in extra:
                z.writestr(name, 'extra')
        return archive

    def test_reject_malformed_paths_and_mismatched_versions(self):
        for extra in ('_internal/../../other', '_internal\\..\\other', '_internal/a:b',
                      'user.opju', '_internal/CON.txt', '_internal/version', '/absolute'):
            with self.assertRaises(launcher.UpdateError, msg=extra):
                launcher._unpack(self.archive(extra), self.incoming, '1.10.0', lambda text: None)
        self.assertFalse((self.stage / 'other').exists())
        with self.assertRaises(launcher.UpdateError):
            launcher._unpack(self.archive(), self.incoming, '2.0.0', lambda text: None)

    def test_successful_install_keeps_user_files(self):
        launcher._unpack(self.archive('examples/test.csv'), self.incoming, '1.10.0', lambda text: None)
        (self.app / launcher.EXE).write_text('old')
        (self.app / 'examples').mkdir()
        (self.app / '_internal').mkdir()
        (self.app / '_internal' / 'extra.csv').write_text('untouched')
        for name in ('result.opju', 'sample.CSV', 'examples/test.csv'):
            (self.app / name).write_text('my data')
        launcher._replace_application(self.app, self.stage, lambda: None)
        self.assertEqual((self.app / launcher.EXE).read_text(), 'new')
        self.assertEqual((self.stage / 'previous' / launcher.EXE).read_text(), 'old')
        self.assertEqual((self.app / '_internal' / 'extra.csv').read_text(), 'untouched')
        for name in ('result.opju', 'sample.CSV', 'examples/test.csv'):
            self.assertEqual((self.app / name).read_text(), 'my data')

    def test_startup_failure_restores_old_exe_and_runtime(self):
        launcher._unpack(self.archive(), self.incoming, '1.10.0', lambda text: None)
        (self.app / launcher.EXE).write_text('old')
        (self.app / '_internal').mkdir()
        (self.app / '_internal' / 'lib').write_text('oldlib')
        with self.assertRaises(OSError):
            launcher._replace_application(self.app, self.stage, MagicMock(side_effect=OSError('startup')))
        self.assertEqual((self.app / launcher.EXE).read_text(), 'old')
        self.assertEqual((self.app / '_internal' / 'lib').read_text(), 'oldlib')
        self.assertFalse((self.app / 'VERSION').exists())

    def test_locked_file_rolls_back_earlier_changes(self):
        launcher._unpack(self.archive(), self.incoming, '1.10.0', lambda text: None)
        (self.app / launcher.EXE).write_text('original')
        (self.app / '_internal').mkdir()
        locked = self.app / '_internal' / 'python313.dll'
        locked.write_text('locked')
        replace = Path.replace

        def simulate_lock(path, dest):
            if path == locked:
                raise PermissionError('in use')
            return replace(path, dest)

        start = MagicMock()
        with patch.object(Path, 'replace', simulate_lock), self.assertRaises(PermissionError):
            launcher._replace_application(self.app, self.stage, start)
        start.assert_not_called()
        self.assertEqual(locked.read_text(), 'locked')
        self.assertEqual((self.app / launcher.EXE).read_text(), 'original')
        self.assertFalse(any(p.is_file() for p in (self.stage / 'previous').rglob('*')))

    def test_reject_cleanup_outside_staging_directory(self):
        for path in ['..', 'examples', '_internal', '.opa-update-../data', str(self.app)]:
            with self.assertRaises(launcher.UpdateError):
                launcher._stage_path(self.app, path)


if __name__ == '__main__':
    unittest.main()
