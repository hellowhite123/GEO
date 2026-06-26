"""
GEO 网页解析器 - 第一个练习项目
================================
功能：抓取任意网页，提取与 GEO（生成式引擎优化）相关的关键信息，
      生成结构化报告。

提取内容：
  1. <title> 标题
  2. <meta name="description"> 描述
  3. 所有 <h1> 标签
  4. 所有 <script type="application/ld+json"> JSON-LD 结构化数据
  5. 语义化 HTML5 标签使用情况（article, main, section, nav...）
  6. Open Graph 标签（og:title, og:description...）
  7. canonical 链接、robots 指令
  8. llms.txt / llms.json 是否存在

用法：
  python geo_scraper.py https://example.com
  python geo_scraper.py https://example.com --csv report.csv
"""

import sys
import json
import csv
import argparse
from datetime import datetime
from urllib.parse import urljoin, urlparse

# 修复 Windows 终端编码问题，确保中文和特殊符号正常输出
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import requests
from bs4 import BeautifulSoup


# ============================================================
# 1. 抓取网页
# ============================================================
def fetch_page(url, timeout=15):
    """发起 HTTP 请求，返回 HTML 文本。"""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        )
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    # 从响应头推断编码，避免乱码
    resp.encoding = resp.apparent_encoding
    return resp.text, resp.status_code, dict(resp.headers)


# ============================================================
# 2. 解析页面，提取 GEO 关键信息
# ============================================================
def parse_geo_elements(html, base_url):
    """用 BeautifulSoup 解析 HTML，提取 GEO 相关字段。"""
    soup = BeautifulSoup(html, "lxml")
    result = {}

    # --- 基础信息 ---
    result["url"] = base_url
    result["fetched_at"] = datetime.now().isoformat(timespec="seconds")

    # title
    title_tag = soup.find("title")
    result["title"] = title_tag.get_text(strip=True) if title_tag else ""

    # meta description
    meta_desc = soup.find("meta", attrs={"name": "description"})
    result["meta_description"] = meta_desc.get("content", "") if meta_desc else ""

    # 所有 h1
    h1_tags = soup.find_all("h1")
    result["h1_list"] = [h.get_text(strip=True) for h in h1_tags]
    result["h1_count"] = len(h1_tags)

    # --- JSON-LD 结构化数据（GEO 核心） ---
    ld_scripts = soup.find_all("script", type="application/ld+json")
    jsonld_blocks = []
    for script in ld_scripts:
        raw = script.string or script.get_text() or ""
        raw = raw.strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
            jsonld_blocks.append(data)
        except json.JSONDecodeError:
            # 有些网站把多个对象塞在一个 script 里，或者有注释干扰
            jsonld_blocks.append({"_parse_error": raw[:200]})
    result["jsonld_blocks"] = jsonld_blocks
    result["jsonld_count"] = len(jsonld_blocks)
    # 汇总所有 Schema 类型
    schema_types = []
    for block in jsonld_blocks:
        if isinstance(block, dict):
            t = block.get("@type", "")
            if isinstance(t, list):
                schema_types.extend(t)
            elif t:
                schema_types.append(t)
        elif isinstance(block, list):
            for item in block:
                if isinstance(item, dict):
                    t = item.get("@type", "")
                    if isinstance(t, list):
                        schema_types.extend(t)
                    elif t:
                        schema_types.append(t)
    result["schema_types"] = schema_types

    # --- 语义化 HTML5 标签（AI 引擎更容易理解结构） ---
    semantic_tags = ["article", "main", "section", "nav", "header", "footer", "aside", "figure"]
    semantic_usage = {}
    for tag in semantic_tags:
        semantic_usage[tag] = len(soup.find_all(tag))
    result["semantic_html"] = semantic_usage
    result["semantic_tag_count"] = sum(semantic_usage.values())

    # --- Open Graph 标签 ---
    og_tags = {}
    for meta in soup.find_all("meta"):
        prop = meta.get("property", "")
        if prop.startswith("og:"):
            og_tags[prop] = meta.get("content", "")
    result["open_graph"] = og_tags

    # --- canonical & robots ---
    canonical = soup.find("link", rel="canonical")
    result["canonical"] = canonical.get("href", "") if canonical else ""

    robots_meta = soup.find("meta", attrs={"name": "robots"})
    result["robots_meta"] = robots_meta.get("content", "") if robots_meta else ""

    # --- 标题层级结构（heading outline） ---
    headings = []
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        headings.append({"level": tag.name, "text": tag.get_text(strip=True)})
    result["heading_outline"] = headings
    result["heading_count"] = len(headings)

    # --- 图片 alt 属性检查（AI 可访问性信号） ---
    images = soup.find_all("img")
    images_with_alt = [img for img in images if img.get("alt", "").strip()]
    result["image_total"] = len(images)
    result["image_with_alt"] = len(images_with_alt)

    # --- 链接统计 ---
    links = soup.find_all("a", href=True)
    internal = []
    external = []
    parsed_base = urlparse(base_url)
    base_domain = parsed_base.netloc
    for a in links:
        href = a.get("href", "")
        full_url = urljoin(base_url, href)
        link_domain = urlparse(full_url).netloc
        if link_domain == base_domain:
            internal.append(full_url)
        else:
            external.append(full_url)
    result["internal_link_count"] = len(set(internal))
    result["external_link_count"] = len(set(external))

    return result


# ============================================================
# 3. 计算 GEO 基础评分（简化版，用于快速诊断）
# ============================================================
def calc_geo_score(data):
    """根据提取的数据计算一个 0-100 的 GEO 基础分。"""
    score = 0
    checks = []

    # title 存在且长度合理
    if data["title"] and 10 <= len(data["title"]) <= 60:
        score += 10
        checks.append("title 长度合理")
    elif data["title"]:
        score += 5
        checks.append("title 存在但长度需优化")

    # meta description
    if data["meta_description"] and len(data["meta_description"]) >= 50:
        score += 10
        checks.append("meta description 完整")
    elif data["meta_description"]:
        score += 5

    # JSON-LD 结构化数据
    if data["jsonld_count"] > 0:
        score += min(25, data["jsonld_count"] * 10)
        checks.append(f"有 {data['jsonld_count']} 个 JSON-LD 块")
    else:
        checks.append("缺少 JSON-LD 结构化数据")

    # 语义化 HTML
    if data["semantic_tag_count"] >= 3:
        score += 15
        checks.append("语义化 HTML 使用充分")
    elif data["semantic_tag_count"] > 0:
        score += 8

    # H1 唯一
    if data["h1_count"] == 1:
        score += 10
        checks.append("有且仅有一个 H1")
    elif data["h1_count"] == 0:
        checks.append("缺少 H1 标签")

    # Open Graph
    if data["open_graph"]:
        score += min(10, len(data["open_graph"]) * 2)
        checks.append(f"有 {len(data['open_graph'])} 个 OG 标签")

    # 图片 alt
    if data["image_total"] > 0:
        alt_ratio = data["image_with_alt"] / data["image_total"]
        score += int(10 * alt_ratio)
        if alt_ratio < 0.5:
            checks.append(f"仅 {data['image_with_alt']}/{data['image_total']} 图片有 alt")

    # canonical
    if data["canonical"]:
        score += 5
        checks.append("有 canonical 标签")

    # heading 层级
    if data["heading_count"] >= 3:
        score += 5

    return min(100, score), checks


# ============================================================
# 4. 输出报告
# ============================================================
def save_json_report(data, filepath):
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def save_csv_summary(data, filepath):
    """把关键字段写入 CSV（适合批量对比多个网站）。"""
    row = {
        "url": data["url"],
        "title": data["title"],
        "meta_description": data["meta_description"][:80],
        "h1_count": data["h1_count"],
        "jsonld_count": data["jsonld_count"],
        "schema_types": ", ".join(data["schema_types"]),
        "semantic_tag_count": data["semantic_tag_count"],
        "og_tag_count": len(data["open_graph"]),
        "image_total": data["image_total"],
        "image_with_alt": data["image_with_alt"],
        "internal_links": data["internal_link_count"],
        "external_links": data["external_link_count"],
        "has_canonical": "yes" if data["canonical"] else "no",
        "geo_score": data["geo_score"],
    }
    with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=row.keys())
        writer.writeheader()
        writer.writerow(row)


def print_summary(data):
    """在终端打印一份可读的摘要。"""
    print("=" * 60)
    print(f"  GEO 审计报告 — {data['url']}")
    print("=" * 60)
    print(f"  抓取时间:    {data['fetched_at']}")
    print(f"  页面标题:    {data['title'][:60]}")
    print(f"  Meta描述:    {data['meta_description'][:60]}...")
    print(f"  H1 数量:     {data['h1_count']}")
    for i, h1 in enumerate(data["h1_list"]):
        print(f"    H1[{i}]:    {h1[:50]}")
    print(f"  JSON-LD块:   {data['jsonld_count']}")
    if data["schema_types"]:
        print(f"    Schema类型: {', '.join(data['schema_types'])}")
    print(f"  语义化标签:  {data['semantic_tag_count']} 个")
    for tag, count in data["semantic_html"].items():
        if count > 0:
            print(f"    {tag}: {count}")
    print(f"  OG标签:      {len(data['open_graph'])} 个")
    print(f"  图片alt:     {data['image_with_alt']}/{data['image_total']}")
    print(f"  内链/外链:   {data['internal_link_count']}/{data['external_link_count']}")
    print(f"  Canonical:   {'有' if data['canonical'] else '无'}")
    print("-" * 60)
    print(f"  GEO 基础评分: {data['geo_score']}/100")
    for c in data["geo_checks"]:
        print(f"    • {c}")
    print("=" * 60)


# ============================================================
# 5. 主程序
# ============================================================
def main():
    parser = argparse.ArgumentParser(description="GEO 网页解析器 - 提取页面 GEO 相关信息")
    parser.add_argument("url", help="要分析的网页 URL，如 https://example.com")
    parser.add_argument("--csv", help="可选：同时输出 CSV 摘要到此路径")
    parser.add_argument("--json", help="可选：输出完整 JSON 报告到此路径")
    args = parser.parse_args()

    url = args.url
    if not url.startswith("http"):
        url = "https://" + url

    print(f"正在抓取: {url} ...")

    # 抓取
    try:
        html, status, headers = fetch_page(url)
    except requests.RequestException as e:
        print(f"抓取失败: {e}")
        sys.exit(1)

    print(f"HTTP 状态码: {status}")

    # 解析
    data = parse_geo_elements(html, url)

    # 评分
    score, checks = calc_geo_score(data)
    data["geo_score"] = score
    data["geo_checks"] = checks

    # 打印摘要
    print_summary(data)

    # 保存报告
    json_path = args.json or "reports/geo_report.json"
    csv_path = args.csv or "reports/geo_summary.csv"
    save_json_report(data, json_path)
    save_csv_summary(data, csv_path)
    print(f"\nJSON 报告已保存: {json_path}")
    print(f"CSV 摘要已保存: {csv_path}")


if __name__ == "__main__":
    main()
