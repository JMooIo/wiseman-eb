#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Wiseman English Builder (EB) 题库答案提取器
============================================
只需要一个已登录的 LMS 会话 cookie（JSESSIONID），全程纯 HTTP，不开浏览器。

用法：
    python eb_answers.py                  # 列出课程
    python eb_answers.py --list           # 同上
    python eb_answers.py --all            # 全部课程 -> answers/
    python eb_answers.py --lesson <id|序号>
    python eb_answers.py --cookie "JSESSIONID=xxxx"   # 指定 cookie

cookie 来源（按优先级）：
    --cookie 参数  >  cookies.json  >  state_full.json
cookies.json 可以是 {"JSESSIONID": "..."}，也可以是 Playwright 的 storage_state。

原理：
  select_lesson 页面拿每节课的 lesson_id
   -> selectLesson.do?id=... 302 到 /lms/scorm/?token=...
   -> /lms/scorm/getLesson.do?token=... 302 到课程目录
   -> assets/config.json -> courseXml(course/course_pc.exml)
   -> XML 里的 correct 属性是 eb2018 算法加密的，seed 在 <course seed="...">，
      用课程 JS 里的 80 字符映射表解密即可得到答案。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import warnings
from urllib.parse import parse_qs, urljoin, urlparse

import requests
import xml.etree.ElementTree as ET
from lxml import html as LH

warnings.filterwarnings("ignore")
try:
    import urllib3
    urllib3.disable_warnings()
except Exception:
    pass

BASE = "https://lms1.wiseman.com.hk"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# 课程 JS（eb2018 解析器）里的 80 字符映射表
MAP = "c3D1RFP9eM[UjINfOZi0Qg+mhkxSJ5p* uX8B}`-rs,LqAH@lnbVT.C{z4YWtGv72^/aw|do_6\\yE~]K"
assert len(MAP) == 80, len(MAP)


class SessionExpired(Exception):
    pass


def decrypt(s: str, seed: int) -> str:
    """eb2018 的 correct 解密。"""
    out = []
    for r, ch in enumerate(s):
        o = ord(ch)
        if o == 32:
            sv = 0
        elif 42 <= o <= 57:
            sv = o - 41
        elif 64 <= o <= 126:
            sv = o - 47
        else:
            sv = -1
        if 0 <= sv <= 79:
            out.append(MAP[(sv + r + seed) % 80])
        else:
            out.append(ch)
    return "".join(out)


def _clean(s: str) -> str:
    return " ".join((s or "").split())


def load_cookies(path: str) -> dict:
    data = json.load(open(path, encoding="utf-8"))
    out = {}
    if isinstance(data, dict) and "cookies" in data:  # playwright storage_state
        for c in data["cookies"]:
            if "lms1.wiseman.com.hk" in (c.get("domain") or ""):
                out[c["name"]] = c["value"]
    elif isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, str):
                out[k] = v
    return out


class EBClient:
    def __init__(self, cookies: dict):
        self.s = requests.Session()
        for k, v in cookies.items():
            self.s.cookies.set(k, v, domain="lms1.wiseman.com.hk")
        self.s.headers.update({
            "User-Agent": UA,
            "Referer": BASE + "/lms/user/secure/course/eb/select_lesson/",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })

    def _get(self, url, **kw):
        kw.setdefault("verify", False)
        kw.setdefault("timeout", 30)
        return self.s.get(url, **kw)

    # ---------- 课程列表 ----------
    def list_lessons(self) -> list:
        r = self._get(BASE + "/lms/user/secure/course/eb/select_lesson/")
        if "session_timeout" in r.url or "Session Timeout" in r.text:
            raise SessionExpired("LMS 会话已过期，请重新登录")
        doc = LH.fromstring(r.text)
        out = []
        for tr in doc.xpath("//table//tbody/tr"):
            links = tr.xpath(".//a[contains(@class,'popup')][@data-id]")
            if not links:
                continue
            a = links[0]
            tds = tr.xpath("./td")
            cell = lambda i: _clean(tds[i].text_content()) if i < len(tds) else ""
            theme = module = ""
            if len(tds) > 2:
                spans = [_clean(x.text_content()) for x in tds[2].xpath("./div[1]/span")]
                spans = [x for x in spans if x and x != "/"]
                if spans:
                    theme = spans[0]
                if len(spans) > 1:
                    module = spans[1]
            out.append({
                "lesson_id": a.get("data-id"),
                "title": _clean(a.text_content()),
                "theme": theme,
                "module": module,
                "release": cell(1),
                "status": cell(3),
                "score": cell(4),
                "expiry": cell(5),
            })
        return out

    # ---------- 课程内容地址 ----------
    def resolve_course(self, lesson_id: str) -> str:
        r = self._get(
            f"{BASE}/lms/user/secure/course/eb/selectLesson.do?id={lesson_id}&from=lesson",
            allow_redirects=False)
        loc = r.headers.get("location") or ""
        if "token=" not in loc:
            raise RuntimeError(f"selectLesson 没有返回 token（status={r.status_code}, loc={loc!r}）")
        token = parse_qs(urlparse(loc).query).get("token", [""])[0]
        r2 = self._get(BASE + "/lms/scorm/getLesson.do?token=" + token, allow_redirects=False)
        loc2 = r2.headers.get("location") or ""
        if not loc2:
            raise RuntimeError(f"getLesson 没有返回课程地址（status={r2.status_code}）")
        base = urljoin(BASE, loc2)
        if not base.endswith("/"):
            base += "/"
        return base

    def fetch_course(self, base: str):
        r = self._get(urljoin(base, "assets/config.json"))
        try:
            cfg = r.json()
        except Exception:
            cfg = {}
        xml_rel = cfg.get("courseXml") or "course/course_pc.exml"
        rx = self._get(urljoin(base, xml_rel))
        ctype = (rx.headers.get("content-type") or "").lower()
        if "html" in ctype or rx.content.lstrip()[:15].lower().startswith(b"<!doctype"):
            raise RuntimeError("该课程是 Extended Speaking（Voice 口语）课程，课程包里没有 course_pc.exml 题库，本工具不解析（这类课需自己录音作答）")
        # 课程 XML 不一定在头里声明 charset，这里统一按 UTF-8 解码，避免中文/特殊符号乱码
        return cfg, rx.content.decode("utf-8", errors="replace")

    def get_lesson(self, lesson_id: str) -> dict:
        base = self.resolve_course(lesson_id)
        cfg, xml_text = self.fetch_course(base)
        parsed = extract_questions(xml_text)
        parsed["course_base"] = base
        parsed["config"] = cfg
        return parsed


# ---------- 课程 XML -> 答案 ----------
def extract_questions(xml_text: str) -> dict:
    root = ET.fromstring(xml_text)
    try:
        seed = int(root.get("seed") or 0)
    except ValueError:
        seed = 0
    result = {
        "title": root.get("title"),
        "level": root.get("level"),
        "type": root.get("type"),
        "seed": seed,
        "groups": [],
    }
    for g in root.findall("group"):
        gd = {
            "name": g.get("name"),
            "score": g.get("score"),
            "description": g.get("description"),
            "parts": [],
        }
        for p in g.findall("part"):
            pd = {"name": p.get("name"), "questions": []}
            for q in p.findall("question"):
                qtype = q.get("type")
                qd = {"type": qtype, "text": _clean(q.get("text"))}
                opts = [_clean(a.get("text")) for a in q.findall("answer")]
                if opts:
                    qd["options"] = opts

                # smc / mcm 的 correct 在 question 上，值是 1-based 的序号串
                if q.get("correct") is not None:
                    dec = decrypt(q.get("correct"), seed)
                    qd["correct_raw"] = q.get("correct")
                    qd["correct_decoded"] = dec
                    if qtype in ("smc", "mcm", "mcq", "multi") and opts:
                        picks = []
                        for n in re.findall(r"\d+", dec):
                            i = int(n)
                            picks.append({"index": i, "text": opts[i - 1] if 1 <= i <= len(opts) else "?"})
                        qd["answers"] = picks

                # fillin 的每个 <set> 是一条句子，<text correct=...> 是空
                sets = q.findall("set")
                if sets:
                    sl = []
                    for st in sets:
                        template = ""
                        blanks = []
                        for t in st.findall("text"):
                            if t.get("correct") is not None:
                                dec = decrypt(t.get("correct"), seed)
                                alts = [x for x in dec.split("/") if x]
                                blanks.append({
                                    "answer": dec,
                                    "alternatives": alts,
                                    "selection": t.get("selection"),
                                })
                                template += "[[" + dec + "]]"
                            else:
                                template += t.get("text") or ""
                        sl.append({
                            "template": _clean(template),
                            "blanks": blanks,
                        })
                    qd["sets"] = sl

                # 兜底：<answer correct=...> 之类的嵌套写法
                extra = []
                for el in q.iter():
                    if el is q:
                        continue
                    if el.get("correct") is not None and el.tag != "text":
                        extra.append({
                            "tag": el.tag,
                            "text": _clean(el.get("text") or el.text or ""),
                            "decoded": decrypt(el.get("correct"), seed),
                        })
                if extra:
                    qd["nested_answers"] = extra

                exp = q.find("explanation")
                if exp is not None and exp.get("text"):
                    qd["explanation"] = _clean(exp.get("text"))
                pd["questions"].append(qd)
            gd["parts"].append(pd)
        result["groups"].append(gd)
    return result


# ---------- 输出 ----------
def format_lesson(meta: dict, data: dict) -> str:
    L = []
    L.append("=" * 78)
    L.append(f"{meta.get('title')}   (lesson_id={meta.get('lesson_id')})")
    L.append(f"主题: {meta.get('theme')} / {meta.get('module')}   状态: {meta.get('status')}   "
             f"发布日期: {meta.get('release')}   截止: {meta.get('expiry')}")
    L.append("=" * 78)
    for g in data.get("groups", []):
        L.append("")
        L.append(f"## {g.get('name')}   (满分 {g.get('score')}%)   {g.get('description') or ''}")
        for p in g.get("parts", []):
            qs = p.get("questions", [])
            if not qs:
                continue
            L.append(f"### {p.get('name')}")
            for i, q in enumerate(qs, 1):
                t = q.get("type")
                L.append(f"  [{i}] ({t}) {q.get('text') or '(无题干)'}")
                if t in ("picture", "polling"):
                    L.append("       （非题目）")
                    continue
                if q.get("options"):
                    for j, o in enumerate(q["options"], 1):
                        L.append(f"       {j}. {o}")
                    for a in q.get("answers", []):
                        L.append(f"       ✔ 答案: {a['index']}. {a['text']}")
                    if not q.get("answers"):
                        L.append(f"       ✔ 答案(解码): {q.get('correct_decoded')}")
                for s in q.get("sets", []):
                    L.append(f"       {s['template']}")
                if q.get("nested_answers"):
                    for x in q["nested_answers"]:
                        L.append(f"       ✔ {x['tag']}: {x['text']} -> {x['decoded']}")
                if q.get("explanation"):
                    L.append(f"       💡 {q['explanation']}")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Wiseman EB 题库答案提取器")
    ap.add_argument("--list", action="store_true", help="只列课程")
    ap.add_argument("--all", action="store_true", help="跑全部课程")
    ap.add_argument("--lesson", help="lesson_id 或在列表中的序号(1-based)")
    ap.add_argument("--cookie", help="JSESSIONID=xxxx")
    ap.add_argument("--cookie-file", help="cookies.json / state_full.json")
    ap.add_argument("--out", default="answers", help="输出目录")
    ap.add_argument("--sleep", type=float, default=0.4)
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))
    cookies = {}
    if args.cookie:
        k, _, v = args.cookie.partition("=")
        cookies[k.strip()] = v.strip()
    else:
        for cand in ([args.cookie_file] if args.cookie_file else []) + \
                    [os.path.join(here, "cookies.json"), os.path.join(here, "state_full.json")]:
            if cand and os.path.exists(cand):
                cookies = load_cookies(cand)
                if cookies:
                    break
    if not cookies.get("JSESSIONID"):
        print("没有找到 JSESSIONID：用 --cookie 或把 cookie 放进 cookies.json")
        sys.exit(1)

    cli = EBClient(cookies)
    try:
        lessons = cli.list_lessons()
    except SessionExpired as e:
        print(str(e))
        sys.exit(2)

    print(f"共 {len(lessons)} 节课")
    if args.list or (not args.all and not args.lesson):
        for i, x in enumerate(lessons, 1):
            print(f"{i:3d}. [{x['status']:<10}] {x['title']}  ({x['theme']} / {x['module']})  id={x['lesson_id']}")
        return

    os.makedirs(os.path.join(here, args.out), exist_ok=True)
    todo = []
    if args.lesson:
        if args.lesson.isdigit():
            idx = int(args.lesson)
            if not (1 <= idx <= len(lessons)):
                print("序号超出范围")
                sys.exit(1)
            todo = [lessons[idx - 1]]
        else:
            todo = [x for x in lessons if x["lesson_id"] == args.lesson] or \
                   [{"lesson_id": args.lesson, "title": args.lesson, "theme": "", "module": "",
                     "status": "", "score": "", "release": "", "expiry": ""}]
    if args.all:
        todo = lessons

    index = []
    for x in todo:
        lid = x["lesson_id"]
        print(f"-> {x['title']}  ({lid}) ...", flush=True)
        try:
            data = cli.get_lesson(lid)
        except Exception as e:
            print("  失败:", e)
            index.append({"lesson_id": lid, "title": x["title"], "error": str(e)})
            continue
        json.dump({"meta": x, "data": data},
                  open(os.path.join(here, args.out, lid + ".json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        txt = format_lesson(x, data)
        open(os.path.join(here, args.out, lid + ".txt"), "w", encoding="utf-8").write(txt)
        # 控制台只打摘要
        counts = []
        for g in data["groups"]:
            for p in g["parts"]:
                counts.append(len(p["questions"]))
        print(f"   OK  {sum(counts)} 题  -> answers/{lid}.txt")
        index.append({"lesson_id": lid, "title": x["title"], "theme": x["theme"],
                      "module": x["module"], "questions": sum(counts)})
        time.sleep(args.sleep)

    if args.all or len(todo) > 1:
        json.dump(index, open(os.path.join(here, args.out, "index.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
