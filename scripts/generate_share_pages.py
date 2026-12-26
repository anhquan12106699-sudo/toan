#!/usr/bin/env python3
"""
Tạo trang chia sẻ (có thẻ xem trước Open Graph) cho từng bài viết, đặt tên theo tiêu đề.

Với mỗi bài trong bảng `posts` của Supabase, script tạo một file ở thư mục gốc của site:
    <tên-bài>.html        ví dụ: chao-mung-ngay-nha-giao-viet-nam-20-11-2026.html
File này chứa sẵn og:title / og:description / og:image của bài (để Facebook, Zalo, Telegram
đọc được), rồi tự chuyển người xem sang  <SITE_URL>/?post=<id>.

<tên-bài> lấy từ tiêu đề: bỏ dấu tiếng Việt, chữ thường, nối bằng dấu gạch ngang.
Trang web (index.html) đọc file share-map.json (id -> tên file) do script này ghi ra
để hiển thị đúng địa chỉ "<SITE_URL>/<tên-bài>.html" trên thanh địa chỉ trình duyệt.

Chỉ dùng thư viện chuẩn của Python (không cần pip install).

Biến môi trường:
  SITE_URL           (bắt buộc) địa chỉ gốc của trang, không có dấu / ở cuối.
                     Ví dụ: https://ten-tai-khoan.github.io/ten-repo
  SUPABASE_URL       địa chỉ Supabase (mặc định: giống trong index.html)
  SUPABASE_ANON_KEY  khóa anon công khai (mặc định: giống trong index.html)
  OG_IMAGE           đường dẫn ảnh bìa so với SITE_URL (mặc định: og-cover.jpg)
  SITE_NAME          tên hiển thị sau tiêu đề bài
  POSTS_FILE         (tùy chọn) đọc bài từ file JSON thay vì Supabase, dùng để thử offline
"""
import base64
import html
import json
import os
import re
import shutil
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SUPABASE_URL = os.environ.get("SUPABASE_URL", "https://dawnjnljkferinamktiq.supabase.co").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_ANON_KEY", "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImRhd25qbmxqa2ZlcmluYW1rdGlxIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODg0MjY5NjgsImV4cCI6MjEwNDAwMjk2OH0.gWZoU3nLm4otno3eUDj9N_iRNyEPipobOm5fkOlHYao")
SITE_URL = os.environ.get("SITE_URL", "").rstrip("/")
OG_IMAGE = os.environ.get("OG_IMAGE", "og-cover.jpg").lstrip("/")
SITE_NAME = os.environ.get("SITE_NAME", "Ngành Toán Kinh Tế - Học viện Tài chính")
ROOT = Path(__file__).resolve().parent.parent
MAP_FILE = ROOT / "share-map.json"
MARKER = "<!-- generated:share-page -->"
RESERVED = {"index", "404", "og-cover", "readme", "share-map", "app", "robots", "sitemap"}
PAGE = 1000
IMG_DIR = ROOT / "share-img"
EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}


def fail(msg):
    print("LỖI:", msg, file=sys.stderr)
    sys.exit(1)


def fetch_posts():
    if os.environ.get("POSTS_FILE"):
        return json.loads(Path(os.environ["POSTS_FILE"]).read_text(encoding="utf-8"))
    cols = "id,title,content,created_at"
    for extra in ("image_url", "detail"):
        if query({"select": extra, "limit": 1}) is not None:
            cols += "," + extra
    rows, offset = [], 0
    while True:
        q = urllib.parse.urlencode(
            {"select": cols, "order": "created_at.desc",
             "limit": PAGE, "offset": offset}
        )
        req = urllib.request.Request(
            f"{SUPABASE_URL}/rest/v1/posts?{q}",
            headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            batch = json.loads(r.read().decode("utf-8"))
        rows += batch
        if len(batch) < PAGE:
            return rows
        offset += PAGE


def query(params):
    """Đọc bảng posts. Trả về None nếu cột được hỏi không tồn tại (lỗi 400)."""
    req = urllib.request.Request(
        f"{SUPABASE_URL}/rest/v1/posts?{urllib.parse.urlencode(params)}",
        headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 400:
            return None
        raise


def save_image(pid, data, mime):
    """Ghi ảnh base64 ra share-img/<id>.<đuôi>, trả về đường dẫn tương đối."""
    if data.startswith("data:"):
        head, data = data.split(",", 1)
        mime = head[5:].split(";")[0]
    ext = EXT.get((mime or "image/jpeg").lower())
    if not ext:
        return ""
    try:
        raw = base64.b64decode(data)
    except ValueError:
        return ""
    IMG_DIR.mkdir(exist_ok=True)
    (IMG_DIR / f"{pid}.{ext}").write_bytes(raw)
    return f"share-img/{pid}.{ext}"


def post_image(p):
    """Ảnh riêng của bài: image_url, rồi ảnh base64, rồi ảnh đầu tiên trong nội dung."""
    pid = str(p["id"])
    url = str(p.get("image_url") or "")
    if url.startswith(("http://", "https://")):
        return url

    old = [f for f in IMG_DIR.glob(f"{pid}.*")]
    if old and not os.environ.get("REFRESH_IMAGES"):
        return f"share-img/{old[0].name}"  # đã có, không tải lại cho đỡ tốn băng thông

    row = p
    if not os.environ.get("POSTS_FILE"):
        rows = query({"select": "image_base64,image_type", "id": f"eq.{pid}"})
        row = rows[0] if rows else {}
    if row.get("image_base64"):
        path = save_image(pid, row["image_base64"], row.get("image_type"))
        if path:
            return path

    body = f"{p.get('content') or ''} {p.get('detail') or ''}"
    m = re.search(r"""<img[^>]+src=["'](https?://[^"']+)""", body)
    return html.unescape(m.group(1)) if m else ""


def plain(text, limit):
    t = re.sub(r"<[^>]*>", " ", str(text or ""))
    t = re.sub(r"\s+", " ", html.unescape(t)).strip()
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def slugify(title):
    t = unicodedata.normalize("NFD", title.replace("đ", "d").replace("Đ", "D"))
    t = "".join(c for c in t if unicodedata.category(c) != "Mn").lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    if len(t) > 90:
        t = t[:90].rsplit("-", 1)[0] or t[:90]
    return t


def render(pid, filename, title, desc, img=""):
    e = lambda x: html.escape(x, quote=True)
    page_url = f"{SITE_URL}/{filename}"
    target = f"{SITE_URL}/?post={urllib.parse.quote(pid)}"
    if img.startswith("http"):
        image = img
    else:
        image = f"{SITE_URL}/{img or OG_IMAGE}"
    # Chỉ ảnh bìa chung mới biết chắc kích thước 1200x630
    size = "" if img else (
        '<meta property="og:image:width" content="1200">\n'
        '<meta property="og:image:height" content="630">\n'
    )
    full_title = f"{title} | {SITE_NAME}"
    # Nếu link được mở kèm ?post=<id khác> (từ liên kết "bài liên quan"...), ưu tiên id đó.
    redirect_js = (
        "(function(){var q=new URLSearchParams(location.search).get('post');"
        "var id=(q&&/^[\\w-]{1,64}$/.test(q))?q:%s;"
        "location.replace(%s+'/?post='+encodeURIComponent(id));})();"
    ) % (json.dumps(pid), json.dumps(SITE_URL))
    return f"""<!DOCTYPE html>
{MARKER}
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(full_title)}</title>
<meta name="description" content="{e(desc)}">
<link rel="canonical" href="{e(page_url)}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="{e(SITE_NAME)}">
<meta property="og:locale" content="vi_VN">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(page_url)}">
<meta property="og:image" content="{e(image)}">
{size}<meta property="og:image:alt" content="{e(title)}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{e(title)}">
<meta name="twitter:description" content="{e(desc)}">
<meta name="twitter:image" content="{e(image)}">
<noscript><meta http-equiv="refresh" content="0;url={e(target)}"></noscript>
<script>{redirect_js}</script>
</head>
<body>
<p><a href="{e(target)}">{e(title)}</a></p>
</body>
</html>
"""


def foreign_names():
    """Tên file .html ở thư mục gốc KHÔNG do script này tạo (tuyệt đối không được ghi đè)."""
    out = set()
    for f in ROOT.glob("*.html"):
        try:
            if MARKER not in f.read_text(encoding="utf-8", errors="ignore")[:200]:
                out.add(f.stem.lower())
        except OSError:
            out.add(f.stem.lower())
    return out


def cleanup_legacy_p_dir():
    """Dọn thư mục p/ của phiên bản cũ (p/<tên>/index.html và p/map.json)."""
    d = ROOT / "p"
    if not d.is_dir():
        return
    for sub in list(d.iterdir()):
        if sub.is_dir() and (sub / "index.html").exists():
            try:
                if "og:url" in (sub / "index.html").read_text(encoding="utf-8"):
                    shutil.rmtree(sub)
            except OSError:
                pass
        elif sub.name == "map.json":
            sub.unlink()
    try:
        d.rmdir()  # chỉ xóa được nếu đã rỗng
    except OSError:
        pass


def main():
    if not SITE_URL.startswith("http"):
        fail("Chưa đặt SITE_URL (ví dụ https://ten-tai-khoan.github.io/ten-repo).")
    try:
        posts = fetch_posts()
    except Exception as exc:  # không xóa file cũ nếu lấy dữ liệu thất bại
        fail(f"Không lấy được bài viết từ Supabase: {exc}")
    if not posts:
        fail("Supabase trả về 0 bài, dừng lại để không xóa nhầm các trang cũ.")

    blocked = RESERVED | foreign_names()
    pages, map_out, used = {}, {}, set()
    for p in posts:
        pid = str(p.get("id", "")).strip()
        title = plain(p.get("title"), 120)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", pid) or not title:
            print(f"Bỏ qua bài id={pid!r} (id lạ hoặc thiếu tiêu đề)")
            continue
        slug = slugify(title) or f"bai-{pid}"
        if slug in used or slug in blocked:  # trùng tiêu đề hoặc trùng tên file có sẵn
            slug = f"{slug}-{pid}"
        used.add(slug)
        filename = f"{slug}.html"
        map_out[pid] = filename
        desc = plain(p.get("content"), 200) or SITE_NAME
        pages[filename] = render(pid, filename, title, desc, post_image(p))

    for filename, content in pages.items():
        f = ROOT / filename
        if not f.exists() or f.read_text(encoding="utf-8") != content:
            f.write_text(content, encoding="utf-8")
    MAP_FILE.write_text(
        json.dumps(map_out, ensure_ascii=False, sort_keys=True, indent=0), encoding="utf-8"
    )

    removed = 0
    for f in ROOT.glob("*.html"):  # xóa trang của bài đã bị xóa / đổi tiêu đề
        if f.name not in pages and MARKER in f.read_text(encoding="utf-8", errors="ignore")[:200]:
            f.unlink()
            removed += 1
    cleanup_legacy_p_dir()
    print(f"Xong: {len(pages)} trang chia sẻ, đã xóa {removed} trang cũ.")


if __name__ == "__main__":
    main()
