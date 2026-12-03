"""Project signed case statistics, model scores and field coordinates into duty reports."""

from ddagent.product.fields import display_number


def _position_labels(markers):
    """Separate nearby roof labels while their boxes retain the exact footprint."""
    centers = []
    for marker in markers:
        cx, cy = marker["x"] + marker["w"] / 2, marker["y"] + marker["h"] / 2
        positions = [(max(5., min(95., cx + dx)), max(5., min(95., cy + dy)))
                     for distance in (5, 10, 15, 20, 30)
                     for dx, dy in ((0, -distance), (distance, 0), (-distance, 0), (0, distance),
                                    (distance, -distance), (-distance, -distance))]
        x, y = next((p for p in positions if all(abs(px - p[0]) >= 9 or abs(py - p[1]) >= 8
                                                for px, py in centers)), positions[-1])
        centers.append((x, y))
        marker.update(cx=cx, cy=cy, label_x=x, label_y=y)


def _dispatch(inventory, scores, health):
    if inventory is None or scores is None:
        return None
    groups = {"fast": [], "field": []}
    for region in inventory.ordered("damaged", scores):
        score = scores[region["key"]]
        # Only a green pair and a high-confidence damaged patch qualify for desk triage.
        lane = "fast" if health and health["status"] == "green" and score >= .8 else "field"
        groups[lane].append({"key": region["key"], "score": score, "level": region["level"]})
    return groups


def _bulletin(report, digest, health, spatial, priorities, missed_count):
    if not report["complete"]:
        return None
    stats = report["measurements"]
    corners = spatial.get("corners_wgs84")
    if corners:
        lon, lat = zip(*corners, strict=True)
        area = f"WGS84 经度 {min(lon):.4f}～{max(lon):.4f}、纬度 {min(lat):.4f}～{max(lat):.4f}。"
    else:
        area = "影像无可核验经纬度，按像元位置派查。"
    lamp = {"green": "绿灯", "yellow": "黄灯", "red": "红灯"}.get((health or {}).get("status"), "未做体检")
    ranks = "区域可信度待补算" if priorities is None else f"优先复核 {len(priorities)} 处受损斑块"
    misses = "" if missed_count is None else f"，另有 {missed_count} 处疑似漏检候选"
    count2 = stats["level_2_count"]["value"]
    count3 = stats["level_3_count"]["value"]
    when = report["created_at"][:16].replace("T", " ")
    name = report["name"][:28]
    return (f"{when} UTC，{name}完成双期光学遥感灾情初筛。{area}"
            f"部分损毁斑块 {count2} 处、完全毁坏斑块 {count3} 处，"
            f"初筛受损面积 {display_number(round(stats['total_damaged_area_m2']['value'], 2))} 平方米。"
            f"影像体检为{lamp}，{ranks}{misses}。请属地核对重点位置，结合现场核查确认房屋栋、户、间数及损坏等级后续报。"
            f"核验编号 {digest[:12]}。")


def report_view(report, digest, health, inventory, confidence, priorities, spatial):
    """Keep model components, review candidates, and official building units distinct."""
    spatial = {"points": {}, "corners_wgs84": None, "buildings": None, "georeferenced": False, **(spatial or {})}
    points = spatial.get("points", {})
    missed = confidence["missed_candidates"] if confidence else []
    count = confidence["missed_candidate_count"] if confidence else None
    markers = []
    if inventory:
        h, w = inventory.grid.shape
        for kind, regions in (("damage", priorities or []), ("missed", missed)):
            for rank, region in enumerate(regions, 1):
                x0, y0, x1, y1 = region["bbox"]
                key = region["key"]
                point = points.get(key, {})
                coord = point.get("wgs84")
                col, row = region["centroid_px"]
                label = (f"WGS84 经度 {coord[0]:.6f}，纬度 {coord[1]:.6f}" if coord else
                         f"像元列 {col:.1f}，行 {row:.1f}")
                markers.append({"key": key, "kind": kind, "mark": "①②③④⑤"[rank-1] if kind == "damage" else f"疑{rank}",
                                "x": 100*x0/w, "y": 100*y0/h, "w": 100*(x1-x0)/w, "h": 100*(y1-y0)/h,
                                "coordinate": label})
    _position_labels(markers)
    return {"markers": markers, "by_key": {m["key"]: m for m in markers}, "missed": missed,
            "missed_count": count, "dispatch": _dispatch(inventory, confidence["scores"] if confidence else None, health),
            "spatial": spatial, "bulletin": _bulletin(report, digest, health, spatial, priorities, count),
            "probability_sha": confidence["probabilities_sha256"] if confidence else None,
            "mask_sha": confidence["mask_sha256"] if confidence else None}
