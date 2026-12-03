"""Render authenticated aggregate evaluation as a standalone mobile HTML report."""
import argparse
import html
import math
from pathlib import Path
from audit import read

def esc(x):
    return html.escape(str(x),quote=True)

def number(x, digits=0, suffix=""):
    return f"{x:,.{digits}f}{suffix}" if type(x) in (int,float) and math.isfinite(x) else "未集計"

def render(report):
    if report.get("paper_only") is not True or report.get("automatic_promotion") is not False:
        raise ValueError("invalid_research_report")
    total=report["total"]
    n=total["races"]
    authenticated=report["authenticated_publications"]
    dates=report.get("by_date",{})
    metric_rows=[]
    for name,label in (("market","市場"),("value_fusion","VALUE FUSION"),("two_stage_fusion","TWO-STAGE FUSION")):
        m=total.get("metrics",{}).get(name,{})
        metric_rows.append(f"<tr><th>{label}</th><td>{number(m.get('log_loss'),5)}</td><td>{number(m.get('brier'),5)}</td></tr>")
    daily=[]
    for date,v in sorted(dates.items(),reverse=True):
        daily.append(f"<tr><th>{esc(date)}</th><td>{number(v.get('races'))}</td><td>{number(v.get('metrics',{}).get('value_fusion',{}).get('log_loss'),5)}</td><td>{number(v.get('metrics',{}).get('market',{}).get('log_loss'),5)}</td></tr>")
    exclusions="".join(f"<li>{esc(k)}: {esc(v)}</li>" for k,v in sorted(report.get("exclusions",{}).items())) or "<li>記録なし</li>"
    paper=[]
    for name,label in (("value_fusion","VALUE FUSION"),("two_stage_fusion","TWO-STAGE FUSION")):
        m=total.get("paper",{}).get(name,{})
        paper.append(f"<tr><th>{label}</th><td>{number(m.get('eligible_races'))}</td><td>{number(m.get('roi_percent'),2,'%')}</td><td>{number(m.get('net_yen'),0,'円')}</td></tr>")
    notice="認証済み実績はまだありません。未集計をゼロ成績として扱いません。" if not n else "認証済み事前予測のみ。過去の探索的検証とは別集計です。"
    return """<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Micro Value | 独立研究実績</title><style>
:root{color-scheme:light dark; font:15px system-ui; background:Canvas;color:CanvasText}body{margin:0 auto;max-width:780px;padding:20px 15px 48px}h1{font-size:25px;margin-bottom:6px}h2{font-size:18px;margin-top:27px}p{line-height:1.65}small{opacity:.75}.stats{display:grid;grid-template-columns:1fr 1fr;gap:10px}.stats div{border:1px solid #8886;border-radius:12px;padding:13px}.stats strong{display:block;font-size:28px;font-variant-numeric:tabular-nums}.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:13px}th,td{padding:11px 6px;border-bottom:1px solid #8885;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}th:first-child{text-align:left}ul{padding-left:20px}footer{margin-top:35px;font-size:12px;opacity:.8}
</style></head><body><small>TK KEIRIN LAB / 研究専用</small><h1>Micro Value</h1><p>独立評価・読み取り専用</p>"""+f"""<div class="stats"><div><small>認証済み予測</small><strong>{number(authenticated)}R</strong></div><div><small>結果照合済み</small><strong>{number(n)}R</strong></div></div><p>{notice}</p>
<h2>予測精度</h2><div class="scroll"><table><thead><tr><th>モデル</th><th>Log Loss</th><th>Brier</th></tr></thead><tbody>{''.join(metric_rows)}</tbody></table></div>
<h2>仮想実績</h2><div class="scroll"><table><thead><tr><th>モデル</th><th>対象R</th><th>回収率</th><th>収支</th></tr></thead><tbody>{''.join(paper)}</tbody></table></div>
<h2>日別成績</h2><div class="scroll"><table><thead><tr><th>日付</th><th>照合R</th><th>VALUE LL</th><th>市場 LL</th></tr></thead><tbody>{''.join(daily) or '<tr><td colspan="4">未集計</td></tr>'}</tbody></table></div>
<h2>除外・未照合理由</h2><ul>{exclusions}</ul><footer>仮想評価のみ。実際の購入・本番自動採用なし。収益性を保証するものではありません。</footer></body></html>"""

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--report",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    a.out.write_text(render(read(a.report)),encoding="utf-8")
