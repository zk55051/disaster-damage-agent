"""Publish six verified full-site assessments into the N15 report."""
import hashlib
import json
import math
from pathlib import Path

N15=Path(__file__).resolve().parents[1]
report=N15.parents[1]/"disaster-damage-agent/docs/codex_reports/N15.md"
sites={"Enshi":"湖北恩施","Longchuan":"广东龙川","Wuxie":"浙江诸暨五泄"}


def load(path):
    return json.loads(path.read_bytes())


def main():
    inputs=load(N15/"D/input_manifest.json")
    rows=[]
    for site,label in sites.items():
        for mode in ("main_059","native"):
            root=N15/"D"/site/mode
            raw=load(root/"metrics.json")
            inf=load(root/"inference.json")
            assert inf["full_pixels"]==raw["grid"]["width"]*raw["grid"]["height"]
            with Path(inf["mask_path"]).open("rb") as stream:
                assert hashlib.file_digest(stream,"sha256").hexdigest()==raw["mask_sha256"]==inf["mask_sha256"]
            tp,fp,fn,tn=[raw[k] for k in ("tp","fp","fn","tn")]
            assert tp+fp+fn+tn==raw["grid"]["valid_pixels"]
            metrics=[("precision",tp,tp+fp),("recall",tp,tp+fn),("f1",2*tp,2*tp+fp+fn),("iou",tp,tp+fp+fn),
                     ("prediction_reference_area_ratio",raw["predicted_m2"],raw["reference_m2"])]
            values=[]
            for name,num,den in metrics:
                if den==0:
                    assert raw[name] is None
                    values.append("未定义")
                else:
                    assert math.isclose(raw[name],num/den,rel_tol=1e-10,abs_tol=1e-12)
                    values.append(f"{raw[name]:.4f}")
            gx,gy=inputs["sites"][site]["images"][0]["center_ground_sample_m"]
            gsd="0.59 m（主）" if mode=="main_059" else f"原始 {gx:.2f} × {gy:.2f} m"
            receipt=f"[{inf['blocks']}](../../../prep/N15/D/{site}/{mode}/metrics.json)"
            rows.append("| "+" | ".join([label,gsd,*values,receipt])+" |")
    table="\n".join(["| 站点 | 像元尺度 | 精确率 | 召回率 | F1 | IoU | 预测/标注面积 | 推理块数与评分明细 |",
                     "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",*rows])
    replacement=("三个站点均完成两种尺度的全站推理。各行按有效标签像元独立计算，"
                 "原网格面积使用 WGS84 逐行像元面积，0.59 m 网格使用投影像元面积。最后一列链接保存该行的混淆计数和完整精度。\n\n"+table)
    start="<!-- D_RESULTS_BEGIN -->"
    end="<!-- D_RESULTS_END -->"
    text=report.read_text(encoding="utf8")
    a,b=text.split(start)
    _,c=b.split(end)
    report.write_text(a+start+"\n"+replacement+"\n"+end+c,encoding="utf8",newline="\n")
    print(table)


if __name__=="__main__":
    main()
