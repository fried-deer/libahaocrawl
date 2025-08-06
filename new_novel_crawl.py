import requests
import re
import json
import concurrent.futures
from tqdm import tqdm
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import time
import os

session = requests.Session()
retry_strategy = Retry(
    total=3,
    backoff_factor=0.1,
    status_forcelist=[429, 500, 502, 503, 504]
)

adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=100, pool_maxsize=100)
session.mount("https://", adapter)
session.mount("http://", adapter)

session.headers.update({
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9',
    'Connection': 'keep-alive'
})


def information_get_url(url):
    print("🔍 正在获取小说信息...")
    try:
        url_data = session.get(url, timeout=10).text
        print("✅ 小说信息获取成功！")
    except Exception as e:
        print(f"❌ 获取小说信息失败: {e}")
        return {}

    meta_properties = {
        'og:title': 'title',
        'og:description': 'description',
        'og:novel:category': 'category',
        'og:novel:author': 'author',
        'og:novel:book_name': 'book_name',
        'og:novel:read_url': 'read_url',
        'og:novel:url': 'url',
        'og:novel:status': 'status',
        'og:novel:update_time': 'update_time',
        'og:novel:lastest_chapter_name': 'latest_chapter_name',
        'og:novel:lastest_chapter_url':'latest_chapter_url'
    }

    novel_info = {}

    for prop, key in meta_properties.items():
        pattern = f'<meta property="{prop}" content="(.*?)">' 
        match = re.search(pattern, url_data)
        if match:
            novel_info[key] = match.group(1)

    novel_json = json.dumps(novel_info, ensure_ascii=False, indent=4)
    return novel_json


def fetch_chapter_page(chapter_url, content_pattern):
    """获取单页内容"""
    try:
        response = session.get(chapter_url, timeout=15)
        response.encoding = 'utf-8'
        match = re.search(content_pattern, response.text, re.DOTALL)
        if match:
            content = match.group(1).strip()
            content = content.replace('<p>', '').replace('</p>', '\n')
            return content
        return None
    except Exception as e:
        print(f"⚠️ 获取页面内容失败: {chapter_url}, 错误: {e}")
        return None


def process_chapter(url, page_pattern, content_pattern, temp_dir, chapter_index):
    """处理单个章节并保存为临时文件"""
    try:
        response = session.get(url, timeout=10)
        response.encoding = 'utf-8'
        match = re.search(page_pattern, response.text)
        if not match:
            print(f"⚠️ 未找到章节信息，跳过该章节: {url}")
            return None, None

        page_info = match.group(1)
        final_page = int(match.group(2))
        url_base = url[:-5]
        
        contents = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as page_executor:
            page_futures = {
                page_executor.submit(fetch_chapter_page, f'{url_base}_{i}.html', content_pattern): i
                for i in range(0, final_page)
            }
            for future in concurrent.futures.as_completed(page_futures):
                content = future.result()
                if content:
                    contents.append((page_futures[future], content))
            contents.sort(key=lambda x: x[0])
            contents = [content for _, content in contents]

        if contents:
            temp_file = os.path.join(temp_dir, f"{chapter_index:04d}.txt")
            with open(temp_file, 'w', encoding='utf-8') as f:
                f.write(page_info)
                f.write('\n')
                f.write('\n'.join(contents))
                f.write('\n')
            return page_info, temp_file
        return None, None
    except Exception as e:
        print(f"⚠️ 处理章节失败: {url}, 错误: {e}")
        return None, None


def get_novel_content(urls, file):
    content_pattern = r'<div class="chapter-content" id="chapterContent">(.*?)<a href'
    page_pattern = r'<h2>(.*?)</h2>\((?:\d+)/(\d+)\)'
    total_chapters = len(urls)
    print(f"📚 准备爬取 {total_chapters} 个章节...\n")

    temp_dir = f"temp_{int(time.time())}"
    os.makedirs(temp_dir, exist_ok=True)
    temp_files = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as executor:
        futures = {
            executor.submit(process_chapter, url, page_pattern, content_pattern, temp_dir, i): i
            for i, url in enumerate(urls)
        }

        for future in tqdm(concurrent.futures.as_completed(futures), total=total_chapters, desc="📖 章节进度", unit="章"):
            i = futures[future]
            try:
                page_info, temp_file = future.result()
                if page_info and temp_file:
                    print(f"✅ 已完成章节 {i+1}/{total_chapters}: {page_info} 👌")
                    temp_files.append((i, temp_file))
                else:
                    print(f"⚠️ 章节 {i+1} 未生成内容")
            except Exception as e:
                print(f"❌ 章节 {i+1} 处理失败: {e}")

    print("🔄 正在合并章节文件...")
    temp_files.sort(key=lambda x: x[0])
    with open(file, 'w', encoding='utf-8') as outfile:
        for _, temp_file in temp_files:
            with open(temp_file, 'r', encoding='utf-8') as infile:
                outfile.write(infile.read())
            os.remove(temp_file)
    os.rmdir(temp_dir)
    print(f"🎉 所有章节合并完成！文件已保存至: {file}")

def novel_list_create(dict_data):
    print("🔗 正在生成章节URL列表...")
    try:
        latest_chapter_url = dict_data["latest_chapter_url"]
        url_pattern = r'https://www\.libahao\.com/book/(.*?)/(\d+)\.html'
        url_match = re.match(url_pattern, latest_chapter_url)
        book_id = url_match.group(1)
        chapter_id = int(url_match.group(2))
        print(f"📚 书籍ID: {book_id}")
        print(f"📈 最新章节号: {chapter_id}")
        chapter_urls = [f"https://www.libahao.com/book/{book_id}/{i}.html" for i in range(1, chapter_id + 1)]
        print(f"✅ 成功生成 {len(chapter_urls)} 个章节URL 🌟\n")
        return chapter_urls
    except Exception as e:
        print(f"❌ 生成章节URL列表失败: {e}")
        return []

if __name__ == "__main__":
    print("🚀 小说爬取程序启动！\n")
    # 只修改下面这一行
    test_url = "https://www.libahao.com/book/8694290_11915/"
    print(f"🔗 正在访问小说页面: {test_url}")
    json_data = information_get_url(test_url)
    dict_data = json.loads(json_data)

    if not dict_data:
        print("❌ 未能获取有效的小说信息，程序退出")
        exit()

    book_name = dict_data.get("book_name", "未知小说")
    name_file = f'{book_name}.txt'
    print(f"📝 准备创建文件: {name_file}")
    with open(name_file,'w',encoding='utf-8') as f:
        pass
    print(f"✅ 文件创建成功！\n")

    chapters_urls = novel_list_create(dict_data)
    if not chapters_urls:
        print("❌ 未能生成章节URL列表，程序退出")
        exit()

    print(f"🚀 开始爬取小说《{book_name}》的内容...\n")
    chapter = get_novel_content(chapters_urls, name_file)
    print("🏁 程序执行完毕！感谢使用~ 👋")