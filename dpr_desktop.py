"""Local entry point for DPR-100. Run from an interactive desktop terminal."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
LAB = ROOT / 'research' / 'dpr-100'
ENV = ROOT / '.dpr-cli'
PIN = '0.8.1'


def run(*command, **kwargs):
    subprocess.run(command, cwd=ROOT, check=True, **kwargs)


def prepare():
    if not (LAB / '.git').exists():
        run('git', 'submodule', 'update', '--init', '--', 'research/dpr-100')
    def revision(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()
    if revision('-C', str(LAB), 'rev-parse', 'HEAD') != revision('rev-parse', 'HEAD:research/dpr-100'):
        raise SystemExit('DPR checkout differs from Voxa pin. Save local edits and review git submodule status.')
    if revision('-C', str(LAB), 'status', '--porcelain', '--untracked-files=no'):
        raise SystemExit('Review or commit changes in the DPR checkout before running its code.')
    run(sys.executable, str(LAB / 'desktop_colab.py'), 'check')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check','link','run'])
    parser.add_argument('--gpu', default='T4', choices=['T4','L4','G4','A100','H100'])
    args=parser.parse_args()
    prepare()
    if args.action == 'check':
        return
    if sys.version_info < (3,12):
        raise SystemExit('Use Python 3.12 or newer for the Colab CLI.')
    scripts=ENV/('Scripts' if os.name=='nt' else 'bin')
    py=scripts/('python.exe' if os.name=='nt' else 'python')
    cli=scripts/('colab.exe' if os.name=='nt' else 'colab')
    if not py.exists():
        venv.create(ENV, with_pip=True)
    if not cli.exists() or subprocess.check_output(
        [py,'-c',"import importlib.metadata as m; print(m.version('google-colab-cli'))"],text=True
    ).strip()!=PIN:
        run(py,'-m','pip','install','google-colab-cli=='+PIN)
    env=dict(os.environ,DPR_COLAB=str(cli))
    run(py, str(LAB/'desktop_colab.py'),args.action,'--gpu',args.gpu,env=env)


if __name__=='__main__':
    main()
