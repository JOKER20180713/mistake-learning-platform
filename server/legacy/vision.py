import io,base64,json
from PIL import Image,ImageOps
from typing import Dict,Any
MAX_SIDE=1800
BINARIZE_211=False

def image_bytes_to_data_url(image_bytes: bytes, max_side: int = MAX_SIDE) -> str:
    """读取并等比缩放图片，按配置保留彩色或执行旧版黑白增强。"""
    with Image.open(io.BytesIO(image_bytes)) as im:
        im = ImageOps.exif_transpose(im)
        w, h = im.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            im = im.resize((int(w*scale), int(h*scale)))
        if BINARIZE_211:
            im = im.convert("L")
            im = im.point(lambda x: 255 if x >= 211 else 0, mode="1").convert("L")
            im = ImageOps.autocontrast(im)
        else:
            # Qwen3-VL uses colour, diagrams and spatial information as part
            # of recognition.  Converting every upload to monochrome destroys
            # useful information in physics/chemistry/biology figures.
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{b64}"

def _robust_json_extract(txt: str) -> Dict[str, Any]:
    """容错：尝试从文本中截出最外层 JSON 对象"""
    s, e = txt.find("{"), txt.rfind("}")
    if s != -1 and e != -1 and e > s:
        return json.loads(txt[s:e+1])
    return json.loads(txt)  # 尝试直接解析
