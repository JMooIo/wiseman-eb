# -*- coding: utf-8 -*-
"""把 answers/*.json 汇总成一个可双击打开的离线 HTML 题库查看器。"""
import glob, json, os, html

HERE = os.path.dirname(os.path.abspath(__file__))
ANS = os.path.join(HERE, "answers")
OUT = os.path.join(HERE, "answers_viewer.html")

lessons = []
for p in sorted(glob.glob(os.path.join(ANS, "*.json"))):
    if os.path.basename(p) == "index.json":
        continue
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception as e:
        print("[skip]", p, e)
        continue
    if "error" in d or "data" not in d:
        continue
    d["meta"]["_file"] = os.path.basename(p)
    lessons.append(d)

# 课程标题排序：按主题/模块/标题
lessons.sort(key=lambda x: (x["meta"].get("theme", ""), x["meta"].get("module", ""), x["meta"].get("title", "")))

def esc(s):
    return html.escape(str(s or ""))

def answer_html(q):
    """生成答案显示 HTML（来自 JSON 结构化数据）。"""
    out = []
    t = q.get("type", "")
    if t == "smc":
        ans = q.get("answers") or []
        opts = q.get("options") or []
        if ans:
            for a in ans:
                idx = None
                txt = ""
                if isinstance(a, dict):
                    idx = a.get("index")
                    txt = a.get("text") or ""
                else:
                    try:
                        idx = int(a)
                    except Exception:
                        idx = None
                if isinstance(idx, int) and not txt and 1 <= idx <= len(opts):
                    txt = opts[idx - 1]
                label = f"{idx}. {txt}" if idx is not None else str(a)
                out.append(f'<span class="ans">✔ {esc(label)}</span>')
        else:
            out.append('<span class="ans muted">（无答案字段）</span>')
    elif t == "fillin":
        for st in q.get("sets") or []:
            blanks = st.get("blanks") or []
            alts = [f'<code>{esc(b.get("answer"))}</code>' + (
                f' <small>（接受: {esc(" / ".join(b.get("alternatives")))}）</small>' if b.get("alternatives") else "")
                for b in blanks]
            out.append(f'<div class="ans-line">{" &nbsp;|&nbsp; ".join(alts)}</div>')
            if st.get("template"):
                out.append(f'<div class="tpl">{esc(st["template"])}</div>')
    elif t == "nested":
        for a in q.get("nested_answers") or []:
            out.append(f'<pre class="ans-pre">{esc(json.dumps(a, ensure_ascii=False, indent=1))}</pre>')
    elif t == "polling":
        out.append('<span class="ans muted">（非题目，投票/问卷）</span>')
    else:
        for a in q.get("answers") or []:
            out.append(f'<span class="ans">{esc(a)}</span>')
        for k in ("answer", "nested_answers"):
            if q.get(k) and not out:
                out.append(f'<pre class="ans-pre">{esc(json.dumps(q[k], ensure_ascii=False, indent=1))}</pre>')
    return "".join(out) or '<span class="ans muted">—</span>'

# 生成前端数据（保持精简）
data = []
for L in lessons:
    m = L["meta"]; d = L["data"]
    groups = []
    for g in d.get("groups") or []:
        qs = []
        for part in g.get("parts") or []:
            for q in part.get("questions") or []:
                qs.append({
                    "part": part.get("name", ""),
                    "type": q.get("type", ""),
                    "text": q.get("text", ""),
                    "options": q.get("options", []),
                    "answers": q.get("answers", []),
                    "sets": q.get("sets", []),
                    "nested_answers": q.get("nested_answers", []),
                    "explanation": q.get("explanation", ""),
                    "html": answer_html(q),
                })
        groups.append({
            "name": g.get("name", ""),
            "score": g.get("score", ""),
            "description": g.get("description", ""),
            "parts": [{"name": p.get("name", ""), "questions": qs} for p in g.get("parts") or []],
            "questions": qs,
        })
    data.append({"meta": m, "title": d.get("title", ""), "level": d.get("level", ""),
                 "type": d.get("type", ""), "groups": groups})

payload = json.dumps(data, ensure_ascii=False)

HTML = """<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Wiseman EB 题库答案查看器</title>
<style>
:root{--bg:#0f1419;--card:#171e26;--line:#26303b;--fg:#e6edf3;--muted:#8b98a5;--ans:#3fb950;--ans-bg:#12351c;--hi:#1f6feb}
*{box-sizing:border-box}
body{margin:0;font:14px/1.55 -apple-system,"Segoe UI",Roboto,"Microsoft YaHei",sans-serif;background:var(--bg);color:var(--fg)}
header{position:sticky;top:0;z-index:10;background:#0b1016ee;backdrop-filter:blur(6px);border-bottom:1px solid var(--line);padding:10px 16px;display:flex;gap:10px;align-items:center;flex-wrap:wrap}
h1{font-size:15px;margin:0 12px 0 0}
input#q{flex:1;min-width:180px;max-width:420px;background:#0f1419;border:1px solid var(--line);color:var(--fg);border-radius:8px;padding:7px 10px;outline:none}
input#q:focus{border-color:var(--hi)}
label{color:var(--muted);user-select:none;cursor:pointer}
.wrap{display:flex;min-height:100vh}
aside{width:320px;border-right:1px solid var(--line);padding:8px;overflow:auto;height:calc(100vh - 52px);position:sticky;top:52px}
main{flex:1;padding:16px 22px;overflow:auto}
.lesson{padding:8px 10px;border-radius:8px;cursor:pointer;border:1px solid transparent;margin-bottom:4px}
.lesson:hover{background:#1a232d}
.lesson.active{background:#1f2a36;border-color:var(--hi)}
.lesson .t{font-weight:600;font-size:13px}
.lesson .s{color:var(--muted);font-size:11px;margin-top:2px}
.badge{display:inline-block;font-size:10px;padding:1px 6px;border-radius:99px;background:#243040;color:#9fb3c8;margin-left:4px}
.badge.new{background:#3a2d12;color:#e3b341}
.badge.done{background:#12351c;color:#3fb950}
h2{margin:4px 0 6px}
.meta{color:var(--muted);font-size:12px;margin-bottom:14px}
.group{margin:18px 0 6px;padding:8px 12px;border-left:3px solid var(--hi);background:#131a22;border-radius:6px}
.group h3{margin:0;font-size:14px}
.group small{color:var(--muted)}
.part{margin:14px 0 6px;font-weight:700;color:#9fb3c8;font-size:13px;letter-spacing:.3px}
.q{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin:8px 0}
.q .qh{display:flex;gap:8px;align-items:baseline}
.q .no{color:var(--muted);font-size:12px;min-width:28px}
.q .tx{white-space:pre-wrap;flex:1}
.q .ty{font-size:11px;color:var(--muted);border:1px solid var(--line);border-radius:99px;padding:0 6px}
.ans{color:var(--ans);font-weight:700}
.ans-line{margin:4px 0}
.ans.muted{color:var(--muted);font-weight:400}
.tpl{color:var(--muted);font-size:12px;margin-top:3px;white-space:pre-wrap}
.options{margin:6px 0 0 0;padding-left:20px;color:#c9d4df;font-size:13px;columns:2}
.options li{margin:2px 0}
.options li.corr{color:#3fb950;font-weight:700}
.ansbox{margin-top:6px;padding:6px 8px;background:var(--ans-bg);border-radius:6px}
.exp{margin-top:6px;color:var(--muted);font-size:12px;white-space:pre-wrap;border-top:1px dashed var(--line);padding-top:5px}
.ans-pre{margin:4px 0;white-space:pre-wrap;font-size:12px;color:#c9d4df}
.hide-exp .exp{display:none}
mark{background:#6b5d00;color:#fff}
.empty{color:var(--muted);padding:40px}
@media(max-width:860px){aside{display:none}}
</style>
</head>
<body>
<header>
  <h1>Wiseman EB 题库答案</h1>
  <input id="q" placeholder="搜索题目 / 选项 / 答案 关键字…">
  <label><input type="checkbox" id="exp" checked> 显示解析</label>
  <span id="stat" style="color:var(--muted);font-size:12px"></span>
</header>
<div class="wrap">
  <aside id="list"></aside>
  <main id="main"><div class="empty">← 选择左边一节课</div></main>
</div>
<script>
const DATA = __PAYLOAD__;
const $ = s => document.querySelector(s);
const esc = s => String(s??'').replace(/[&<>"]/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let cur = 0;

function buildHay(){
  DATA.forEach(L=>{
    const parts = [L.meta.title, L.meta.theme, L.meta.module, L.title, L.level, L.type];
    L.groups.forEach(g=>{
      parts.push(g.name, g.description);
      g.parts.forEach(p=>{
        parts.push(p.name);
        p.questions.forEach(q=>{
          const qp = [
            q.text || '',
            (q.options || []).join(' '),
            (q.answers || []).map(a => (a && typeof a === 'object') ? (a.text || '') : String(a)).join(' '),
            q.explanation || '',
            (q.sets || []).map(s => [s.template || '', (s.blanks || []).map(b => [b.answer || '', (b.alternatives || []).join(' ')].join(' ')).join(' ')].join(' ')).join(' '),
            (q.nested_answers || []).map(x => [x.tag || '', x.text || '', (x.decoded || '')].join(' ')).join(' ')
          ].join(' ');
          q._hay = qp.toLowerCase();
          parts.push(qp);
        });
      });
    });
    L._hay = parts.join(' ').toLowerCase();
  });
}
buildHay();

function renderList(){
  const kw = $('#q').value.trim().toLowerCase();
  const list = $('#list');
  list.innerHTML = '';
  const matched = [];
  DATA.forEach((L,i)=>{
    if(kw && !L._hay.includes(kw)) return;
    matched.push(i);
    const el = document.createElement('div');
    el.className = 'lesson' + (i===cur?' active':'');
    el.innerHTML = `<div class="t">${esc(L.meta.title)}</div><div class="s">${esc(L.meta.theme)} / ${esc(L.meta.module)} <span class="badge ${L.meta.status==='completed'?'done':(L.meta.status==='new'?'new':'')}">${esc(L.meta.status)}</span></div>`;
    el.onclick = ()=>{ cur=i; renderList(); renderLesson(); };
    list.appendChild(el);
  });
  return matched;
}

function qHtml(q, idx){
  let h = `<div class="q"><div class="qh"><span class="no">${idx+1}.</span><span class="tx">${esc(q.text)||'<span style="color:#8b98a5">（无题干）</span>'}</span><span class="ty">${esc(q.type)}</span></div>`;
  if(q.options && q.options.length){
    const corr = new Set();
    (q.answers||[]).forEach(a=>{ if(a && typeof a==='object' && a.index!=null) corr.add(Number(a.index)); else if(typeof a==='number') corr.add(a); });
    h += '<ol class="options">' + q.options.map((o,i)=>`<li class="${corr.has(i+1)?'corr':''}">${esc(o)}</li>`).join('') + '</ol>';
  }
  h += `<div class="ansbox">${q.html||'<span class="ans muted">—</span>'}</div>`;
  if(q.explanation) h += `<div class="exp">${esc(q.explanation)}</div>`;
  h += '</div>';
  return h;
}

function renderLesson(){
  const L = DATA[cur]; if(!L) return;
  const kw = $('#q').value.trim().toLowerCase();
  const main = $('#main');
  let h = `<h2>${esc(L.meta.title)}</h2><div class="meta">${esc(L.meta.theme)} / ${esc(L.meta.module)} · ${esc(L.level)} · ${esc(L.type)} · 状态 ${esc(L.meta.status)} · 截止 ${esc(L.meta.expiry)} · 满分 ${esc(L.meta.score)}</div>`;
  let matched = 0;
  for(const g of L.groups){
    const gp = [];
    let n = 0;
    for(const p of g.parts){
      const qs = [];
      for(const q of p.questions){ if(!kw || (q._hay||'').includes(kw)) qs.push(q); }
      if(qs.length){ n += qs.length; matched += qs.length; gp.push({name:p.name, qs}); }
    }
    if(!gp.length) continue;
    h += `<div class="group"><h3>${esc(g.name)} <small>${esc(g.description||('满分 '+g.score+'%'))}</small></h3>`;
    for(const p of gp){
      h += `<div class="part">${esc(p.name||'Questions')}</div>`;
      p.qs.forEach((q,i)=>{ h += qHtml(q, i); });
    }
    h += '</div>';
  }
  if(kw && matched === 0) h += '<div class="empty">这一课没有匹配的题目</div>';
  if(kw) h = `<div class="meta" style="margin:-6px 0 10px">搜索 “${esc(kw)}” 命中 ${matched} 题（本课）</div>` + h;
  main.innerHTML = h;
  const total = L.groups.reduce((a,g)=>a+g.parts.reduce((b,p)=>b+p.questions.length,0),0);
  $('#stat').textContent = kw ? `命中 ${matched} 题（本课）` : `${DATA.length} 节课 · 当前 ${total} 题`;
}

function applySearch(){
  const kw = $('#q').value.trim().toLowerCase();
  const matched = renderList();
  if(kw && matched.length && (!DATA[cur] || !(DATA[cur]._hay||'').includes(kw))) cur = matched[0];
  renderLesson();
}
$('#q').addEventListener('input', applySearch);
$('#exp').addEventListener('change', ()=>{ document.body.classList.toggle('hide-exp', !$('#exp').checked); });
try { const q0 = new URLSearchParams(location.search).get('q'); if(q0) $('#q').value = q0; } catch(e) {}
applySearch();
</script>
</body>
</html>
"""
HTML = HTML.replace("__PAYLOAD__", payload.replace("</", "<\\/"))
open(OUT, "w", encoding="utf-8").write(HTML)
print("wrote", OUT, len(HTML), "bytes,", len(data), "lessons")
