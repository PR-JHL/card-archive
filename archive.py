#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""卡片档案馆：把散在 daily/<date>/ 里的卡片汇成一个可浏览的本地画廊（单文件 HTML）。

为什么要有这个
--------------
gh-zh-card 每天出一批卡，攒到今天已经 76+ 张、散在 13 个日期目录里 —— 想回顾
「上个月看过什么、哪张值得再看」，只能 cd 进去一个个翻。这个工具把全部卡片读回来，
汇成一个带过滤的画廊：按日期 / 主题 / 标签 / 作者 / 风格 / 星数 / 来源 / 适配情况看。

维度分两类，界线很清楚：
  · **数据能证明的**（日期、作者、风格、标签、星数、来源、适配 = for_who + 实际渲过的风格）
    —— 自动读，不猜。
  · **要人判断的**（主题、发展前景）—— 存在 `index.json` 里当**可编辑字段**：
    `edit` 命令填，`build` 永远不会覆盖它们。工具不编判断。

用法
----
    python archive.py build                 # 扫源目录，出 index.html + index.json
    python archive.py build --source ..\gh-zh-card\daily
    python archive.py edit addyosmani/agent-skills --theme "agent 立规矩" --prospects "看生态"
    python archive.py refresh               # 顺手抓一次现在的星数（可证明「增星」）
    python archive.py --selftest

退出码：0 成功；1 失败。
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_SOURCE = HERE.parent / "gh-zh-card" / "daily"
INDEX_JSON = HERE / "index.json"
OUT_HTML = HERE / "index.html"
NOT_PAYLOADS = ("candidates.json",)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _age_days(iso: str | None, now: datetime) -> int | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (now - dt).days


def scan(source: Path) -> list[dict]:
    """读全部已出卡的档案（.card.json 是权威：数字、风格、能不能发）。"""
    cards = []
    for m in sorted(source.rglob("*.card.json")):
        try:
            d = json.loads(m.read_text(encoding="utf-8"))
        except ValueError:
            continue
        payload_path = m.with_name(m.name[: -len(".card.json")] + ".json")
        payload = {}
        if payload_path.exists():
            try:
                payload = json.loads(payload_path.read_text(encoding="utf-8"))
            except ValueError:
                payload = {}
        stats = d.get("stats") or {}
        cards.append({
            "key": f"{payload.get('owner','')}/{payload.get('repo','')}".lower(),
            "owner": payload.get("owner") or "",
            "repo": payload.get("repo") or "",
            "name_zh": payload.get("name_zh") or payload.get("repo") or "",
            "tagline": payload.get("tagline") or "",
            "date": (m.parent.name if m.parent.name != "daily" else ""),
            "dir": str(m.parent),
            # file:// URL 需要正斜杠：Windows 反斜杠路径浏览器打不开
            "png": m.with_name(m.name[: -len(".card.json")] + ".png").as_posix(),
            "md": m.with_name(m.name[: -len(".card.json")] + ".md").as_posix(),
            "style": (d.get("style") or {}).get("id") or "",
            "style_name": (d.get("style") or {}).get("name") or "",
            "stars_at_publish": stats.get("stars"),
            "fetched_at": stats.get("fetched_at"),
            "provenance": d.get("stats_provenance") or "",
            "publishable": bool(d.get("publishable")),
            "for_who": payload.get("for_who") or "",
            "topics": [t for t in (payload.get("topics") or []) if t][:5],
            "language": payload.get("language") or "",
            "license": payload.get("license") or "",
            "verdict": payload.get("verdict") or "",
            "start": payload.get("start") or payload.get("install") or "",
            "stars_now": None, "stars_now_at": None, "stars_delta": None,
        })
    return cards


def load_overlay() -> dict:
    """人工判断的字段（主题 / 前景）。build 不覆盖它们。"""
    if INDEX_JSON.exists():
        try:
            return json.loads(INDEX_JSON.read_text(encoding="utf-8")).get("overlay") or {}
        except ValueError:
            return {}
    return {}


def save_overlay(overlay: dict) -> None:
    payload = {"overlay": overlay, "updated_at": _now_iso()}
    INDEX_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def edit_overlay(key: str, theme: str | None, prospects: str | None) -> dict:
    overlay = load_overlay()
    entry = overlay.setdefault(key, {})
    if theme is not None:
        entry["theme"] = theme
    if prospects is not None:
        entry["prospects"] = prospects
    save_overlay(overlay)
    return entry


def apply_overlay(cards: list[dict]) -> None:
    overlay = load_overlay()
    for c in cards:
        extra = overlay.get(c["key"]) or {}
        c["theme"] = extra.get("theme") or ""
        c["prospects"] = extra.get("prospects") or ""


def refresh(cards: list[dict], token: str | None = None) -> int:
    """抓一次现在的星数 —— 「增星」只有这样才可证明。失败就不写，不猜。"""
    import requests

    s = requests.Session()
    s.trust_env = False
    h = {"Accept": "application/vnd.github+json", "User-Agent": "card-archive-refresh"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    ok = 0
    for c in cards:
        if not c["owner"] or not c["repo"]:
            continue
        try:
            r = s.get(f"https://api.github.com/repos/{c['owner']}/{c['repo']}", headers=h, timeout=20)
            if r.status_code != 200:
                continue
            stars = r.json().get("stargazers_count")
            c["stars_now"] = stars
            c["stars_now_at"] = _now_iso()
            c["stars_delta"] = (stars - c["stars_at_publish"]) if (stars is not None and c["stars_at_publish"] is not None) else None
            ok += 1
        except Exception:  # noqa: BLE001 - 一张抓不到不该拖垮整批
            continue
    return ok


PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>卡片档案馆</title>
<style>
  :root {{ --bg:#14161c; --card:#1d2129; --line:#2a2f3a; --fg:#e8ecf2; --dim:#9aa4b5; --acc:#5aa9e6; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--fg); font-family:"Microsoft YaHei",sans-serif; }}
  header {{ padding:22px 26px 10px; }}
  h1 {{ margin:0 0 4px; font-size:22px; }}
  .sub {{ color:var(--dim); font-size:13px; }}
  .filters {{ display:flex; flex-wrap:wrap; gap:8px; padding:12px 26px; border-bottom:1px solid var(--line); }}
  .filters select, .filters input {{ background:var(--card); color:var(--fg); border:1px solid var(--line);
    border-radius:6px; padding:6px 8px; font-size:13px; }}
  .filters input {{ min-width:150px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(260px,1fr)); gap:14px; padding:18px 26px 40px; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:10px; overflow:hidden; cursor:pointer; }}
  .card img {{ width:100%; display:block; aspect-ratio:1080/1440; object-fit:cover; }}
  .card .meta {{ padding:10px 12px; }}
  .card .name {{ font-weight:700; font-size:14px; }}
  .card .tag {{ color:var(--dim); font-size:12px; margin-top:4px; }}
  .card .badges {{ margin-top:8px; display:flex; flex-wrap:wrap; gap:4px; }}
  .badge {{ font-size:11px; background:#232936; color:var(--dim); border-radius:4px; padding:2px 6px; }}
  .badge.good {{ color:#7fd6a4; }}
  .badge.warn {{ color:#e0a35c; }}
  .empty {{ color:var(--dim); padding:40px; text-align:center; }}
  dialog {{ background:var(--card); color:var(--fg); border:1px solid var(--line); border-radius:12px;
    max-width:640px; width:92%; padding:0; }}
  dialog img {{ width:100%; border-radius:12px 12px 0 0; }}
  .detail {{ padding:16px 20px 22px; }}
  .detail h2 {{ margin:0 0 2px; font-size:18px; }}
  .kv {{ display:grid; grid-template-columns:88px 1fr; gap:4px 10px; margin-top:12px; font-size:13px; }}
  .kv dt {{ color:var(--dim); }} .kv dd {{ margin:0; }}
  .close {{ float:right; background:none; border:none; color:var(--dim); font-size:20px; cursor:pointer; }}
</style></head><body>
<header><h1>卡片档案馆</h1>
<div class="sub" id="sub"></div></header>
<div class="filters">
  <select id="f-date"><option value="">全部日期</option></select>
  <select id="f-style"><option value="">全部风格</option></select>
  <select id="f-author"><option value="">全部作者</option></select>
  <select id="f-tag"><option value="">全部标签</option></select>
  <select id="f-provenance"><option value="">全部来源</option></select>
  <input id="f-q" placeholder="搜名字 / 定位 / 结论…">
</div>
<div class="grid" id="grid"></div>
<dialog id="d"><button class="close" onclick="document.getElementById('d').close()">×</button>
  <img id="d-img"><div class="detail" id="d-body"></div></dialog>
<script>
const DATA = __DATA__;
const $ = id => document.getElementById(id);
function fill(sel, values, label) {{
  values.forEach(v => {{ if(!v) return; const o=document.createElement('option');
    o.value=v; o.textContent=label(v); sel.appendChild(o); }}); }}
fill($('f-date'), [...new Set(DATA.map(c=>c.date))].sort(), v=>v);
fill($('f-style'), [...new Set(DATA.map(c=>c.style).filter(Boolean))].sort(), v=>v);
fill($('f-author'), [...new Set(DATA.map(c=>c.owner).filter(Boolean))].sort(), v=>v);
const tags=[...new Set(DATA.flatMap(c=>c.topics))].sort(); fill($('f-tag'), tags, v=>'#'+v);
fill($('f-provenance'), [...new Set(DATA.map(c=>c.provenance).filter(Boolean))],
  v=>v==='fetched'?'有来源时间':'无来源时间');
function card(c) {{
  const el=document.createElement('div'); el.className='card';
  el.innerHTML = `<img src="file:///${{c.png}}" loading="lazy">
    <div class="meta"><div class="name">${{esc(c.name_zh)}} <span style="color:#9aa4b5;font-weight:400">${{esc(c.owner+'/'+c.repo)}}</span></div>
    <div class="tag">${{esc(c.tagline)}}</div>
    <div class="badges">
      <span class="badge">${{c.date}}</span>
      ${{c.style?`<span class="badge">${{esc(c.style)}}</span>`:''}}
      ${{c.stars_at_publish!=null?`<span class="badge good">★${{c.stars_at_publish}}</span>`:''}}
      ${{c.stars_delta!=null&&c.stars_delta>0?`<span class="badge good">+${{c.stars_delta}}</span>`:''}}
      ${{c.theme?`<span class="badge warn">${{esc(c.theme)}}</span>`:''}}
      ${{c.publishable?'':'<span class="badge warn">未过闸门</span>'}}
      ${{c.provenance==='fetched'?'<span class="badge">有来源</span>':'<span class="badge warn">无来源</span>'}}
    </div></div>`;
  el.onclick=()=>open(c); return el;
}}
function open(c) {{
  $('d-img').src='file:///'+c.png;
  $('d-body').innerHTML = `<h2>${{esc(c.name_zh)}}</h2>
    <div style="color:#9aa4b5;font-size:13px">${{esc(c.owner+'/'+c.repo)}} · ${{c.date}}</div>
    <dl class="kv">
      <dt>定位</dt><dd>${{esc(c.tagline)||'—'}}</dd>
      <dt>主题</dt><dd>${{esc(c.theme)||'<i style="color:#6b7280">（待人工填）</i>'}}</dd>
      <dt>标签</dt><dd>${{c.topics.length?c.topics.map(t=>'#'+esc(t)).join(' '):'—'}}</dd>
      <dt>作者</dt><dd>${{esc(c.owner)||'—'}}</dd>
      <dt>风格</dt><dd>${{esc(c.style_name||c.style)||'—'}}（实际渲过的）</dd>
      <dt>星数</dt><dd>发布时 ★${{c.stars_at_publish??'—'}}
        ${{c.stars_now!=null?`· 现在 ★${{c.stars_now}}（${{c.stars_now_at}}）`:''}}
        ${{c.stars_delta!=null?`· 增 <b style="color:#7fd6a4">+${{c.stars_delta}}</b>`:''}}</dd>
      <dt>来源</dt><dd>${{c.provenance==='fetched'?'有抓取时间 '+esc(c.fetched_at):'无来源时间（无法复核）'}}</dd>
      <dt>适配</dt><dd>${{esc(c.for_who)||'—'}}（适合谁）</dd>
      <dt>前景</dt><dd>${{esc(c.prospects)||'<i style="color:#6b7280">（待人工填）</i>'}}</dd>
      <dt>结论</dt><dd>${{esc(c.verdict)||'—'}}</dd>
      <dt>怎么开始</dt><dd><code>${{esc(c.start)||'—'}}</code></dd>
      <dt>语言/许可</dt><dd>${{esc(c.language)||'—'}} · ${{esc(c.license)||'—'}}</dd>
    </dl>`;
  $('d').showModal();
}}
function esc(s) {{ return String(s??'').replace(/[&<>"]/g, m=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[m])); }}
function filtered() {{
  const q=$('f-q').value.trim().toLowerCase();
  return DATA.filter(c => {{
    if($('f-date').value && c.date!==$('f-date').value) return false;
    if($('f-style').value && c.style!==$('f-style').value) return false;
    if($('f-author').value && c.owner!==$('f-author').value) return false;
    if($('f-tag').value && !c.topics.includes($('f-tag').value)) return false;
    if($('f-provenance').value && c.provenance!==$('f-provenance').value) return false;
    if(q && !(c.name_zh+c.tagline+c.verdict+c.owner+c.repo).toLowerCase().includes(q)) return false;
    return true;
  }});
}}
function render() {{
  const g=$('grid'); g.innerHTML='';
  const rows=filtered();
  if(!rows.length) {{ g.innerHTML='<div class="empty">没有符合条件的卡</div>'; return; }}
  rows.forEach(c=>g.appendChild(card(c)));
}}
['f-date','f-style','f-author','f-tag','f-provenance','f-q'].forEach(id=>$(id).addEventListener('input',render));
$('sub').textContent = DATA.length + ' 张卡 · 数据可证明的自动读；主题 / 前景是人工字段（python archive.py edit …）';
render();
</script></body></html>
"""


def build(source: Path, with_refresh: bool = False, token: str | None = None) -> dict:
    cards = scan(source)
    apply_overlay(cards)
    # 上次 refresh 抓的「现在星数」要留住：build 不带 refresh 时不该把它冲掉
    if INDEX_JSON.exists():
        try:
            prev = {c["key"]: c for c in
                    json.loads(INDEX_JSON.read_text(encoding="utf-8")).get("cards") or []}
            for c in cards:
                old = prev.get(c["key"])
                if old and old.get("stars_now") is not None:
                    c["stars_now"] = old["stars_now"]
                    c["stars_now_at"] = old["stars_now_at"]
                    c["stars_delta"] = old["stars_delta"]
        except ValueError:
            pass
    if with_refresh:
        refresh(cards, token)
    INDEX_JSON.write_text(json.dumps({"cards": cards, "overlay": load_overlay(),
                                      "updated_at": _now_iso()},
                                     ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    page = PAGE.replace("__DATA__", json.dumps(cards, ensure_ascii=False))
    OUT_HTML.write_text(page, encoding="utf-8")
    return {"cards": len(cards), "html": OUT_HTML, "index": INDEX_JSON,
            "with_overlay": sum(1 for c in cards if c["theme"] or c["prospects"])}


def selftest() -> int:
    import tempfile

    ok = True

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and bool(cond)
        print(f"  {name:40} {'✓' if cond else '✗'}  {'' if cond else detail}")

    print("archive 自检")
    global INDEX_JSON, OUT_HTML
    with tempfile.TemporaryDirectory() as td:
        INDEX_JSON = Path(td) / "index.json"
        OUT_HTML = Path(td) / "index.html"
        src = Path(td) / "daily" / "2026-12-18"
        src.mkdir(parents=True)
        p = src / "demo__thing.json"
        p.write_text(json.dumps({"owner": "demo", "repo": "thing", "name_zh": "Thing",
                                 "tagline": "一句话", "pain": ["痛"], "for_who": "给谁",
                                 "start": "pip install thing", "verdict": "结论。",
                                 "topics": ["agent", "cli"], "stars": 100,
                                 "language": "Python", "license": "MIT",
                                 "updated": "2026-12-18T00:00:00Z"}), encoding="utf-8")
        (src / "demo__thing.png").write_bytes(b"png")
        (src / "demo__thing.card.json").write_text(json.dumps({
            "publishable": True, "style": {"id": "obsidian", "name": "曜石"},
            "stats": {"stars": 100, "fetched_at": "2026-12-17T00:00:00Z"},
            "stats_provenance": "fetched", "rendered_at": "2026-12-18T00:00:00Z",
        }), encoding="utf-8")
        (src / "candidates.json").write_text("{}", encoding="utf-8")

        res = build(Path(td))
        check("读到 1 张卡", res["cards"] == 1, str(res["cards"]))
        check("HTML 写出来了", res["html"].exists() and res["html"].stat().st_size > 3000)
        check("index.json 写出来了", res["index"].exists())

        cards = json.loads(res["index"].read_text(encoding="utf-8"))["cards"]
        c = cards[0]
        check("字段齐（作者/风格/星数/来源/适配）",
              c["owner"] == "demo" and c["style"] == "obsidian"
              and c["stars_at_publish"] == 100 and c["provenance"] == "fetched"
              and c["for_who"] == "给谁", str(c)[:120])
        check("日期取自目录名", c["date"] == "2026-12-18", c["date"])
        check("主题/前景初始为空（等人填）", c["theme"] == "" and c["prospects"] == "")

        # 人工字段：填上，build 再跑一次也不该被覆盖
        edit_overlay("demo/thing", "agent 立规矩", "看生态")
        build(Path(td))
        cards = json.loads(res["index"].read_text(encoding="utf-8"))["cards"]
        check("人工字段被记下来", cards[0]["theme"] == "agent 立规矩"
              and cards[0]["prospects"] == "看生态")
        build(Path(td))
        cards = json.loads(res["index"].read_text(encoding="utf-8"))["cards"]
        check("重建不覆盖人工字段", cards[0]["theme"] == "agent 立规矩", cards[0]["theme"])

        # 坏档案 / 缺 png 也不崩
        (src / "bad.card.json").write_text("{not json", encoding="utf-8")
        (src / "bad.json").write_text("{}", encoding="utf-8")
        res2 = build(Path(td))
        check("坏档案被跳过", res2["cards"] == 1, str(res2["cards"]))

    print("\n结果:", "通过" if ok else "失败")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="卡片档案馆：卡片汇成可浏览画廊")
    ap.add_argument("command", nargs="?", default="build",
                    help="build / edit / refresh / selftest")
    ap.add_argument("--source", default=str(DEFAULT_SOURCE), help="卡片源目录")
    ap.add_argument("--key", help="edit：owner/repo（小写）")
    ap.add_argument("--theme", help="edit：主题")
    ap.add_argument("--prospects", help="edit：发展前景")
    ap.add_argument("--token", help="refresh：GitHub token（不传走匿名额度）")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest or args.command == "selftest":
        return selftest()

    source = Path(args.source)
    if args.command == "build":
        if not source.is_dir():
            raise SystemExit(f"源目录不存在：{source}")
        res = build(source, with_refresh=False)
        ov = res["with_overlay"]
        print(f"档案馆：{res['cards']} 张卡 -> {res['html']}")
        print(f"  人工字段已填：{ov} 张（主题 / 前景）")
        print("  想补增星：python archive.py refresh")
        return 0
    if args.command == "edit":
        if not args.key:
            ap.error("edit 需要 --key owner/repo")
        entry = edit_overlay(args.key.lower(), args.theme, args.prospects)
        print(f"已更新 {args.key}：主题={entry.get('theme') or '（空）'} 前景={entry.get('prospects') or '（空）'}")
        return 0
    if args.command == "refresh":
        if not source.is_dir():
            raise SystemExit(f"源目录不存在：{source}")
        cards = scan(source)
        apply_overlay(cards)
        ok = refresh(cards, args.token)
        print(f"刷新了 {ok} / {len(cards)} 张的现在星数")
        INDEX_JSON.write_text(json.dumps({"cards": cards, "overlay": load_overlay(),
                                         "updated_at": _now_iso()},
                                        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        page = PAGE.replace("__DATA__", json.dumps(cards, ensure_ascii=False))
        OUT_HTML.write_text(page, encoding="utf-8")
        return 0 if ok else 1
    ap.error(f"未知命令：{args.command}")


if __name__ == "__main__":
    sys.exit(main())
