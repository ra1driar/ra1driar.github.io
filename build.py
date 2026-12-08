#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 posts/*.md 构建成 docs/ 下的静态站点。

只依赖 Python 3 标准库，不需要 pip / npm / pandoc。
用法：python3 build.py
"""

import configparser
import html
import re
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
POSTS = ROOT / "posts"
STATIC = ROOT / "static"
OUT = ROOT / "docs"


def load_site_config():
    """站点信息放在 site.ini，不写死在代码里。"""
    parser = configparser.ConfigParser()
    parser.read(ROOT / "site.ini", encoding="utf-8")

    def get(key, default=""):
        return parser.get("site", key, fallback=default).strip()

    return {
        "title": get("title", "我的站点"),
        "description": get("description", ""),
        "author": get("author", ""),
        "domain": get("domain", ""),
        "url": get("url", ""),
        "credit": get("credit", ""),
    }


SITE = load_site_config()
SITE_TITLE = SITE["title"]
SITE_DESC = SITE["description"]
AUTHOR = SITE["author"]
SITE_URL = SITE["url"]  # 填上 GitHub Pages 地址后 RSS 里才是绝对链接

TEMPLATE = (ROOT / "template.html").read_text(encoding="utf-8")

COLUMNS_FILE = ROOT / "columns.ini"


def load_columns():
    """专栏定义。文件里的顺序就是导航顺序。"""
    parser = configparser.ConfigParser()
    parser.read(COLUMNS_FILE, encoding="utf-8")
    columns = []
    for key in parser.sections():
        columns.append({
            "key": key,
            "name": parser.get(key, "name", fallback=key).strip(),
            "description": parser.get(key, "description", fallback="").strip(),
        })
    return columns


COLUMNS = load_columns()
COLUMN_COUNTS = {}


def default_column():
    for c in COLUMNS:
        if c["key"] == "essay":
            return c
    return COLUMNS[0] if COLUMNS else None


def find_column(value):
    """front matter 里写中文名或 key 都能匹配。"""
    wanted = (value or "").strip().lower()
    if not wanted:
        return None
    for column in COLUMNS:
        if wanted in (column["key"].lower(), column["name"].lower()):
            return column
    return None


def nav_html(root, active=""):
    links = []
    for c in COLUMNS:
        cls = "theme-%s" % c["key"]
        if c["key"] == active:
            cls += " active"
        count = COLUMN_COUNTS.get(c["key"], 0)
        links.append('<a class="%s" href="%scolumns/%s.html">%s'
                     '<span class="nav-count">%d</span></a>'
                     % (cls, root, c["key"], html.escape(c["name"]), count))
    return "".join(links)


# ---------- Markdown ----------

def _link(text, url):
    if url.lower().startswith(("javascript:", "data:")):
        return text
    return '<a href="%s">%s</a>' % (url, text)


def inline(text):
    """处理行内语法。传入的 text 必须已经过 html.escape。"""
    codes = []

    def stash(m):
        codes.append(m.group(1))
        return "\x00%d\x00" % (len(codes) - 1)

    text = re.sub(r"`([^`]+)`", stash, text)
    text = re.sub(
        r"!\[([^\]]*)\]\(([^)\s]+)\)",
        lambda m: '<img src="%s" alt="%s" loading="lazy">' % (m.group(2), m.group(1)),
        text,
    )
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)",
                  lambda m: _link(m.group(1), m.group(2)), text)
    # 尖括号自动链接：<https://example.com>
    text = re.sub(r"&lt;((?:https?|mailto):[^\s]+?)&gt;",
                  lambda m: '<a href="%s">%s</a>' % (m.group(1), m.group(1)), text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\w)__([^_]+)__(?!\w)", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^\s*](?:[^*\n]*[^\s*])?)\*(?!\*)",
                  r"<em>\1</em>", text)
    text = re.sub(r"~~([^~]+)~~", r"<del>\1</del>", text)
    text = re.sub("\x00([0-9]+)\x00",
                  lambda m: "<code>%s</code>" % codes[int(m.group(1))], text)
    return text


LIST_RE = re.compile(r"^([-*+]|\d+\.)\s+(.*)$")
ITEM_RE = re.compile(r"^(\s*)([-*+]|\d+\.)\s+(.*)$")
HEAD_RE = re.compile(r"^(#{1,6})\s+(.*)$")
HR_RE = re.compile(r"^(-{3,}|\*{3,}|_{3,})$")
TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$")
RAW_RE = re.compile(r"^</?[a-zA-Z][a-zA-Z0-9-]*(\s[^>]*)?/?>\s*$|^<!--")


def _is_block_start(s):
    return bool(
        HEAD_RE.match(s)
        or LIST_RE.match(s)
        or HR_RE.match(s)
        or s.startswith((">", "```", "|"))
        or RAW_RE.match(s)
    )


def render_list(items):
    """items: [(缩进, 是否有序, 文本), ...]，按缩进还原嵌套。"""
    out, stack = [], []
    for indent, ordered, text in items:
        tag = "ol" if ordered else "ul"
        if not stack:
            out.append("<%s>" % tag)
            stack.append((indent, tag))
        elif indent > stack[-1][0]:
            out.append("<%s>" % tag)
            stack.append((indent, tag))
        else:
            out.append("</li>")
            while len(stack) > 1 and indent < stack[-1][0]:
                out.append("</%s>" % stack.pop()[1])
                out.append("</li>")
        out.append("<li>%s" % inline(html.escape(text)))

    while stack:
        out.append("</li>")
        out.append("</%s>" % stack.pop()[1])
    return "".join(out)


def render_text(text):
    """纯文本模式：原样输出，保留空格、缩进和换行。"""
    body = text.replace("\r\n", "\n").replace("\r", "\n")
    return '<div class="plaintext">%s</div>' % html.escape(body.strip("\n"))


def render_markdown(text):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out = []
    i, n = 0, len(lines)

    while i < n:
        s = lines[i].strip()
        if not s:
            i += 1
            continue

        # 围栏代码块
        if s.startswith("```"):
            lang = s[3:].strip()
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1  # 跳过结束围栏
            cls = ' class="language-%s"' % html.escape(lang) if lang else ""
            out.append("<pre><code%s>%s</code></pre>"
                       % (cls, html.escape("\n".join(buf))))

        # 原始 HTML 块：从标签行开始，到空行为止，原样输出
        elif RAW_RE.match(s):
            buf = []
            while i < n and lines[i].strip():
                buf.append(lines[i])
                i += 1
            out.append("\n".join(buf))

        # 标题
        elif HEAD_RE.match(s):
            level = len(HEAD_RE.match(s).group(1))
            out.append("<h%d>%s</h%d>"
                       % (level, inline(html.escape(HEAD_RE.match(s).group(2).strip())), level))
            i += 1

        # 分隔线
        elif HR_RE.match(s):
            out.append("<hr>")
            i += 1

        # 引用
        elif s.startswith(">"):
            buf = []
            while i < n and lines[i].strip().startswith(">"):
                buf.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote>%s</blockquote>"
                       % render_markdown("\n".join(buf)))

        # 表格
        elif ("|" in s
              and i + 1 < n
              and TABLE_SEP_RE.match(lines[i + 1].strip())):
            header = [c.strip() for c in s.strip("|").split("|")]
            i += 2
            rows = []
            while i < n and lines[i].strip() and "|" in lines[i]:
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            thead = "".join("<th>%s</th>" % inline(html.escape(c)) for c in header)
            tbody = "".join(
                "<tr>%s</tr>" % "".join("<td>%s</td>" % inline(html.escape(c)) for c in r)
                for r in rows
            )
            out.append("<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>"
                       % (thead, tbody))

        # 列表（按缩进支持嵌套）
        elif LIST_RE.match(s):
            items = []
            while i < n:
                m = ITEM_RE.match(lines[i])
                if not m:
                    break
                items.append((len(m.group(1)), m.group(2).endswith("."), m.group(3)))
                i += 1
            out.append(render_list(items))

        # 段落：单个换行保留为 <br>，方便中文排版
        else:
            buf = []
            while i < n:
                s2 = lines[i].strip()
                if not s2 or _is_block_start(s2):
                    break
                buf.append(html.escape(s2))
                i += 1
            para = inline("\n".join(buf)).replace("\n", "<br>")
            out.append("<p>%s</p>" % para)

    return "\n".join(out)


# ---------- 页面 ----------

def parse_front_matter(text):
    meta = {}
    if text.startswith("---"):
        lines = text.split("\n")
        if lines[0].strip() == "---":
            for idx in range(1, len(lines)):
                if lines[idx].strip() == "---":
                    for line in lines[1:idx]:
                        if ":" in line:
                            k, v = line.split(":", 1)
                            meta[k.strip()] = v.strip().strip('"').strip("'")
                    return meta, "\n".join(lines[idx + 1:])
    return meta, text


COLOR_VAR = {"essay": "essay", "reading": "reading",
             "topic-discuss": "topic", "excerpt": "excerpt"}


def accent_html(keys):
    """顶部色块：每个 key 一段，按顺序排列。"""
    keys = [k for k in keys if k]
    if not keys:
        keys = ["essay", "topic", "reading"]
    return '<span class="site-accent">%s</span>' % "".join(
        '<i style="background: var(--c-%s)"></i>' % k for k in keys)


MOOD_LABELS = ["很不开心", "不开心", "一般", "开心", "很开心"]
MOOD_VALUES = [-80, -40, 0, 40, 80]

MOOD_FACES = [
    # 很不开心
    '<circle cx="12" cy="12" r="9"/><path d="M8 9.8l2 1.5"/><path d="M16 9.8l-2 1.5"/>'
    '<path d="M7.6 16.4c1.6-2.4 7.2-2.4 8.8 0"/>',
    # 不开心
    '<circle cx="12" cy="12" r="9"/><circle cx="9" cy="10" r="1" fill="currentColor" stroke="none"/>'
    '<circle cx="15" cy="10" r="1" fill="currentColor" stroke="none"/>'
    '<path d="M8.6 15.6c1.2-1.4 5.6-1.4 6.8 0"/>',
    # 一般
    '<circle cx="12" cy="12" r="9"/><circle cx="9" cy="10" r="1" fill="currentColor" stroke="none"/>'
    '<circle cx="15" cy="10" r="1" fill="currentColor" stroke="none"/>'
    '<path d="M8.8 14.8h6.4"/>',
    # 开心
    '<circle cx="12" cy="12" r="9"/><circle cx="9" cy="10" r="1" fill="currentColor" stroke="none"/>'
    '<circle cx="15" cy="10" r="1" fill="currentColor" stroke="none"/>'
    '<path d="M8 13.6c1.3 2.1 6.7 2.1 8 0"/>',
    # 很开心
    '<circle cx="12" cy="12" r="9"/><path d="M7.7 10.4q1.7-1.7 3.4 0"/>'
    '<path d="M12.9 10.4q1.7-1.7 3.4 0"/>'
    '<path d="M7.6 12.9c1.6 3.2 7.2 3.2 8.8 0"/>'
    '<circle cx="6.9" cy="13.3" r="1.3" fill="currentColor" opacity="0.22" stroke="none"/>'
    '<circle cx="17.1" cy="13.3" r="1.3" fill="currentColor" opacity="0.22" stroke="none"/>',
]


def parse_mood(value):
    """五档心情：返回 0~4。兼容旧的 -100~100 数字。"""
    text = str(value or "").strip()
    if not text:
        return 2
    if text in MOOD_LABELS:
        return MOOD_LABELS.index(text)
    try:
        number = int(text)
    except ValueError:
        return 2
    if number < -60:
        return 0
    if number < -20:
        return 1
    if number < 20:
        return 2
    if number < 60:
        return 3
    return 4


def mood_face(level):
    return ('<svg class="mood-face" viewBox="0 0 24 24" width="20" height="20" '
            'fill="none" stroke="currentColor" stroke-width="1.6" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">%s</svg>'
            % MOOD_FACES[level])


def mood_chart(posts, counts):
    """首页顶部：横轴时间、纵轴心情的心电图，右侧五档计数与虚线对齐。"""
    if not posts:
        return ""

    width, mid, amp, height = 1000.0, 40.0, 34.0, 80.0
    n = len(posts)
    points = []
    for i, p in enumerate(posts):
        x = width / 2 if n == 1 else width * i / (n - 1)
        y = mid - MOOD_VALUES[p["mood"]] / 100.0 * amp
        color = COLOR_VAR.get(p["column"]["key"], "essay") if p["column"] else "essay"
        points.append((x, y, color))

    out = ['<div class="mood-flex">', '<div class="mood-plot">',
           '<div class="mood-chart-area">',
           '<svg class="mood-chart" viewBox="0 0 1000 80" '
           'preserveAspectRatio="none" role="img" aria-label="心情曲线">']

    for value in MOOD_VALUES:
        y = mid - value / 100.0 * amp
        out.append('<line x1="0" y1="%.1f" x2="1000" y2="%.1f" stroke-width="1" '
                   'stroke-dasharray="4 5" vector-effect="non-scaling-stroke" '
                   'style="stroke: var(--line)" opacity="0.85"/>' % (y, y))

    base = 40.0
    for i in range(n):
        x, y, color = points[i]
        left = 0.0 if i == 0 else (points[i - 1][0] + x) / 2.0
        right = width if i == n - 1 else (x + points[i + 1][0]) / 2.0
        y_left = y if i == 0 else (points[i - 1][1] + y) / 2.0
        y_right = y if i == n - 1 else (y + points[i + 1][1]) / 2.0

        out.append('<polygon points="%.1f,%.1f %.1f,%.1f %.1f,%.1f %.1f,%.1f %.1f,%.1f" '
                   'style="fill: var(--c-%s); opacity: 0.16"/>'
                   % (left, base, left, y_left, x, y, right, y_right, right, base, color))
        out.append('<polyline points="%.1f,%.1f %.1f,%.1f %.1f,%.1f" fill="none" '
                   'stroke-width="1.8" vector-effect="non-scaling-stroke" '
                   'stroke-linecap="round" stroke-linejoin="round" '
                   'style="stroke: var(--c-%s)"/>'
                   % (left, y_left, x, y, right, y_right, color))

    out.append("</svg>")

    for i, p in enumerate(posts):
        x_pct = 50.0 if n == 1 else 100.0 * i / (n - 1)
        y_pct = points[i][1] / height * 100.0
        out.append('<span class="mood-dot" tabindex="0" '
                   'style="left:%.2f%%;top:%.2f%%;--dot:var(--c-%s)" '
                   'data-title="%s" aria-label="%s"></span>'
                   % (x_pct, y_pct, points[i][2],
                      html.escape(p["title"], quote=True),
                      html.escape(p["title"], quote=True)))

    out.append("</div>")  # chart-area

    stats = ['<div class="mood-stats">']
    for level in range(len(MOOD_LABELS) - 1, -1, -1):
        top = (mid - MOOD_VALUES[level] / 100.0 * amp) / height * 100.0
        stats.append('<button type="button" class="mood-stat" data-mood="%d" '
                     'style="top:%.2f%%" aria-pressed="false">%s%s<b>%d</b></button>'
                     % (level, top, mood_face(level), MOOD_LABELS[level], counts[level]))
    stats.append("</div></div></div>")  # mood-stats, mood-plot, mood-flex
    out.append("".join(stats))
    return "".join(out)


def colorize(text):
    """给标题里的关键词上专栏色。"""
    out = html.escape(text)
    for word, cls in (("内心", "c-essay"), ("真理", "c-topic"), ("幸福", "c-reading")):
        out = out.replace(word, '<span class="%s">%s</span>' % (cls, word))
    return out


def page(body, page_title, description, root, theme="", accent=None,
         head_extra="", body_extra=""):
    body_class = ' class="theme-%s"' % theme if theme else ""
    if accent is None:
        accent = accent_html([])
    return (TEMPLATE
            .replace("{{body}}", body)
            .replace("{{body_class}}", body_class)
            .replace("{{accent}}", accent)
            .replace("{{page_title}}", html.escape(page_title))
            .replace("{{description}}", html.escape(description))
            .replace("{{site_title}}", html.escape(SITE_TITLE))
            .replace("{{site_title_html}}", html.escape(SITE_TITLE))
            .replace("{{author}}", html.escape(AUTHOR))
            .replace("{{nav}}", nav_html(root, theme))
            .replace("{{year}}", str(datetime.now().year))
            .replace("{{head_extra}}", head_extra)
            .replace("{{body_extra}}", body_extra)
            .replace("{{root}}", root))


def prefix_urls(fragment, prefix):
    """文章页在 /posts/ 下，把相对链接补成相对站点根。"""
    return re.sub(
        r'(src|href)="(?!https?:|#|mailto:|/)([^"]*)"',
        lambda m: '%s="%s%s"' % (m.group(1), prefix, m.group(2)),
        fragment,
    )


WEEKDAYS = "一二三四五六日"


def post_list_html(posts, prefix="", show_column=False):
    if not posts:
        return '<p class="empty">还没有文章。</p>'
    items = []
    for p in posts:
        weekday = "周" + WEEKDAYS[p["date"].weekday()]
        stamp = p["date_str"] + " " + weekday + (" " + p["time"] if p["time"] else "")
        dt = p["date_str"] + ("T" + p["time"] if p["time"] else "")
        meta = '<time datetime="%s">%s</time>' % (dt, stamp)
        if p["pinned"]:
            meta += '<span class="badge badge-pin">置顶</span>'
        if p["draft"]:
            meta += '<span class="badge badge-draft">草稿</span>'
        if p["aigc"]:
            meta += '<span class="badge badge-aigc">AIGC</span>'
        if show_column and p["column"]:
            meta += '<span class="post-column theme-%s">%s</span>' % (
            p["column"]["key"], html.escape(p["column"]["name"]))
        folder = p["column"]["key"] if p["column"] else "posts"
        if p["is_excerpt"]:
            inner = ('<span class="excerpt-quote">%s</span>'
                     % html.escape(p["quote"]).replace("\n", "<br>"))
            if p["source"]:
                inner += ('<span class="list-source">—— %s</span>'
                          % html.escape(p["source"]))
        else:
            plain = re.sub(r"\s+", " ", p["quote"]).strip()
            preview = plain[:20] + ("…" if len(plain) > 20 else "")
            inner = ('<span class="post-title">%s</span>'
                     '<span class="post-preview">%s</span>'
                     % (html.escape(p["title"]), html.escape(preview)))

        items.append(
            '<li data-mood="%s" data-column="%s" class="theme-%s"%s>'
            '<a class="post-link" href="%s%s/%s.html">'
            '<span class="post-meta">%s</span>%s</a></li>'
            % ("" if p["is_excerpt"] else str(p["mood"]),
               p["column"]["key"] if p["column"] else "essay",
               p["column"]["key"] if p["column"] else "essay",
               ' data-excerpt="1" style="display:none"' if p["is_excerpt"] else "",
               prefix, folder, p["slug"], meta, inner)
        )
    return '<ul class="post-list">\n%s\n</ul>' % "\n".join(items)


def load_posts():
    posts = []
    for path in sorted(POSTS.glob("*.md")):
        meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
        stem = path.stem
        m = re.match(r"^(\d{4}-\d{2}-\d{2})-(.+)$", stem)
        if m:
            date_str, slug = m.group(1), m.group(2)
        else:
            date_str, slug = meta.get("date", ""), stem

        date_str = meta.get("date") or date_str
        try:
            date = datetime.strptime(date_str, "%Y-%m-%d")
        except ValueError:
            raise SystemExit("文章日期格式不对（应为 YYYY-MM-DD）：%s" % path)

        mood = parse_mood(meta.get("mood", ""))

        raw_body = body
        comment = ""
        if "\n::comment::\n" in raw_body:
            raw_body, comment = raw_body.split("\n::comment::\n", 1)
            comment = comment.strip()

        md = meta.get("markdown", "").lower() in ("true", "yes", "1")
        if md:
            rendered = '<div class="markdown-body">%s</div>' % render_markdown(raw_body)
        else:
            rendered = render_text(raw_body)
        column = find_column(meta.get("column", "")) or default_column()
        if meta.get("column") and not column:
            print("警告：%s 的 column「%s」不在 columns.ini 里，按未分类处理"
                  % (path.name, meta.get("column")))
        title = meta.get("title") or slug
        source = meta.get("source", "").strip()
        if column and column["key"] == "excerpt":
            first = (raw_body.strip().split("\n") or [""])[0].strip()
            title = meta.get("title") or (first[:24] + ("…" if len(first) > 24 else ""))

        posts.append({
            "path": path,
            "title": title,
            "date": date,
            "date_str": date.strftime("%Y-%m-%d"),
            "time": meta.get("time", "").strip(),
            "source": source,
            "slug": slug,
            "body": rendered,
            "quote": raw_body.strip(),
            "comment": comment,
            "markdown": md,
            "video": meta.get("video", ""),
            "poster": meta.get("poster", ""),
            "column": column,
            "is_excerpt": bool(column and column["key"] == "excerpt"),
            "mood": mood,
            "pinned": meta.get("pinned", "").lower() in ("true", "yes", "1"),
            "draft": meta.get("draft", "").lower() in ("true", "yes", "1"),
            "aigc": meta.get("aigc", "").lower() in ("true", "yes", "1"),
        })

    posts.sort(key=lambda p: (p["date"], p["time"].rjust(5, "0"), p["title"]), reverse=True)
    return posts


def build():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    if STATIC.exists():
        shutil.copytree(STATIC, OUT, dirs_exist_ok=True)

    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    (OUT / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    if SITE["domain"]:
        (OUT / "CNAME").write_text(SITE["domain"] + "\n", encoding="utf-8")

    posts = load_posts()

    COLUMN_COUNTS.clear()
    for c in COLUMNS:
        COLUMN_COUNTS[c["key"]] = 0
    for p in posts:
        if p["column"]:
            COLUMN_COUNTS[p["column"]["key"]] = COLUMN_COUNTS.get(
                p["column"]["key"], 0) + 1

    # 文章页：有专栏的放 /<column key>/ 下，没有的放 /posts/
    folders = sorted({p["column"]["key"] if p["column"] else "posts" for p in posts})
    for folder in folders:
        (OUT / folder).mkdir()
    for p in posts:
        stamp = p["date_str"] + " " + "周" + WEEKDAYS[p["date"].weekday()] + (
            " " + p["time"] if p["time"] else "")
        dt = p["date_str"] + ("T" + p["time"] if p["time"] else "")
        meta = '<time datetime="%s">%s</time>' % (dt, stamp)
        if not p["is_excerpt"]:
            label = MOOD_LABELS[p["mood"]]
            meta += ' <span class="mood">%s%s</span>' % (mood_face(p["mood"]), label)
        if p["draft"]:
            meta += '<span class="badge badge-draft">草稿</span>'
        if p["aigc"]:
            meta += '<span class="badge badge-aigc">AIGC</span>'
        if p["column"]:
            meta += ' · <a href="../columns/%s.html">%s</a>' % (
                p["column"]["key"], html.escape(p["column"]["name"]))
        parts = ["<article>"]
        if not (p["column"] and p["column"]["key"] == "excerpt"):
            parts.append("<h1>%s</h1>" % html.escape(p["title"]))
        parts.append('<p class="meta">%s</p>' % meta)
        if p["video"]:
            poster = ' poster="%s%s"' % ("../", p["poster"]) if p["poster"] else ""
            parts.append('<figure class="video"><video controls preload="metadata" '
                         'playsinline src="../%s"%s></video></figure>'
                         % (p["video"], poster))
        parts.append(prefix_urls(p["body"], "../"))
        if p["source"]:
            parts.append('<p class="excerpt-source">—— %s</p>' % html.escape(p["source"]))
        if p["comment"]:
            parts.append('<div class="excerpt-comment">'
                         '<span class="excerpt-comment-label">评论</span>'
                         '<div class="excerpt-comment-body">%s</div></div>'
                         % html.escape(p["comment"]).replace("\n", "<br>"))
        parts.append("</article>")

        title = "%s · %s" % (p["title"], SITE_TITLE)
        theme_key = COLOR_VAR.get(p["column"]["key"], "") if p["column"] else ""
        head_extra = ""
        body_extra = ""
        if p["markdown"] and "$" in p["quote"]:
            head_extra = ('<link rel="stylesheet" href="../katex/katex.min.css">')
            body_extra = ('<script defer src="../katex/katex.min.js"></script>'
                          '<script defer src="../katex/contrib/auto-render.min.js"></script>'
                          '<script>(function(){function run(){'
                          'var el=document.querySelector(".markdown-body");'
                          'if(!el||!window.renderMathInElement)return;'
                          'renderMathInElement(el,{delimiters:['
                          '{left:"$$",right:"$$",display:true},'
                          '{left:"\\[",right:"\\]",display:true},'
                          '{left:"$",right:"$",display:false},'
                          '{left:"\\(",right:"\\)",display:false}],'
                          'throwOnError:false});}'
                          'if(document.readyState==="loading")'
                          'document.addEventListener("DOMContentLoaded",run);'
                          'else run();'
                          'window.addEventListener("load",run);})();</script>')

        page_html = page("\n".join(parts), title, SITE_DESC, "../",
                         p["column"]["key"] if p["column"] else "",
                         accent_html([theme_key]), head_extra, body_extra)
        folder = p["column"]["key"] if p["column"] else "posts"
        (OUT / folder / (p["slug"] + ".html")).write_text(page_html, encoding="utf-8")

    # 专栏页
    (OUT / "columns").mkdir()
    for column in COLUMNS:
        column_posts = [p for p in posts
                        if p["column"] and p["column"]["key"] == column["key"]]
        chunks = ["<h1>%s</h1>" % html.escape(column["name"])]
        if column["description"]:
            chunks.append('<p class="intro">%s</p>' % html.escape(column["description"]))
        chunks.append(post_list_html(column_posts, prefix="../"))
        (OUT / "columns" / (column["key"] + ".html")).write_text(
            page("\n".join(chunks),
                 "%s · %s" % (column["name"], SITE_TITLE),
                 column["description"] or SITE_DESC,
                 "../", column["key"], accent_html([COLOR_VAR[column["key"]]])),
            encoding="utf-8")

    # 首页：开头是 about，然后是文章列表；首页不重复站名
    about_html = ""
    about_path = ROOT / "about.md"
    if about_path.exists():
        about_html = ('<section class="about">\n%s\n</section>'
                      % render_markdown(about_path.read_text(encoding="utf-8")))

    home_posts = [p for p in posts if p["pinned"]] + [p for p in posts if not p["pinned"]]
    counts = [0] * len(MOOD_LABELS)
    for p in posts:
        if not p["is_excerpt"] and not p["draft"]:
            counts[p["mood"]] += 1
    chart_posts = [p for p in reversed(posts)
                   if not p["is_excerpt"] and not p["draft"]][-20:]
    accent = mood_chart(chart_posts, counts)

    excerpts = [p for p in posts
                if p["column"] and p["column"]["key"] == "excerpt"]
    excerpt_html = ""
    if excerpts:
        items = []
        for i, p in enumerate(excerpts):
            source = ('<span class="excerpt-source">—— %s</span>'
                      % html.escape(p["source"])) if p["source"] else ""
            items.append('<div class="excerpt-item"%s>'
                         '<span class="excerpt-text">%s</span>%s</div>'
                         % ("" if i == 0 else " hidden",
                            html.escape(p["quote"]).replace("\n", "<br>"), source))
        excerpt_html = ('<section class="excerpt-spot">%s</section>'
                        % "".join(items))

    hero_html = ('<div class="hero">%s%s</div>' % (about_html, excerpt_html)
                 if excerpt_html else about_html)
    index_body = '%s\n%s\n<p class="mood-empty" hidden>没有符合条件的文章。</p>' % (
        hero_html, post_list_html(home_posts, show_column=True))
    (OUT / "index.html").write_text(
        page(index_body, SITE_TITLE, SITE_DESC, "", accent=accent), encoding="utf-8")

    # RSS
    if SITE_URL:
        base = SITE_URL.rstrip("/") + "/"
    elif SITE["domain"]:
        base = "https://%s/" % SITE["domain"]
    else:
        base = ""
    entries = []
    for p in posts:
        if p["draft"]:
            continue
        folder = p["column"]["key"] if p["column"] else "posts"
        rel = folder + "/" + p["slug"] + ".html"
        link = base + rel if base else rel
        entries.append(
            "<item><title>%s</title><link>%s</link><guid>%s</guid>"
            "<pubDate>%s</pubDate>%s</item>"
            % (html.escape(p["title"]), html.escape(link), html.escape(link),
               p["date"].strftime("%a, %d %b %Y ") + (
                   (p["time"] or "00:00") + ":00 +0800"),
               "<category>%s</category>" % html.escape(p["column"]["name"])
               if p["column"] else "")
        )
    feed = ('<?xml version="1.0" encoding="utf-8"?>\n<rss version="2.0"><channel>'
            "<title>%s</title><link>%s</link><description>%s</description>"
            "<language>zh-CN</language>%s</channel></rss>"
            % (html.escape(SITE_TITLE), html.escape(base or "index.html"),
               html.escape(SITE_DESC), "".join(entries)))
    (OUT / "feed.xml").write_text(feed, encoding="utf-8")

    print("构建完成：%d 篇文章 -> %s" % (len(posts), OUT))
    for p in posts:
        folder = p["column"]["key"] if p["column"] else "posts"
        print("  %s/%s.html  %s  %s" % (folder, p["slug"], p["date_str"], p["title"]))


if __name__ == "__main__":
    build()
