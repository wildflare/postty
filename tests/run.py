#!/usr/bin/env python3
"""テストを流す。パーツ（tests/*.py）ごとに自分のサーバーを立て、並列に走らせる。

  python3 tests/run.py test          受け入れテスト全部（test_*.py）
  python3 tests/run.py ui            ブラウザでの確認全部（ui_*.py）
  python3 tests/run.py stress        並行シェル
  python3 tests/run.py files ime     test_files.py と ui_ime.py だけ

サーバーは実行ファイルを一時フォルダに置いてそこから動かす。空きポートで待ち、
postty.url もそこに書くので、動いている本番には触らない。本番の中のシェルが
継いでいる PT_* もここで外す。ビルドはしない（先に make）。

パーツには環境変数で PT_PORT・PT_TOKEN・BIN・LOG・SRV_PID を渡す（wt.py が読む）。"""
import argparse, concurrent.futures, os, pathlib, re, shutil, shlex, subprocess, sys
import tempfile, time
from wt import free_port, listening

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
SLOW = ['test_poll', 'test_auth', 'test_session', 'ui_ime', 'ui_transport']    # 先に始めるもの


def pick(names):
    """引数の名前からパーツのファイルを選ぶ"""
    parts = []
    for name in names:
        found = sorted(HERE.glob(f'{name}_*.py')) or sorted(HERE.glob(f'*_{name}.py')) \
                or [p for p in [HERE / f'{name}.py'] if p.exists()]
        if not found: sys.exit(f'テストが見つからない: {name}')
        parts += found
    return sorted(dict.fromkeys(parts), key=lambda p: (p.stem not in SLOW, p.stem))


def run_part(part, exe0, a):
    """サーバーを立てて 1 本流し、(成否, 出力, 秒) を返す"""
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix='wt-test-') as d:
        exe = f'{d}/postty'
        os.link(exe0, exe)
        log = f'{d}/server.log'
        env = {k: v for k, v in os.environ.items() if not k.startswith('PT_')}
        env.update(PT_PORT=str(free_port()), PT_TOKEN='testtoken0123456789abcdef',
                   BIN=exe, LOG=log)
        with open(log, 'w') as f:
            srv = subprocess.Popen([*shlex.split(a.wrap), exe], env=env, stdout=f, stderr=f)
        try:
            if not listening(int(env['PT_PORT']), srv, 30):
                return False, 'サーバーが起動しない\n' + open(log).read(), time.time() - t0
            env['SRV_PID'] = str(srv.pid)           # valgrind も同じプロセスのまま動かす
            p = subprocess.run([sys.executable, '-u', part], cwd=ROOT, env=env, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        finally:
            srv.terminate(); srv.wait()
        ok, out = p.returncode == 0, p.stdout
        text = open(log, errors='replace').read()
        if a.detect and re.search(a.detect, text, re.M):
            ok, out = False, out + '\n!! サーバーのログに検出あり\n' + text
        return ok, out, time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('names', nargs='+', help='test / ui / stress か、パーツの名前')
    ap.add_argument('--bin', default='postty', help='動かす実行ファイル')
    ap.add_argument('--wrap', default='', help='サーバーをこの下で動かす（valgrind など）')
    ap.add_argument('--detect', default='', help='サーバーのログにこの正規表現が出たら失敗')
    ap.add_argument('-j', type=int, default=4, help='同時に流す数')
    a = ap.parse_args()

    t0, failed, passed = time.time(), [], 0
    # 実行ファイルを写すのは、並列に走らせる前の 1 回だけ。写している最中に別の
    # スレッドが子を起こすと、書き込み中の fd が子に渡って「Text file busy」になる
    with tempfile.TemporaryDirectory(prefix='wt-exe-') as d, \
         concurrent.futures.ThreadPoolExecutor(a.j) as pool:
        exe0 = shutil.copy(ROOT / a.bin, d)
        jobs = {pool.submit(run_part, p, exe0, a): p.stem for p in pick(a.names)}
        for job in concurrent.futures.as_completed(jobs):
            name = jobs[job]
            ok, out, sec = job.result()
            print(f'######## {name}  {"ok" if ok else "FAIL"}  {sec:.0f}s\n{out}', flush=True)
            passed += len(re.findall(r'^  ok   ', out, re.M))
            if not ok: failed.append(name)
            for line in re.findall(r'^  FAIL .*', out, re.M): failed.append(line)
    print(f'=== 合計 {passed} 項目 ok、{time.time() - t0:.0f} 秒 ===')
    if failed: sys.exit('失敗:\n' + '\n'.join(failed))


if __name__ == '__main__':
    main()
