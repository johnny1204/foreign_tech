from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    p = argparse.ArgumentParser(description='Create a small segments.ja.json for TTS smoke test')
    p.add_argument('--input', required=True, help='Path to full *.segments.ja.json')
    p.add_argument('--output', required=True, help='Path to smoke *.segments.ja.json')
    p.add_argument('--count', type=int, default=20, help='Number of head segments to keep')
    args = p.parse_args()

    inp = Path(args.input).resolve()
    out = Path(args.output).resolve()

    data = json.loads(inp.read_text(encoding='utf-8'))
    if not isinstance(data, list):
        raise RuntimeError(f'invalid json list: {inp}')

    count = max(1, min(len(data), args.count))
    smoke = data[:count]

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(smoke, ensure_ascii=False, indent=2), encoding='utf-8')

    print(f'input:  {inp}')
    print(f'output: {out}')
    print(f'segments: {count}/{len(data)}')


if __name__ == '__main__':
    main()
