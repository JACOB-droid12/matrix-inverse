"""Build an allowlisted deployment tree; never copy local databases or secrets."""
from pathlib import Path
import argparse
import json
import shutil

ROOT = Path(__file__).resolve().parents[1]


def prepare(target=None):
    if target is not None and target.exists() and any(target.iterdir()):
        raise ValueError('The custom deployment directory must be empty.')
    target = target or ROOT / 'output' / 'vercel-deploy'
    target.mkdir(parents=True, exist_ok=True)
    for directory in ('core','content','web_api'):
        shutil.copytree(ROOT / directory, target / directory, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__','*.pyc','.env*','*.sqlite3*','*.db'))
    shutil.copytree(ROOT/'web'/'dist',target/'web'/'dist',dirs_exist_ok=True)
    link = target/'.vercel'
    link.mkdir(exist_ok=True)
    shutil.copyfile(ROOT/'.vercel'/'project.json',link/'project.json')
    (target/'main.py').write_text("import os\nos.environ['MATRIX_PUBLIC']='1'\nos.environ['MATRIX_SERVERLESS']='1'\nfrom web_api.app import app\n",encoding='utf-8')
    (target/'requirements.txt').write_text((ROOT/'web_api'/'requirements.txt').read_text(encoding='utf-8')+'\npsycopg[binary]==3.2.13\n',encoding='utf-8')
    dependencies = [line for line in (target/'requirements.txt').read_text(encoding='utf-8').splitlines() if line.strip()]
    (target/'pyproject.toml').write_text('[project]\nname="matrix-inverse-hosted"\nversion="1.0.0"\nrequires-python=">=3.12,<3.13"\ndependencies='+json.dumps(dependencies)+'\n[tool.vercel]\nentrypoint="main:app"\n',encoding='utf-8')
    (target/'vercel.json').write_text(json.dumps({'$schema':'https://openapi.vercel.sh/vercel.json','framework':'fastapi','regions':['sin1'],'functions':{'main.py':{'maxDuration':300}},'headers':[{'source':'/(.*)','headers':[{'key':'X-Content-Type-Options','value':'nosniff'},{'key':'Referrer-Policy','value':'no-referrer'}]}]},indent=2),encoding='utf-8')
    (target/'.vercelignore').write_text('.vercel\n.env*\n__pycache__\n**/__pycache__\n',encoding='utf-8')
    print(target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, help='Package into a new or empty directory.')
    prepare(parser.parse_args().output)
