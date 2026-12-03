"""Run and evaluate six GVLM grids serially following the N14 GPU gate."""
import json
import os
from datetime import UTC,datetime
from pathlib import Path
import subprocess
import sys

from gvlm_infer import EVIDENCE, SITES, save, wait_for_n14


def main():
    scripts=Path(__file__).resolve().parent
    events=[]
    for site in SITES:
        for mode in ("main_059","native"):
            record={"site":site,"mode":mode,"state":"waiting_for_exclusive_gpu",
                    "queued_utc":datetime.now(UTC).isoformat()}
            events.append(record)
            save(EVIDENCE/"queue_status.json",events)
            record["n14_before_dispatch"]=wait_for_n14()
            record["state"]="inference"
            save(EVIDENCE/"queue_status.json",events)
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE="1")
            subprocess.run([sys.executable,str(scripts/"gvlm_infer.py"),site,mode],env=env,check=True)
            record["state"]="inference_complete"
            save(EVIDENCE/"queue_status.json",events)
            subprocess.run([sys.executable,str(scripts/"gvlm_evaluate.py"),site,mode],env=env,check=True)
            result=json.loads((EVIDENCE/site/mode/"metrics.json").read_text("utf-8"))
            record["state"]="assessed"
            record["metrics"]={key:result[key] for key in ("precision","recall","f1","iou","prediction_reference_area_ratio")}
            record["completed_utc"]=datetime.now(UTC).isoformat()
            save(EVIDENCE/"queue_status.json",events)
            print("assessed",site,mode,record["metrics"],flush=True)


if __name__=="__main__":
    main()
