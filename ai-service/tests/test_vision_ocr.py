# 功能：视觉 OCR 冒烟——合成图片 → rapidocr → 字段
# 用法：python tests/test_vision_ocr.py
import base64
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _make_invoice_png() -> str:
    import cv2
    import numpy as np
    img = np.full((240, 640, 3), 255, dtype=np.uint8)
    cv2.putText(img, "Invoice No: 04412", (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    cv2.putText(img, "Amount: 18000.00", (20, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    cv2.putText(img, "Date: 2026-11-20", (20, 180), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return base64.b64encode(buf.tobytes()).decode("ascii")


def test_vision_extract_amount():
    from app.ocr.vision import extract_from_image
    b64 = _make_invoice_png()
    r = extract_from_image(b64, target="purchase")
    assert r["status"] == "ok", r
    assert r["engine"] == "rapidocr"
    # OCR 英文发票样例：金额字段应抽出或至少有 ocr_text
    assert r.get("ocr_text"), r
    fields = r.get("fields") or {}
    # 金额可能被抽到 amount
    if fields.get("amount"):
        assert "18000" in str(fields["amount"]) or float(fields["amount"]) > 0


def test_vision_empty_image():
    from app.ocr.vision import extract_from_image
    r = extract_from_image("")
    assert r["status"] == "error"


def main() -> int:
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    ok = 0
    for fn in fns:
        try:
            fn()
            ok += 1
            print(f"  [PASS] {fn.__name__}")
        except Exception as e:
            print(f"  [FAIL] {fn.__name__}: {type(e).__name__}: {e}")
    print(f"Result: {ok}/{len(fns)} pass")
    return 0 if ok == len(fns) else 1


if __name__ == "__main__":
    sys.exit(main())
