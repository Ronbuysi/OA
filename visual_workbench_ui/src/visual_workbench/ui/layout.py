"""页面布局脚手架：对齐 Stratus CRM 宽幅 Bento 画布（1560px 最大宽 + 紧凑呼吸留白）。

配合左侧 68px 极简圆形图标栏与顶部融合导航栏，将原本 1120px 的窄列扩展至 1560px，
并收紧外边距至 (18, 8, 24, 18)，让 Bento 容器与内部白卡舒展通透、不再臃肿拥挤。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

CONTENT_MAX_WIDTH = 1560
CONTENT_MARGINS = (22, 10, 24, 20)


class PageColumn(QWidget):
    """页面内容的居中列。"""

    def __init__(self, parent=None, max_width: int = CONTENT_MAX_WIDTH,
                 margins: tuple[int, int, int, int] = CONTENT_MARGINS):
        super().__init__(parent)
        self.setObjectName("PageScrollViewport")
        self._max_width = max_width
        self._margins = margins
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*margins)
        self.body.setSpacing(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        left, top, right, bottom = self._margins
        # A long child label must not inflate the margins and feed its own
        # minimum width back into the scroll area's next layout pass.
        viewport = self.parentWidget()
        available = viewport.width() if viewport is not None else self.width()
        extra = max(0, (available - self._max_width) // 2)
        self.body.setContentsMargins(left + extra, top, right + extra, bottom)


def page_body(page: QWidget, spacing: int = 0,
              max_width: int = CONTENT_MAX_WIDTH,
              margins: tuple[int, int, int, int] = CONTENT_MARGINS,
              scrollable: bool = False) -> QVBoxLayout:
    """给页面套一个居中列，返回真正放内容的布局。"""
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    column = PageColumn(page, max_width, margins)
    if scrollable:
        scroll = QScrollArea(page)
        scroll.setObjectName("PageScrollArea")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setObjectName("PageScrollViewport")
        scroll.setWidget(column)
        outer.addWidget(scroll)
        page._scroll = scroll
    else:
        outer.addWidget(column)
    page._column = column
    body = column.body
    body.setSpacing(spacing)
    return body
