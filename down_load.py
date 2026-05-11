from pathlib import Path

from pdf_builder import PdfBuildError, build_pdf_from_url_file


if __name__ == '__main__':
    input_file = Path('ppt_urls.txt')
    output_file = Path('output_presentation.pdf')

    print('提示: 推荐改用 `python main.py fetch --url <课程回放链接>` 进行全流程自动化。')

    try:
        result = build_pdf_from_url_file(input_file, output_file)
    except PdfBuildError as exc:
        print(exc)
    else:
        print(f'PDF 已保存为: {result.output_pdf}')
        if result.failures:
            print(f'有 {len(result.failures)} 张图片下载失败。')
