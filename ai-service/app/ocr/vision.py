# 功能：图片 OCR——rapidocr 识别文字 → 复用字段抽取
# 数据流向：base64 图片 → decode → OCR 文本 → extract_fields → {fields, ocr_text, confidence}
# 数据形状：in {image_base64:"iVBOR..."} out {fields:{invoice_no,amount,...}, ocr_text:"...", engine:"rapidocr"}

import base64
import binascii
import re
from typing import Any

from app.ocr.extract import extract_fields

_engine = None


def _get_engine():
    global _engine
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _engine = RapidOCR()
    return _engine


def _decode_image(image_b64: str) -> Any | None:
    raw = image_b64.strip()
    if "," in raw and raw[:5].lower() in ("data:",):
        raw = raw.split(",", 1)[1]
    try:
        data = base64.b64decode(raw, validate=False)
    except (binascii.Error, ValueError):
        return None
    try:
        import cv2
        import numpy as np
        arr = np.frombuffer(data, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        return img
    except Exception:
        return None


def extract_from_image(image_base64: str, target: str = "purchase") -> dict[str, Any]:
    """图片 → OCR 文本 → 字段抽取。OCR 失败返回 error，不抛给路由。"""
    if not image_base64 or not image_base64.strip():
        return {"status": "error", "error": "图片数据为空", "fields": {}, "ocr_text": ""}

    img = _decode_image(image_base64)
    if img is None:
        return {"status": "error", "error": "图片解码失败，请上传 PNG/JPEG", "fields": {}, "ocr_text": ""}

    try:
        engine = _get_engine()
        result, _elapse = engine(img)
    except Exception as e:
        return {"status": "error", "error": f"OCR 引擎失败: {e}", "fields": {}, "ocr_text": ""}

    if not result:
        return {
            "status": "ok",
            "fields": {},
            "ocr_text": "",
            "confidence": 0.0,
            "engine": "rapidocr",
            "error": "未识别到文字，请换更清晰的图片",
            "required_ok": False,
        }

    # rapidocr: list of [box, text, score]
    texts: list[str] = []
    scores: list[float] = []
    for item in result:
        try:
            _box, txt, score = item[0], item[1], float(item[2])
            if txt:
                texts.append(str(txt).strip())
                scores.append(score)
        except Exception:
            continue
    ocr_text = "\n".join(texts)
    conf = round(sum(scores) / len(scores), 3) if scores else 0.0

    # 兼容常见票据键值：把「键 值」同行或邻行拼成 extract_fields 友好格式
    normalized = _normalize_kv(ocr_text)
    extracted = extract_fields(normalized, target=target)
    field_map = extracted.get("fields") if isinstance(extracted, dict) else {}
    if not isinstance(field_map, dict):
        field_map = {}
    # 文本字段抽取自己的 confidence 与 OCR 平均分取低者
    text_conf = float(extracted.get("confidence") or 0)
    conf = min(conf, text_conf) if text_conf else conf
    required_ok = bool(field_map.get("amount"))
    err = extracted.get("error") if not required_ok else None
    if required_ok:
        err = None
    elif not err:
        err = "OCR 完成但缺少金额，拒绝预填"
    return {
        "status": "ok",
        "fields": field_map,
        "ocr_text": ocr_text[:4000],
        "confidence": conf,
        "engine": "rapidocr",
        "required_ok": required_ok,
        "error": err,
        "target": target,
    }


def _normalize_kv(text: str) -> str:
    """把 OCR 常见「发票号 04412」压成「发票号: 04412」便于正则。"""
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # 键值间已是冒号/空格则保留
        line = re.sub(r"^([一-鿿A-Za-z]{2,12})\s*[:：]?\s*(.+)$", r"\1: \2", line)
        lines.append(line)
    return "\n".join(lines)
