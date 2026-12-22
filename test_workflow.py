"""无需启动 Origin：数据兼容性、项目保护与多样品保存的回归检查。"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock
import plot_data as p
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
                        '1000,101\n1200,30', '波数,透过率\n1000,30'):
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    path.write_text(raw, encoding='utf-8')
                    p._read_sample_xy(path)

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


if __name__ == '__main__':
    unittest.main()
