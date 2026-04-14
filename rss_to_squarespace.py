#!/usr/bin/env python3
"""
RSS to Squarespace Importer
============================
Fetches new posts from a TidBITS RSS feed and generates a WordPress-format
XML file that can be imported into Squarespace.

Usage:
    python3 rss_to_squarespace.py

To import into Squarespace:
    1. Log into your Squarespace admin
    2. Go to Settings > Import & Export > Import
    3. Choose "WordPress" then click "Advanced"
    4. Upload the generated XML file
    5. Leave processor as "Standard WordPress"
    6. Click "Begin Import"
    7. Check "Not Linked" section in Pages panel
"""

import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
import urllib.request
import json
import os
import sys
import re

# ============================================================
# CONFIGURATION - Edit these values
# ============================================================

RSS_FEED_URL = "https://tcn.tidbits.com/category/apple-pros/feed/?memberkey=5335a0b77ac84ae94b12814517660276"

OUTPUT_DIR = os.path.expanduser("~/Desktop")

TRACKING_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "imported_posts.json")

# ============================================================
# END CONFIGURATION
# ============================================================


def load_imported_posts():
    if os.path.exists(TRACKING_FILE):
        with open(TRACKING_FILE, "r") as f:
            return json.load(f)
    return []


def save_imported_posts(guids):
    with open(TRACKING_FILE, "w") as f:
        json.dump(guids, f, indent=2)


def fetch_rss(url):
    print("Fetching RSS feed...")
    req = urllib.request.Request(url, headers={"User-Agent": "RSS-to-Squarespace/1.0"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return ET.parse(response)


def rss_date_to_wp_format(rss_date_str):
    """Convert 'Fri, 03 Apr 2026 17:08:08 +0000' to '2026-04-03 17:08:08'"""
    if not rss_date_str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        dt = parsedate_to_datetime(rss_date_str)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_rss_items(tree):
    ns = {
        "content": "http://purl.org/rss/1.0/modules/content/",
        "dc": "http://purl.org/dc/elements/1.1/",
        "media": "http://search.yahoo.com/mrss/",
    }

    items = []
    for item in tree.findall(".//item"):
        title = item.findtext("title", "")
        link = item.findtext("link", "")
        guid = item.findtext("guid", link)
        pub_date = item.findtext("pubDate", "")
        creator = item.findtext("dc:creator", "TidBITS", ns)
        description = item.findtext("description", "")
        content_encoded = item.findtext("content:encoded", description, ns)

        skip_cats = {"Restricted Content", "APros Archive", "ASMC", "ASMC Archive"}
        categories = [
            cat.text for cat in item.findall("category")
            if cat.text and cat.text not in skip_cats
        ]

        featured_image = ""
        media_content = item.find("media:content", ns)
        if media_content is not None:
            featured_image = media_content.get("url", "")
        if not featured_image:
            enclosure = item.find("enclosure")
            if enclosure is not None and enclosure.get("type", "").startswith("image/"):
                featured_image = enclosure.get("url", "")

        slug = link.rstrip("/").split("/")[-1] if link else ""
        wp_date = rss_date_to_wp_format(pub_date)

        items.append({
            "title": title,
            "link": link,
            "guid": guid,
            "pub_date": pub_date,
            "wp_date": wp_date,
            "creator": creator,
            "content": content_encoded,
            "description": description,
            "categories": categories,
            "featured_image": featured_image,
            "slug": slug,
        })

    return items


def escape_cdata(text):
    if not text:
        return ""
    return text.replace("]]>", "]]]]><![CDATA[>")


def build_wordpress_xml(posts):
    authors = list(set(p["creator"] for p in posts))

    wxr = """<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0"
    xmlns:excerpt="http://wordpress.org/export/1.2/excerpt/"
    xmlns:content="http://purl.org/rss/1.0/modules/content/"
    xmlns:wfw="http://wellformedweb.org/CommentAPI/"
    xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:wp="http://wordpress.org/export/1.2/">
<channel>
    <title>Blog</title>
    <link>https://tcn.tidbits.com</link>
    <description>Syndicated content for Apple professionals</description>
    <language>en-US</language>
    <wp:wxr_version>1.2</wp:wxr_version>
    <wp:base_site_url>https://tcn.tidbits.com</wp:base_site_url>
    <wp:base_blog_url>https://tcn.tidbits.com</wp:base_blog_url>
"""

    for i, author in enumerate(authors, 1):
        author_slug = re.sub(r'[^a-z0-9]+', '-', author.lower()).strip('-')
        wxr += f"""
    <wp:author>
        <wp:author_id>{i}</wp:author_id>
        <wp:author_login><![CDATA[{author_slug}]]></wp:author_login>
        <wp:author_email><![CDATA[]]></wp:author_email>
        <wp:author_display_name><![CDATA[{author}]]></wp:author_display_name>
        <wp:author_first_name><![CDATA[]]></wp:author_first_name>
        <wp:author_last_name><![CDATA[]]></wp:author_last_name>
    </wp:author>"""

    all_categories = set()
    for post in posts:
        all_categories.update(post["categories"])

    for i, cat in enumerate(sorted(all_categories), 1):
        cat_slug = re.sub(r'[^a-z0-9]+', '-', cat.lower()).strip('-')
        wxr += f"""
    <wp:category>
        <wp:term_id>{i}</wp:term_id>
        <wp:category_nicename><![CDATA[{cat_slug}]]></wp:category_nicename>
        <wp:category_parent><![CDATA[]]></wp:category_parent>
        <wp:cat_name><![CDATA[{cat}]]></wp:cat_name>
    </wp:category>"""

    for i, post in enumerate(posts, 1):
        title = escape_cdata(post["title"])
        description = escape_cdata(post["description"])
        creator = escape_cdata(post["creator"])

        # Prepend featured image to post body
        raw_content = post["content"]
        if post["featured_image"]:
            raw_content = f'<img src="{post["featured_image"]}" alt="{post["title"]}" />\n{raw_content}'
        content = escape_cdata(raw_content)

        cat_tags = ""
        for cat in post["categories"]:
            cat_slug = re.sub(r'[^a-z0-9]+', '-', cat.lower()).strip('-')
            cat_tags += f"""
        <category domain="category" nicename="{cat_slug}"><![CDATA[{cat}]]></category>"""

        wxr += f"""
    <item>
        <title>{title}</title>
        <link>{post["link"]}</link>
        <pubDate>{post["pub_date"]}</pubDate>
        <dc:creator><![CDATA[{creator}]]></dc:creator>
        <guid isPermaLink="false">{post["guid"]}</guid>
        <description></description>
        <content:encoded><![CDATA[{content}]]></content:encoded>
        <excerpt:encoded><![CDATA[{description}]]></excerpt:encoded>
        <wp:post_id>{i}</wp:post_id>
        <wp:post_date><![CDATA[{post["wp_date"]}]]></wp:post_date>
        <wp:post_date_gmt><![CDATA[{post["wp_date"]}]]></wp:post_date_gmt>
        <wp:comment_status><![CDATA[closed]]></wp:comment_status>
        <wp:ping_status><![CDATA[closed]]></wp:ping_status>
        <wp:post_name><![CDATA[{post["slug"]}]]></wp:post_name>
        <wp:status><![CDATA[draft]]></wp:status>
        <wp:post_parent>0</wp:post_parent>
        <wp:menu_order>0</wp:menu_order>
        <wp:post_type><![CDATA[post]]></wp:post_type>
        <wp:post_password><![CDATA[]]></wp:post_password>
        <wp:is_sticky>0</wp:is_sticky>{cat_tags}
    </item>"""

    wxr += """
</channel>
</rss>"""

    return wxr


def main():
    imported_guids = load_imported_posts()
    print(f"Previously imported: {len(imported_guids)} posts")

    try:
        tree = fetch_rss(RSS_FEED_URL)
    except Exception as e:
        print(f"Error fetching RSS feed: {e}")
        sys.exit(1)

    all_posts = parse_rss_items(tree)
    print(f"Found {len(all_posts)} posts in feed")

    new_posts = [p for p in all_posts if p["guid"] not in imported_guids]

    if not new_posts:
        print("\nNo new posts to import. You're up to date!")
        return

    print(f"\n{len(new_posts)} new post(s) to import:")
    for p in new_posts:
        print(f"  - {p['title']}")

    xml_content = build_wordpress_xml(new_posts)

    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    filename = f"squarespace_import_{timestamp}.xml"
    filepath = os.path.join(OUTPUT_DIR, filename)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(xml_content)

    print(f"\nXML file saved to: {filepath}")

    new_guids = [p["guid"] for p in new_posts]
    imported_guids.extend(new_guids)
    save_imported_posts(imported_guids)
    print(f"Tracking updated ({len(imported_guids)} total posts tracked)")

    print(f"""
=====================================================
  Next step: Import into Squarespace

  1. Log into your Squarespace admin
  2. Go to Settings > Import & Export > Import
  3. Choose "WordPress" then click "Advanced"
  4. Upload: {filename}
  5. Leave processor as "Standard WordPress"
  6. Click "Begin Import"
  7. Check "Not Linked" in the Pages panel
=====================================================
""")


if __name__ == "__main__":
    main()
