"""回归检查，运行 python -m unittest -v test_carver.py。"""
import unittest
import struct
import zlib

from forensic_carver import (SIGNATURE, exact_extents, generate_case,
                            make_png, png_chunk, search_image, validate_png)


class CarverTests(unittest.TestCase):
    def test_modes_and_provenance(self):
        supported = {
            'contiguous': {'contiguous', 'ordered', 'unordered'},
            'gap': {'ordered', 'unordered'},
            'reverse': {'unordered'},
            'three_runs': set(), 'damaged': set(), 'noise': set()}
        for scenario, successful_modes in supported.items():
            image, originals = generate_case(4, scenario)
            for mode in ('contiguous', 'ordered', 'unordered'):
                with self.subTest(scenario=scenario, mode=mode):
                    items, stats = search_image(image, mode)
                    self.assertTrue(stats['search_complete'])
                    self.assertEqual(bool(items), mode in successful_modes)
                    for item in items:
                        self.assertIn(item['data'], originals)
                        for extents in item['source_extents']:
                            reconstructed = b''.join(
                                image[e['offset']:e['offset'] + e['length']]
                                for e in extents)
                            self.assertEqual(reconstructed, item['data'])

    def test_multiple_targets(self):
        image, originals = generate_case(2, 'multiple')
        items, stats = search_image(image)
        self.assertEqual({i['data'] for i in items}, set(originals))

    def test_budget(self):
        image, _ = generate_case(0, 'reverse')
        _, stats = search_image(image, max_candidates=1)
        self.assertEqual(stats['validation_calls'], 1)
        self.assertFalse(stats['search_complete'])

    def test_invalid_parameters(self):
        with self.assertRaises(ValueError):
            search_image(b'x')
        with self.assertRaises(ValueError):
            search_image(bytes(512), block_size=0)

    def test_png_boundaries(self):
        valid = make_png(0)
        self.assertEqual(validate_png(valid + bytes(100)), valid)
        self.assertIsNone(validate_png(valid[:-1]))
        self.assertIsNone(validate_png(valid, max_decoded=10))
        bad = bytearray(valid)
        bad[50] ^= 1
        self.assertIsNone(validate_png(bytes(bad)))

    def test_ancillary_and_data_order(self):
        valid = make_png(1)
        # 在IHDR之后插入合法文本辅助块。
        text = png_chunk(b'tEXt', b'Comment\0test')
        with_text = valid[:33] + text + valid[33:]
        self.assertEqual(validate_png(with_text), with_text)
        size = int.from_bytes(valid[33:37], 'big')
        compressed = valid[41:41 + size]
        split = len(compressed) // 2
        invalid = (valid[:33] + png_chunk(b'IDAT', compressed[:split])
                   + text + png_chunk(b'IDAT', compressed[split:])
                   + png_chunk(b'IEND', b''))
        self.assertIsNone(validate_png(invalid))

    def test_trimmed_extents(self):
        self.assertEqual(exact_extents([(8, 1), (2, 2)], 512, 1124),
                         [{'offset': 4096, 'length': 512},
                          {'offset': 1024, 'length': 612}])

    def test_color_and_filter_profiles(self):
        for color, channels in [(0, 1), (2, 3), (4, 2), (6, 4)]:
            for filter_type in range(5):
                header = struct.pack('>IIBBBBB', 2, 2, 8, color, 0, 0, 0)
                raw = (bytes([filter_type]) + bytes(2 * channels)) * 2
                image = (SIGNATURE + png_chunk(b'IHDR', header)
                         + png_chunk(b'IDAT', zlib.compress(raw))
                         + png_chunk(b'IEND', b''))
                self.assertEqual(validate_png(image), image)


if __name__ == '__main__':
    unittest.main()
