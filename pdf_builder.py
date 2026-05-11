from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from PIL import Image


class PdfBuildError(RuntimeError):
    pass


@dataclass
class DownloadFailure:
    url: str
    reason: str


@dataclass
class PdfBuildResult:
    output_pdf: Path
    artifact_url_file: Path
    kept_url_file: Path | None
    downloaded_count: int
    failures: list[DownloadFailure]


def build_pdf(
    urls: list[str],
    output_pdf: Path,
    artifact_dir: Path,
    cookies: list[dict[str, Any]] | None = None,
    user_agent: str | None = None,
    referer: str | None = None,
    keep_urls: bool = False,
    timeout: int = 15,
    retries: int = 3,
) -> PdfBuildResult:
    if not urls:
        raise PdfBuildError('没有可用于合成 PDF 的图片链接。')

    artifact_dir.mkdir(parents=True, exist_ok=True)
    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    artifact_url_file = artifact_dir / 'ppt_urls.txt'
    artifact_url_file.write_text('\n'.join(urls), encoding='utf-8')

    kept_url_file: Path | None = None
    if keep_urls:
        kept_url_file = output_pdf.with_name(f'{output_pdf.stem}.ppt_urls.txt')
        kept_url_file.write_text('\n'.join(urls), encoding='utf-8')

    session = requests.Session()
    session.headers.update(
        {
            'User-Agent': user_agent
            or 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
            '(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
            'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
        }
    )
    if referer:
        session.headers['Referer'] = referer

    _inject_cookies(session, cookies or [])

    images: list[Image.Image] = []
    failures: list[DownloadFailure] = []

    for index, url in enumerate(urls, start=1):
        print(f'下载图片 ({index}/{len(urls)}): {url}')
        image, failure_reason = _download_image(session, url, timeout=timeout, retries=retries)
        if image is None:
            failures.append(DownloadFailure(url=url, reason=failure_reason or '未知错误'))
            continue

        images.append(image)

    if not images:
        raise PdfBuildError('所有图片均下载失败，未生成 PDF。')

    first_image, remaining_images = images[0], images[1:]
    first_image.save(
        output_pdf,
        'PDF',
        resolution=100.0,
        save_all=True,
        append_images=remaining_images,
    )

    for image in images:
        image.close()

    return PdfBuildResult(
        output_pdf=output_pdf,
        artifact_url_file=artifact_url_file,
        kept_url_file=kept_url_file,
        downloaded_count=len(images),
        failures=failures,
    )


def build_pdf_from_url_file(url_file_path: Path, output_pdf: Path) -> PdfBuildResult:
    if not url_file_path.exists():
        raise PdfBuildError(f'错误：找不到文件 `{url_file_path}`。')

    urls = [line.strip() for line in url_file_path.read_text(encoding='utf-8').splitlines() if line.strip()]
    artifact_dir = output_pdf.parent / 'artifacts' / output_pdf.stem
    return build_pdf(urls=urls, output_pdf=output_pdf, artifact_dir=artifact_dir, keep_urls=False)


def _inject_cookies(session: requests.Session, cookies: list[dict[str, Any]]) -> None:
    for cookie in cookies:
        name = cookie.get('name')
        value = cookie.get('value')
        if not name or value is None:
            continue

        session.cookies.set(
            name,
            value,
            domain=cookie.get('domain'),
            path=cookie.get('path', '/'),
        )


def _download_image(
    session: requests.Session,
    url: str,
    timeout: int,
    retries: int,
) -> tuple[Image.Image | None, str | None]:
    last_reason: str | None = None

    for attempt in range(1, retries + 1):
        try:
            response = session.get(url, timeout=timeout)
            response.raise_for_status()

            image = Image.open(io.BytesIO(response.content))
            image.load()
            if image.mode != 'RGB':
                image = image.convert('RGB')
            return image, None
        except requests.RequestException as exc:
            last_reason = f'请求失败，第 {attempt} 次尝试: {exc}'
        except Exception as exc:
            last_reason = f'解析失败，第 {attempt} 次尝试: {exc}'

    return None, last_reason
