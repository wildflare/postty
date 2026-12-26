"""設定を変えたサーバーをもう 1 つ立てる道具"""
import os, pathlib, subprocess
from wt import free_port, listening

def fake_pam(d):
    """パスワード "ok" で通る PAM を d に作り、spawn に渡す環境変数を返す"""
    so = f'{d}/fakepam.so'
    subprocess.run(['gcc', '-shared', '-fPIC', '-o', so,
                    pathlib.Path(__file__).with_name('fakepam.c')], check=True)
    return {'LD_PRELOAD': so}

def spawn(port=None, **extra):
    """別のサーバーを立てて待ち受けまで待つ。戻りは (プロセス, ポート)。
    起動を断られたときも返るので、呼び手が returncode と出力を見る"""
    port = port or free_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith('PT_')}   # 親のトークンも継がせない
    env.update(PT_PORT=str(port), **extra)
    p = subprocess.Popen([os.environ['BIN']], env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    listening(port, p)
    return p, port
