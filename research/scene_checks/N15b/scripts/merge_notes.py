"""Merge the two deferred notes only when both shared files match the current commit."""
from pathlib import Path
import re
import subprocess

base = Path(__file__).resolve().parents[1]
repo = base.parents[1] / 'disaster-damage-agent'
targets = ['docs/27_lessons_and_execution_rules.md', 'docs/OPEN_QUESTIONS.md']


def git(*args):
    return subprocess.check_output(['git', '-C', str(repo), *args])


def repoint(text):
    return re.sub(r'\]\(([BC]/[^)]+)\)', r'](../../prep/N15b/\1)', text)


def merge():
    shared = [repo/p for p in targets]
    status = git('status','--porcelain','--',*targets)
    if status:
        print('Deferred: existing changes in shared files.')
        return
    snapshot = [p.read_bytes() for p in shared]
    assert all(content == git('show','HEAD:'+name) for content,name in zip(snapshot,targets))
    lessons = repoint((base/'docs27_additions.md').read_text(encoding='utf-8').split('\n\n',2)[2].strip())
    limits = repoint((base/'open_questions_additions.md').read_text(encoding='utf-8').split('\n\n',1)[1].strip())
    edits = [snapshot[0].decode().replace('## 6. 路径边界与公开访问', '**N15b 开源场景复测。**\n\n'+lessons+'\n\n## 6. 路径边界与公开访问',1),
             snapshot[1].decode().replace('## N15 · 贵州场景验证后的数据缺口','## N15b · 三地复测的数据可验证范围\n\n'+limits+'\n\n## N15 · 贵州场景验证后的数据缺口',1)]
    for p,original,body,needle in zip(shared,snapshot,edits,['**N15b 开源场景复测。**','## N15b ·']):
        assert original.decode().count(needle)==0 and body.count(needle)==1
        assert p.read_bytes()==original
        for link in re.findall(r'\]\((\.\./\.\./prep/N15b/[^)]+)\)',body):
            assert (p.parent / link).is_file(), link
    assert not git('status','--porcelain','--',*targets)
    for p,source,newtext in zip(shared,snapshot,edits):
        assert p.read_bytes()==source
        p.write_bytes(newtext.encode('utf-8'))
    print('Merged N15b additions in previously clean shared files.')


if __name__=='__main__':
    merge()
