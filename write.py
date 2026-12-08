#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地写作工具。用法：python3 write.py

只依赖标准库。会起一个小服务器，在浏览器里写 Markdown、实时预览、一键发布。
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import build

ROOT = Path(__file__).resolve().parent
POSTS = ROOT / "posts"
TRASH = POSTS / ".trash"


def to_trash(path):
    """不直接删除，挪到 posts/.trash，误删还能找回来。"""
    TRASH.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.move(str(path), str(TRASH / ("%s-%s" % (stamp, path.name))))
EDITOR = ROOT / "editor.html"
HOST = "127.0.0.1"



def read_post(path):
    meta, body = build.parse_front_matter(path.read_text(encoding="utf-8"))
    comment = ""
    if "\n::comment::\n" in body:
        body, comment = body.split("\n::comment::\n", 1)
        comment = comment.strip()
    m = re.match(r"^(\d{4}-\d{2}-\d{2})-(.+)$", path.stem)
    column = meta.get("column") or (build.COLUMNS[0]["name"] if build.COLUMNS else "随笔")
    title = meta.get("title") or ""
    column_obj = build.find_column(column)
    if not title:
        if column_obj and column_obj["key"] == "excerpt":
            first = (body.strip().split("\n") or [""])[0].strip()
            title = first[:24] + ("…" if len(first) > 24 else "")
        title = title or path.stem

    return {
        "file": path.stem,
        "slug": m.group(2) if m else path.stem,
        "date": meta.get("date") or (m.group(1) if m else ""),
        "time": meta.get("time", ""),
        "title": title,
        "column": column,
        "mood": build.MOOD_LABELS[build.parse_mood(meta.get("mood", ""))],
        "source": meta.get("source", ""),
        "pinned": meta.get("pinned", "").lower() in ("true", "yes", "1"),
        "draft": meta.get("draft", "").lower() in ("true", "yes", "1"),
        "aigc": meta.get("aigc", "").lower() in ("true", "yes", "1"),
        "body": body.strip("\n"),
        "comment": comment,
        "markdown": meta.get("markdown", "").lower() in ("true", "yes", "1"),
    }


def list_posts():
    items = []
    for path in POSTS.glob("*.md"):
        post = read_post(path)
        column = build.find_column(post["column"])
        if column and column["key"] == "excerpt":
            continue
        items.append(post)
    items.sort(key=lambda x: (x["date"], x["time"].rjust(5, "0"), x["title"]),
               reverse=True)
    return items


def write_post(data):
    title = (data.get("title") or "").strip()
    column_name = (data.get("column") or "").strip() or (
        build.COLUMNS[0]["name"] if build.COLUMNS else "随笔")
    column_obj = build.find_column(column_name)
    is_excerpt = bool(column_obj and column_obj["key"] == "excerpt")
    source = (data.get("source") or "").strip()
    day = (data.get("date") or "").strip() or date.today().isoformat()
    slug = (data.get("slug") or "").strip() or ("post-" + datetime.now().strftime("%H%M"))
    body = (data.get("body") or "").replace("\r\n", "\n").strip("\n")
    comment = (data.get("comment") or "").strip()

    if not title and not is_excerpt:
        raise ValueError("标题不能为空")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
        raise ValueError("日期格式应为 YYYY-MM-DD")
    if not re.match(r"^[a-z0-9][a-z0-9-]*$", slug):
        raise ValueError("网址只能用小写字母、数字和连字符")

    hhmm = (data.get("time") or "").strip()
    if not hhmm:
        hhmm = datetime.now().strftime("%H:%M")
    if not re.match(r"^[0-2]\d:[0-5]\d$", hhmm):
        raise ValueError("时间格式应为 HH:MM")

    mood = build.MOOD_LABELS[build.parse_mood(data.get("mood", ""))]

    lines = ["---"]
    if title and not is_excerpt:
        lines.append("title: %s" % title)
    lines.append("date: %s" % day)
    lines.append("time: %s" % hhmm)
    lines.append("column: %s" % column_name)
    if is_excerpt and source:
        lines.append("source: %s" % source)
    if mood != "一般" and not is_excerpt:
        lines.append("mood: %s" % mood)
    if data.get("pinned"):
        lines.append("pinned: true")
    if data.get("draft"):
        lines.append("draft: true")
    if data.get("aigc"):
        lines.append("aigc: true")
    if data.get("markdown") and not is_excerpt:
        lines.append("markdown: true")
    lines.append("---")
    lines.append("")

    old = (data.get("file") or "").strip()
    stem = "%s-%s" % (day, slug)

    if not (old and old == stem):
        base = stem
        n = 2
        while (POSTS / (stem + ".md")).exists():
            stem = "%s-%d" % (base, n)
            n += 1

    content = "\n".join(lines) + "\n" + body + "\n"
    if comment and is_excerpt:
        content += "\n::comment::\n" + comment + "\n"

    path = POSTS / (stem + ".md")
    path.write_text(content, encoding="utf-8")

    if old and old != stem:
        old_path = POSTS / (old + ".md")
        if old_path.exists():
            to_trash(old_path)

    return stem


def run_build():
    proc = subprocess.run([sys.executable, "build.py"], cwd=str(ROOT),
                          capture_output=True, text=True)
    return proc.returncode == 0, (proc.stdout + proc.stderr).strip()


def git_publish(title):
    def run(*args, timeout=None):
        try:
            return subprocess.run(["git", *args], cwd=str(ROOT),
                                  capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            class Timeout:
                returncode = 124
                stdout = ""
                stderr = "命令超时（%s）" % " ".join(args)
            return Timeout()

    logs = []
    add = run("add", "posts", "docs")
    logs.append(add.stderr.strip())
    commit = run("commit", "-m", "post: %s" % title)
    logs.append((commit.stdout + commit.stderr).strip())

    ok = False
    for attempt in range(3):
        push = run("push", timeout=90)
        if push.returncode == 0:
            ok = True
            break
        last = (push.stdout + push.stderr).strip()
        if attempt < 2:
            time.sleep(5)

    logs.append((last if not ok else (push.stdout + push.stderr).strip()))
    if not ok:
        logs.append("推送重试 3 次仍失败，多半是网络；已提交到本地，稍后再点一次发布即可。")
    return ok, "\n".join(x for x in logs if x)


def preview_page(data):
    body = data.get("body") or ""
    math = bool(data.get("markdown")) and "$" in body
    if data.get("markdown"):
        fragment = '<div class="markdown-body">%s</div>' % build.render_markdown(body)
    else:
        fragment = build.render_text(body)

    head = '<link rel="stylesheet" href="/style.css">'
    extra = ""
    if math:
        head += '<link rel="stylesheet" href="/katex/katex.min.css">'
        extra = ('<script defer src="/katex/katex.min.js"></script>'
                 '<script defer src="/katex/contrib/auto-render.min.js"></script>'
                 '<script>(function(){function run(){'
                 'var el=document.querySelector(".markdown-body");'
                 'if(!el||!window.renderMathInElement)return;'
                 'renderMathInElement(el,{delimiters:['
                 '{left:"$$",right:"$$",display:true},'
                 '{left:"\\\\[",right:"\\\\]",display:true},'
                 '{left:"$",right:"$",display:false},'
                 '{left:"\\\\(",right:"\\\\)",display:false}],'
                 'throwOnError:false});}'
                 'if(document.readyState==="loading")'
                 'document.addEventListener("DOMContentLoaded",run);'
                 'else run();'
                 'window.addEventListener("load",run);})();</script>')
    return ("<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<base href=\"/\">%s</head>"
            "<body><main><article>%s</article></main>%s</body></html>"
            % (head, fragment, extra))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json")

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/":
            body = EDITOR.read_text(encoding="utf-8")
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif path == "/style.css":
            self._send(200, (ROOT / "static" / "style.css").read_bytes(), "text/css")
        elif path.startswith("/katex/"):
            target = (ROOT / "static" / path.lstrip("/")).resolve()
            if target.is_file() and str(target).startswith(str(ROOT / "static")):
                mime = {"css": "text/css", "js": "application/javascript",
                        "woff2": "font/woff2"}.get(target.suffix.lstrip("."), "application/octet-stream")
                self._send(200, target.read_bytes(), mime)
            else:
                self._send(404, "not found", "text/plain")
        elif path.startswith(("/images/", "/videos/")):
            target = (ROOT / "static" / path.lstrip("/")).resolve()
            if target.is_file() and str(target).startswith(str(ROOT / "static")):
                self._send(200, target.read_bytes(), "application/octet-stream")
            else:
                self._send(404, "not found", "text/plain")
        elif path == "/api/meta":
            self._json({
                "today": date.today().isoformat(),
                "now": datetime.now().strftime("%H%M"),
                "now_time": datetime.now().strftime("%H:%M"),
                "columns": [{"key": c["key"], "name": c["name"]} for c in build.COLUMNS],
            })
        elif path == "/api/pending":
            out = subprocess.run(["git", "status", "--porcelain", "--", "posts"],
                                 cwd=str(ROOT), capture_output=True, text=True).stdout
            files = [line[3:].strip() for line in out.splitlines() if line.strip()]
            self._json({"count": len(files), "files": files})
        elif path == "/api/posts":
            self._json(list_posts())
        elif path == "/api/post":
            stem = (query.get("file") or [""])[0]
            target = POSTS / (stem + ".md")
            if not target.exists():
                self._json({"error": "找不到这篇文章"}, 404)
                return
            self._json(read_post(target))
        else:
            self._send(404, "not found", "text/plain")

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            data = self._body()
        except json.JSONDecodeError:
            self._json({"error": "请求格式不对"}, 400)
            return

        try:
            if path == "/api/save":
                stem = write_post(data)
                ok, log = run_build()
                self._json({"file": stem, "ok": ok, "log": log})
            elif path == "/api/preview":
                self._send(200, preview_page(data), "text/html")
            elif path == "/api/publish":
                stem = write_post(data)
                ok_build, log_build = run_build()
                if not ok_build:
                    self._json({"ok": False, "log": "构建失败：\n" + log_build})
                    return
                ok, log = git_publish(data.get("title", ""))
                self._json({"file": stem, "ok": ok, "log": log})
            elif path == "/api/delete":
                stem = (data.get("file") or "").strip()
                target = POSTS / (stem + ".md")
                if not target.exists():
                    self._json({"ok": False, "log": "文件不存在"}, 404)
                    return
                to_trash(target)
                ok, log = run_build()
                self._json({"ok": ok, "log": log})
            else:
                self._send(404, "not found", "text/plain")
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            self._json({"error": "出错了：%s" % exc}, 500)


def main():
    port = 8124
    for candidate in range(8124, 8135):
        try:
            server = ThreadingHTTPServer((HOST, candidate), Handler)
            port = candidate
            break
        except OSError:
            continue
    else:
        print("端口都被占用了")
        sys.exit(1)

    url = "http://%s:%d/" % (HOST, port)
    print("写作工具已启动：%s" % url)
    print("Ctrl+C 退出")
    if os.environ.get("NO_BROWSER") != "1":
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已退出")


if __name__ == "__main__":
    main()
