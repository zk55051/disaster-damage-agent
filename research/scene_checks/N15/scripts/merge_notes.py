"""Merge staged N15 lessons only when both shared working files match HEAD."""
import json
import re
import subprocess
import hashlib
from pathlib import Path

N15=Path(__file__).resolve().parents[1]
REPO=N15.parents[1]/"disaster-damage-agent"
names=["docs/27_lessons_and_execution_rules.md","docs/OPEN_QUESTIONS.md"]


def main():
    status=subprocess.check_output(["git","-C",str(REPO),"status","--porcelain","--",*names],text=True)
    if status.strip():
        raise RuntimeError("Shared files currently contain changes")
    paths=[REPO/n for n in names]
    original=[p.read_bytes() for p in paths]
    changed=[b.decode("utf8") for b in original]
    assert all("\r" not in s for s in changed)
    lessons=(N15/"docs27_additions.md").read_text("utf8")
    groups=re.split(r"^## §(\d+)[^\n]*\n",lessons,flags=re.M)
    def outward(text):
        return re.sub(r"\]\((?!https?:)([^)\s]+)\)",r"](../../prep/N15/\1)",text)
    for number,body in zip(groups[1::2],groups[2::2]):
        header=re.search(rf"^## {number}\. [^\n]+\n",changed[0],flags=re.M)
        assert header
        next_section=re.search("^## [0-9]+\\. ",changed[0][header.end():],flags=re.M)
        at=header.end()+next_section.start() if next_section else len(changed[0])
        left=changed[0][:at].rstrip("\n")
        changed[0]=left+"\n\n**N15 开源数据实测。**\n\n"+outward(body.strip())+"\n\n"+changed[0][at:]
    new=(N15/"open_questions_additions.md").read_text("utf8").split("\n",1)[1].strip()
    old_header=changed[1].index("\n## ")
    changed[1]=changed[1][:old_header]+"\n## N15 · 贵州场景验证后的数据缺口\n\n"+outward(new)+"\n"+changed[1][old_header:]
    for path,baseline,final in zip(paths,original,changed):
        assert baseline==path.read_bytes()
        edited=final.rstrip("\n")+"\n"
        path.write_bytes(edited.encode("utf8"))
    print(json.dumps({n:hashlib.sha256(p.read_bytes()).hexdigest() for n,p in zip(names,paths)}))


if __name__=="__main__":
    main()
