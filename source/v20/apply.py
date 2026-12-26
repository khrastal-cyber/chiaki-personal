"""Apply only V20 transport compatibility before the Xbox receive hooks."""
from pathlib import Path
import shutil
import subprocess

src = Path(__file__).resolve().parent
upstream = Path('upstream')
patch = src/'transport.patch'
for args in (['--check'], []):
    subprocess.run(['git','-C',str(upstream),'apply',*args,str(patch)],check=True)
for name in ('ecdh','gkcrypt'):
    for ext,folder in [('c','src'),('h','include/chiaki')]:
        f = name+'.'+ext
        dest = upstream/'lib'/folder/f
        if not dest.is_file():
            raise FileNotFoundError(dest)
        shutil.copyfile(src/f,dest)
print('0078 V20 transport applied. Original Xbox receive hooks run next.')
