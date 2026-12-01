import collections
import html
import json
import re
import shutil
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote_plus

SITE_TITLE = "네이버 블로그 전체 아카이브 | 뭉다라네 · 전기차 카라반 일지"
SITE_DESC = "네이버 블로그 뭉다라네(강아지·여행·맛집·생활)와 전기차 카라반 일지(아이오닉5·카라반·세차)의 전체 공개 글을 카테고리별로 정리한 아카이브입니다."
SITE_BASE_URL = "https://hsc870708-glitch.github.io/myBlogLinks"
KST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"

BLOGS = [
    {
        "id": "retriangle",
        "name": "뭉다라네",
        "badge": "뭉다라네",
        "color": "#03c75a",
        "desc": "반려견(산다라·뭉치) 일상과 정보, 애견동반 캠핑·나들이, 국내외 여행·맛집, 생활 꿀팁 기록",
        "fallback_cats": {
            "36": "살림 노하우",
            "41": "강아지 정보",
            "50": "맛집과 카페",
            "57": "강아지동반 나들이",
            "37": "리빙 아이템 리뷰",
            "28": "국내 나들이",
            "42": "강아지 용품 리뷰",
            "52": "촬영장비/스튜디오",
            "54": "자동차/세차",
            "53": "IT/전자기기",
            "56": "코스트코 장바구니",
            "55": "게임",
            "58": "강아지 사진관",
            "20": "집안 생활",
            "59": "뭉다라 일상",
            "61": "해외여행",
            "43": "취미 아카이브",
        },
    },
    {
        "id": "american_ricefood",
        "name": "전기차 카라반 일지",
        "badge": "카라반 일지",
        "color": "#2563eb",
        "desc": "아이오닉 5·스타리아 EV 전기차 오너 기록, 카라반 캠핑·견인, 세차와 차량 관리 일지",
        "fallback_cats": {},
    },
]


def http_get(url: str, referer: str | None = None, timeout: int = 12) -> str:
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def fetch_category_names(blog_id: str, fallback: dict[str, str]) -> dict[str, str]:
    names = dict(fallback)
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
        print(f"[{blog_id}] 카테고리 API 조회 생략(기본 매핑 사용): {e}")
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
                    "blogId": blog_id,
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
                "blogId": blog_id,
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
.wrap { max-width: 900px; margin: 0 auto; padding: 32px 20px 64px; }
header { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 24px; margin-bottom: 20px; }
header h1 { margin: 0 0 8px; font-size: 1.5rem; }
header p { margin: 0 0 12px; color: var(--muted); font-size: 0.94rem; }
.meta { font-size: 0.85rem; color: var(--muted); display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
.meta a { color: var(--accent); font-weight: 600; text-decoration: none; }
.meta a:hover { text-decoration: underline; }
.blog-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 14px; margin-bottom: 24px; }
.blog-card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px; display: flex; flex-direction: column; gap: 8px; }
.blog-card h2 { margin: 0; font-size: 1.12rem; display: flex; align-items: center; gap: 8px; }
.blog-card p { margin: 0; font-size: 0.88rem; color: var(--muted); flex: 1; }
.blog-card .card-links { display: flex; gap: 12px; font-size: 0.85rem; margin-top: 4px; }
.blog-card .card-links a { font-weight: 600; text-decoration: none; color: var(--text); }
.blog-card .card-links a:hover { text-decoration: underline; }
.badge { display: inline-block; font-size: 0.75rem; font-weight: 600; padding: 2px 8px; border-radius: 999px; color: #fff; white-space: nowrap; }
.blog-heading { margin: 34px 0 12px; font-size: 1.25rem; display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 8px; }
.blog-heading a { font-size: 0.86rem; font-weight: 600; color: var(--accent); text-decoration: none; }
.blog-heading a:hover { text-decoration: underline; }
nav.cats { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }
nav.cats a { display: inline-block; padding: 5px 11px; background: var(--card); border: 1px solid var(--border); border-radius: 999px; font-size: 0.84rem; color: var(--text); text-decoration: none; }
nav.cats a:hover { border-color: var(--accent); color: var(--accent); }
section.box { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 18px 22px; margin-bottom: 16px; }
section.box h3 { margin: 0 0 12px; font-size: 1.08rem; display: flex; justify-content: space-between; align-items: baseline; border-bottom: 1px solid var(--border); padding-bottom: 9px; gap: 8px; }
section.box h3 a.more { font-size: 0.81rem; font-weight: 500; color: var(--muted); text-decoration: none; white-space: nowrap; }
section.box h3 a.more:hover { color: var(--accent); }
ul.posts { list-style: none; padding: 0; margin: 0; }
ul.posts li { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; padding: 6px 0; border-bottom: 1px dashed #f0f1f3; font-size: 0.93rem; }
ul.posts li:last-child { border-bottom: none; }
ul.posts .left { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
ul.posts a { color: var(--text); text-decoration: none; word-break: keep-all; }
ul.posts a:hover { color: var(--accent); text-decoration: underline; }
ul.posts time { color: var(--muted); font-size: 0.81rem; white-space: nowrap; flex-shrink: 0; }
.back { display: inline-block; margin-bottom: 14px; color: var(--muted); text-decoration: none; font-size: 0.88rem; }
.back:hover { color: var(--accent); }
footer { margin-top: 36px; text-align: center; font-size: 0.82rem; color: var(--muted); }
@media (max-width: 600px) { ul.posts li { flex-direction: column; gap: 2px; } }
""".strip()


def render_post_items(items: list[dict], blog_meta: dict[str, dict] | None = None) -> str:
    rows = []
    for p in items:
        t = html.escape(p["title"])
        u = html.escape(p["url"])
        d = html.escape(p["date"])
        time_tag = f"<time>{d}</time>" if d else ""
        if blog_meta is not None:
            meta = blog_meta[p["blogId"]]
            badge = f'<span class="badge" style="background:{meta["color"]}">{html.escape(meta["badge"])}</span>'
            rows.append(f'<li><span class="left">{badge}<a href="{u}" rel="noopener">{t}</a></span>{time_tag}</li>')
        else:
            rows.append(f'<li><a href="{u}" rel="noopener">{t}</a>{time_tag}</li>')
    return "\n        ".join(rows)


def generate_files() -> None:
    now_kst = datetime.now(KST)
    today = now_kst.strftime("%Y-%m-%d")

    # 구 단일 블로그용 categories 폴더가 남아 있으면 정리
    old_cat_dir = Path("categories")
    if old_cat_dir.exists():
        shutil.rmtree(old_cat_dir)

    blog_meta = {b["id"]: b for b in BLOGS}
    all_posts: list[dict] = []
    blog_results: list[dict] = []

    for b in BLOGS:
        bid = b["id"]
        cat_names = fetch_category_names(bid, b["fallback_cats"])
        try:
            posts = fetch_all_posts(bid, now_kst)
        except Exception as e:
            print(f"[{bid}] 전체 목록 조회 실패, RSS 폴백 시도: {e}")
            posts = fetch_rss_fallback(bid)

        if not posts:
            raise RuntimeError(f"[{bid}] 블로그 글을 가져오지 못했습니다. 기존 파일을 유지합니다.")

        grouped: dict[str, list[dict]] = collections.defaultdict(list)
        for p in posts:
            grouped[p["categoryNo"]].append(p)
        sorted_cats = sorted(grouped.items(), key=lambda kv: (-len(kv[1]), kv[0]))

        all_posts.extend(posts)
        blog_results.append(
            {
                "config": b,
                "posts": posts,
                "cat_names": cat_names,
                "sorted_cats": sorted_cats,
            }
        )

    sitemap_urls = [
        f"""  <url>
    <loc>{SITE_BASE_URL}/</loc>
    <lastmod>{today}</lastmod>
    <priority>1.0</priority>
  </url>"""
    ]

    blog_cards_html = []
    home_blog_blocks_html = []

    for res in blog_results:
        b = res["config"]
        bid = b["id"]
        bname = b["name"]
        bdesc = b["desc"]
        bcolor = b["color"]
        posts = res["posts"]
        cat_names = res["cat_names"]
        sorted_cats = res["sorted_cats"]

        bdir = Path(bid)
        if bdir.exists():
            shutil.rmtree(bdir)
        bdir.mkdir(parents=True, exist_ok=True)

        sitemap_urls.append(
            f"""  <url>
    <loc>{SITE_BASE_URL}/{bid}/</loc>
    <lastmod>{today}</lastmod>
    <priority>0.9</priority>
  </url>"""
        )

        blog_cards_html.append(
            f"""      <div class="blog-card">
        <h2><span class="badge" style="background:{bcolor}">{html.escape(b["badge"])}</span> {html.escape(bname)} ({len(posts)}편)</h2>
        <p>{html.escape(bdesc)}</p>
        <div class="card-links">
          <a href="{bid}/" style="color:{bcolor}">전체 아카이브 보기 →</a>
          <a href="https://m.blog.naver.com/{bid}" rel="noopener">네이버 블로그 →</a>
        </div>
      </div>"""
        )

        nav_links_home = []
        nav_links_sub = []
        sections_home = []
        sections_sub = []

        for cat_no, items in sorted_cats:
            cname = cat_names.get(cat_no) or f"카테고리 {cat_no}"
            safe_cname = html.escape(cname)
            cat_rel_sub = f"cat-{cat_no}.html"
            cat_rel_home = f"{bid}/{cat_rel_sub}"

            nav_links_home.append(f'<a href="#{bid}-cat-{cat_no}">{safe_cname} ({len(items)})</a>')
            nav_links_sub.append(f'<a href="#cat-{cat_no}">{safe_cname} ({len(items)})</a>')

            # 카테고리 개별 페이지
            cat_page = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="description" content="{html.escape(bname)} · {safe_cname} 전체 글 목록 ({len(items)}편)">
  <title>{safe_cname} | {html.escape(bname)} 아카이브</title>
  <link rel="canonical" href="{SITE_BASE_URL}/{cat_rel_home}">
  <style>{BASE_CSS}</style>
</head>
<body>
  <div class="wrap">
    <a class="back" href="./">← {html.escape(bname)} 아카이브</a> · <a class="back" href="../">전체 홈</a>
    <header>
      <h1>{safe_cname} ({len(items)}편)</h1>
      <p>{html.escape(bname)} 블로그의 '{safe_cname}' 카테고리 전체 공개 글 목록입니다.</p>
      <div class="meta">
        <span>업데이트: {today}</span>
        <a href="https://m.blog.naver.com/{bid}" rel="noopener" style="color:{bcolor}">{html.escape(bname)} 네이버 블로그 →</a>
      </div>
    </header>
    <section class="box">
      <ul class="posts">
        {render_post_items(items)}
      </ul>
    </section>
    <footer>{html.escape(bname)} 아카이브 · 매일 자동 갱신</footer>
  </div>
</body>
</html>
"""
            (bdir / cat_rel_sub).write_text(cat_page, encoding="utf-8")

            sitemap_urls.append(
                f"""  <url>
    <loc>{SITE_BASE_URL}/{cat_rel_home}</loc>
    <lastmod>{today}</lastmod>
    <priority>0.8</priority>
  </url>"""
            )

            sections_home.append(
                f"""    <section class="box" id="{bid}-cat-{cat_no}">
      <h3><span>{safe_cname} ({len(items)})</span><a class="more" href="{cat_rel_home}">카테고리 페이지 →</a></h3>
      <ul class="posts">
        {render_post_items(items)}
      </ul>
    </section>"""
            )
            sections_sub.append(
                f"""    <section class="box" id="cat-{cat_no}">
      <h3><span>{safe_cname} ({len(items)})</span><a class="more" href="{cat_rel_sub}">단독 페이지 →</a></h3>
      <ul class="posts">
        {render_post_items(items)}
      </ul>
    </section>"""
            )

        # 블로그별 메인 아카이브 페이지 (<blog_id>/index.html)
        blog_index = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="description" content="{html.escape(bname)} 네이버 블로그 전체 공개 글 아카이브 ({len(posts)}편) — {html.escape(bdesc)}">
  <title>{html.escape(bname)} 블로그 아카이브</title>
  <link rel="canonical" href="{SITE_BASE_URL}/{bid}/">
  <style>{BASE_CSS}</style>
</head>
<body>
  <div class="wrap">
    <a class="back" href="../">← 전체 블로그 홈으로</a>
    <header>
      <h1>{html.escape(bname)} 블로그 아카이브</h1>
      <p>{html.escape(bdesc)}</p>
      <div class="meta">
        <span>전체 공개 글: <strong>{len(posts)}편</strong></span>
        <span>카테고리: {len(sorted_cats)}개</span>
        <span>마지막 업데이트: {today}</span>
        <a href="https://m.blog.naver.com/{bid}" rel="noopener" style="color:{bcolor}">네이버 블로그 바로가기 →</a>
      </div>
    </header>
    <nav class="cats" aria-label="{html.escape(bname)} 카테고리">
      {" ".join(nav_links_sub)}
    </nav>
{chr(10).join(sections_sub)}
    <footer>{html.escape(bname)} 아카이브 · 매일 자동 업데이트</footer>
  </div>
</body>
</html>
"""
        (bdir / "index.html").write_text(blog_index, encoding="utf-8")

        home_blog_blocks_html.append(
            f"""    <h2 class="blog-heading" id="blog-{bid}">
      <span><span class="badge" style="background:{bcolor}">{html.escape(b["badge"])}</span> {html.escape(bname)} 전체 글 ({len(posts)}편)</span>
      <a href="{bid}/" style="color:{bcolor}">{html.escape(bname)} 전용 페이지 →</a>
    </h2>
    <nav class="cats" aria-label="{html.escape(bname)} 카테고리">
      {" ".join(nav_links_home)}
    </nav>
{chr(10).join(sections_home)}"""
        )

    # 두 블로그 합산 최신 20편 (날짜 + logNo 내림차순)
    latest_posts = sorted(
        all_posts,
        key=lambda p: (p["date"], int(p["logNo"]) if p["logNo"].isdigit() else 0),
        reverse=True,
    )[:20]

    index_html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="description" content="{html.escape(SITE_DESC)}">
  <title>{html.escape(SITE_TITLE)}</title>
  <link rel="canonical" href="{SITE_BASE_URL}/">
  <style>{BASE_CSS}</style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>네이버 블로그 전체 아카이브</h1>
      <p>{html.escape(SITE_DESC)}</p>
      <div class="meta">
        <span>전체 공개 글: <strong>{len(all_posts)}편</strong> (블로그 {len(BLOGS)}곳)</span>
        <span>마지막 업데이트: {today}</span>
      </div>
    </header>

    <div class="blog-cards">
{chr(10).join(blog_cards_html)}
    </div>

    <section class="box" id="latest">
      <h3><span>최근 올라온 글 (두 블로그 합산 최신 {len(latest_posts)}편)</span></h3>
      <ul class="posts">
        {render_post_items(latest_posts, blog_meta)}
      </ul>
    </section>

{chr(10).join(home_blog_blocks_html)}

    <footer>네이버 블로그 아카이브 · 매일 자동 업데이트</footer>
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

    summary = ", ".join(
        f"{r['config']['id']}: {len(r['posts'])}편/{len(r['sorted_cats'])}카테고리"
        for r in blog_results
    )
    print(f"성공: 총 {len(all_posts)}편 ({summary}) 생성 완료 ({today})")


if __name__ == "__main__":
    generate_files()
