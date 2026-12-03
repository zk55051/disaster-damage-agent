"""Read only N15-authored documents, check bytes, relative links and secret patterns."""
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit,parse_qsl

N15=Path(__file__).resolve().parents[1]
repo=N15.parents[1]/"disaster-damage-agent"
archive=repo/"prompts/codex/N15_guizhou_open_data_feasibility.md"
report=repo/"docs/codex_reports/N15.md"
files=[archive,report,N15/"docs27_additions.md",N15/"open_questions_additions.md"]
known_secret=re.compile(r"(?:hf_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{22,}|-----BEGIN [ A-Z]*PRIVATE KEY-----|Bearer [A-Za-z0-9._~-]{15,}|[?&](?:sig|X-Amz-Signature|X-Goog-Signature)=)",re.I)
checks=[]
for path in files:
    raw=path.read_bytes()
    text=raw.decode("utf-8")
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n"),path.name
    assert not known_secret.search(text),path.name
    urls=re.findall(r"\[[^\]\n]*\]\(([^)\s]+)\)",text)
    local=[u for u in urls if "://" not in u and not u.startswith("#")]
    for link in local:
        assert (path.parent/link.split("#")[0]).is_file(),(path,link)
    checks.append({"file":path.name,"bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest(),
                   "local_links":len(local),"utf8_lf":True,"terminal_lf":True,"sensitive_pattern_hits":0})
assert archive.read_bytes()==(N15/archive.name).read_bytes()
receipt=json.loads((N15/"acceptance_n15.json").read_bytes())
for row in receipt["downloads"]:
    link=urlsplit(row["source_url"])
    assert link.scheme=="https" and link.password is None
    assert not known_secret.search(row["source_url"])
    assert not any(k.lower() in {"key","token","signature","sig","x-goog-credential","x-amz-credential","access_token"} for k,_ in parse_qsl(link.query))
print(json.dumps(checks,indent=2))
