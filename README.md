# Wiseman English Builder（LMS）题库答案读取工具

目标：`https://lms1.wiseman.com.hk/lms/user/secure/course/eb/select_lesson/`

**结论：题库答案可以直接从课程资源里解出来。** 课程内容是一份 SCORM 课程包，题目和正确答案都在
`course/course_pc.exml` 里，只是 `correct` 属性用课程自带的 `eb2018` 算法加密（seed 在
`<course seed="...">`，映射表是课程 JS 里的 80 字符表）。脚本把这些全自动化了，纯 HTTP，不开浏览器。

## 快速开始

```powershell
cd D:\AI\HACKING\wiseman_eb

# 1. 列出所有课程（并刷新列表）
python eb_answers.py --list

# 2. 抓全部课程的题目 + 答案 -> answers/
python eb_answers.py --all

# 3. 重新生成离线 HTML 查看器（可搜索、显示解析）
python build_viewer.py

# 4. 打开 answers_viewer.html（双击即可，不需要联网/服务器）
```

单节课：

```powershell
python eb_answers.py --lesson 4ec3ecb6dcaa4cc3a63de501d8e79b5c   # 按 lesson_id
python eb_answers.py --lesson 2                                # 或按列表里的序号
```

## 输出

| 路径 | 内容 |
|---|---|
| `answers/<lesson_id>.txt` | 人可读版本：分组（Easy/Challenging）、题目、选项、✔答案、解析 |
| `answers/<lesson_id>.json` | 结构化数据（含每个空的接受答案 `alternatives`） |
| `answers/index.json` | 所有课程的索引（标题、主题、状态、题数） |
| `answers_viewer.html` | 离线查看器（单文件，内嵌全部数据，可搜索） |

当前已抓取 **28 节课**（Breaking the Stigma / The Perfection Paradox / Beyond Rescue /
A Phenomenal Era – Taylor Swift / Love vs. Attraction / Can AI 'Rot Your Brain'? 等），
题型包括 smc（单选，带选项序号 + 文本）、fillin（填空，`[[填空]]` 模板 + 多个可接受答案）、T/F/NG。

## 认证 / cookie

脚本只需要已登录 LMS 的 `JSESSIONID`，按优先级读取：

1. `--cookie "JSESSIONID=xxxx"`
2. `cookies.json`（`{"JSESSIONID":"..."}` 或 Playwright storage_state 格式）
3. `state_full.json`（Playwright storage_state，默认）

会话过期会报 `LMS 会话已过期，请重新登录`：重新在浏览器登录后更新 `state_full.json`
或直接传 `--cookie`。

## 原理（三步）

1. `select_lesson` 页面拿到每节课的 `data-id`（lesson_id）。
2. `GET /lms/user/secure/course/eb/selectLesson.do?id=<id>&from=lesson` → 302 到 `getLesson.do?token=...`
   → 302 到课程目录（如 `/lms/course/eb/lessons/<module>/<lesson>/`）。
3. 读 `assets/config.json` 取 `courseXml`（默认 `course/course_pc.exml`），解析题目；
   `correct` 用 `decrypt(s, seed)` 解密：

```python
MAP = "c3D1RFP9eM[UjINfOZi0Qg+mhkxSJ5p* uX8B}`-rs,LqAH@lnbVT.C{z4YWtGv72^/aw|do_6\\yE~]K"  # 80 个字符

def decrypt(s, seed):
    out = []
    for r, ch in enumerate(s):
        o = ord(ch)
        if o == 32: sv = 0
        elif 42 <= o <= 57: sv = o - 41
        elif 64 <= o <= 126: sv = o - 47
        else: sv = -1
        out.append(MAP[(sv + r + seed) % 80] if 0 <= sv <= 79 else ch)
    return "".join(out)
```

## 已知限制

- **Extended Speaking（Hot Issues voice）13 节课**没有解析：它们是另一套 Angular「Voice」应用，
  内容不在 exml 里而是走语音会话（WebSocket）评分，没有静态可读的答案字符串。
- 单选题的 `correct` 是**选项在解码后的序号**（1-based）；脚本已换算成选项文本，直接照抄答案即可。
- 填空题标了 `[[答案]]`，有多个可接受答案的用 `/` 分隔；`alternatives` 字段里是合法变体。
- 正常课程共 41 节，其中 28 节为普通文字/听力/写作课（已全部提取），13 节为上述语音课。
