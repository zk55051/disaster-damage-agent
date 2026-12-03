"""Verify locally saved downloads and write N15 acceptance from existing phase receipts."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from importlib.metadata import distributions

N15=Path(__file__).resolve().parents[1]
REPO=N15.parents[1]/"disaster-damage-agent"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def load(path):
    return json.loads((N15/path).read_bytes())


def build():
    envsite=Path("D:/anaconda3/envs/ict/Lib/site-packages")
    installed={str(d.metadata["Name"]).lower().replace("_","-"):d.version for d in distributions(path=[str(envsite)])}
    requested="numpy scipy rasterio scikit-image pillow tifffile pyproj shapely matplotlib torch torchvision albumentations fastmcp safetensors huggingface-hub requests geopandas opencv-python-headless".split()
    initial_dirty=["docs/27_lessons_and_execution_rules.md","docs/33_product_overview.md","docs/36_product_architecture.md",
        "docs/40_platform_eval_results.md","docs/OPEN_QUESTIONS.md","docs/codex_reports/N14.md",
        "src/ddagent/gateway/mcp_server.py","src/ddagent/gateway/schema_profiles.py","tests/integration/test_mcp_transport.py",
        "tests/integration/test_pre_guard.py"]
    aoi=sha(N15/"aoi.json")
    fallback=sha(N15/"C/aoi_huarong.json")
    assert aoi=="8cca1672d3c7f5f4d363bc15f3efc856f5cff25cf82413521e8e76b1278ce1a0"
    assert fallback=="e7d6fe51c128ef2a363b447b3140eb4d7870ec37b75f4cec9e4a3e9554ff7b2a"
    prompt="N15_guizhou_open_data_feasibility.md"
    assert sha(N15/prompt)==sha(REPO/"prompts/codex"/prompt)
    files=[*load("weight_receipt.json")["files"],*load("B/input_manifest_s2.json").values(),
           *load("B/input_manifest_dem.json").values(),load("D/archive.json")]
    for row in files:
        path=Path(row["path"])
        if path.stat().st_size!=row["bytes"] or sha(path)!=row["sha256"]:
            raise ValueError("Downloaded file verification failed: "+path.name)
        if not row.get("source_url") or not row.get("product_id"):
            raise ValueError("Missing source identity")
    b=load("B/numbers.json")
    assert b["triptych_sha256"]==sha(Path(b["triptych_path"]))
    for side in ("pre","post"):
        assert b["periods"][side]["mask_sha256"]==sha(N15/"B"/f"{side}_mask.tif")
    c=load("C/numbers.json")
    d={}
    for site in ("Enshi","Longchuan","Wuxie"):
        d[site]={}
        for mode in ("main_059","native"):
            rel=f"D/{site}/{mode}/metrics.json"
            if (N15/rel).is_file():
                m=load(rel)
                d[site][mode]={"status":"evaluated","receipt":rel,"sha256":sha(N15/rel),
                               **{k:m[k] for k in ("precision","recall","f1","iou","prediction_reference_area_ratio")}}
            else:
                d[site][mode]={"status":"pending","receipt":None}
    all_scored=all(case["status"]=="evaluated" for site in d.values() for case in site.values())
    result={"task":"N15","verified_utc":datetime.now(timezone.utc).isoformat(),"aoi_sha256":aoi,"fallback_aoi_sha256":fallback,
            "repository":{"initial_branch":"task/N02-agentarts-real-chain-preparation","initial_head":"f88249636a309d680b7d65cefd6a2cf8299b1836",
                          "initial_unstaged":initial_dirty,"initial_staged":[],"protocol_only_commit":"1d5e3f6e9f86fbf65eda8c9867d9d7d94b1e00bb",
                          "protocol_sha256":sha(N15/prompt),"pinned_dora":"0463254facde24302fa4fef360975f6d1f195eee"},
            "environment":{"ict":{p:installed.get(p) for p in requested},"extra_installs":[],
                          "absent_optional":{p:installed.get(p) for p in ("pystac-client","planetary-computer","h5py","fiona")}},
            "downloads":files,"verified_download_file_count":len(files),"verified_download_file_bytes":sum(r["bytes"] for r in files),
            "independent_bc_check":{"path":"BC_independent_check.json","sha256":sha(N15/"BC_independent_check.json"),
                                    "status":load("BC_independent_check.json")["status"]},
            "download_scope":"Files of released data, raw measurements, saved source metadata, cloud masks and explicit HTTP 206 ranges. Archive members and derived outputs are identified separately in each phase's own input manifest.",
            "stages":{"A":{"status":"complete","weight_receipt":"weight_receipt.json","data_sources":"source_notes.md"},
                      "B":{"status":"complete","video_eligible":b["video_eligible"],"gates":b["gates"],"numbers":"B/numbers.json",
                           "triptych_sha256":b["triptych_sha256"],"triptych":"B/shuicheng_triptych.png"},
                      "C":{"status":"concluded_no_qualifying_post_event_acquisition","video_eligible":False,
                           "scenes":c,"numbers":"C/numbers.json","triptych":None,"manual_kit":None},
                      "D":{"status":"complete" if all_scored else "pending_full_site_evaluation","site_metrics":d,
                           "eligibility_evidence":"D/input_manifest.json","grid_evidence":"D/grid_verification.json"}}}
    if all_scored:
        audit=load("D/score_audit.json")
        assert all(audit[k] is True for k in ("all_six_scored","all_tiles_cover_exact_grid","n14_check_before_each_direct_call_verified"))
        result["stages"]["D"]["execution_audit"]={"path":"D/score_audit.json","sha256":sha(N15/"D/score_audit.json")}
    path=N15/"acceptance_n15.json"
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
    tmp.replace(path)
    print(len(files),result["verified_download_file_bytes"],result["stages"]["D"]["status"])


if __name__=="__main__":
    build()
