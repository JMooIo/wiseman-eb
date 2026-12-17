#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Wiseman English Builder (LMS) 题库答案读取工具
================================================
目标站点 : https://lms1.wiseman.com.hk/lms/user/secure/course/eb/select_lesson/
登录入口 : https://lms1.wiseman.com.hk/lms/user/index.shtml
           表单 POST /lms/user/login.do  (username / password)

用法
----
1) 自动登录 + 遍历课程 + 截取网络响应 + 抽取答案字段（需要 Playwright）:
     python wiseman_eb.py crawl --user 用户名 --pass 密码 --headed
     python wiseman_eb.py crawl --user 用户名 --pass 密码 --state state.json
   (第一次 --headed 登录后把登录态存进 state.json，之后不带 --user/--pass 也可以)

2) 附着到已登录的 Chrome（无需再输入密码，推荐）:
     # 先用调试端口启动 Chrome:
     #   chrome.exe --remote-debugging-port=9222 --user-data-dir=C:\\tmp\\chrome-prof
     # 在这个 Chrome 里正常登录好 LMS，然后:
     python wiseman_eb.py crawl --cdp http://127.0.0.1:9222

3) 没有 Playwright 时用纯 HTTP 模式（只对服务端渲染/接口返回有效）:
     python wiseman_eb.py crawl --http --user 用户名 --pass 密码

4) 分析浏览器 DevTools 导出的 HAR（最稳，不挑页面结构）:
     python wiseman_eb.py har network.har

5) 打印浏览器控制台脚本（DevTools 里粘贴用）:
     python wiseman_eb.py userscript

输出
----
out/answers.json   —— 抽到的候选答案（带 question 上下文）
out/hits.txt       —— 可读版
out/raw/           —— 原始响应/页面（便于进一步定位接口）
"""
import argparse
import base64
import getpass
import json
import os
import re
import sys
import time
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlparse

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

BASE = "https://lms1.wiseman.com.hk"
LOGIN_PAGE = BASE + "/lms/user/index.shtml"
LOGIN_URL = BASE + "/lms/user/login.do"
LESSON_PAGE = BASE + "/lms/user/secure/course/eb/select_lesson/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# 可能是"答案"的字段名
ANSWER_KEY_RE = re.compile(
    r"(answer|answers|correct|correct[_\-]?answer|correct[_\-]?option|right[_\-]?answer"
    r"|\bans\b|\bkey\b|solution|\bsol\b|explanation|feedback|is[_\-]?correct)",
    re.I,
)

TEXT_KV_RE = re.compile(
    r"""(?ix)
    ["']?\b(response|answer|answers|correct_answer|correctAnswer|correct_option|correctOption|
              correct|ans|solution|right_answer|explanation)\b["']?
    \s*[:=]\s*
    ( "(?:[^"\\]|\\.){1,400}"
    | '(?:[^'\\]|\\.){1,400}'
    | \[[^\[\]\n]{1,600}\]
    | \{[^{}\n]{1,600}\}
    | [A-Za-z0-9_\-\.]{1,80}
    )
    """,
)

HIDDEN_INPUT_RE = re.compile(r"<input\b[^>]*type\s*=\s*[\"']?hidden[\"']?[^>]*>", re.I)
DATA_ATTR_RE = re.compile(
    r"\b(data-(?:answer|correct|correct-answer|solution)[\w-]*)\s*=\s*(\"[^\"]*\"|'[^']*')", re.I)
SCRIPT_RE = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S | re.I)
IFRAME_RE = re.compile(r"<iframe\b[^>]*\bsrc\s*=\s*[\"']([^\"']+)[\"']", re.I)
SRC_RE = re.compile(r"<(?:script|link)\b[^>]*\b(?:src|href)\s*=\s*[\"']([^\"']+)[\"']", re.I)
HREF_RE = re.compile(r"href\s*=\s*[\"']([^\"']+)[\"']", re.I)


# --------------------------------------------------------------------------
# 抽取逻辑
# --------------------------------------------------------------------------
def _ctx_from_dict(d):
    for k in ("question", "questionText", "question_text", "text", "prompt", "stem",
              "title", "content", "sentence", "q", "desc", "description"):
        v = d.get(k)
        if isinstance(v, (str, int, float)) and str(v).strip():
            return str(v).strip()[:300]
    return None


def extract_from_json(obj):
    """递归遍历 JSON，找出名字像答案的字段，并尽量带上题目上下文。"""
    hits = []

    def walk(node, path=""):
        if isinstance(node, dict):
            ctx = _ctx_from_dict(node)
            for k, v in node.items():
                p = f"{path}.{k}" if path else str(k)
                if ANSWER_KEY_RE.search(str(k)) and v not in (None, "", [], {}):
                    if isinstance(v, (str, int, float, bool)) or (
                        isinstance(v, list) and all(isinstance(x, (str, int, float, bool)) for x in v)
                    ):
                        hit = {"path": p, "key": str(k), "value": v}
                        if ctx:
                            hit["question"] = ctx
                        # 同一层的选项
                        for ok in ("options", "choices", "option", "answersList", "list"):
                            if ok in node:
                                hit.setdefault("options", node[ok])
                                break
                        hits.append(hit)
                walk(v, p)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")

    walk(obj)
    return hits


def _match_brace(s, i):
    """从 s[i] 开始匹配一个成对的 { } 或 [ ]（忽略字符串内的括号）。"""
    open_ch = s[i]
    close_ch = "}" if open_ch == "{" else "]"
    depth = 0
    in_str = None
    esc = False
    for j in range(i, min(len(s), i + 400_000)):
        c = s[j]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == in_str:
                in_str = None
            continue
        if c in "\"'":
            in_str = c
        elif c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return s[i:j + 1]
    return None


def extract_embedded_json(text):
    """从 <script> 里挖出内嵌的 JSON 对象（var questions = [...]; 之类）。"""
    out = []
    if len(text) > 5_000_000:
        return out
    for m in SCRIPT_RE.finditer(text):
        s = m.group(1)
        tried = 0
        for i, ch in enumerate(s):
            if ch in "{[" and i + 1 < len(s) and s[i + 1] in '{["0123456789-ntf':
                tried += 1
                if tried > 60:
                    break
                sub = _match_brace(s, i)
                if sub and len(sub) > 30:
                    try:
                        obj = json.loads(sub)
                    except Exception:
                        continue
                    if isinstance(obj, (dict, list)):
                        out.append(obj)
    return out


def analyze_text(text, url=""):
    """对一段文本（JSON / HTML / JS）做全部答案抽取，返回去重后的命中列表。"""
    hits = []
    if not text:
        return hits

    # 1) 整体就是 JSON
    st = text.lstrip()
    if st[:1] in "{[":
        try:
            obj = json.loads(st)
            for h in extract_from_json(obj):
                h["url"] = url
                h["via"] = "json"
                hits.append(h)
        except Exception:
            pass

    # 2) HTML/JS 里内嵌的 JSON
    if "<script" in text.lower() or "var " in text or "let " in text:
        for obj in extract_embedded_json(text):
            for h in extract_from_json(obj):
                h["url"] = url
                h["via"] = "embedded-json"
                hits.append(h)

    # 3) 文本键值对
    for m in TEXT_KV_RE.finditer(text):
        hits.append({"url": url, "via": "regex", "key": m.group(1),
                     "value": m.group(2)[:400]})

    # 4) 隐藏 input
    for m in HIDDEN_INPUT_RE.finditer(text):
        tag = m.group(0)
        if re.search(r"(answer|correct|ans|solution|key|option)", tag, re.I):
            hits.append({"url": url, "via": "html-hidden", "key": "hidden-input",
                         "value": tag[:500]})

    # 5) data-* 属性
    for m in DATA_ATTR_RE.finditer(text):
        hits.append({"url": url, "via": "html-data", "key": m.group(1),
                     "value": m.group(2)[:300]})

    # 去重
    seen = set()
    uniq = []
    for h in hits:
        k = (h.get("url"), h.get("path"), h.get("key"), json.dumps(h.get("value"),
             ensure_ascii=False, default=str)[:200])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(h)
    return uniq


def hits_to_report(hits):
    """把命中整理成 [(question, key, value)] 的可读列表。"""
    rows = []
    for h in hits:
        q = h.get("question") or ""
        v = h.get("value")
        if not isinstance(v, str):
            v = json.dumps(v, ensure_ascii=False, default=str)
        rows.append((q[:160], str(h.get("key")), v[:300], h.get("url", "")))
    return rows


# --------------------------------------------------------------------------
# 纯 HTTP 模式
# --------------------------------------------------------------------------
class HttpSession:
    def __init__(self, state_file=None):
        if requests is None:
            raise SystemExit("需要 requests: pip install requests")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept-Language": "zh-HK,zh;q=0.9,en;q=0.8",
                               "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8"})
        if state_file and Path(state_file).exists():
            data = json.loads(Path(state_file).read_text(encoding="utf-8"))
            for c in data.get("cookies", []):
                self.s.cookies.set(c["name"], c["value"], domain=c.get("domain", "lms1.wiseman.com.hk"),
                                   path=c.get("path", "/"))

    def login(self, user, pwd):
        self.s.get(LOGIN_PAGE, timeout=30)
        r = self.s.post(LOGIN_URL, data={"username": user, "password": pwd},
                        headers={"Referer": LOGIN_PAGE, "Origin": BASE}, timeout=30,
                        allow_redirects=True)
        return r

    def is_logged_in(self):
        r = self.s.get(LESSON_PAGE, timeout=30, allow_redirects=True)
        u = r.url or ""
        if "login" in u or "session_timeout" in u or "index.shtml" in u:
            return False, r
        if "Please login again" in r.text or "Session Timeout" in r.text:
            return False, r
        return True, r

    def save_state(self, path):
        cookies = []
        for c in self.s.cookies:
            cookies.append({"name": c.name, "value": c.value, "domain": c.domain, "path": c.path})
        Path(path).write_text(json.dumps({"cookies": cookies}, ensure_ascii=False, indent=2),
                              encoding="utf-8")


def extract_links(html, base):
    links = []
    for m in HREF_RE.finditer(html):
        href = unescape(m.group(1)).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        if re.search(r"(logout|signout|forget_password|../)", href, re.I):
            continue
        links.append(urljoin(base, href))
    return links


def crawl_http(args):
    outdir = Path(args.out)
    rawdir = outdir / "raw"
    rawdir.mkdir(parents=True, exist_ok=True)
    hs = HttpSession(args.state)

    if args.user:
        pwd = args.password or os.environ.get("WISEMAN_PASS") or getpass.getpass("Password: ")
        hs.login(args.user, pwd)
        if args.state:
            hs.save_state(args.state)

    ok, r = hs.is_logged_in()
    if not ok:
        print(f"[!] 登录失败或会话无效（最终 URL: {r.url}）")
        print("    - 确认账号密码；或先用浏览器登录后导出 cookie 给 --state")
        return 2
    print(f"[+] 登录成功，select_lesson 页面 {len(r.text)} 字节")

    pages = [(LESSON_PAGE, r.text)]
    seen_urls = {LESSON_PAGE}
    hits_all = []
    idx = 0

    def add_page(url, text):
        nonlocal idx
        idx += 1
        (rawdir / f"{idx:03d}_page.html").write_text(text, encoding="utf-8", errors="ignore")
        for h in analyze_text(text, url):
            hits_all.append(h)

    add_page(LESSON_PAGE, r.text)

    # 课程链接
    lesson_links = []
    for u in extract_links(r.text, LESSON_PAGE):
        if u.startswith(BASE) and u not in seen_urls and re.search(
                r"(lesson|course|eb/|exercise|content|module|unit)", u, re.I):
            lesson_links.append(u)
    # 去重保持顺序
    lesson_links = list(dict.fromkeys(lesson_links))
    print(f"[+] select_lesson 页面发现 {len(lesson_links)} 个课程链接")
    for u in lesson_links[: args.max_lessons]:
        print("   -", u)

    for u in lesson_links[: args.max_lessons]:
        try:
            rr = hs.s.get(u, timeout=30)
            print(f"[*] {u} -> {rr.status_code} {len(rr.text)}B")
            add_page(u, rr.text)
            # iframe / script / link 资源
            sub_urls = set()
            for m in IFRAME_RE.finditer(rr.text):
                sub_urls.add(urljoin(u, m.group(1)))
            for m in SRC_RE.finditer(rr.text):
                sub_urls.add(urljoin(u, m.group(1)))
            for su in list(sub_urls)[:40]:
                if not su.startswith("http"):
                    continue
                try:
                    sr = hs.s.get(su, timeout=30)
                    if "json" in (sr.headers.get("content-type") or "").lower() or su.endswith(".js"):
                        idx += 1
                        (rawdir / f"{idx:03d}_{os.path.basename(urlparse(su).path) or 'res'}.txt").write_text(
                            sr.text, encoding="utf-8", errors="ignore")
                        for h in analyze_text(sr.text, su):
                            hits_all.append(h)
                except Exception as e:
                    pass
        except Exception as e:
            print(f"[!] {u}: {e}")

    write_results(outdir, hits_all)
    return 0


# --------------------------------------------------------------------------
# Playwright 浏览器模式
# --------------------------------------------------------------------------
def _browser_login(page, args):
    page.goto(LOGIN_PAGE, wait_until="domcontentloaded", timeout=60_000)
    page.fill('input[name="username"]', args.user)
    page.fill('input[name="password"]', args.password)
    page.click('button[type="submit"], input[type="submit"], #loginform button')
    page.wait_for_timeout(2500)
    page.wait_for_load_state("domcontentloaded")
    return page


def crawl_browser(args):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("需要 Playwright: pip install playwright && playwright install chromium")
        return 3

    outdir = Path(args.out)
    rawdir = outdir / "raw"
    rawdir.mkdir(parents=True, exist_ok=True)
    results = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "pages": []}
    hits_all = []
    raw_i = 0

    with sync_playwright() as p:
        browser = None
        if args.cdp:
            browser = p.chromium.connect_over_cdp(args.cdp)
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.new_page()
        else:
            browser = p.chromium.launch(headless=args.headless)
            kw = {"locale": "zh-HK", "user_agent": UA}
            if args.state and Path(args.state).exists():
                kw["storage_state"] = args.state
            ctx = browser.new_context(**kw)
            page = ctx.new_page()
            if args.user and not args.password:
                args.password = os.environ.get("WISEMAN_PASS") or getpass.getpass("Password: ")
            need_login = bool(args.user)
            if not need_login and not (args.state and Path(args.state).exists()):
                print("[!] 需要 --user/--pass，或先在浏览器里登录并用 --state/--cdp")
                return 2
            if need_login:
                _browser_login(page, args)
                cur = page.url or ""
                if "index.shtml" in cur or "login" in cur:
                    body = page.inner_text("body")[:300] if page.query_selector("body") else ""
                    print("[!] 登录可能失败，当前 URL:", cur)
                    print("    页面:", body.replace("\n", " ")[:200])
                    return 2
                if args.state:
                    ctx.storage_state(path=args.state)
                    print("[+] 登录态已保存:", args.state)

        captured = []

        def on_response(resp):
            try:
                ct = (resp.headers.get("content-type") or "").lower()
                if any(k in ct for k in ("json", "text", "xml", "javascript")):
                    body = resp.text()
                    if body and len(body) < 6_000_000:
                        captured.append({"url": resp.url, "status": resp.status,
                                         "ct": ct, "body": body})
            except Exception:
                pass

        page.on("response", on_response)

        page.goto(LESSON_PAGE, wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(1500)
        cur = page.url or ""
        if "session_timeout" in cur or "index.shtml" in cur:
            print("[!] 未登录（被重定向）:", cur)
            print("    可用 --cdp 附着到已登录 Chrome，或先 --user/--pass 登录")
            return 2
        print("[+] select_lesson 页面标题:", page.title())

        # 列出课程链接
        links = page.eval_on_selector_all(
            "a[href]",
            "els => els.map(e => ({href: e.href, text: (e.innerText||'').trim().slice(0,120)}))")
        candidates = []
        for l in links:
            href = l.get("href", "")
            if not href.startswith(BASE):
                continue
            if re.search(r"(logout|signout|password|profile)", href, re.I):
                continue
            if href == cur or href.rstrip("/") == cur.rstrip("/"):
                continue
            if re.search(r"(lesson|course|eb/|exercise|content|module|unit|study)", href, re.I):
                candidates.append(l)
        # 去重
        seen = set()
        uniq = []
        for l in candidates:
            if l["href"] in seen:
                continue
            seen.add(l["href"])
            uniq.append(l)
        print(f"[+] 发现 {len(uniq)} 个候选课程链接")
        for l in uniq[: args.max_lessons]:
            print(f"   - {l['text'][:40]!r} {l['href']}")

        targets = [LESSON_PAGE] + [l["href"] for l in uniq[: args.max_lessons]]

        for url in targets:
            captured.clear()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                try:
                    page.wait_for_load_state("networkidle", timeout=15_000)
                except Exception:
                    page.wait_for_timeout(3000)
                page.wait_for_timeout(args.wait * 1000)
            except Exception as e:
                print(f"[!] 打开失败 {url}: {e}")
                continue

            html = page.content()
            raw_i += 1
            (rawdir / f"{raw_i:03d}_page.html").write_text(html, encoding="utf-8", errors="ignore")
            page_hits = analyze_text(html, url)
            # 网络响应
            for c in captured:
                raw_i += 1
                fn = f"{raw_i:03d}_resp.txt"
                (rawdir / fn).write_text(c["body"], encoding="utf-8", errors="ignore")
                for h in analyze_text(c["body"], c["url"]):
                    h["raw_file"] = fn
                    page_hits.append(h)
            hits_all.extend(page_hits)
            results["pages"].append({"url": url, "title": page.title(),
                                     "hits": len(page_hits),
                                     "captured_responses": len(captured)})
            print(f"[*] {url}  hits={len(page_hits)}  responses={len(captured)}")

        if not args.cdp:
            browser.close()

    write_results(outdir, hits_all, results)
    return 0


# --------------------------------------------------------------------------
# HAR 模式
# --------------------------------------------------------------------------
def cmd_har(args):
    har_path = Path(args.har)
    if not har_path.exists():
        print("找不到 HAR:", har_path)
        return 2
    har = json.loads(har_path.read_text(encoding="utf-8", errors="ignore"))
    entries = har.get("log", {}).get("entries", [])
    outdir = Path(args.out)
    rawdir = outdir / "raw"
    rawdir.mkdir(parents=True, exist_ok=True)

    hits_all = []
    stats = {"entries": len(entries), "text_responses": 0}
    for i, e in enumerate(entries):
        resp = (e.get("response") or {})
        content = (resp.get("content") or {})
        text = content.get("text") or ""
        if content.get("encoding") == "base64" and text:
            try:
                text = base64.b64decode(text).decode("utf-8", "ignore")
            except Exception:
                continue
        url = ((e.get("request") or {}).get("url")) or ""
        if not text:
            continue
        stats["text_responses"] += 1
        raw = (rawdir / f"har_{i:04d}.txt")
        raw.write_text(text, encoding="utf-8", errors="ignore")
        for h in analyze_text(text, url):
            h["raw_file"] = raw.name
            h["mime"] = content.get("mimeType", "")
            hits_all.append(h)

    print(f"[+] HAR 共 {stats['entries']} 条请求 / {stats['text_responses']} 条文本响应")
    write_results(outdir, hits_all, {"har": str(har_path), "stats": stats})
    return 0


# --------------------------------------------------------------------------
# 输出
# --------------------------------------------------------------------------
def write_results(outdir: Path, hits, meta=None):
    outdir.mkdir(parents=True, exist_ok=True)
    doc = {"meta": meta or {}, "count": len(hits), "hits": hits}
    (outdir / "answers.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2, default=str),
                                         encoding="utf-8")
    lines = []
    for q, k, v, u in hits_to_report(hits):
        lines.append(f"[{k}] {v}")
        if q:
            lines.append(f"    Q: {q}")
        if u:
            lines.append(f"    URL: {u}")
    (outdir / "hits.txt").write_text("\n".join(lines) or "(无命中)", encoding="utf-8")

    print(f"\n[=] 共 {len(hits)} 条候选命中 -> {outdir / 'answers.json'}")
    if not hits:
        print("[!] 没有发现答案字段。可能原因：")
        print("    1) 答案只在服务器端（提交后才判定），客户端拿不到；")
        print("    2) 课程页面是 JS/iframe 动态加载，需用 --cdp / Playwright 模式重抓；")
        print("    3) 字段名不在启发式里 —— 打开 out/raw/ 看接口响应内容，再告诉我字段名。")
    else:
        for q, k, v, u in hits_to_report(hits)[:40]:
            print(f"  - [{k}] {v[:120]}")
            if q:
                print(f"      Q: {q[:100]}")


# --------------------------------------------------------------------------
# 浏览器控制台脚本
# --------------------------------------------------------------------------
USERSCRIPT = r"""
/* ============================================================
   Wiseman LMS 答题流量抓取器（DevTools Console / Tampermonkey）
   在已登录的课程页面打开 F12 -> Console，粘贴本段回车；
   然后去做题/切页/刷新题目，再运行 ebDump() 查看命中的"答案"响应。
   ============================================================ */
(function () {
  var KEY = /(answer|correct|solution|right_answer|\bans\b|\bkey\b|explanation|feedback)/i;
  var store = (window.__EB_CAPTURE__ = window.__EB_CAPTURE__ || { items: [], hits: [] });
  var MAXLEN = 3000000;

  function keep(kind, url, body) {
    if (typeof body !== 'string' || !body) return;
    if (body.length > MAXLEN) body = body.slice(0, MAXLEN);
    var item = { kind: kind, url: url, body: body, t: Date.now() };
    store.items.push(item);
    if (KEY.test(body)) {
      store.hits.push(item);
      console.log('%c[HIT] ' + url, 'color:#0c0', body.slice(0, 400));
    }
  }

  if (!window.__EB_FETCH_HOOKED__) {
    window.__EB_FETCH_HOOKED__ = true;
    var _fetch = window.fetch;
    window.fetch = function () {
      var args = arguments;
      return _fetch.apply(this, args).then(function (res) {
        try {
          var u = res.url || (args[0] && args[0].url) || String(args[0]);
          res.clone().text().then(function (t) { keep('fetch', u, t); });
        } catch (e) {}
        return res;
      });
    };
  }

  if (!window.__EB_XHR_HOOKED__) {
    window.__EB_XHR_HOOKED__ = true;
    var XHR = XMLHttpRequest.prototype;
    var _open = XHR.open, _send = XHR.send;
    XHR.open = function (m, u) { this.__eb_url = u; return _open.apply(this, arguments); };
    XHR.send = function () {
      var self = this;
      self.addEventListener('load', function () {
        try { keep('xhr', self.responseURL || self.__eb_url, self.responseText); } catch (e) {}
      });
      return _send.apply(this, arguments);
    };
  }

  window.ebScanDom = function () {
    var out = [];
    document.querySelectorAll('input[type=hidden], [data-answer], [data-correct], [data-correct-answer], [data-solution]').forEach(function (el) {
      out.push({
        tag: el.tagName, id: el.id, name: el.name, value: el.value,
        cls: (el.className || '').toString().slice(0, 80),
        answer: el.getAttribute('data-answer'),
        correct: el.getAttribute('data-correct'),
        solution: el.getAttribute('data-solution')
      });
    });
    console.table(out);
    return out;
  };

  window.ebDump = function () {
    console.log('%c捕获 ' + store.items.length + ' 条响应，命中 ' + store.hits.length + ' 条', 'color:#08f');
    store.hits.forEach(function (h, i) {
      console.log('--- [' + i + '] ' + h.kind + ' ' + h.url);
      console.log(h.body.slice(0, 1500));
    });
    return store.hits;
  };

  window.ebSave = function () {
    var blob = new Blob([JSON.stringify(store, null, 2)], { type: 'application/json' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'eb_capture_' + Date.now() + '.json';
    a.click();
    return a.download;
  };

  console.log('%c[EB] hook 已安装。做几道题后运行 ebDump() 查看命中；ebScanDom() 扫隐藏字段；ebSave() 存 JSON。', 'color:#08f');
})();
"""


def cmd_userscript(_args):
    print(USERSCRIPT)
    return 0


def main():
    ap = argparse.ArgumentParser(description="Wiseman English Builder 题库答案读取工具")
    sub = ap.add_subparsers(dest="cmd")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--out", default="out", help="输出目录 (默认 out)")
    common.add_argument("--user", help="LMS 用户名")
    common.add_argument("--pass", dest="password", help="LMS 密码")
    common.add_argument("--state", default="state.json", help="浏览器/cookie 状态文件")
    common.add_argument("--cdp", help="附着到已登录 Chrome，例如 http://127.0.0.1:9222")
    common.add_argument("--headless", action="store_true", help="无头模式（登录建议不要用）")
    common.add_argument("--http", action="store_true", help="纯 HTTP 模式（不用 Playwright）")
    common.add_argument("--max-lessons", type=int, default=50)
    common.add_argument("--wait", type=int, default=4, help="每页等待秒数")

    sub.add_parser("crawl", parents=[common], help="登录并遍历课程")

    hp = sub.add_parser("har", parents=[common], help="分析 HAR 文件")
    hp.add_argument("har", help="HAR 文件路径")

    sub.add_parser("userscript", help="打印浏览器控制台脚本")

    args = ap.parse_args()
    if args.cmd == "crawl":
        if args.http:
            return crawl_http(args)
        return crawl_browser(args)
    if args.cmd == "har":
        return cmd_har(args)
    if args.cmd == "userscript":
        return cmd_userscript(args)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
