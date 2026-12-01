import collections
import html
import json
import os
import re
import shutil
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote_plus

BLOG_ID = "retriangle"
BLOG_NAME = "뭉다라네 블로그 아카이브"
BLOG_DESC = "반려견(산다라·뭉치) 일상과 정보, 애견동반 캠핑·나들이, 국내외 여행·맛집, 생활 꿀팁 글을 카테고리별로 정리한 아카이브입니다."
SITE_BASE_URL = "https://hsc870708-glitch.github.io/myBlogLinks"
KST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"

FALLBACK_CATEGORY_NAMES = {
    "36": "생활정보",
    "41": "강아지 정보",
    "50": "맛집",
    "57": "애견동반·노지캠핑",
    "37": "생활용품·가전",
    "28": "국내여행·나들이",
    "42": "강아지 용품",
    "52": "카메라·촬영",
    "54": "자동차",
    "53": "IT·기타정보",
    "56": "코스트코",
    "55": "게임",
    "58": "강아지 사진",
    "20": "살림·세탁",
    "61": "해외여행",
    "43": "블로그 기록",
}


def http_get(url: str, referer: str | None = None, timeout: int = 12) -> str:
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def fetch_category_names(blog_id: str) -> dict[str, str]:
    names = dict(FALLBACK_CATEGORY_NAMES)
    # 1) 모바일 블로그 카테고리 목록 API 시도
    try:
        url = f"https://m.blog.naver.com/api/blogs/{blog_id}/category-list"
        raw = http_get(url, referer=f"https://m.blog.naver.com/{blog_id}")
        data = json.loads(raw)
        cat_list = (
            data.get("result", {}).get("mylogCategoryList")
            or data.get("result", {}).get("categoryList")
            or []
        )
        for cat in cat_list:
            cno = str(cat.get("categoryNo", "")).strip()
            cname = str(cat.get("categoryName", "")).strip()
            if cno and cname:
                names[cno] = html.unescape(cname)
    except Exception as e:
        print(f"카테고리 API 조회 생략(기본 매핑 사용): {e}")
    return names


def normalize_date(raw_date: str, now_kst: datetime) -> str:
    s = (raw_date or "").strip()
    m = re.match(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})", s)
    if m:
        y, mo, d = map(int, m.groups())
        return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.match(r"(\d+)\s*(분|시간)\s*전", s)
    if m:
        n = int(m.group(1))
        dt = now_kst - (timedelta(minutes=n) if m.group(2) == "분" else timedelta(hours=n))
        return dt.strftime("%Y-%m-%d")
    if "어제" in s:
        return (now_kst - timedelta(days=1)).strftime("%Y-%m-%d")
    return s


def fetch_all_posts(blog_id: str, now_kst: datetime) -> list[dict]:
    posts: list[dict] = []
    seen_log_nos: set[str] = set()

    for page in range(1, 100):
        url = (
            f"https://blog.naver.com/PostTitleListAsync.naver"
            f"?blogId={blog_id}&currentPage={page}&categoryNo=0&countPerPage=30"
        )
        raw = http_get(url, referer=f"https://blog.naver.com/{blog_id}")
        # 네이버 비표준 이스케이프(\') 보정
        cleaned = raw.replace("\\'", "'")
        data = json.loads(cleaned)
        batch = data.get("postList") or []
        if not batch:
            break

        added_in_page = 0
        for p in batch:
            log_no = str(p.get("logNo", "")).strip()
            if not log_no or log_no in seen_log_nos:
                continue
            seen_log_nos.add(log_no)
            title = unquote_plus(str(p.get("title", ""))).strip()
            cat_no = str(p.get("categoryNo", "0")).strip() or "0"
            date_str = normalize_date(str(p.get("addDate", "")), now_kst)
            posts.append(
                {
                    "logNo": log_no,
                    "title": title,
                    "date": date_str,
                    "categoryNo": cat_no,
                    "url": f"https://m.blog.naver.com/{blog_id}/{log_no}",
                }
            )
            added_in_page += 1

        if added_in_page == 0:
            break
        time.sleep(0.15)

    return posts


def fetch_rss_fallback(blog_id: str) -> list[dict]:
    url = f"https://rss.blog.naver.com/{blog_id}.xml"
    xml_text = http_get(url)
    root = ET.fromstring(xml_text)
    posts: list[dict] = []
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        m = re.search(r"/(\d+)(?:\?|$)", link)
        if not m:
            continue
        log_no = m.group(1)
        posts.append(
            {
                "logNo": log_no,
                "title": title,
                "date": "",
                "categoryNo": "0",
                "url": f"https://m.blog.naver.com/{blog_id}/{log_no}",
            }
        )
    return posts


BASE_CSS = """
:root { --bg: #fafafa; --card: #ffffff; --text: #1f2328; --muted: #59636e; --border: #e5e7eb; --accent: #03c75a; }
* { box-sizing: border-box; }
body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Noto Sans KR", sans-serif; background: var(--bg); color: var(--text); line-height: 1.65; }
.wrap { max-width: 860px; margin: 0 auto; padding: 32px 20px 64px; }
header { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 24px; margin-bottom: 24px; }
header h1 { margin: 0 0 8px; font-size: 1.55rem; }
header p { margin: 0 0 12px; color: var(--muted); font-size: 0.95rem; }
.meta { font-size: 0.85rem; color: var(--muted); display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
.meta a { color: var(--accent); font-weight: 600; text-decoration: none; }
.meta a:hover { text-decoration: underline; }
nav.cats { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 24px; }
nav.cats a { display: inline-block; padding: 6px 12px; background: var(--card); border: 1px solid var(--border); border-radius: 999px; font-size: 0.86rem; color: var(--text); text-decoration: none; }
nav.cats a:hover { border-color: var(--accent); color: var(--accent); }
section.box { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 20px 24px; margin-bottom: 20px; }
section.box h2 { margin: 0 0 14px; font-size: 1.15rem; display: flex; justify-content: space-between; align-items: baseline; border-bottom: 1px solid var(--border); padding-bottom: 10px; }
section.box h2 a.more { font-size: 0.82rem; font-weight: 500; color: var(--muted); text-decoration: none; }
section.box h2 a.more:hover { color: var(--accent); }
ul.posts { list-style: none; padding: 0; margin: 0; }
ul.posts li { display: flex; justify-content: space-between; gap: 12px; padding: 7px 0; border-bottom: 1px dashed #f0f1f3; font-size: 0.94rem; }
ul.posts li:last-child { border-bottom: none; }
ul.posts a { color: var(--text); text-decoration: none; word-break: keep-all; }
ul.posts a:hover { color: var(--accent); text-decoration: underline; }
ul.posts time { color: var(--muted); font-size: 0.82rem; white-space: nowrap; flex-shrink: 0; }
.back { display: inline-block; margin-bottom: 16px; color: var(--muted); text-decoration: none; font-size: 0.9rem; }
.back:hover { color: var(--accent); }
footer { margin-top: 32px; text-align: center; font-size: 0.82rem; color: var(--muted); }
@media (max-width: 600px) { ul.posts li { flex-direction: column; gap: 2px; } }
""".strip()


def render_post_items(items: list[dict]) -> str:
    rows = []
    for p in items:
        t = html.escape(p["title"])
        u = html.escape(p["url"])
        d = html.escape(p["date"])
        time_tag = f"<time>{d}</time>" if d else ""
        rows.append(f'<li><a href="{u}" rel="noopener">{t}</a>{time_tag}</li>')
    return "\n        ".join(rows)


def generate_files() -> None:
    now_kst = datetime.now(KST)
    today = now_kst.strftime("%Y-%m-%d")

    cat_names = fetch_category_names(BLOG_ID)
    try:
        posts = fetch_all_posts(BLOG_ID, now_kst)
    except Exception as e:
        print(f"전체 목록 조회 실패, RSS 폴백 시도: {e}")
        posts = fetch_rss_fallback(BLOG_ID)

    if not posts:
        raise RuntimeError("블로그 글을 가져오지 못했습니다. 기존 파일을 유지합니다.")

    # 카테고리별 그룹화 (글 많은 순)
    grouped: dict[str, list[dict]] = collections.defaultdict(list)
    for p in posts:
        grouped[p["categoryNo"]].append(p)

    sorted_cats = sorted(grouped.items(), key=lambda kv: (-len(kv[1]), kv[0]))

    # categories/ 폴더 재생성
    cat_dir = Path("categories")
    if cat_dir.exists():
        shutil.rmtree(cat_dir)
    cat_dir.mkdir(parents=True, exist_ok=True)

    sitemap_urls = [
        f"""  <url>
    <loc>{SITE_BASE_URL}/</loc>
    <lastmod>{today}</lastmod>
    <priority>1.0</priority>
  </url>"""
    ]

    nav_links = []
    sections_html = []

    for cat_no, items in sorted_cats:
        cname = cat_names.get(cat_no) or f"카테고리 {cat_no}"
        safe_cname = html.escape(cname)
        cat_file = f"categories/cat-{cat_no}.html"

        nav_links.append(
            f'<a href="#cat-{cat_no}">{safe_cname} ({len(items)})</a>'
        )

        # 카테고리 개별 페이지 생성
        cat_page = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="description" content="{safe_cname} — {html.escape(BLOG_NAME)} 전체 글 목록 ({len(items)}편)">
  <title>{safe_cname} | {html.escape(BLOG_NAME)}</title>
  <link rel="canonical" href="{SITE_BASE_URL}/{cat_file}">
  <style>{BASE_CSS}</style>
</head>
<body>
  <div class="wrap">
    <a class="back" href="../">← 전체 아카이브로 돌아가기</a>
    <header>
      <h1>{safe_cname} ({len(items)}편)</h1>
      <p>{html.escape(BLOG_NAME)}의 '{safe_cname}' 카테고리 전체 공개 글 목록입니다.</p>
      <div class="meta">
        <span>업데이트: {today}</span>
        <a href="https://m.blog.naver.com/{BLOG_ID}" rel="noopener">네이버 블로그 바로가기 →</a>
      </div>
    </header>
    <section class="box">
      <ul class="posts">
        {render_post_items(items)}
      </ul>
    </section>
    <footer>{html.escape(BLOG_NAME)} · 자동 갱신</footer>
  </div>
</body>
</html>
"""
        Path(cat_file).write_text(cat_page, encoding="utf-8")

        sitemap_urls.append(
            f"""  <url>
    <loc>{SITE_BASE_URL}/{cat_file}</loc>
    <lastmod>{today}</lastmod>
    <priority>0.8</priority>
  </url>"""
        )

        sections_html.append(
            f"""    <section class="box" id="cat-{cat_no}">
      <h2><span>{safe_cname} ({len(items)})</span><a class="more" href="{cat_file}">카테고리 페이지 →</a></h2>
      <ul class="posts">
        {render_post_items(items)}
      </ul>
    </section>"""
        )

    latest_posts = posts[:20]
    index_html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="description" content="{html.escape(BLOG_DESC)}">
  <title>{html.escape(BLOG_NAME)}</title>
  <link rel="canonical" href="{SITE_BASE_URL}/">
  <style>{BASE_CSS}</style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>{html.escape(BLOG_NAME)}</h1>
      <p>{html.escape(BLOG_DESC)}</p>
      <div class="meta">
        <span>전체 공개 글: <strong>{len(posts)}편</strong></span>
        <span>마지막 업데이트: {today}</span>
        <a href="https://m.blog.naver.com/{BLOG_ID}" rel="noopener">네이버 블로그 바로가기 →</a>
      </div>
    </header>

    <nav class="cats" aria-label="카테고리 목록">
      {" ".join(nav_links)}
    </nav>

    <section class="box" id="latest">
      <h2><span>최근 올라온 글 (최신 {len(latest_posts)}편)</span></h2>
      <ul class="posts">
        {render_post_items(latest_posts)}
      </ul>
    </section>

{chr(10).join(sections_html)}

    <footer>{html.escape(BLOG_NAME)} · 매일 자동 업데이트</footer>
  </div>
</body>
</html>
"""
    Path("index.html").write_text(index_html, encoding="utf-8")

    sitemap_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{chr(10).join(sitemap_urls)}
</urlset>
"""
    Path("sitemap.xml").write_text(sitemap_xml, encoding="utf-8")

    robots_txt = f"""User-agent: *
Allow: /

Sitemap: {SITE_BASE_URL}/sitemap.xml
"""
    Path("robots.txt").write_text(robots_txt, encoding="utf-8")

    print(f"성공: 총 {len(posts)}편 / {len(sorted_cats)}개 카테고리 생성 완료 ({today})")


if __name__ == "__main__":
    generate_files()
