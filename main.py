from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

ARTIFACTS_ROOT = Path('artifacts')


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == 'fetch':
        return handle_fetch(args)

    parser.print_help()
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='北航 PPT 下载器自动化工具')
    subparsers = parser.add_subparsers(dest='command')

    fetch_parser = subparsers.add_parser('fetch', help='抓取课程回放中的 PPT 并生成 PDF')
    fetch_parser.add_argument('--url', required=True, help='课程回放链接')
    fetch_parser.add_argument('--output', help='输出 PDF 路径')
    fetch_parser.add_argument(
        '--keep-urls',
        action='store_true',
        help='额外在 PDF 同目录保留一份 URL 清单。',
    )

    return parser


def handle_fetch(args: argparse.Namespace) -> int:
    try:
        browser_module = _load_browser_module()
        pdf_module = _load_pdf_module()
        fetch_result = browser_module.fetch_ppt_data(args.url)
        output_pdf = _resolve_output_path(args.output, fetch_result.title)
        artifact_dir = _resolve_artifact_dir(fetch_result.title, output_pdf)

        print(f'共捕获到 {len(fetch_result.image_urls)} 个图片链接，开始生成 PDF...')
        pdf_result = pdf_module.build_pdf(
            urls=fetch_result.image_urls,
            output_pdf=output_pdf,
            artifact_dir=artifact_dir,
            cookies=fetch_result.cookies,
            user_agent=fetch_result.user_agent,
            referer=fetch_result.page_url,
            keep_urls=args.keep_urls,
        )
    except RuntimeError as exc:
        print(f'执行失败: {exc}', file=sys.stderr)
        return 1

    print(f'PDF 已生成: {pdf_result.output_pdf}')
    print(f'URL 清单已保存: {pdf_result.artifact_url_file}')

    if pdf_result.kept_url_file:
        print(f'额外保留的 URL 清单: {pdf_result.kept_url_file}')

    if pdf_result.failures:
        print(f'下载完成，但有 {len(pdf_result.failures)} 页图片失败:')
        for failure in pdf_result.failures:
            print(f'- {failure.url}')
            print(f'  原因: {failure.reason}')
    else:
        print(f'全部 {pdf_result.downloaded_count} 页图片已成功写入 PDF。')

    return 0


def _resolve_output_path(output_arg: str | None, page_title: str) -> Path:
    if output_arg:
        return Path(output_arg).expanduser().resolve()

    title = _sanitize_filename(page_title)
    if not title:
        title = 'output_presentation'

    return Path.cwd() / f'{title}.pdf'


def _resolve_artifact_dir(page_title: str, output_pdf: Path) -> Path:
    slug = _sanitize_filename(page_title) or _sanitize_filename(output_pdf.stem)
    if not slug:
        slug = datetime.now().strftime('task_%Y%m%d_%H%M%S')

    return ARTIFACTS_ROOT / slug


def _sanitize_filename(value: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', '_', value or '')
    cleaned = re.sub(r'\s+', ' ', cleaned).strip().strip('.')
    return cleaned[:120]


def _load_browser_module():
    try:
        import browser_fetcher
    except ModuleNotFoundError as exc:
        if exc.name == 'playwright':
            raise RuntimeError(
                '缺少依赖 `playwright`。请先执行 `pip install -r requirements.txt`，再执行 '
                '`python -m playwright install chromium`。'
            ) from exc
        raise RuntimeError(f'无法加载浏览器自动化模块: {exc}') from exc

    return browser_fetcher


def _load_pdf_module():
    try:
        import pdf_builder
    except ModuleNotFoundError as exc:
        raise RuntimeError(f'缺少 PDF 构建依赖: {exc.name}') from exc

    return pdf_builder


if __name__ == '__main__':
    raise SystemExit(main())
