"""Verify the final N15b inputs, deliverables and documentation, without inference or network."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote

base = Path(__file__).resolve().parents[1]
repo = base.parents[1] / 'disaster-damage-agent'
report = repo / 'docs/codex_reports/N15b.md'
protocol = repo / 'prompts/codex/N15b_scale_alignment_and_flood_window.md'
acceptance = base / 'acceptance_n15b.json'
secret = re.compile(r'hf_[A-Za-z0-9]{22,}|Bearer\s+[A-Za-z0-9._~-]{16,}|[?&](?:sig|access_token|X-Amz-Signature|X-Goog-Signature)=|-----BEGIN [ A-Z]*PRIVATE KEY-----', re.I)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def load(path):
    return json.loads(path.read_text(encoding='utf-8'), parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))


def fileinfo(path):
    return dict(path=str(path.relative_to(base)) if path.is_relative_to(base) else str(path),
                sha256=sha(path), bytes=path.stat().st_size)


def check_doc(path):
    raw = path.read_bytes()
    text = raw.decode('utf-8')
    assert b'\r' not in raw and raw.endswith(b'\n') and not raw.startswith(b'\xef\xbb\xbf'), path
    assert not secret.search(text), path
    assert not any(line.endswith((' ', '\t')) for line in text.splitlines()), path
    targets = re.findall(r'\[[^\]\n]*\]\(([^)\s]+)\)', text)
    rel = [u for u in targets if '://' not in u and not u.startswith('#')]
    for u in rel:
        p = (path.parent / unquote(u.split('#')[0])).resolve()
        assert p.is_file() or p == acceptance, (path.name, u)
    return dict(**fileinfo(path), local_links_checked=len(rel), encoding='UTF-8', line_endings='LF',
                terminal_newline=True, secret_pattern_matches=0, trailing_whitespace_lines=0)


def run():
    freeze = load(base/'freeze_and_inputs.json')
    b, c = (load(base/k/'numbers.json') for k in 'BC')
    bm, cm = (load(base/k/'input_manifest.json') for k in 'BC')
    refs = load(base/'B/reference_manifest.json')
    audited_b = load(base/'B/independent_check.json')
    audited_c = load(base/'C/independent_check.json')
    audited_c2 = load(base/'C/catalogue_and_mask_audit.json')
    for item in refs['files']:
        assert sha(Path(item['path'] if 'path' in item else item['local_path'])) == item['sha256']
    for phase in ('pre','post'):
        assert sha(Path(bm['shuicheng'][phase]['stack']['path'])) == bm['shuicheng'][phase]['stack']['sha256']
        assert sha(base/'B'/f'{phase}_mask.tif') == b['after'][phase]['mask_sha256']
    assert sha(Path(bm['weight']['path'])) == bm['weight']['sha256']
    assert b['video_eligible'] is audited_b['video_eligible'] is True and all(b['gates'].values())
    assert audited_c['checks']['mask_pixel_mismatches']==0 and audited_c2['identical_binary_mask']
    assert audited_c['numbers_sha256'] == sha(base/'C/numbers.json')
    for item in cm['inputs']:
        assert sha(Path(item['local_grid_path'])) == item['grid_sha256']
        chunks = load(base/'C'/item['source_range_manifest'])
        for s in chunks.values():
            p = Path(s['path'])
            assert sha(p) == s['sha256'] and p.stat().st_size == s['bytes'] == s['range_inclusive'][1] - s['range_inclusive'][0]+1
    assert sha(base/'C/flood_mask.tif') == c['huarong']['flood_mask_sha256'] == audited_c2['flood_mask_sha256']
    for row in load(base/'B/figures.json')['files']:
        assert sha(Path(row['path'])) == row['sha256'] == audited_b['figures'][Path(row['path']).name]['sha256']
    assert sha(base/'C/triptych.png') == c['huarong']['triptych_sha256']
    frame=load(base/'C/manual_kit/frame.json')
    assert all(sha(base/'C/manual_kit'/f'{name}.png')==expected for name,expected in frame['blind_png_sha256'].items())
    assert freeze['freeze_sha256'] == sha(protocol) == sha(base/protocol.name)
    assert freeze['n15_report_original_and_current_sha256'] == sha(repo/'docs/codex_reports/N15.md')
    assert not c['rongjiang']['passes_in_full_inventory']
    files = sorted(p for stage in ('B','C') for p in (base/stage).rglob('*') if p.is_file())
    evidence = [fileinfo(p) for p in files]
    for p in files:
        if p.suffix=='.json':
            load(p)
        if p.suffix in ('.json','.md'):
            assert not secret.search(p.read_text(encoding='utf-8')), p
    docs = [report,protocol,base/'docs27_additions.md',base/'open_questions_additions.md',base/'C/decision.md',base/'C/manual_kit/勾画说明.md']
    shared = repo/'docs/27_lessons_and_execution_rules.md'
    shared_merged = '滑坡模型先用自带样例校验输入尺度' in shared.read_text(encoding='utf-8')
    qc = [check_doc(p) for p in docs]
    def git(*args):
        return subprocess.check_output(['git','-C',str(repo),*args])
    report_log = git('log','-1','--diff-filter=A','--format=%H','--','docs/codex_reports/N15b.md').decode().strip() or None
    commits_verified = []
    for commit, expected_path in ((freeze['freeze_commit'],str(protocol.relative_to(repo).as_posix())),(report_log,str(report.relative_to(repo).as_posix()))):
        if commit:
            assert git('diff-tree','--no-commit-id','-r','--name-only',commit).decode().splitlines()==[expected_path]
            if expected_path.startswith('prompts/'):
                assert git('show',commit+':'+expected_path)==(repo/expected_path).read_bytes()
            assert not git('diff','--check',commit+'^',commit,'--',expected_path)
            commits_verified.append({'commit':commit,'single_path':expected_path,'git_diff_check':True})
    latest = git('log','-1','--format=%H','--','docs/codex_reports/N15b.md').decode().strip()
    if latest and latest != report_log:
        paths = git('diff-tree','--no-commit-id','-r','--name-only',latest).decode().splitlines()
        assert set(paths)=={'docs/27_lessons_and_execution_rules.md','docs/OPEN_QUESTIONS.md','docs/codex_reports/N15b.md'}
        for path in paths:
            blob=git('show',latest+':'+path)
            assert blob==(repo/path).read_bytes() and b'\r' not in blob and blob.endswith(b'\n')
            blob.decode('utf-8')
        assert not git('diff','--check',latest+'^',latest,'--',*paths)
        patch=git('diff','--unified=0',latest+'^',latest,'--',*paths).decode('utf-8')
        added=[line[1:] for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++')]
        assert not secret.search('\n'.join(added))
        commits_verified.append({'commit':latest,'paths':paths,'git_diff_check':True,'shared_files_clean_at_merge_base':True})
    catalogue_bytes = sum(page['bytes'] for p in (base/'C').glob('*_*.json') if 'inventory_' in p.name or '_nearest_' in p.name
                          for page in load(p)['response_pages'])
    verified_bytes = refs['downloaded_image_bytes'] + refs['manifest_download_bytes'] + cm['source_range_payload_bytes'] + catalogue_bytes
    assert verified_bytes == 31198193
    result = {
        'task':'N15b','status':'scientific_evaluation_complete','verified_utc':datetime.now(timezone.utc).isoformat(),
        'freeze_commit':freeze['freeze_commit'],'freeze_sha256':freeze['freeze_sha256'],'initial_head':freeze['initial_head'],
        'protocol_source_equals_frozen_git_blob':True,'n15_report_sha256':freeze['n15_report_original_and_current_sha256'],
        'data_identity':freeze['inputs'],'dora_commit':freeze['dora_commit'],
        'phase_B':{
            'outcome':'可进视频','date_utc':b['dates_utc'],'device':b['device'],'positive_control_gate':b['positive_control_pass'],
            'controls':{k:{x:r[x] for x in ('positive_pixels','pixel_count','positive_fraction','elapsed_s')} for k,r in b['positive_controls'].items()},
            'scale_by_period':b['scale'],'reference_terrain':b['terrain_reference'],'gates':b['gates'],
            'negative_control_ratio':b['pre_to_post_circle_ratio'],'before':b['before'],'after':b['after'],
            'direct_model_s':b['total_model_call_s'],'wall_including_decision_s':b['elapsed_s'],'masks_audited':True},
        'phase_C':{'huarong':c['huarong'],'rongjiang':{'outcome':'该时段无可配对的 Sentinel-1 影像',
                'inventory_passes':[],'full_inclusive_dates':['2025-05-15','2025-07-31'],'flood_area_m2':None,
                'first_post_event_pass_local':'2025-08-07','days_after_event':44,'timeliness':'该次县城洪灾无法及时成图'},
                'manual_kit':c['manual_kit'],'manual_comparison':c['manual_comparison'],
                'independent_pixel_mismatches':audited_c['checks']['mask_pixel_mismatches']},
        'documented_download_bytes':{'reference_tiffs':refs['downloaded_image_bytes'],'release_manifest':refs['manifest_download_bytes'],
                                     'huarong_cog_ranges':cm['source_range_payload_bytes'],'catalogue_payloads':catalogue_bytes,
                                     'subtotal_not_network_traffic':verified_bytes},
        'decision_origin':{'frozen':'按 N15b 冻结协议执行','dialogue':freeze['decisions'],'implementation_actor':'Codex 自行决定',
            'implementation_details':['逐带源有效值、按像元合并与总体标准差；正对照补报有效分母',
                '显示色阶、真实比例尺及图例；核验、证据组织',
                'RTC 和地类最近邻、DEM 双线性；中心与足迹独立复核；榕江附近查询 03-01 至 10-31']},
        'constraints':{'gpu_used':False,'new_dependencies_installed':False,'product_code_or_tool_schema_modified':False,
                       'public_inbound_service_started':False,'product_llm_called':False,'test_or_gold_opened':False},
        'documentation_check':qc,'document_commits_verified':commits_verified,'default_pytest_rerun':False,'ruff_rerun':False,
        'lessons':{'draft':fileinfo(base/'docs27_additions.md'),'merged_into_docs27':shared_merged},
        'remaining_data_limits':fileinfo(base/'open_questions_additions.md'),
        'evidence_files':evidence,'scripts':[fileinfo(p) for p in sorted((base/'scripts').glob('*.py'))],
    }
    acceptance.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
    assert load(acceptance)['status'] == 'scientific_evaluation_complete'
    assert not secret.search(acceptance.read_text(encoding='utf-8'))
    print(f'{len(evidence)} evidence files and {sum(r["local_links_checked"] for r in qc)} local links checked')


if __name__=='__main__':
    run()
