import os
import io
import requests
from PIL import Image

def images_to_pdf(url_file_path, output_pdf_name):
    # 检查文件是否存在
    if not os.path.exists(url_file_path):
        print(f"错误：找不到文件 '{url_file_path}'，请确认文件路径正确。")
        return

    # 读取链接
    with open(url_file_path, 'r', encoding='utf-8') as f:
        # 去除空白行和首尾空格
        urls =[line.strip() for line in f if line.strip()]

    if not urls:
        print("文本文件中没有找到任何链接。")
        return

    print(f"共读取到 {len(urls)} 个图片链接，开始下载...")

    image_objects =[]
    # 添加请求头伪装成浏览器，防止部分网站防爬虫拦截
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                      'AppleWebKit/537.36 (KHTML, like Gecko) '
                      'Chrome/114.0.0.0 Safari/537.36'
    }

    # 遍历下载每一张图片
    for i, url in enumerate(urls, 1):
        try:
            print(f"正在下载 ({i}/{len(urls)}): {url}")
            response = requests.get(url, headers=headers, timeout=15)
            response.raise_for_status() # 检查请求是否成功
            
            # 使用 io.BytesIO 将图片数据加载到内存中，而不是保存到本地硬盘
            image_bytes = io.BytesIO(response.content)
            img = Image.open(image_bytes)
            
            # PDF 格式不支持带透明度 (Alpha) 频道的图片(如PNG)，统一转为 RGB 格式
            if img.mode != 'RGB':
                img = img.convert('RGB')
                
            image_objects.append(img)
            
        except requests.exceptions.RequestException as e:
            print(f"下载失败 URL: {url}\n原因: {e}")
        except Exception as e:
            print(f"解析图片失败 URL: {url}\n原因: {e}")

    # 合并为 PDF
    if image_objects:
        print(f"下载完成，成功获取 {len(image_objects)} 张图片。正在合成 PDF...")
        # 取第一张图片作为基础，将剩余的图片追加到后面
        image_objects[0].save(
            output_pdf_name, 
            "PDF", 
            resolution=100.0, 
            save_all=True, 
            append_images=image_objects[1:]
        )
        print(f"大功告成！PDF已保存为：{output_pdf_name}")
    else:
        print("未能成功下载任何图片，PDF 生成取消。")

if __name__ == "__main__":
    # 配置输入文件名和输出文件名
    INPUT_FILE = "ppt_urls.txt"
    OUTPUT_FILE = "output_presentation.pdf"
    
    images_to_pdf(INPUT_FILE, OUTPUT_FILE)