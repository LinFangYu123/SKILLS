#!/usr/bin/env python3
"""抓取全球头条（The Hear）+ 国内热点源的零依赖脚本。

只用标准库，输出 JSON 到 stdout，供 agent 组织成中文简报。

    python3 scripts/fetch_news.py --countries us,china,uk --limit 5
    python3 scripts/fetch_news.py --countries none --sources cn --limit 8
    python3 scripts/fetch_news.py --countries all --sources hear --limit 3
    python3 scripts/fetch_news.py --hours 24 --timeout 10 --workers 8
    python3 scripts/fetch_news.py --check        # 源健康检查（文本）
    python3 scripts/fetch_news.py --list

数据源：
  The Hear  https://www.thehear.org/api/country-view/<country>   （公开、免 key、20 国）
  微博热搜  https://weibo.com/ajax/side/hotSearch
  腾讯新闻  https://i.news.qq.com/web_backend/v2/getTagInfo?tagId=aEWqxLtdgmQ%3D
  华尔街见闻 https://api-one.wallstcn.com/apiv1/content/information-flow
  少数派    https://sspai.com/feed
  InfoQ 中文 https://www.infoq.cn/feed.xml
  France 24 https://www.france24.com/en/rss
"""
import argparse
import concurrent.futures
import html as html_mod
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# 运行期可覆盖（--timeout / --retries）
REQUEST_TIMEOUT = 12.0
REQUEST_RETRIES = 1

# The Hear 支持的 20 个国家；DEFAULT 是「每天先扫一遍」的热区。
COUNTRIES = ["china", "us", "uk", "russia", "ukraine", "israel", "palestine",
             "iran", "lebanon", "france", "germany", "italy", "spain",
             "netherlands", "poland", "finland", "turkey", "india", "japan", "kenya"]
DEFAULT_COUNTRIES = ["china", "us", "uk", "russia", "ukraine", "israel", "iran"]


def http(url, referer=None, timeout=None, retries=None):
    """GET 字节；超时/网络错误重试，4xx 立即失败。"""
    timeout = REQUEST_TIMEOUT if timeout is None else timeout
    retries = REQUEST_RETRIES if retries is None else retries
    headers = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        **({"Referer": referer} if referer else {}),
    }
    last_exc = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if 400 <= exc.code < 500 or attempt >= retries:
                raise
            last_exc = exc
        except Exception as exc:  # URLError / TimeoutError / OSError ...
            if attempt >= retries:
                raise
            last_exc = exc
        time.sleep(0.5 * (attempt + 1))
    raise last_exc  # pragma: no cover


def http_json(url, referer=None, timeout=None):
    return json.loads(http(url, referer, timeout).decode("utf-8", "replace"))


def clean_link(url):
    """个别源把域名前缀重复拼进链接（…pravda.com.uahttps://www.pravda.com.ua/news/…），
    取后半段完整的那个。"""
    url = (url or "").strip()
    if not url:
        return ""
    idx = url.find("http", 5)
    if idx > 0 and url[:idx].rstrip("/") in url[idx:]:
        return url[idx:]
    return url


def strip_tags(text, limit=300):
    """RSS 摘要常带 HTML 标签：去标签 + 解码实体，压成一行纯文本。"""
    out, in_tag = [], False
    for ch in text or "":
        if ch == "<":
            in_tag = True
        elif ch == ">":
            in_tag = False
        elif not in_tag:
            out.append(ch)
    plain = html_mod.unescape("".join(out))
    return " ".join(plain.split())[:limit]


def parse_pub_time(value):
    """解析 RFC822 / ISO8601 / 常见 'YYYY-MM-DD HH:MM[:SS]'；失败返回 None。"""
    s = (value or "").strip()
    if not s:
        return None
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except Exception:
            continue
    return None


def filter_recent(items, hours):
    """按 --hours 过滤过期条目；无时间/解析失败保留（fail-open）。"""
    if not hours or hours <= 0:
        return items
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    out = []
    for it in items:
        dt = parse_pub_time(it.get("time") or it.get("captured_at"))
        if dt is None or dt >= cutoff:
            out.append(it)
    return out


def rss_items(url, limit, hours=0):
    """极简 RSS 2.0 / Atom 解析：标题、链接、时间、摘要。"""
    root = ET.fromstring(http(url))
    items = []
    for node in root.iter():
        tag = node.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        title = link = alt_link = when = digest = ""
        for child in node:
            name = child.tag.split("}")[-1]
            if name == "title":
                title = strip_tags(child.text or "", 200)
            elif name == "link":
                href = (child.get("href") or child.text or "").strip()
                rel = (child.get("rel") or "").lower()
                if href and not link and rel in ("", "alternate"):
                    link = href
                elif href and not alt_link:
                    alt_link = href
            elif name in ("pubDate", "published", "updated", "date"):
                when = (child.text or "").strip()
            elif name in ("description", "summary", "content", "encoded"):
                if not digest:
                    digest = strip_tags(child.text or "", 200)
        if not link:
            link = alt_link
        if not title:
            continue
        item = {"title": title, "url": link, "time": when}
        if digest:
            item["digest"] = digest
        if hours and hours > 0:
            dt = parse_pub_time(when)
            if dt is not None and dt < datetime.now(timezone.utc) - timedelta(hours=hours):
                continue
        items.append(item)
        if len(items) >= limit:
            break
    return items


# ---- 全球头条：The Hear ------------------------------------------------

def fetch_hear(country, limit):
    data = http_json(f"https://www.thehear.org/api/country-view/{country}")
    headlines = [{
        "source": h.get("sourceLabel", ""),
        "headline": strip_tags(h.get("headline", ""), 220),
        "subtitle": strip_tags(h.get("subtitle", ""), 160),
        "link": clean_link(h.get("link", "")),
        "captured_at": h.get("capturedAt", ""),
    } for h in (data.get("headlines") or [])[:limit]]
    overview = ((data.get("overviews") or {}).get("current") or {}).get("summary", "")
    return {
        "country": country,
        "country_name": data.get("countryName", country),
        "as_of_utc": data.get("asOfUtc", ""),
        "source_count": len(data.get("headlines") or []),
        "headlines": headlines,
        "ai_overview": strip_tags(overview, 600),
    }


# ---- 国内热点源 --------------------------------------------------------

def fetch_weibo(limit):
    data = http_json("https://weibo.com/ajax/side/hotSearch", referer="https://weibo.com/")
    out = []
    for item in (data.get("data") or {}).get("realtime") or []:
        word = item.get("word") or item.get("note")
        if not word:
            continue
        out.append({
            "title": word,
            "url": f"https://s.weibo.com/weibo?q={urllib.parse.quote('#' + word + '#')}&Refer=top",
            "heat": str(item.get("num") or item.get("raw_hot") or ""),
        })
        if len(out) >= limit:
            break
    return out


def fetch_tencent(limit):
    data = http_json("https://i.news.qq.com/web_backend/v2/getTagInfo?tagId=aEWqxLtdgmQ%3D",
                     referer="https://news.qq.com/")
    out = []
    for tab in (data.get("data") or {}).get("tabs") or []:
        for entry in tab.get("articleList") or []:
            title = entry.get("title") or entry.get("short_title")
            if not title:
                continue
            link = (entry.get("link_info") or {}).get("url", "")
            out.append({
                "title": strip_tags(title, 160),
                "url": link,
                "time": entry.get("publish_time", ""),
                "digest": strip_tags(entry.get("desc", ""), 160),
            })
            if len(out) >= limit:
                return out
    return out


def fetch_wallstreetcn(limit):
    urls = (
        "https://api-one-wscn.awtmt.com/apiv1/content/information-flow"
        "?channel=global-channel&accept=article&limit=30",
        "https://api-one.wallstcn.com/apiv1/content/information-flow"
        "?channel=global-channel&accept=article&limit=30",
    )
    data, last_exc = None, None
    for url in urls:
        try:
            data = http_json(url)
            break
        except Exception as exc:  # 域名 DNS 不稳定时换备用域
            last_exc = exc
    if data is None:
        raise last_exc or RuntimeError("wallstreetcn: empty response")
    out = []
    for item in (data.get("data") or {}).get("items") or []:
        res = item.get("resource") or {}
        title = res.get("title") or res.get("content_short")
        if not title:
            continue
        ts = res.get("display_time") or 0
        out.append({
            "title": strip_tags(title, 160),
            "url": res.get("uri") or res.get("web_uri") or "",
            "time": datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if ts else "",
        })
        if len(out) >= limit:
            break
    return out


CN_SOURCES = {
    "weibo": ("微博热搜", fetch_weibo),
    "tencent": ("腾讯新闻", fetch_tencent),
    "wallstreetcn": ("华尔街见闻", fetch_wallstreetcn),
    "sspai": ("少数派", lambda n: rss_items("https://sspai.com/feed", n)),
    "infoq": ("InfoQ 中文", lambda n: rss_items("https://www.infoq.cn/feed.xml", n)),
}
INTL_RSS = {
    "france24": ("France 24", "https://www.france24.com/en/rss"),
}


def parse_groups(raw):
    groups = set()
    for g in (x.strip().lower() for x in raw.split(",") if x.strip()):
        if g == "all":
            groups |= {"hear", "cn", "intl"}
        elif g == "both":
            groups |= {"cn", "intl"}
        elif g in ("hear", "cn", "intl"):
            groups.add(g)
        else:
            raise argparse.ArgumentTypeError(
                f"unknown source group: {g}（可选 hear/cn/intl/both/all）")
    return groups


def item_count(group, value):
    if isinstance(value, dict):
        if group == "hear":
            return len(value.get("headlines") or [])
        return len(value.get("items") or [])
    return len(value or [])


def run_task(fn):
    """在线程里执行单个抓取任务，返回 (ok, value_or_exc, elapsed_ms)。"""
    t0 = time.time()
    try:
        return True, fn(), int((time.time() - t0) * 1000)
    except Exception as exc:  # noqa: BLE001
        return False, exc, int((time.time() - t0) * 1000)


def main():
    ap = argparse.ArgumentParser(description="全球头条 + 国内热点抓取（零依赖）")
    ap.add_argument("--countries", default=",".join(DEFAULT_COUNTRIES),
                    help="The Hear 国家键，逗号分隔；all = 全部 20 国；none = 不抓。"
                         "默认热区：" + ",".join(DEFAULT_COUNTRIES))
    ap.add_argument("--sources", default="hear,cn,intl",
                    help="源分组：hear / cn / intl / both(=cn+intl) / all，逗号分隔（默认 hear,cn,intl）")
    ap.add_argument("--skip", nargs="*", default=[],
                    help="跳过的源键，如 weibo tencent（仅对 cn/intl 生效）")
    ap.add_argument("--limit", type=int, default=5, help="每个源取几条，默认 5")
    ap.add_argument("--hours", type=float, default=48.0,
                    help="时效过滤：只保留 N 小时内的条目（0=不过滤；无时间的条目保留；默认 48）")
    ap.add_argument("--timeout", type=float, default=12.0, help="单次 HTTP 超时秒数（默认 12）")
    ap.add_argument("--retries", type=int, default=1, help="超时/网络错误重试次数（默认 1）")
    ap.add_argument("--workers", type=int, default=8, help="并发数（默认 8）")
    ap.add_argument("--check", action="store_true", help="源健康检查：文本输出各源 ok/fail 与耗时")
    ap.add_argument("--list", action="store_true", help="列出国家键与源键后退出")
    args = ap.parse_args()

    if args.list:
        print("The Hear 国家键:", ", ".join(COUNTRIES))
        print("热区默认:", ", ".join(DEFAULT_COUNTRIES))
        print("源分组: hear(全球头条) / cn(国内) / intl(国际) / both / all")
        print("国内源:", ", ".join(f"{k}({v[0]})" for k, v in CN_SOURCES.items()))
        print("国际源:", ", ".join(f"{k}({v[0]})" for k, v in INTL_RSS.items()))
        print(f"默认: sources=hear,cn,intl  hours={args.hours:g}  timeout={args.timeout:g}s  "
              f"retries={args.retries}  workers={args.workers}")
        return

    if args.limit < 1:
        ap.error("--limit 必须 >= 1")
    if args.workers < 1:
        ap.error("--workers 必须 >= 1")
    if args.retries < 0:
        ap.error("--retries 必须 >= 0")

    try:
        groups = parse_groups(args.sources)
    except argparse.ArgumentTypeError as exc:
        ap.error(str(exc))
    if not groups:
        ap.error("--sources 不能为空（可选 hear/cn/intl/both/all）")

    global REQUEST_TIMEOUT, REQUEST_RETRIES
    REQUEST_TIMEOUT = args.timeout
    REQUEST_RETRIES = args.retries

    errors = []
    raw_countries = args.countries.strip().lower()
    if "hear" not in groups or raw_countries in ("none", "-", ""):
        wanted = []
    elif raw_countries == "all":
        wanted = list(COUNTRIES)
    else:
        wanted = [c.strip() for c in args.countries.split(",") if c.strip()]

    # 任务清单：保持输出顺序与任务顺序一致
    tasks = []  # (group, key, fn)
    for country in wanted:
        if country not in COUNTRIES:
            errors.append(f"unknown country key: {country}")
            continue
        tasks.append(("hear", country, lambda c=country: fetch_hear(c, args.limit)))

    skip = set(args.skip)
    if "cn" in groups:
        for key, (label, fn) in CN_SOURCES.items():
            if key in skip:
                continue
            tasks.append(("cn", key, lambda f=fn: filter_recent(f(args.limit), args.hours)))
    if "intl" in groups:
        for key, (label, url) in INTL_RSS.items():
            if key in skip:
                continue
            tasks.append(("intl", key, lambda u=url: rss_items(u, args.limit, args.hours)))

    t0 = time.time()
    results = {}  # (group,key) -> (ok, value_or_exc, elapsed_ms)
    if tasks:
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=min(args.workers, len(tasks))) as pool:
            futs = {pool.submit(run_task, fn): (group, key) for group, key, fn in tasks}
            for fut in concurrent.futures.as_completed(futs):
                results[futs[fut]] = fut.result()

    # 按任务顺序归位 + 记录失败
    out = {"hear": {}, "cn": {}, "intl": {}}
    ordered_errors = list(errors)
    for group, key, _fn in tasks:
        ok, val, ms = results.get((group, key),
                                  (False, RuntimeError("missing result"), 0))
        if not ok:
            ordered_errors.append(f"{group}/{key}: {type(val).__name__}: {str(val)[:200]}")
            continue
        labels = CN_SOURCES if group == "cn" else (INTL_RSS if group == "intl" else {})
        if not labels:
            out[group][key] = val
        else:
            label = labels[key][0]
            items = val
            if not items:
                ordered_errors.append(f"{key}: 0 items (hours={args.hours:g})")
            else:
                out[group][key] = {"label": label, "items": items}

    elapsed_ms = int((time.time() - t0) * 1000)

    if args.check:
        print(f"[check] sources={','.join(sorted(groups))}  countries={','.join(wanted) or '-'}  "
              f"elapsed={elapsed_ms}ms")
        bad = 0
        for group, key, _fn in tasks:
            ok, val, ms = results.get((group, key),
                                      (False, RuntimeError("missing"), 0))
            if ok:
                print(f"  [ok]   {group}/{key}: {item_count(group, val)} items ({ms}ms)")
            else:
                bad += 1
                print(f"  [fail] {group}/{key}: {type(val).__name__}: {str(val)[:160]} ({ms}ms)")
        for e in ordered_errors:
            if e.startswith("unknown "):
                print(f"  [fail] {e}")
                bad += 1
        print(f"[check] {'全部可用' if bad == 0 else f'{bad} 个源失败'}")
        return 1 if bad else 0

    result = {
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "limit_per_source": args.limit,
        "hours": args.hours,
        "elapsed_ms": elapsed_ms,
        "hear": out["hear"],
        "cn": out["cn"],
        "intl": out["intl"],
        "errors": ordered_errors,
    }
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
