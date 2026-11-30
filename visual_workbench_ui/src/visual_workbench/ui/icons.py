"""导航与界面图标 —— 全部用 QPainter 画，不依赖字体字形。

规格：18×18 画布，1.5px 描边，圆头圆角，颜色由调用方给。
新增 Stratus CRM 侧栏与顶栏专属线性图标：
chevron_left、share_nodes、bell、mail、star、database、send、alert_triangle。
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from .styles import to_qcolor  # noqa: F401  (对外仍然可用：icons.to_qcolor)

CANVAS = 18.0
INSET = 2.6
STROKE = 1.5

NAV_ICONS = (
    "home", "library", "archive", "task", "calendar", "chart", "cleaner", "sliders",
)


# ── 各图标的路径定义（都在 18×18 画布内） ──

def _home(p: QPainter, path: QPainterPath) -> None:
    path.moveTo(2.8, 8.4)
    path.lineTo(9, 3.0)
    path.lineTo(15.2, 8.4)
    p.drawPath(path)
    p.drawRoundedRect(QRectF(4.6, 7.6, 8.8, 7.6), 1.6, 1.6)


def _library(p: QPainter, path: QPainterPath) -> None:
    p.drawRoundedRect(QRectF(2.8, 4.2, 12.4, 9.6), 2.2, 2.2)
    p.drawEllipse(QPointF(6.4, 7.6), 1.05, 1.05)
    path.moveTo(3.9, 12.6)
    path.lineTo(7.4, 9.2)
    path.lineTo(10.1, 11.8)
    path.lineTo(11.9, 10.1)
    path.lineTo(14.1, 12.2)
    p.drawPath(path)


def _archive(p: QPainter, path: QPainterPath) -> None:
    p.drawRoundedRect(QRectF(3.0, 3.6, 12.0, 4.2), 1.6, 1.6)
    p.drawRoundedRect(QRectF(3.0, 10.2, 12.0, 4.2), 1.6, 1.6)
    path.moveTo(7.2, 5.7)
    path.lineTo(10.8, 5.7)
    p.drawPath(path)


def _task(p: QPainter, path: QPainterPath) -> None:
    path.moveTo(3.4, 9.6)
    path.lineTo(7.2, 13.2)
    path.lineTo(14.6, 5.0)
    p.drawPath(path)


def _calendar(p: QPainter, path: QPainterPath) -> None:
    p.drawRoundedRect(QRectF(2.8, 4.4, 12.4, 10.8), 2.2, 2.2)
    path.moveTo(2.8, 8.2)
    path.lineTo(15.2, 8.2)
    p.drawPath(path)
    p.drawLine(QPointF(6.4, 2.9), QPointF(6.4, 5.7))
    p.drawLine(QPointF(11.6, 2.9), QPointF(11.6, 5.7))


def _chart(p: QPainter, path: QPainterPath) -> None:
    for x, top in ((4.5, 9.8), (9.0, 4.6), (13.5, 7.4)):
        path.moveTo(x, 14.6)
        path.lineTo(x, top)
    p.drawPath(path)


def _cleaner(p: QPainter, path: QPainterPath) -> None:
    """四角星（魔棒 / 清理）。"""
    cx, cy, r_out, r_in = 9.0, 9.0, 6.4, 2.0
    start = -math.pi / 2
    path.moveTo(cx, cy - r_out)
    for step in range(1, 8):
        angle = start + step * math.pi / 4
        radius = r_in if step % 2 else r_out
        path.lineTo(cx + radius * math.cos(angle), cy + radius * math.sin(angle))
    path.closeSubpath()
    p.drawPath(path)


def _sliders(p: QPainter, path: QPainterPath) -> None:
    path.moveTo(2.9, 5.8)
    path.lineTo(15.1, 5.8)
    path.moveTo(2.9, 12.2)
    path.lineTo(15.1, 12.2)
    p.drawPath(path)
    p.drawEllipse(QPointF(6.6, 5.8), 1.85, 1.85)
    p.drawEllipse(QPointF(11.4, 12.2), 1.85, 1.85)


def _moon(p: QPainter, path: QPainterPath) -> None:
    """精致弯月（双圆弧闭合轮廓，避免退化成字母 C）。"""
    path.moveTo(13.6, 11.4)
    path.cubicTo(12.2, 13.5, 9.6, 14.7, 7.1, 14.0)
    path.cubicTo(4.2, 13.2, 2.7, 10.2, 3.6, 7.3)
    path.cubicTo(4.3, 4.9, 6.4, 3.4, 8.8, 3.3)
    path.cubicTo(7.4, 5.1, 7.3, 7.6, 8.7, 9.5)
    path.cubicTo(9.9, 11.1, 11.9, 11.8, 13.6, 11.4)
    path.closeSubpath()
    p.drawPath(path)


def _sun(p: QPainter, path: QPainterPath) -> None:
    p.drawEllipse(QPointF(9.0, 9.0), 3.1, 3.1)
    for step in range(8):
        angle = step * math.pi / 4
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        path.moveTo(9 + 5.3 * cos_a, 9 + 5.3 * sin_a)
        path.lineTo(9 + 7.1 * cos_a, 9 + 7.1 * sin_a)
    p.drawPath(path)


def _search(p: QPainter, path: QPainterPath) -> None:
    p.drawEllipse(QPointF(8.1, 8.1), 5.0, 5.0)
    path.moveTo(11.8, 11.8)
    path.lineTo(15.2, 15.2)
    p.drawPath(path)


def _folder(p: QPainter, path: QPainterPath) -> None:
    path.moveTo(2.8, 13.6)
    path.lineTo(2.8, 5.4)
    path.lineTo(6.9, 5.4)
    path.lineTo(8.3, 7.3)
    path.lineTo(15.2, 7.3)
    path.lineTo(15.2, 13.6)
    path.closeSubpath()
    p.drawPath(path)


def _bottle(p: QPainter, path: QPainterPath) -> None:
    """产品瓶：瓶颈 + 瓶身 + 标签线（产品库图标）。"""
    path.moveTo(7.6, 2.8)
    path.lineTo(10.4, 2.8)
    path.lineTo(10.4, 5.6)
    path.lineTo(12.0, 7.6)
    path.lineTo(12.0, 14.6)
    path.lineTo(6.0, 14.6)
    path.lineTo(6.0, 7.6)
    path.lineTo(7.6, 5.6)
    path.closeSubpath()
    p.drawPath(path)
    label = QPainterPath()
    label.moveTo(6.0, 10.2)
    label.lineTo(12.0, 10.2)
    p.drawPath(label)


def _file(p: QPainter, path: QPainterPath) -> None:
    path.moveTo(4.2, 2.9)
    path.lineTo(10.3, 2.9)
    path.lineTo(13.8, 6.4)
    path.lineTo(13.8, 15.1)
    path.lineTo(4.2, 15.1)
    path.closeSubpath()
    p.drawPath(path)
    fold = QPainterPath()
    fold.moveTo(10.3, 2.9)
    fold.lineTo(10.3, 6.4)
    fold.lineTo(13.8, 6.4)
    p.drawPath(fold)


def _image(p: QPainter, path: QPainterPath) -> None:
    """图片（相框 + 远山）。"""
    p.drawRoundedRect(QRectF(2.8, 3.6, 12.4, 10.8), 2.2, 2.2)
    p.drawEllipse(QPointF(6.6, 7.2), 1.15, 1.15)
    path.moveTo(4.2, 13.2)
    path.lineTo(8.0, 9.4)
    path.lineTo(10.4, 11.8)
    path.lineTo(12.2, 10.1)
    path.lineTo(14.0, 11.9)
    p.drawPath(path)


def _copy(p: QPainter, path: QPainterPath) -> None:
    """复制（两张叠纸）。"""
    p.drawRoundedRect(QRectF(3.0, 3.0, 8.4, 8.4), 1.8, 1.8)
    p.drawRoundedRect(QRectF(6.6, 6.6, 8.4, 8.4), 1.8, 1.8)


def _external(p: QPainter, path: QPainterPath) -> None:
    """定位 / 外链（方框 + 逃逸箭头）。"""
    p.drawRoundedRect(QRectF(3.0, 6.0, 9.0, 9.0), 1.8, 1.8)
    path.moveTo(9.4, 8.6)
    path.lineTo(15.0, 3.0)
    p.drawPath(path)
    path.moveTo(10.6, 3.0)
    path.lineTo(15.0, 3.0)
    path.lineTo(15.0, 7.4)
    p.drawPath(path)


def _close(p: QPainter, path: QPainterPath) -> None:
    """关闭（叉号）。"""
    path.moveTo(4.8, 4.8)
    path.lineTo(13.2, 13.2)
    path.moveTo(13.2, 4.8)
    path.lineTo(4.8, 13.2)
    p.drawPath(path)


def _plus(p: QPainter, path: QPainterPath) -> None:
    """加号（继续添加）。"""
    path.moveTo(9.0, 4.0)
    path.lineTo(9.0, 14.0)
    path.moveTo(4.0, 9.0)
    path.lineTo(14.0, 9.0)
    p.drawPath(path)


def _upload(p: QPainter, path: QPainterPath) -> None:
    """上传 / 导入产品入库（向上箭头 + 底部托盘）。"""
    path.moveTo(9.0, 11.5)
    path.lineTo(9.0, 3.4)
    path.moveTo(5.8, 6.4)
    path.lineTo(9.0, 3.2)
    path.lineTo(12.2, 6.4)
    path.moveTo(3.2, 11.6)
    path.lineTo(3.2, 14.0)
    path.lineTo(14.8, 14.0)
    path.lineTo(14.8, 11.6)
    p.drawPath(path)


def _bolt(p: QPainter, path: QPainterPath) -> None:
    """闪电（高效 / 快捷动作）。"""
    path.moveTo(9.8, 2.6)
    path.lineTo(4.4, 9.8)
    path.lineTo(9.0, 9.8)
    path.lineTo(8.2, 15.4)
    path.lineTo(13.6, 8.2)
    path.lineTo(9.0, 8.2)
    path.closeSubpath()
    p.drawPath(path)


def _sparkles(p: QPainter, path: QPainterPath) -> None:
    """双星芒（AI / 视觉高光）。"""
    cx, cy, r_out, r_in = 7.8, 9.6, 5.0, 1.5
    start = -math.pi / 2
    path.moveTo(cx, cy - r_out)
    for step in range(1, 8):
        angle = start + step * math.pi / 4
        radius = r_in if step % 2 else r_out
        path.lineTo(cx + radius * math.cos(angle), cy + radius * math.sin(angle))
    path.closeSubpath()
    path.moveTo(13.6, 3.2)
    path.lineTo(13.6, 6.8)
    path.moveTo(11.8, 5.0)
    path.lineTo(15.4, 5.0)
    p.drawPath(path)


def _check_circle(p: QPainter, path: QPainterPath) -> None:
    """圆圈对勾。"""
    p.drawEllipse(QPointF(9.0, 9.0), 6.0, 6.0)
    path.moveTo(6.3, 9.2)
    path.lineTo(8.2, 11.1)
    path.lineTo(12.0, 7.1)
    p.drawPath(path)


def _tag(p: QPainter, path: QPainterPath) -> None:
    """分类标签。"""
    path.moveTo(3.2, 9.2)
    path.lineTo(3.2, 3.6)
    path.lineTo(8.8, 3.6)
    path.lineTo(14.8, 9.6)
    path.lineTo(9.2, 15.2)
    path.closeSubpath()
    p.drawPath(path)
    p.drawEllipse(QPointF(6.2, 6.6), 0.9, 0.9)


def _edit(p: QPainter, path: QPainterPath) -> None:
    """编辑 / 重命名铅笔。"""
    path.moveTo(11.8, 3.4)
    path.lineTo(14.6, 6.2)
    path.lineTo(6.8, 14.0)
    path.lineTo(3.4, 14.6)
    path.lineTo(4.0, 11.2)
    path.closeSubpath()
    p.drawPath(path)


def _restore(p: QPainter, path: QPainterPath) -> None:
    """窗口还原（双层叠框）。"""
    p.drawRoundedRect(QRectF(3.4, 6.0, 8.6, 8.0), 1.4, 1.4)
    path.moveTo(6.2, 6.0)
    path.lineTo(6.2, 4.0)
    path.lineTo(14.4, 4.0)
    path.lineTo(14.4, 11.6)
    path.lineTo(12.0, 11.6)
    p.drawPath(path)


def _trash(p: QPainter, path: QPainterPath) -> None:
    """清空 / 垃圾桶。"""
    path.moveTo(3.6, 5.4)
    path.lineTo(14.4, 5.4)
    path.moveTo(7.0, 5.4)
    path.lineTo(7.0, 3.6)
    path.lineTo(11.0, 3.6)
    path.lineTo(11.0, 5.4)
    p.drawPath(path)
    p.drawRoundedRect(QRectF(4.8, 5.4, 8.4, 9.4), 1.4, 1.4)


def _chevron_left(p: QPainter, path: QPainterPath) -> None:
    path.moveTo(11.0, 4.4)
    path.lineTo(6.6, 9.0)
    path.lineTo(11.0, 13.6)
    p.drawPath(path)


def _chevron_right(p: QPainter, path: QPainterPath) -> None:
    path.moveTo(7.0, 4.2)
    path.lineTo(11.4, 9.0)
    path.lineTo(7.0, 13.8)
    p.drawPath(path)


def _chevron_down(p: QPainter, path: QPainterPath) -> None:
    path.moveTo(4.2, 7.0)
    path.lineTo(9.0, 11.4)
    path.lineTo(13.8, 7.0)
    p.drawPath(path)


def _grid(p: QPainter, path: QPainterPath) -> None:
    """网格密度（四宫格）。"""
    for x, y in ((3.0, 3.0), (9.6, 3.0), (3.0, 9.6), (9.6, 9.6)):
        p.drawRoundedRect(QRectF(x, y, 5.4, 5.4), 1.4, 1.4)


def _layers(p: QPainter, path: QPainterPath) -> None:
    """图层堆叠（三层菱形），用于 PSD 工具。"""
    for cy in (5.4, 9.0, 12.6):
        p.drawPolyline([
            QPointF(9.0, cy - 3.0),
            QPointF(16.2, cy),
            QPointF(9.0, cy + 3.0),
            QPointF(1.8, cy),
            QPointF(9.0, cy - 3.0),
        ])


def _group(p: QPainter, path: QPainterPath) -> None:
    """工单批量建组（文件夹 + 右下角层叠加号）。"""
    path.moveTo(2.6, 13.4)
    path.lineTo(2.6, 4.8)
    path.lineTo(6.8, 4.8)
    path.lineTo(8.2, 6.6)
    path.lineTo(15.2, 6.6)
    path.lineTo(15.2, 9.6)
    p.drawPath(path)
    p.drawLine(QPointF(2.6, 13.4), QPointF(9.6, 13.4))
    p.drawLine(QPointF(12.8, 10.6), QPointF(12.8, 15.0))
    p.drawLine(QPointF(10.6, 12.8), QPointF(15.0, 12.8))


def _newdoc(p: QPainter, path: QPainterPath) -> None:
    """新建画布（矩形画布 + 居中加号）。"""
    p.drawRoundedRect(QRectF(3.0, 3.2, 12.0, 11.6), 2.2, 2.2)
    path.moveTo(9.0, 6.4)
    path.lineTo(9.0, 11.6)
    path.moveTo(6.4, 9.0)
    path.lineTo(11.6, 9.0)
    p.drawPath(path)


def _text(p: QPainter, path: QPainterPath) -> None:
    """文字（T 字形），用于 PSD 文字替换。"""
    p.drawLine(QPointF(3.2, 4.4), QPointF(14.8, 4.4))
    p.drawLine(QPointF(9.0, 4.4), QPointF(9.0, 13.6))
    p.drawLine(QPointF(6.0, 13.6), QPointF(12.0, 13.6))


def _share_nodes(p: QPainter, path: QPainterPath) -> None:
    """Stratus 侧栏节点连接图标（工作流主页）。"""
    p.drawEllipse(QPointF(5.0, 9.0), 1.9, 1.9)
    p.drawEllipse(QPointF(13.0, 4.8), 1.9, 1.9)
    p.drawEllipse(QPointF(13.0, 13.2), 1.9, 1.9)
    path.moveTo(6.7, 8.1)
    path.lineTo(11.3, 5.7)
    path.moveTo(6.7, 9.9)
    path.lineTo(11.3, 12.3)
    p.drawPath(path)


def _star(p: QPainter, path: QPainterPath) -> None:
    """五角星（Stratus 精选 / 产品库）。"""
    cx, cy, r_out, r_in = 9.0, 9.2, 6.0, 2.5
    start = -math.pi / 2
    for step in range(10):
        angle = start + step * math.pi / 5
        r = r_in if step % 2 else r_out
        pt = QPointF(cx + r * math.cos(angle), cy + r * math.sin(angle))
        if step == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    path.closeSubpath()
    p.drawPath(path)


def _database(p: QPainter, path: QPainterPath) -> None:
    """数据库圆柱（Stratus 资产库 / 归档库）。"""
    p.drawEllipse(QRectF(3.6, 3.2, 10.8, 3.4))
    path.moveTo(3.6, 4.9)
    path.lineTo(3.6, 13.1)
    path.arcTo(QRectF(3.6, 11.4, 10.8, 3.4), 180, 180)
    path.lineTo(14.4, 4.9)
    p.drawPath(path)
    mid = QPainterPath()
    mid.arcTo(QRectF(3.6, 7.3, 10.8, 3.4), 180, 180)
    p.drawPath(mid)


def _send(p: QPainter, path: QPainterPath) -> None:
    """纸飞机（Stratus 快速递交 / PSD 脚本）。"""
    path.moveTo(14.8, 3.4)
    path.lineTo(2.8, 8.2)
    path.lineTo(7.8, 10.2)
    path.lineTo(9.8, 15.2)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(7.8, 10.2), QPointF(14.8, 3.4))


def _alert_triangle(p: QPainter, path: QPainterPath) -> None:
    """三角感叹号（Stratus 异常核查 / 工单清洗）。"""
    path.moveTo(9.0, 3.2)
    path.lineTo(15.2, 14.2)
    path.lineTo(2.8, 14.2)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(9.0, 7.4), QPointF(9.0, 10.6))
    p.drawEllipse(QPointF(9.0, 12.5), 0.45, 0.45)


def _bell(p: QPainter, path: QPainterPath) -> None:
    """顶栏提醒铃铛。"""
    path.moveTo(5.0, 12.2)
    path.lineTo(13.0, 12.2)
    path.lineTo(12.2, 8.0)
    path.arcTo(QRectF(5.8, 3.6, 6.4, 6.4), 0, 180)
    path.closeSubpath()
    p.drawPath(path)
    p.drawArc(QRectF(7.6, 12.0, 2.8, 2.6), 180 * 16, 180 * 16)


def _mail(p: QPainter, path: QPainterPath) -> None:
    """顶栏周报/信封图标。"""
    p.drawRoundedRect(QRectF(2.8, 4.4, 12.4, 9.2), 1.8, 1.8)
    path.moveTo(3.4, 5.2)
    path.lineTo(9.0, 9.6)
    path.lineTo(14.6, 5.2)
    p.drawPath(path)


def _refresh(p: QPainter, path: QPainterPath) -> None:
    """刷新 / 重新扫描（双圆弧循环箭头）。"""
    p.drawArc(QRectF(3.4, 3.4, 11.2, 11.2), 35 * 16, 135 * 16)
    p.drawArc(QRectF(3.4, 3.4, 11.2, 11.2), 215 * 16, 135 * 16)
    path.moveTo(12.2, 3.2)
    path.lineTo(14.5, 5.8)
    path.lineTo(11.6, 6.2)
    path.moveTo(5.8, 14.8)
    path.lineTo(3.5, 12.2)
    path.lineTo(6.4, 11.8)
    p.drawPath(path)


def _undo(p: QPainter, path: QPainterPath) -> None:
    """撤回（左回转箭头）。"""
    path.moveTo(7.2, 4.6)
    path.lineTo(3.6, 8.0)
    path.lineTo(7.2, 11.4)
    p.drawPath(path)
    arc = QPainterPath()
    arc.moveTo(4.0, 8.0)
    arc.lineTo(10.8, 8.0)
    arc.cubicTo(13.6, 8.0, 15.0, 9.6, 15.0, 11.6)
    arc.cubicTo(15.0, 13.6, 13.4, 14.8, 10.6, 14.8)
    arc.lineTo(8.0, 14.8)
    p.drawPath(arc)


def _redo(p: QPainter, path: QPainterPath) -> None:
    """重做（右回转箭头）。"""
    path.moveTo(10.8, 4.6)
    path.lineTo(14.4, 8.0)
    path.lineTo(10.8, 11.4)
    p.drawPath(path)
    arc = QPainterPath()
    arc.moveTo(14.0, 8.0)
    arc.lineTo(7.2, 8.0)
    arc.cubicTo(4.4, 8.0, 3.0, 9.6, 3.0, 11.6)
    arc.cubicTo(3.0, 13.6, 4.6, 14.8, 7.4, 14.8)
    arc.lineTo(10.0, 14.8)
    p.drawPath(arc)


def _download(p: QPainter, path: QPainterPath) -> None:
    """导出 / 下载（向下箭头 + 托盘）。"""
    path.moveTo(9.0, 3.2)
    path.lineTo(9.0, 11.2)
    path.moveTo(5.8, 8.4)
    path.lineTo(9.0, 11.6)
    path.lineTo(12.2, 8.4)
    path.moveTo(3.2, 11.8)
    path.lineTo(3.2, 14.2)
    path.lineTo(14.8, 14.2)
    path.lineTo(14.8, 11.8)
    p.drawPath(path)


def _play(p: QPainter, path: QPainterPath) -> None:
    """运行 / 执行（圆润播放三角）。"""
    path.moveTo(5.4, 3.8)
    path.lineTo(14.4, 9.0)
    path.lineTo(5.4, 14.2)
    path.closeSubpath()
    p.drawPath(path)


def _stop(p: QPainter, path: QPainterPath) -> None:
    """停止等待。"""
    p.drawRoundedRect(QRectF(4.4, 4.4, 9.2, 9.2), 2.0, 2.0)


def _clock(p: QPainter, path: QPainterPath) -> None:
    """时钟 / 最近 / 定时提醒。"""
    p.drawEllipse(QPointF(9.0, 9.0), 6.0, 6.0)
    path.moveTo(9.0, 5.4)
    path.lineTo(9.0, 9.2)
    path.lineTo(11.8, 10.8)
    p.drawPath(path)


def _shield(p: QPainter, path: QPainterPath) -> None:
    """安全备份 / 透底保障（盾牌 + 对勾）。"""
    path.moveTo(9.0, 2.8)
    path.lineTo(14.4, 4.8)
    path.lineTo(14.4, 9.2)
    path.cubicTo(14.4, 12.4, 11.8, 14.6, 9.0, 15.4)
    path.cubicTo(6.2, 14.6, 3.6, 12.4, 3.6, 9.2)
    path.lineTo(3.6, 4.8)
    path.closeSubpath()
    p.drawPath(path)
    chk = QPainterPath()
    chk.moveTo(6.6, 9.1)
    chk.lineTo(8.3, 10.8)
    chk.lineTo(11.6, 7.3)
    p.drawPath(chk)


def _save(p: QPainter, path: QPainterPath) -> None:
    """保存（精工软盘框）。"""
    path.moveTo(3.6, 3.4)
    path.lineTo(12.2, 3.4)
    path.lineTo(14.6, 5.8)
    path.lineTo(14.6, 14.6)
    path.lineTo(3.6, 14.6)
    path.closeSubpath()
    p.drawPath(path)
    p.drawRoundedRect(QRectF(6.2, 3.4, 5.0, 3.6), 0.8, 0.8)
    p.drawRoundedRect(QRectF(5.8, 9.8, 6.4, 4.8), 1.0, 1.0)


def _eye(p: QPainter, path: QPainterPath) -> None:
    """预览 / 检视（眼睛）。"""
    path.moveTo(2.4, 9.0)
    path.cubicTo(4.6, 5.0, 13.4, 5.0, 15.6, 9.0)
    path.cubicTo(13.4, 13.0, 4.6, 13.0, 2.4, 9.0)
    p.drawPath(path)
    p.drawEllipse(QPointF(9.0, 9.0), 2.0, 2.0)


def _sidebar(p: QPainter, path: QPainterPath) -> None:
    """侧栏收起 / 展开（分栏窗口）。"""
    p.drawRoundedRect(QRectF(2.8, 3.6, 12.4, 10.8), 2.0, 2.0)
    p.drawLine(QPointF(7.2, 3.6), QPointF(7.2, 14.4))


def _wand(p: QPainter, path: QPainterPath) -> None:
    """魔棒 / 缓存清理。"""
    p.drawLine(QPointF(3.4, 14.6), QPointF(12.2, 5.8))
    p.drawLine(QPointF(13.6, 2.8), QPointF(13.6, 5.4))
    p.drawLine(QPointF(12.3, 4.1), QPointF(14.9, 4.1))
    p.drawLine(QPointF(9.2, 2.8), QPointF(9.2, 4.6))
    p.drawLine(QPointF(8.3, 3.7), QPointF(10.1, 3.7))
    p.drawLine(QPointF(14.2, 8.2), QPointF(14.2, 10.0))
    p.drawLine(QPointF(13.3, 9.1), QPointF(15.1, 9.1))


def _arrow_right(p: QPainter, path: QPainterPath) -> None:
    """向右流转箭头。"""
    p.drawLine(QPointF(3.4, 9.0), QPointF(14.2, 9.0))
    path.moveTo(10.2, 5.2)
    path.lineTo(14.4, 9.0)
    path.lineTo(10.2, 12.8)
    p.drawPath(path)


def _ratio_square(p: QPainter, path: QPainterPath) -> None:
    """1:1 方形主图画板。"""
    p.drawRoundedRect(QRectF(3.6, 3.6, 10.8, 10.8), 2.0, 2.0)
    p.drawLine(QPointF(5.8, 6.2), QPointF(7.6, 6.2))
    p.drawLine(QPointF(5.8, 6.2), QPointF(5.8, 8.0))


def _ratio_wide(p: QPainter, path: QPainterPath) -> None:
    """横版 Banner 画板。"""
    p.drawRoundedRect(QRectF(2.4, 5.2, 13.2, 7.6), 1.8, 1.8)


def _ratio_tall(p: QPainter, path: QPainterPath) -> None:
    """竖版详情长图 / 直播贴片画板。"""
    p.drawRoundedRect(QRectF(5.0, 2.4, 8.0, 13.2), 1.8, 1.8)


_PAINTERS = {
    "home": _home,
    "library": _library,
    "archive": _archive,
    "task": _task,
    "calendar": _calendar,
    "chart": _chart,
    "cleaner": _cleaner,
    "sliders": _sliders,
    "moon": _moon,
    "sun": _sun,
    "search": _search,
    "folder": _folder,
    "file": _file,
    "bottle": _bottle,
    "image": _image,
    "copy": _copy,
    "external": _external,
    "close": _close,
    "plus": _plus,
    "upload": _upload,
    "bolt": _bolt,
    "sparkles": _sparkles,
    "check_circle": _check_circle,
    "tag": _tag,
    "edit": _edit,
    "restore": _restore,
    "trash": _trash,
    "grid": _grid,
    "layers": _layers,
    "text": _text,
    "group": _group,
    "newdoc": _newdoc,
    "chevron_left": _chevron_left,
    "chevron_right": _chevron_right,
    "chevron_down": _chevron_down,
    "share_nodes": _share_nodes,
    "star": _star,
    "database": _database,
    "send": _send,
    "alert_triangle": _alert_triangle,
    "bell": _bell,
    "mail": _mail,
    "refresh": _refresh,
    "undo": _undo,
    "redo": _redo,
    "download": _download,
    "play": _play,
    "stop": _stop,
    "clock": _clock,
    "shield": _shield,
    "save": _save,
    "eye": _eye,
    "sidebar": _sidebar,
    "wand": _wand,
    "arrow_right": _arrow_right,
    "ratio_square": _ratio_square,
    "ratio_wide": _ratio_wide,
    "ratio_tall": _ratio_tall,
}


_PIXMAP_CACHE: dict[tuple[str, int, int, int], QPixmap] = {}
_ICON_CACHE: dict[tuple[str, int, int, int], QIcon] = {}
_CACHE_LIMIT = 640


def clear_icon_cache() -> None:
    """清空位图与图标缓存（仅在极端测试重置 QApplication 时按需调用）。"""
    _PIXMAP_CACHE.clear()
    _ICON_CACHE.clear()


def icon_pixmap(name: str, color: QColor, size: int = 18, weight: float = STROKE) -> QPixmap:
    """画一个 2× 超采样抗锯齿图标位图（带内存缓存，重绘零光栅化开销）。"""
    qcolor = color if isinstance(color, QColor) else to_qcolor(str(color))
    key = (name, int(qcolor.rgba()), int(size), int(round(weight * 100)))
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached

    dpr = 2.0
    px_size = max(1, int(round(size * dpr)))
    scale = (size * dpr) / CANVAS
    pixmap = QPixmap(px_size, px_size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(qcolor)
    pen.setWidthF(weight)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.scale(scale, scale)

    path = QPainterPath()
    _PAINTERS.get(name, _file)(painter, path)
    painter.end()
    pixmap.setDevicePixelRatio(dpr)

    if len(_PIXMAP_CACHE) >= _CACHE_LIMIT:
        _PIXMAP_CACHE.clear()
    _PIXMAP_CACHE[key] = pixmap
    return pixmap


def icon(name: str, color, size: int = 18, weight: float = STROKE) -> QIcon:
    """生成带缓存的 QIcon，颜色可以是 #hex 或 rgba(...) 字符串，也可以是 QColor。"""
    qcolor = color if isinstance(color, QColor) else to_qcolor(str(color))
    key = (name, int(qcolor.rgba()), int(size), int(round(weight * 100)))
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    ic = QIcon(icon_pixmap(name, qcolor, size, weight))
    if len(_ICON_CACHE) >= _CACHE_LIMIT:
        _ICON_CACHE.clear()
    _ICON_CACHE[key] = ic
    return ic
