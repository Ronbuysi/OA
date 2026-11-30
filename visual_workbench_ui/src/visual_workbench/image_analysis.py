"""Thread-safe image analysis without widget state."""
from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import QSize
from PySide6.QtGui import QImage, QImageReader

PIXEL_EMPTY_CONTENT = 0.005    # 实心内容低于此 → 空白画布
PIXEL_EDGE_FULL = 0.90         # 边缘圈不透明高于此 → 满幅图（主图 / 详情 / 活动）
PIXEL_BBOX_FULL = 0.85         # 内容外接框占画布高于此 → 铺满画布（活动图 / 贴图）
PIXEL_TINY_CONTENT = 0.05      # 实心内容低于此且形状规则 → 链接占位图
PIXEL_FILL_RECT = 0.90         # 外接框填充率高于此 → 形状接近一整块矩形

_SOLID_TABLE = bytes((255 if value > 128 else 0) for value in range(256))
_ANY_TABLE = bytes((1 if value > 16 else 0) for value in range(256))


def analyze_alpha(path: Path, max_side: int = 256) -> tuple[float, float, float] | None:
    """缩略解码后统计透明特征 → (实心占比, 边缘不透明比, 外接框填充率)。

    字节运算全走 C 实现（`bytes.translate` + `sum`），单张几毫秒，不必引入 numpy。
    """
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    original = reader.size()
    if not original.isValid():
        return None
    scale = max_side / max(original.width(), original.height())
    if scale < 1:
        reader.setScaledSize(QSize(max(1, int(original.width() * scale)),
                                   max(1, int(original.height() * scale))))
    image = reader.read()
    if image.isNull():
        return None
    image = image.convertToFormat(QImage.Format.Format_ARGB32)
    width, height = image.width(), image.height()
    if width < 8 or height < 8:
        return None
    raw = bytes(image.constBits())
    stride = image.bytesPerLine()
    if stride != width * 4:                     # 有行尾填充时按行剥掉
        raw = b"".join(raw[y * stride:y * stride + width * 4] for y in range(height))
    total = width * height
    alphas = raw[3::4][:total]                  # BGRA 的第 4 个字节
    if len(alphas) < total:
        return None
    solid = alphas.translate(_SOLID_TABLE)      # 0 / 255：看得见的内容
    anypix = alphas.translate(_ANY_TABLE)       # 0 / 1：有一点点也算
    solid_ratio = sum(solid) / 255 / total
    border = (anypix[:2 * width] + anypix[-2 * width:]
              + anypix[0::width] + anypix[1::width]
              + anypix[width - 2::width] + anypix[width - 1::width])
    edge = (sum(border) / len(border)) if border else 0.0
    rows = [y for y in range(height) if max(solid[y * width:(y + 1) * width])]
    cols = [x for x in range(width) if max(solid[x::width])]
    fill = 0.0
    if rows and cols:
        y0, y1, x0, x1 = rows[0], rows[-1], cols[0], cols[-1]
        # 注意 sum() 不能直接加 bytes —— 先把整框拼起来再一次求和
        band = b"".join(solid[y * width + x0:y * width + x1 + 1] for y in range(y0, y1 + 1))
        inside = sum(band)
        area = (y1 - y0 + 1) * (x1 - x0 + 1)
        fill = inside / 255 / area if area else 0.0
    return solid_ratio, edge, fill


def judge_transparent(stats: tuple[float, float, float] | None) -> bool:
    """这图是不是「透明底免抠产品图」。"""
    if stats is None:
        return False
    solid, edge, fill = stats
    if solid < PIXEL_EMPTY_CONTENT:
        return False                            # 空白画布
    if edge > PIXEL_EDGE_FULL:
        return False                            # 四周几乎全不透明 → 满幅主图 / 详情 / 活动
    bbox = (solid / fill) if fill > 0 else 0.0
    if bbox > PIXEL_BBOX_FULL and fill > PIXEL_FILL_RECT:
        return False                            # 内容铺满整张画布 → 活动图 / 满幅贴图
    if solid < PIXEL_TINY_CONTENT and fill > PIXEL_FILL_RECT:
        return False                            # 极小的一块规则内容 → 链接占位图
    return True

