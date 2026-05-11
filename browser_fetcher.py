from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Frame, Page, TimeoutError, sync_playwright

SESSION_ROOT = Path('.session')
BROWSER_SESSION_DIR = SESSION_ROOT / 'browser'
DEFAULT_LOGIN_URL = os.environ.get('BUAA_LOGIN_URL', 'https://spoc.buaa.edu.cn/spocnew/jxkj2')
IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp')
LOGIN_TEXT_MARKERS = ('登录', '统一身份认证', '账号', '密码')

SCAN_IMAGES_JS = """
() => {
    const found = [];
    const seen = new Set();
    for (const img of Array.from(document.images)) {
        const width = Math.max(img.naturalWidth || 0, img.width || 0);
        const height = Math.max(img.naturalHeight || 0, img.height || 0);
        if (width < 160 || height < 90) {
            continue;
        }

        const src =
            img.currentSrc ||
            img.src ||
            img.getAttribute('data-src') ||
            img.getAttribute('data-original') ||
            img.getAttribute('data-lazy-src');

        if (!src || seen.has(src)) {
            continue;
        }

        seen.add(src);
        found.push(src);
    }

    return found;
}
"""

SCROLL_SCORE_JS = """
() => {
    const scoreElement = (el) => {
        if (!(el instanceof HTMLElement)) {
            return -1;
        }

        const style = window.getComputedStyle(el);
        if (!["auto", "scroll", "overlay"].includes(style.overflowY)) {
            return -1;
        }

        const scrollDelta = el.scrollHeight - el.clientHeight;
        if (scrollDelta < 120) {
            return -1;
        }

        const rect = el.getBoundingClientRect();
        const imageCount = el.querySelectorAll('img').length;
        return imageCount * 1000000 + scrollDelta + Math.round((rect.width * rect.height) / 100);
    };

    let bestScore = -1;
    for (const el of Array.from(document.querySelectorAll('*'))) {
        const score = scoreElement(el);
        if (score > bestScore) {
            bestScore = score;
        }
    }

    return bestScore;
}
"""

SCROLL_STEP_JS = """
() => {
    const scoreElement = (el) => {
        if (!(el instanceof HTMLElement)) {
            return -1;
        }

        const style = window.getComputedStyle(el);
        if (!["auto", "scroll", "overlay"].includes(style.overflowY)) {
            return -1;
        }

        const scrollDelta = el.scrollHeight - el.clientHeight;
        if (scrollDelta < 120) {
            return -1;
        }

        const rect = el.getBoundingClientRect();
        const imageCount = el.querySelectorAll('img').length;
        return imageCount * 1000000 + scrollDelta + Math.round((rect.width * rect.height) / 100);
    };

    let target = null;
    let bestScore = -1;
    for (const el of Array.from(document.querySelectorAll('*'))) {
        const score = scoreElement(el);
        if (score > bestScore) {
            target = el;
            bestScore = score;
        }
    }

    if (!target) {
        target = document.scrollingElement || document.documentElement;
    }

    const maxTop = Math.max(0, target.scrollHeight - target.clientHeight);
    const previousTop = target.scrollTop;
    const step = Math.max(400, Math.floor(target.clientHeight * 0.85));
    target.scrollTop = Math.min(maxTop, previousTop + step);

    return {
        scrolled: target.scrollTop > previousTop,
        top: target.scrollTop,
        maxTop: maxTop,
        tagName: target.tagName || null,
        className: target.className || null
    };
}
"""


class BrowserAutomationError(RuntimeError):
    pass


class BrowserSetupError(BrowserAutomationError):
    pass


class SessionExpiredError(BrowserAutomationError):
    pass


class PptFlowNotFoundError(BrowserAutomationError):
    pass


class ImageCaptureError(BrowserAutomationError):
    pass


@dataclass
class FetchResult:
    title: str
    page_url: str
    image_urls: list[str]
    cookies: list[dict[str, Any]]
    user_agent: str


def fetch_ppt_data(replay_url: str) -> FetchResult:
    BROWSER_SESSION_DIR.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        context = _launch_context(playwright, headless=False)
        page = context.pages[0] if context.pages else context.new_page()

        seen_urls: set[str] = set()
        ordered_urls: list[str] = []

        def record_url(url: str) -> None:
            normalized = _normalize_image_url(url)
            if not normalized or normalized in seen_urls:
                return
            seen_urls.add(normalized)
            ordered_urls.append(normalized)

        print(f'打开课程回放: {replay_url}')
        page.goto(replay_url, wait_until='domcontentloaded')
        page.wait_for_timeout(2500)

        if _looks_like_login_page(page):
            print('检测到当前会话已失效，正在进入自动登录流程...')
            page = _interactive_relogin(context, replay_url)
            page.wait_for_timeout(1500)

        page.on('response', lambda response: _capture_response(response, record_url))
        opened_ppt = _open_ppt_flow(page)
        if not opened_ppt:
            print('提示: 未显式点击到 `PPT流/PPT` 标签，尝试直接在当前页面抓取 PPT 图片。')
        page.wait_for_timeout(1500)

        _collect_images(page, record_url, lambda: len(ordered_urls))

        title = page.title().strip()
        page_url = page.url
        user_agent = page.evaluate('() => navigator.userAgent')
        cookies = context.cookies()
        context.close()

    if not ordered_urls:
        raise ImageCaptureError('未捕获到任何 PPT 图片链接。页面结构可能变化，或 PPT 流未成功加载。')

    return FetchResult(
        title=title,
        page_url=page_url,
        image_urls=ordered_urls,
        cookies=cookies,
        user_agent=user_agent,
    )


def _interactive_relogin(context: Any, replay_url: str) -> Page:
    print('请在弹出的浏览器中完成登录。登录完成后回到终端按回车继续。')
    input()

    page = _ensure_replay_page_ready(context, replay_url)
    storage_state_path = SESSION_ROOT / 'storage_state.json'
    context.storage_state(path=str(storage_state_path))
    print(f'登录态已自动更新到 {BROWSER_SESSION_DIR}')
    return page


def _ensure_replay_page_ready(context: Any, replay_url: str) -> Page:
    last_error: str | None = None

    candidate_pages = _ordered_pages(context.pages, replay_url)
    if not candidate_pages:
        candidate_pages = [context.new_page()]

    for page in candidate_pages:
        try:
            page.bring_to_front()
        except PlaywrightError:
            pass

        try:
            page.goto(replay_url, wait_until='domcontentloaded')
            page.wait_for_timeout(2500)
        except PlaywrightError as exc:
            last_error = str(exc)
            continue

        if not _looks_like_login_page(page):
            return page

        last_error = f'页面仍停留在登录态: {page.url}'

    try:
        retry_page = context.new_page()
        retry_page.goto(replay_url, wait_until='domcontentloaded')
        retry_page.wait_for_timeout(2500)
        if not _looks_like_login_page(retry_page):
            return retry_page
        last_error = f'新标签页仍停留在登录态: {retry_page.url}'
    except PlaywrightError as exc:
        last_error = str(exc)

    raise BrowserAutomationError(
        '登录后仍无法访问目标回放页。'
        f' 请确认浏览器中已经成功进入 `{urlparse(replay_url).netloc}`，'
        f' 当前最后一次检查结果: {last_error}'
    )


def _launch_context(playwright: Any, headless: bool) -> Any:
    try:
        return playwright.chromium.launch_persistent_context(
            user_data_dir=str(BROWSER_SESSION_DIR),
            headless=headless,
            viewport={'width': 1440, 'height': 900},
        )
    except PlaywrightError as exc:
        message = str(exc)
        if "Executable doesn't exist" in message:
            raise BrowserSetupError(
                '未找到 Playwright Chromium 浏览器。请先执行 `python -m playwright install chromium`。'
            ) from exc
        raise BrowserAutomationError(f'启动浏览器失败: {message}') from exc


def _capture_response(response: Any, record_url: Callable[[str], None]) -> None:
    resource_type = None
    try:
        resource_type = response.request.resource_type
    except PlaywrightError:
        resource_type = None

    normalized = _normalize_image_url(response.url, resource_type == 'image')
    if normalized:
        record_url(normalized)


def _normalize_image_url(url: str | None, treat_as_image: bool = False) -> str | None:
    if not url:
        return None

    candidate = url.strip()
    if not candidate.startswith(('http://', 'https://')):
        return None

    lower_url = candidate.lower()
    if any(extension in lower_url for extension in IMAGE_EXTENSIONS):
        return candidate

    if treat_as_image:
        return candidate

    return None


def _looks_like_login_page(page: Page) -> bool:
    current_url = page.url.lower()
    if any(token in current_url for token in ('login', 'auth', 'cas')):
        return True

    try:
        password_inputs = page.locator("input[type='password']").count()
        if password_inputs > 0:
            return True
    except PlaywrightError:
        pass

    try:
        body_text = page.locator('body').inner_text(timeout=3000)
    except PlaywrightError:
        return False

    return any(marker in body_text for marker in LOGIN_TEXT_MARKERS) and 'PPT流' not in body_text


def _pick_best_page(pages: list[Page], preferred_url: str | None = None) -> Page:
    ordered = _ordered_pages(pages, preferred_url)
    if ordered:
        return ordered[0]
    raise BrowserAutomationError('未找到可用的浏览器页面。')


def _ordered_pages(pages: list[Page], preferred_url: str | None = None) -> list[Page]:
    target_host = urlparse(preferred_url).netloc.lower() if preferred_url else ''

    def score(page: Page) -> tuple[int, int]:
        if page.is_closed():
            return (-1, -1)

        page_url = page.url or ''
        page_host = urlparse(page_url).netloc.lower()
        host_match = 1 if target_host and page_host == target_host else 0

        try:
            login_like = 1 if _looks_like_login_page(page) else 0
        except PlaywrightError:
            login_like = 1

        return (host_match, -login_like)

    live_pages = [page for page in pages if not page.is_closed()]
    live_pages.sort(key=score, reverse=True)
    return live_pages


def _open_ppt_flow(page: Page) -> bool:
    selector_factories = [
        lambda frame: frame.get_by_text('PPT', exact=True),
        lambda frame: frame.locator("[role='tab']").filter(has_text='PPT'),
        lambda frame: frame.locator('button').filter(has_text='PPT'),
        lambda frame: frame.locator("div,span,a").filter(has_text='PPT'),
        lambda frame: frame.locator("[class*='ppt'],[id*='ppt']"),
    ]

    for frame in page.frames:
        for factory in selector_factories:
            locator = factory(frame).first
            try:
                locator.wait_for(state='visible', timeout=2500)
                locator.click(timeout=2500)
                page.wait_for_timeout(1000)
                return True
            except TimeoutError:
                continue
            except PlaywrightError:
                continue

    return False


def _collect_images(
    page: Page,
    record_url: Callable[[str], None],
    url_count: Callable[[], int],
) -> None:
    stable_rounds = 0
    max_rounds = 60
    previous_count = 0
    scroll_failures = 0

    for _ in range(max_rounds):
        for frame in page.frames:
            for url in _scan_frame_images(frame):
                record_url(url)

        current_count = url_count()
        scrolled = _scroll_best_frame(page)

        page.wait_for_timeout(1200)

        if current_count == previous_count:
            stable_rounds += 1
        else:
            stable_rounds = 0

        if not scrolled:
            scroll_failures += 1
        else:
            scroll_failures = 0

        previous_count = current_count

        if stable_rounds >= 4 and scroll_failures >= 2:
            break

    for frame in page.frames:
        for url in _scan_frame_images(frame):
            record_url(url)

    if url_count() == 0:
        raise ImageCaptureError('PPT 流打开后没有发现可用的大图资源。')


def _scan_frame_images(frame: Frame) -> list[str]:
    try:
        urls = frame.evaluate(SCAN_IMAGES_JS)
    except PlaywrightError:
        return []

    if not isinstance(urls, list):
        return []

    return [url for url in urls if isinstance(url, str)]


def _scroll_best_frame(page: Page) -> bool:
    best_frame: Frame | None = None
    best_score = -1

    for frame in page.frames:
        try:
            score = frame.evaluate(SCROLL_SCORE_JS)
        except PlaywrightError:
            continue

        if isinstance(score, (int, float)) and score > best_score:
            best_score = int(score)
            best_frame = frame

    if best_frame is None:
        return False

    try:
        result = best_frame.evaluate(SCROLL_STEP_JS)
    except PlaywrightError:
        return False

    return bool(result.get('scrolled')) if isinstance(result, dict) else False
