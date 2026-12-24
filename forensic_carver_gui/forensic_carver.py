"""课程数字取证项目：PNG连续、有序间隙与乱序双区段恢复。

Python 3.9+，仅使用标准库。无参数运行会在脚本目录生成实验结果。
"""

import argparse
import csv
import hashlib
import json
import platform
import random
import struct
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

VERSION = '1.0.0'
SIGNATURE = b'\x89PNG\r\n\x1a\n'
SCENARIOS = ('contiguous', 'gap', 'reverse', 'three_runs', 'damaged',
             'noise', 'multiple')
MODES = ('contiguous', 'ordered', 'unordered')


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2),
                    encoding='utf-8')


def new_directory(path):
    """独占创建输出目录，防止覆盖已有证据或结果。"""
    path = Path(path).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=False)
    return path


def png_chunk(kind, payload):
    return (struct.pack('>I', len(payload)) + kind + payload
            + struct.pack('>I', zlib.crc32(kind + payload)))


def make_png(seed):
    rng = random.Random(seed)
    raw = b''.join(b'\0' + rng.randbytes(32) for _ in range(32))
    header = struct.pack('>IIBBBBB', 32, 32, 8, 0, 0, 0, 0)
    return (SIGNATURE + png_chunk(b'IHDR', header)
            + png_chunk(b'IDAT', zlib.compress(raw))
            + png_chunk(b'IEND', b''))


def validate_png(data, max_decoded=16 * 1024 * 1024):
    """返回真实PNG字节或None。支持非交错8位灰度/RGB/灰度A/RGBA。

    接受滤波类型0至4及合法类型名的辅助块。调色板、APNG、交错、
    其他位深超出本验证器的格式范围。IEND之后的数据作为区段尾部填充截去。
    """
    if not data.startswith(SIGNATURE):
        return None
    pos = 8
    seen_header = False
    seen_data = False
    data_finished = False
    compressed = bytearray()
    expected = stride = height = 0
    while pos + 12 <= len(data):
        size = int.from_bytes(data[pos:pos + 4], 'big')
        end = pos + size + 12
        if end > len(data):
            return None
        kind = data[pos + 4:pos + 8]
        if not all(65 <= x <= 90 or 97 <= x <= 122 for x in kind):
            return None
        if kind[2] & 32:
            return None
        payload = data[pos + 8:end - 4]
        stored_crc = int.from_bytes(data[end - 4:end], 'big')
        if zlib.crc32(kind + payload) != stored_crc:
            return None
        if not seen_header and kind != b'IHDR':
            return None
        if kind == b'IHDR':
            if seen_header or size != 13:
                return None
            width, height, depth, color, comp, filt, inter = struct.unpack(
                '>IIBBBBB', payload)
            channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color)
            if (not width or not height or not channels or depth != 8
                    or (comp, filt, inter) != (0, 0, 0)):
                return None
            stride = 1 + width * channels
            expected = stride * height
            if expected > max_decoded:
                return None
            seen_header = True
        elif kind == b'IDAT':
            if data_finished:
                return None
            seen_data = True
            compressed.extend(payload)
        elif kind == b'IEND':
            if size or not seen_data:
                return None
            try:
                decoder = zlib.decompressobj()
                raw = decoder.decompress(bytes(compressed), expected + 1)
            except zlib.error:
                return None
            if (len(raw) != expected or not decoder.eof
                    or decoder.unused_data or decoder.unconsumed_tail):
                return None
            if any(raw[row * stride] > 4 for row in range(height)):
                return None
            return data[:end]
        else:
            if not (kind[0] & 32) or kind in (b'acTL', b'fcTL', b'fdAT'):
                return None
            if seen_data:
                data_finished = True
        pos = end
    return None


def exact_extents(runs, block_size, valid_size):
    """按逻辑顺序记录实际使用的字节区间，末段不含填充。"""
    remaining = valid_size
    extents = []
    for start, length in runs:
        used = min(length * block_size, remaining)
        if used:
            extents.append({'offset': start * block_size, 'length': used})
            remaining -= used
    return extents


def search_image(image, mode='unordered', block_size=512,
                 max_file_blocks=16, max_candidates=200000):
    if mode not in MODES:
        raise ValueError('未知搜索模式')
    if min(block_size, max_file_blocks, max_candidates) < 1:
        raise ValueError('块大小、文件块数和候选预算必须为正整数')
    if len(image) % block_size:
        raise ValueError('镜像长度必须为块大小的整数倍')
    count = len(image) // block_size
    blocks = [image[i:i + block_size]
              for i in range(0, len(image), block_size)]
    headers = [i for i in range(count)
               if image[i * block_size:i * block_size + 8] == SIGNATURE]
    recovered = {}
    calls = 0
    started = time.perf_counter()

    def attempt(candidate, runs):
        nonlocal calls
        if calls >= max_candidates:
            return False
        calls += 1
        valid = validate_png(candidate)
        if valid is not None:
            digest = sha256(valid)
            extents = exact_extents(runs, block_size, len(valid))
            if digest not in recovered:
                recovered[digest] = {'data': valid, 'sha256': digest,
                                     'size': len(valid), 'source_extents': []}
            # 保留同内容的不同来源，但去除等价搜索产生的重复区间。
            if extents not in recovered[digest]['source_extents']:
                recovered[digest]['source_extents'].append(extents)
        return True

    def finish(complete):
        return list(recovered.values()), {
            'mode': mode, 'block_size': block_size,
            'max_file_blocks': max_file_blocks,
            'max_candidates': max_candidates, 'header_blocks': headers,
            'validation_calls': calls, 'search_complete': complete,
            'elapsed_ms': round((time.perf_counter() - started) * 1000, 3),
            'unique_files': len(recovered)}

    for header in headers:
        for first_length in range(1, min(count - header, max_file_blocks) + 1):
            prefix = b''.join(blocks[header:header + first_length])
            first = (header, first_length)
            if not attempt(prefix, [first]):
                return finish(False)
            if mode == 'contiguous':
                continue
            for second in range(count):
                if mode == 'ordered' and second <= header + first_length:
                    continue
                limit = min(count - second, max_file_blocks - first_length)
                for second_length in range(1, limit + 1):
                    if max(header, second) < min(
                            header + first_length, second + second_length):
                        continue
                    candidate = prefix + b''.join(
                        blocks[second:second + second_length])
                    if not attempt(candidate, [first, (second, second_length)]):
                        return finish(False)
    return finish(True)


def generate_case(seed, scenario):
    """生成24块镜像，原文件/布局仅传给评价层。"""
    rng = random.Random(1000 + seed)
    blocks = [rng.randbytes(512) for _ in range(24)]
    originals = []
    layouts = {'contiguous': [2, 3, 4], 'gap': [2, 7, 8],
               'reverse': [8, 2, 3], 'three_runs': [2, 5, 9],
               'damaged': [2, 7, 8], 'multiple': [2, 7, 8]}
    if scenario not in SCENARIOS:
        raise ValueError('未知测试场景')
    if scenario == 'noise':
        # 伪文件头用于检验签名命中后是否仍执行结构验证。
        blocks[2] = SIGNATURE + blocks[2][len(SIGNATURE):]
    else:
        original = make_png(seed)
        originals.append(original)
        padded = original + bytes((-len(original)) % 512)
        assert len(padded) == 1536
        for j, destination in enumerate(layouts[scenario]):
            blocks[destination] = padded[j * 512:(j + 1) * 512]
        if scenario == 'damaged':
            damaged = bytearray(blocks[7])
            damaged[100] ^= 1
            blocks[7] = bytes(damaged)
        if scenario == 'multiple':
            second = make_png(seed + 10000)
            originals.append(second)
            padded = second + bytes((-len(second)) % 512)
            assert len(padded) == 1536
            for j, destination in enumerate([20, 12, 13]):
                blocks[destination] = padded[j * 512:(j + 1) * 512]
    return b''.join(blocks), originals


def save_recoveries(directory, recovered):
    files = []
    for index, item in enumerate(recovered, 1):
        filename = f'recovered_{index:03d}_{item["sha256"][:12]}.png'
        (directory / filename).write_bytes(item['data'])
        files.append({key: value for key, value in item.items() if key != 'data'})
        files[-1]['filename'] = filename
    return files


def environment():
    return {'software_version': VERSION, 'python': sys.version,
            'platform': platform.platform(), 'processor': platform.processor(),
            'utc_time': datetime.now(timezone.utc).isoformat()}


def carve_command(args):
    source = Path(args.image).expanduser().resolve()
    with source.open('rb') as handle:
        image = handle.read(args.max_image_mib * 1024 * 1024 + 1)
    if len(image) > args.max_image_mib * 1024 * 1024:
        raise ValueError('镜像超过当前内存读取上限，可用--max-image-mib调整')
    before = sha256(image)
    recovered, stats = search_image(
        image, args.mode, args.block_size,
        args.max_file_blocks, args.max_candidates)
    # 输出目录必须全新，且在读取证据后才创建。
    destination = new_directory(args.out)
    files = save_recoveries(destination, recovered)
    with source.open('rb') as handle:
        digest = hashlib.sha256()
        for part in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(part)
    after = digest.hexdigest()
    manifest = {'environment': environment(), 'input_path': str(source),
                'input_size': len(image), 'input_sha256_before': before,
                'input_sha256_after': after, 'input_unchanged': before == after,
                'statistics': stats, 'files': files}
    write_json(destination / 'manifest.json', manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    print(f'恢复文件与记录已保存至 {destination}')
    if before != after:
        return 3
    return 0 if stats['search_complete'] else 2


def generate_command(args):
    destination = new_directory(args.out)
    image, originals = generate_case(args.seed, args.scenario)
    (destination / 'image.bin').write_bytes(image)
    hashes = []
    for i, data in enumerate(originals, 1):
        (destination / f'original_{i}.png').write_bytes(data)
        hashes.append(sha256(data))
    write_json(destination / 'ground_truth.json', {
        'scenario': args.scenario, 'seed': args.seed, 'block_size': 512,
        'image_sha256': sha256(image), 'original_sha256': hashes})
    print(f'样本已保存至 {destination}')
    return 0


def benchmark_command(args):
    destination = new_directory(args.out)
    rows = []
    details = []
    corpus = destination / 'cases'
    corpus.mkdir()
    for scenario in SCENARIOS:
        aggregates = {mode: {'targets': 0, 'exact_recovered': 0,
                            'false_candidates': 0, 'validation_calls': 0,
                            'elapsed_ms': 0.0, 'complete_runs': 0}
                      for mode in MODES}
        for seed in range(args.trials):
            image, originals = generate_case(seed, scenario)
            case = corpus / f'{scenario}_{seed:02d}'
            case.mkdir()
            (case / 'image.bin').write_bytes(image)
            for index, data in enumerate(originals, 1):
                (case / f'original_{index}.png').write_bytes(data)
            expected = {sha256(data) for data in originals}
            for mode in MODES:
                recovered, stats = search_image(
                    image, mode, max_file_blocks=16,
                    max_candidates=args.max_candidates)
                output = case / mode
                output.mkdir()
                files = save_recoveries(output, recovered)
                found = {item['sha256'] for item in recovered}
                # 原文件仅在搜索结束后用于逐字节评价。
                exact = sum(any(item['data'] == original for item in recovered)
                            for original in originals)
                record = {'scenario': scenario, 'seed': seed,
                          'input_sha256': sha256(image),
                          'expected_sha256': sorted(expected),
                          'exact_recovered': exact,
                          'false_candidates': len(found - expected),
                          'statistics': stats, 'files': files}
                write_json(output / 'manifest.json', record)
                details.append(record)
                total = aggregates[mode]
                total['targets'] += len(originals)
                total['exact_recovered'] += exact
                total['false_candidates'] += record['false_candidates']
                total['validation_calls'] += stats['validation_calls']
                total['elapsed_ms'] += stats['elapsed_ms']
                total['complete_runs'] += stats['search_complete']
        for mode in MODES:
            row = {'scenario': scenario, 'mode': mode, 'trials': args.trials,
                   **aggregates[mode]}
            row['elapsed_ms'] = round(row['elapsed_ms'], 3)
            row['recovery_rate'] = (round(row['exact_recovered'] / row['targets'], 4)
                                    if row['targets'] else None)
            rows.append(row)
            print(f'{scenario:12s} {mode:10s} '
                  f'{row["exact_recovered"]}/{row["targets"]} '
                  f'误候选={row["false_candidates"]} '
                  f'验证次数={row["validation_calls"]} '
                  f'完整运行={row["complete_runs"]}/{args.trials}')
    write_json(destination / 'summary.json', {
        'environment': environment(), 'trials_per_scenario': args.trials,
        'block_size': 512, 'image_blocks': 24, 'max_file_blocks': 16,
        'max_candidates': args.max_candidates, 'rows': rows})
    write_json(destination / 'details.json', details)
    with (destination / 'summary.csv').open('w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f'实验完成，结果目录 {destination}')
    return 0 if all(r['complete_runs'] == args.trials for r in rows) else 2


def positive_integer(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError('请输入正整数')
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', action='version', version=VERSION)
    sub = parser.add_subparsers(dest='command')
    generate = sub.add_parser('generate', help='生成一份可复现测试镜像')
    generate.add_argument('--scenario', choices=SCENARIOS, default='reverse')
    generate.add_argument('--seed', type=int, default=0)
    generate.add_argument('--out', required=True)
    generate.set_defaults(handler=generate_command)
    carve = sub.add_parser('carve', help='从已有原始镜像恢复PNG文件')
    carve.add_argument('--image', required=True)
    carve.add_argument('--out', required=True)
    carve.add_argument('--mode', choices=MODES, default='unordered')
    carve.add_argument('--block-size', type=positive_integer, default=512)
    carve.add_argument('--max-file-blocks', type=positive_integer, default=16)
    carve.add_argument('--max-candidates', type=positive_integer, default=200000)
    carve.add_argument('--max-image-mib', type=positive_integer, default=64)
    carve.set_defaults(handler=carve_command)
    benchmark = sub.add_parser('benchmark', help='运行全部七类样本与三种模式')
    benchmark.add_argument('--out', required=True)
    benchmark.add_argument('--trials', type=positive_integer, default=10)
    benchmark.add_argument('--max-candidates', type=positive_integer,
                           default=200000)
    benchmark.set_defaults(handler=benchmark_command)
    args = parser.parse_args(argv)
    if not args.command:
        args.out = str(Path(__file__).resolve().parent / (
            'results_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f')))
        args.trials, args.max_candidates = 10, 200000
        args.handler = benchmark_command
    try:
        return args.handler(args)
    except (OSError, ValueError) as error:
        print(f'运行失败：{error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
