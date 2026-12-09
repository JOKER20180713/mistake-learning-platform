# -*- coding: utf-8 -*-
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from flask import abort, current_app, redirect, request, send_file, send_from_directory

from .common import *
from .catalog import _database_paper

try:
    from PIL import Image
except Exception:
    Image = None


def _is_answer_image_path(path: Path) -> bool:
    """只允许答案图片进入降噪逻辑，避免影响题干图、公式图。"""
    parts = {part.lower() for part in path.parts}
    return bool({"answer_images", "answer_line_image", "answer_inline_images"} & parts)


def _is_formula_asset_path(path: Path) -> bool:
    """公式资源可以缓存，但必须重新验证，避免旧 MIME/坏响应被长期锁死。"""
    return "formula" in {part.lower() for part in path.parts}

def _should_denoise_request(path: Path) -> bool:
    if not ANSWER_IMAGE_DENOISE_ENABLED:
        return False
    if request.args.get("denoise", "") not in {"1", "true", "True", "yes", "on"}:
        return False
    if not _is_answer_image_path(path):
        return False
    return path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

def _parse_threshold() -> int:
    """
    答案图片阈值只由本文件控制。
    即使 URL 里带了 threshold=xxx，也不再读取 request.args，避免前端旧缓存覆盖后端配置。
    """
    return ANSWER_IMAGE_DENOISE_THRESHOLD

def _send_denoised_image_from_bytes(raw: bytes, download_name: str = "answer_denoise.png"):
    """
    对静态服务器取回的答案图片执行同一套灰度阈值降噪逻辑。
    这里必须和本地文件版保持一致：不额外降低阈值，不做背景水印强擦除。
    """
    if Image is None:
        return send_file(BytesIO(raw), mimetype="application/octet-stream", max_age=0, download_name=download_name)

    threshold = _parse_threshold()
    color_delta_threshold = ANSWER_IMAGE_COLOR_DELTA_THRESHOLD

    try:
        from PIL import ImageChops

        with Image.open(BytesIO(raw)) as img:
            rgba = img.convert("RGBA")
            white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            composited = Image.alpha_composite(white_bg, rgba)
            out_img = composited.convert("RGB")

            r, g, b = out_img.split()
            max_c = ImageChops.lighter(ImageChops.lighter(r, g), b)
            min_c = ImageChops.darker(ImageChops.darker(r, g), b)
            color_delta = ImageChops.subtract(max_c, min_c)

            non_color_mask = color_delta.point(
                lambda x: 255 if x <= color_delta_threshold else 0,
                mode="L",
            )

            gray = out_img.convert("L")
            light_mask = gray.point(
                lambda x: 255 if x >= threshold else 0,
                mode="L",
            )

            white_mask = ImageChops.multiply(non_color_mask, light_mask)
            pure_white = Image.new("RGB", out_img.size, (255, 255, 255))
            out_img.paste(pure_white, mask=white_mask)

            bio = BytesIO()
            out_img.save(bio, format="PNG", optimize=True)
            bio.seek(0)

            resp = send_file(
                bio,
                mimetype="image/png",
                max_age=0,
                download_name=download_name,
            )
            resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            resp.headers["Pragma"] = "no-cache"
            resp.headers["X-Answer-Image-Denoise"] = (
                f"color_aware_pil_keep_color_v1; "
                f"threshold={threshold}; "
                f"color_delta_threshold={color_delta_threshold}; "
                f"source=remote_static"
            )
            return resp
    except Exception:
        current_app.logger.exception("remote answer image color-aware denoise failed: %s", download_name)
        try:
            with Image.open(BytesIO(raw)) as img:
                gray_img = img.convert("L")
                out_img = gray_img.point(lambda x: 255 if x >= threshold else x, mode="L")
                bio = BytesIO()
                out_img.save(bio, format="PNG", optimize=True)
                bio.seek(0)
                resp = send_file(
                    bio,
                    mimetype="image/png",
                    max_age=0,
                    download_name=download_name,
                )
                resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
                resp.headers["Pragma"] = "no-cache"
                resp.headers["X-Answer-Image-Denoise"] = f"gray_threshold_keep_dark_fallback; threshold={threshold}; source=remote_static"
                return resp
        except Exception:
            current_app.logger.exception("remote answer image gray fallback failed: %s", download_name)
            return send_file(BytesIO(raw), mimetype="application/octet-stream", max_age=0, download_name=download_name)

def _remote_asset_url_for_item(item: dict, subpath: str) -> str:
    folder_rel = str(item.get("folder_rel") or "").strip()
    base = _external_asset_base(folder_rel)
    if not base:
        return ""
    rel = _quote_rel_path(subpath)
    if not rel:
        return ""
    return base + rel

def _fetch_remote_asset_bytes(url: str) -> bytes:
    if _is_forbidden_zujuan_url(url):
        raise ValueError("forbidden remote asset source")
    req = Request(
        url,
        headers={
            "User-Agent": "AI-Xinmiao-RealPaperAssetProxy/1.0",
            "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
        },
    )
    with urlopen(req, timeout=ANSWER_IMAGE_REMOTE_FETCH_TIMEOUT) as resp:
        content_length = resp.headers.get("Content-Length")
        if content_length and int(content_length) > ANSWER_IMAGE_REMOTE_MAX_BYTES:
            raise ValueError(f"remote asset too large: {content_length} bytes")
        data = resp.read(ANSWER_IMAGE_REMOTE_MAX_BYTES + 1)
        if len(data) > ANSWER_IMAGE_REMOTE_MAX_BYTES:
            raise ValueError(f"remote asset exceeds limit: {len(data)} bytes")
        return data

def _send_remote_denoised_image(item: dict, subpath: str):
    url = _remote_asset_url_for_item(item, subpath)
    if not url or _is_forbidden_zujuan_url(url):
        abort(404)
    try:
        raw = _fetch_remote_asset_bytes(url)
        download_name = f"{Path(_normalize_rel_path(subpath)).stem or 'answer'}_denoise.png"
        return _send_denoised_image_from_bytes(raw, download_name=download_name)
    except Exception:
        current_app.logger.exception("fetch remote answer image failed: %s", url)
        abort(404)

def _send_denoised_image(path: Path):
    """
    答案图片显示降噪：在已经验证成功的灰度阈值方案基础上，增加“彩色像素保护”。

    处理规则：
    1. 先把图片统一转成 RGBA；
    2. 透明区域安全合成到白底，避免透明 PNG 出现黑底；
    3. 再转成 RGB；
    4. 计算每个像素的 RGB 通道差值：max(R,G,B) - min(R,G,B)；
    5. 通道差值 <= ANSWER_IMAGE_COLOR_DELTA_THRESHOLD 的像素，认为是非彩色/灰度像素；
    6. 只有“非彩色/灰度像素”并且灰度值 >= threshold 时，才置为白色；
    7. 彩色像素完全保留原 RGB，不参与阈值处理；
    8. 只返回处理后的图片流，不写回原图。

    这版不用 numpy，避免 numpy 不可用时自动退回灰度图，导致蓝色内容变灰。
    """
    if Image is None:
        return send_from_directory(path.parent, path.name)

    threshold = _parse_threshold()
    color_delta_threshold = ANSWER_IMAGE_COLOR_DELTA_THRESHOLD

    try:
        from PIL import ImageChops

        with Image.open(path) as img:
            # 关键 1：先处理透明通道，避免透明底层颜色导致黑底。
            rgba = img.convert("RGBA")
            white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            composited = Image.alpha_composite(white_bg, rgba)
            out_img = composited.convert("RGB")

            # 关键 2：用 PIL 计算颜色差值，不依赖 numpy。
            r, g, b = out_img.split()
            max_c = ImageChops.lighter(ImageChops.lighter(r, g), b)
            min_c = ImageChops.darker(ImageChops.darker(r, g), b)
            color_delta = ImageChops.subtract(max_c, min_c)

            # 差值小：黑白/灰度/浅灰背景；差值大：彩色内容。
            non_color_mask = color_delta.point(
                lambda x: 255 if x <= color_delta_threshold else 0,
                mode="L",
            )

            gray = out_img.convert("L")
            light_mask = gray.point(
                lambda x: 255 if x >= threshold else 0,
                mode="L",
            )

            # 只对白色/浅灰的非彩色部分提白。
            white_mask = ImageChops.multiply(non_color_mask, light_mask)
            pure_white = Image.new("RGB", out_img.size, (255, 255, 255))
            out_img.paste(pure_white, mask=white_mask)

            bio = BytesIO()
            out_img.save(bio, format="PNG", optimize=True)
            bio.seek(0)

            resp = send_file(
                bio,
                mimetype="image/png",
                max_age=0,
                download_name=f"{path.stem}_denoise.png",
            )
            resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            resp.headers["Pragma"] = "no-cache"
            resp.headers["X-Answer-Image-Denoise"] = (
                f"color_aware_pil_keep_color_v1; "
                f"threshold={threshold}; "
                f"color_delta_threshold={color_delta_threshold}"
            )
            return resp
    except Exception:
        # 如果彩色保护逻辑异常，退回你已经验证成功的灰度矩阵逻辑；不会再回到全黑逻辑。
        current_app.logger.exception("answer image color-aware denoise failed: %s", path)
        try:
            with Image.open(path) as img:
                gray_img = img.convert("L")
                out_img = gray_img.point(lambda x: 255 if x >= threshold else x, mode="L")
                bio = BytesIO()
                out_img.save(bio, format="PNG", optimize=True)
                bio.seek(0)
                resp = send_file(
                    bio,
                    mimetype="image/png",
                    max_age=0,
                    download_name=f"{path.stem}_denoise.png",
                )
                resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
                resp.headers["Pragma"] = "no-cache"
                resp.headers["X-Answer-Image-Denoise"] = f"gray_threshold_keep_dark_fallback; threshold={threshold}"
                return resp
        except Exception:
            current_app.logger.exception("answer image gray fallback failed: %s", path)
            return send_from_directory(path.parent, path.name)

def serve_real_paper_asset_response(paper_id: str, subpath: str):
    paper_id = str(paper_id or "").strip()
    subpath = _normalize_rel_path(subpath)
    item = _database_paper(paper_id)
    if item:
        virtual_path = Path(subpath)
        wants_denoise = _should_denoise_request(virtual_path)
        is_answer_image = _is_answer_image_path(virtual_path)
        folder = _paper_folder(item)
        safe = (folder / subpath).resolve()
        local_asset_exists = (
            folder in safe.parents
            and safe.exists()
            and not safe.is_dir()
        )

        # 答案/解析图片只能读取本地答案元数据指向的受控相对路径。
        # 开发环境和本地专辑库优先读取已经落盘的图片；部署环境没有本地
        # 文件时再读取我们自己的静态资源库。两种来源都不会使用答案 HTML
        # 中残留的第三方链接。
        if is_answer_image:
            if local_asset_exists:
                if wants_denoise:
                    return _send_denoised_image(safe)
                return send_from_directory(safe.parent, safe.name)
            remote_url = _remote_asset_url_for_item(item, subpath)
            if not remote_url:
                current_app.logger.error(
                    "answer image requires static asset library, but REAL_PAPER_ASSET_BASE_URL is missing/invalid: paper_id=%s subpath=%s",
                    paper_id,
                    subpath,
                )
                abort(502, description="答案图片必须从静态资源库读取，请配置 REAL_PAPER_ASSET_BASE_URL")
            if wants_denoise:
                return _send_remote_denoised_image(item, subpath)
            # 非降噪请求也不读本地文件，直接跳转到我们自己的静态资源库原图。
            return redirect(remote_url, code=302)

        # 非答案图片（题干图、公式图等）保持原有兼容：优先本地，线上通常直接由 asset_base 指向静态资源库。
        if local_asset_exists:
            # Windows' MIME registry commonly reports SVG as ``image/svg``.
            # Chromium/Edge may refuse that non-standard type in an <img>,
            # leaving generated-paper formula placeholders visually blank.
            is_svg = safe.suffix.lower() == ".svg"
            is_formula = _is_formula_asset_path(safe)
            resp = send_from_directory(
                safe.parent,
                safe.name,
                # 公式资源曾出现过错误 MIME；不能再把同一坏响应 immutable
                # 缓存 30 天。max-age=0 仍可配合 ETag 做条件请求。
                max_age=0 if is_formula else 60 * 60 * 24 * 30,
                conditional=True,
                mimetype="image/svg+xml" if is_svg else None,
            )
            resp.headers["Cache-Control"] = (
                "public, max-age=0, must-revalidate"
                if is_formula
                else "public, max-age=2592000, immutable"
            )
            return resp
    abort(404)


__all__ = [name for name in globals() if not name.startswith("__")]
