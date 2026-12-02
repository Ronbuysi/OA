from __future__ import annotations

import base64
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QSize, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QImage, QImageReader
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSizePolicy,
    QSplitter, QStackedWidget, QVBoxLayout, QWidget,
)

from ..performance_draft import (
    KEY_PLAN_COUNT, WORKBUDDY_ASSISTANT_URL, Allocation, Completion, ModelConfig, PlanItem, allocation_messages,
    format_month_draft, group_draft, model_answer, parse_allocation, parse_plans, parse_records,
    recognition_messages, recognized_plans,
)
from ..workbuddy_task import WorkBuddyTask, installed_workbuddy
from .. import workbuddy_cli

_MAX_IMAGE_SIDE = 3000
_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_REQUEST_TIMEOUT_MS = 120_000
_WORKBUDDY_TIMEOUT_MS = 10 * 60_000


def _label(text: str, role: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setObjectName(role)
    return label


class _PlanSelectionDialog(QDialog):
    def __init__(self, plans: list[PlanItem], parent: QWidget):
        super().__init__(parent)
        self.setObjectName("AppDialog")
        self.setWindowTitle("选择八项重点工作")
        self.resize(610, 425)
        self.plans = plans
        layout = QVBoxLayout(self)
        layout.addWidget(_label(f"识别到 {len(plans)} 项，请保留本月表格要填写的八项。"))
        self.plan_list = QListWidget()
        self.plan_list.setWordWrap(True)
        self.plan_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for plan in plans:
            item = QListWidgetItem(plan.label, self.plan_list)
            item.setCheckState(Qt.CheckState.Checked)
        layout.addWidget(self.plan_list)
        self.count = _label("", "Muted")
        layout.addWidget(self.count)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.confirm = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.confirm.setText("使用这八项")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.plan_list.itemChanged.connect(self._update_count)
        self._update_count()

    def selected_plans(self) -> list[PlanItem]:
        return [
            plan for index, plan in enumerate(self.plans)
            if self.plan_list.item(index).checkState() == Qt.CheckState.Checked
        ]

    def _update_count(self):
        count = len(self.selected_plans())
        self.count.setText(f"已选 {count} / {KEY_PLAN_COUNT} 项")
        self.confirm.setEnabled(count == KEY_PLAN_COUNT)


class _AllocationReviewDialog(QDialog):
    def __init__(
        self, plans: list[PlanItem], records: list[Completion], allocation: Allocation, parent: QWidget,
    ):
        super().__init__(parent)
        self.setObjectName("AppDialog")
        self.setWindowTitle("核对重点工作分配")
        self.resize(760, 485)
        self.plans = plans
        self.records = records
        self.targets = list(allocation.targets)
        self.review = set(allocation.review)
        layout = QVBoxLayout(self)
        layout.addWidget(_label("选中一条完成记录，下方可调整归属。每条归入一项，八项均有记录后即可继续。"))
        self.record_list = QListWidget()
        self.record_list.setWordWrap(True)
        self.record_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for index in range(len(records)):
            self.record_list.addItem(self._record_label(index))
        layout.addWidget(self.record_list, 1)
        choice = QHBoxLayout()
        choice.addWidget(QLabel("归到"))
        self.plan_choice = QComboBox()
        self.plan_choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.plan_choice.addItem("待分配")
        for plan in plans:
            self.plan_choice.addItem(plan.label)
        choice.addWidget(self.plan_choice, 1)
        layout.addLayout(choice)
        self.coverage = _label("", "Muted")
        layout.addWidget(self.coverage)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.confirm = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.confirm.setText("采用分配")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("返回")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.plan_choice.activated.connect(self._change_target)
        self.record_list.currentRowChanged.connect(self._select_record)
        first = next((index for index, target in enumerate(self.targets) if target is None or index in self.review), 0)
        self.record_list.setCurrentRow(first)
        self._update_coverage()

    def _record_label(self, row: int) -> str:
        target = self.targets[row]
        if target is None:
            label = "待分配"
        else:
            plan = self.plans[target]
            label = f"第 {plan.number or target + 1} 项"
            if row in self.review:
                label = f"待核对 · {label}"
        return f"{label}  |  {self.records[row].line}"

    def _select_record(self, row: int):
        if row >= 0:
            target = self.targets[row]
            self.plan_choice.setCurrentIndex(0 if target is None else target + 1)

    def _change_target(self, index: int):
        row = self.record_list.currentRow()
        if row < 0:
            return
        self.targets[row] = None if index == 0 else index - 1
        self.review.discard(row)
        self.record_list.item(row).setText(self._record_label(row))
        self._update_coverage()

    def _update_coverage(self):
        empty = [plan.number or str(index + 1) for index, plan in enumerate(self.plans) if index not in self.targets]
        pending = self.targets.count(None)
        suffix = f" · 暂缺记录的项 {', '.join(empty)}" if empty else ""
        self.coverage.setText(
            f"已覆盖 {KEY_PLAN_COUNT - len(empty)} / {KEY_PLAN_COUNT} 项 · 待分配 {pending} 条"
            f" · 待核对 {len(self.review)} 条{suffix}"
        )
        self.confirm.setEnabled(not empty and pending == 0)


class _ModelSettingsDialog(QDialog):
    def __init__(self, config: ModelConfig, parent: QWidget):
        super().__init__(parent)
        self.config = config
        self.setObjectName("AppDialog")
        self.setWindowTitle("绩效模型设置")
        self.resize(550, 240)
        root = QVBoxLayout(self)
        self.help = _label("", "Muted")
        root.addWidget(self.help)
        self.form = QFormLayout()
        self.provider = QComboBox()
        self.provider.addItem("OpenAI 兼容 API", "api")
        self.provider.addItem("本机 WorkBuddy（自动调用）", "workbuddy")
        self.form.addRow("生成方式", self.provider)
        self.url = QLineEdit(config.url)
        self.url.setPlaceholderText("https://服务地址/v1")
        self.model = QLineEdit(config.model)
        self.model.setPlaceholderText("服务提供的视觉模型 ID")
        self.key = QLineEdit(config.api_key)
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setClearButtonEnabled(True)
        self.key.setPlaceholderText("本地无鉴权接口可留空")
        self.url.textEdited.connect(self.key.clear)
        self.buddy_token = QLineEdit(config.workbuddy_token)
        self.buddy_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.buddy_token.setClearButtonEnabled(True)
        self.buddy_token.setPlaceholderText("可选；已有开放平台令牌时填写")
        self.buddy_cli = QLineEdit(config.workbuddy_cli)
        self.buddy_cli.setPlaceholderText("留空自动检测；也可填写 codebuddy.exe 或 CLI 脚本完整路径")
        self.form.addRow("API 地址", self.url)
        self.form.addRow("模型 ID", self.model)
        self.form.addRow("API Key", self.key)
        self.form.addRow("WorkBuddy 授权令牌", self.buddy_token)
        self.form.addRow("命令行路径（可选）", self.buddy_cli)
        root.addLayout(self.form)
        self.status = _label("")
        root.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存设置")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self.provider.currentIndexChanged.connect(self._show_provider)
        self.provider.setCurrentIndex(1 if config.provider == "workbuddy" else 0)
        self._show_provider()

    def _show_provider(self):
        use_workbuddy = self.provider.currentData() == "workbuddy"
        for field in (self.url, self.model, self.key):
            self.form.setRowVisible(field, not use_workbuddy)
        self.form.setRowVisible(self.buddy_token, use_workbuddy)
        self.form.setRowVisible(self.buddy_cli, use_workbuddy)
        if use_workbuddy:
            self.help.setText(
                "自动调用本机 WorkBuddy，传入截图和记录并接收结果。命令行入口需先登录；无需复制指令。"
                "也支持已授权的开放平台令牌，令牌仅本次运行有效。"
            )
        else:
            self.help.setText("填写支持图片输入的 OpenAI 兼容服务。API Key 在本次运行期间有效。")
        self.status.clear()

    def _save(self):
        config = ModelConfig(
            self.url.text().strip(), self.model.text().strip(), self.key.text().strip(),
            self.provider.currentData(), self.buddy_token.text().strip(),
            self.buddy_cli.text().strip(),
        )
        try:
            if config.provider == "api":
                config.chat_endpoint()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.config = config
        self.accept()


class PerformanceDraftDialog(QDialog):
    model_changed = Signal(object)

    def __init__(
        self, month: date, records: list[Completion], config: ModelConfig,
        apply_draft: Callable[[str], bool], parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.month = month
        self.config = config
        self.apply_draft = apply_draft
        self._screenshot = QImage()
        self._plans: list[PlanItem] = []
        self._bodies: list[str] = []
        self._network = QNetworkAccessManager(self)
        self._reply: QNetworkReply | None = None
        self._workbuddy_task: WorkBuddyTask | None = None
        self._workbuddy_job: workbuddy_cli.LocalTask | None = None
        self._accept_workbuddy_result: Callable[[dict], None] | None = None
        self._workbuddy_poll = QTimer(self)
        self._workbuddy_poll.setInterval(450)
        self._workbuddy_poll.timeout.connect(self._read_workbuddy_result)
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(self._request_timed_out)
        self._result_status = ""

        self.setObjectName("AppDialog")
        self.setWindowTitle("按月度计划写绩效")
        self.setMinimumSize(670, 430)
        self.resize(890, 570)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)
        root.addWidget(_label(f"{month.year}年{month.month}月 · 绩效草稿", "SectionTitle"))
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_inputs(records))
        self.pages.addWidget(self._build_results())
        root.addWidget(self.pages, 1)
        self.status = _label("", "Muted")
        root.addWidget(self.status)
        actions = QHBoxLayout()
        actions.addStretch()
        self.back_button = QPushButton("返回核对")
        self.back_button.clicked.connect(self._return_to_inputs)
        actions.addWidget(self.back_button)
        self.copy_button = QPushButton("复制本行")
        self.copy_button.clicked.connect(self._copy_current_row)
        actions.addWidget(self.copy_button)
        self.stop_button = QPushButton("停止等待")
        self.stop_button.clicked.connect(self._stop_request)
        self.stop_button.hide()
        actions.addWidget(self.stop_button)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.reject)
        actions.addWidget(close_button)
        self.generate_button = QPushButton("生成绩效草稿")
        self.generate_button.setObjectName("PrimaryButton")
        self.generate_button.clicked.connect(self._generate)
        actions.addWidget(self.generate_button)
        self.apply_button = QPushButton("填入月报")
        self.apply_button.setObjectName("PrimaryButton")
        self.apply_button.clicked.connect(self._apply)
        actions.addWidget(self.apply_button)
        root.addLayout(actions)
        self._sync_model_notice()
        self._show_page(0)

    def _build_inputs(self, records: list[Completion]) -> QWidget:
        self.inputs = QWidget()
        layout = QVBoxLayout(self.inputs)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        toolbar = QHBoxLayout()
        choose_button = QPushButton("选择截图")
        choose_button.clicked.connect(self._choose_screenshot)
        toolbar.addWidget(choose_button)
        paste_button = QPushButton("粘贴截图")
        paste_button.clicked.connect(self._paste_screenshot)
        toolbar.addWidget(paste_button)
        self.screenshot_label = _label("未选截图", "Muted")
        self.screenshot_label.setWordWrap(False)
        self.screenshot_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(self.screenshot_label, 1)
        self.recognize_button = QPushButton("识别计划")
        self.recognize_button.setEnabled(False)
        self.recognize_button.clicked.connect(self._recognize)
        toolbar.addWidget(self.recognize_button)
        settings_button = QPushButton("模型设置")
        settings_button.clicked.connect(self._configure)
        toolbar.addWidget(settings_button)
        layout.addLayout(toolbar)
        self.model_notice = _label("", "Muted")
        layout.addWidget(self.model_notice)

        self.plans_editor = QPlainTextEdit()
        self.plans_editor.setAccessibleName("八项重点工作")
        self.plans_editor.setPlaceholderText("识别后可核对或粘贴八项重点工作。每行一项，可填写原表行号。")
        self.records_editor = QPlainTextEdit("\n".join(record.line for record in records))
        self.records_editor.setAccessibleName("本月完成记录")
        self.records_editor.setPlaceholderText("每行一条，例如 已完成。10月13日完成会员日海报设计。")
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(12)
        for title, description, editor in (
            ("八项重点工作", "每项保留原表行号和填写顺序。", self.plans_editor),
            ("本月完成记录", f"已从工单和周清读取 {len(records)} 条，可编辑或粘贴补充。", self.records_editor),
        ):
            column = QWidget()
            group = QVBoxLayout(column)
            group.setContentsMargins(0, 0, 0, 0)
            group.addWidget(_label(title, "SubSectionTitle"))
            group.addWidget(_label(description, "Muted"))
            group.addWidget(editor, 1)
            splitter.addWidget(column)
        splitter.setSizes([420, 440])
        layout.addWidget(splitter, 1)
        return self.inputs

    def _build_results(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        navigation = QFrame()
        navigation.setObjectName("Card")
        links = QVBoxLayout(navigation)
        links.setContentsMargins(10, 10, 10, 10)
        links.addWidget(_label("计划项目", "SubSectionTitle"))
        self.result_list = QListWidget()
        self.result_list.setAccessibleName("计划与分配结果")
        self.result_list.setWordWrap(True)
        self.result_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.result_list.setSpacing(3)
        self.result_list.setStyleSheet("QListWidget::item { padding: 5px 7px; }")
        self.result_list.currentRowChanged.connect(self._select_row)
        links.addWidget(self.result_list, 1)
        splitter.addWidget(navigation)
        panel = QWidget()
        content = QVBoxLayout(panel)
        content.setContentsMargins(8, 0, 0, 0)
        self.result_heading = _label("", "SubSectionTitle")
        content.addWidget(self.result_heading)
        self.result_editor = QPlainTextEdit()
        self.result_editor.setAccessibleName("选中计划的完成情况")
        self.result_editor.setPlaceholderText("此项暂无匹配记录，可手动补充。")
        self.result_editor.textChanged.connect(self._edit_row)
        content.addWidget(self.result_editor, 1)
        splitter.addWidget(panel)
        splitter.setSizes([310, 550])
        layout.addWidget(splitter)
        return page

    def _show_page(self, index: int):
        self.pages.setCurrentIndex(index)
        self.generate_button.setVisible(index == 0)
        for button in (self.back_button, self.copy_button, self.apply_button):
            button.setVisible(index == 1)

    def _return_to_inputs(self):
        self._show_page(0)
        self.status.setText("核对后可重新生成草稿。")

    def _configure(self) -> bool:
        settings = _ModelSettingsDialog(self.config, self)
        accepted = settings.exec() == QDialog.DialogCode.Accepted
        if accepted:
            self.config = settings.config
            self.model_changed.emit(self.config)
            self._sync_model_notice()
        settings.deleteLater()
        return accepted

    def _sync_model_notice(self):
        if self.config.provider == "workbuddy":
            self.model_notice.setText(
                "本机 WorkBuddy · 已配置自动发送。完成后自动读取结果。"
                if self.config.workbuddy_token else
                "本机 WorkBuddy · 自动发送截图和完成记录，完成后自动读取结果，无需复制指令。"
            )
        elif not self.config.url or not self.config.model:
            self.model_notice.setText("请先配置模型。识别时发送截图，分配时发送已核对的计划和完成记录。")
        else:
            host = QUrl(self.config.url).host()
            self.model_notice.setText(f"模型 {self.config.model} · {host}。识别时发送截图，分配时发送编辑框中的文字。")

    def _choose_screenshot(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择月度工作计划截图", "",
                                               "图片 (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            self.load_screenshot(Path(path))

    def load_screenshot(self, path: Path):
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid() and max(size.width(), size.height()) > _MAX_IMAGE_SIDE:
            reader.setScaledSize(size.scaled(QSize(_MAX_IMAGE_SIDE, _MAX_IMAGE_SIDE),
                                             Qt.AspectRatioMode.KeepAspectRatio))
        self._set_screenshot(reader.read(), path.name)

    def _paste_screenshot(self):
        self._set_screenshot(QApplication.clipboard().image(), "剪贴板截图")

    def _set_screenshot(self, image: QImage, label: str):
        if image.isNull():
            self.status.setText("没有读取到图片，请选择图片文件或复制截图后再粘贴。")
            return
        if max(image.width(), image.height()) > _MAX_IMAGE_SIDE:
            image = image.scaled(_MAX_IMAGE_SIDE, _MAX_IMAGE_SIDE,
                                 Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self._screenshot = image
        self.screenshot_label.setText(label)
        self.recognize_button.setEnabled(True)
        self.status.setText("截图已就绪，点「识别计划」提取左侧工作计划。")

    def _image_url(self) -> str:
        data = QBuffer()
        data.open(QIODevice.OpenModeFlag.WriteOnly)
        if not self._screenshot.save(data, "PNG"):
            raise ValueError("截图编码失败，请重新选择图片。")
        if data.size() > _MAX_IMAGE_BYTES:
            raise ValueError("截图超过 8 MB，请裁剪到计划区域后再试。")
        encoded = base64.b64encode(bytes(data.data())).decode("ascii")
        return f"data:image/png;base64,{encoded}"

    def _recognize(self):
        if self.plans_editor.toPlainText().strip():
            choice = QMessageBox.question(
                self, "重新识别计划", "是否用新识别的结果替换编辑框中的计划？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return
        try:
            messages = recognition_messages(self._image_url())
            self._request(messages, self._show_recognized, "正在识别计划…")
        except ValueError as exc:
            self.status.setText(str(exc))

    def _show_recognized(self, answer: dict):
        plans = recognized_plans(answer)
        self.plans_editor.setPlainText("\n".join(plan.label for plan in plans))
        if len(plans) > KEY_PLAN_COUNT:
            note = "生成时可勾选要填写的八项。"
        elif len(plans) < KEY_PLAN_COUNT:
            note = "请核对并补齐八项重点工作。"
        else:
            note = "请核对八项重点工作和本月完成记录。"
        self.status.setText(f"识别到 {len(plans)} 项。{note}")

    def _generate(self):
        try:
            plans = parse_plans(self.plans_editor.toPlainText())
            if len(plans) < KEY_PLAN_COUNT:
                raise ValueError(f"当前有 {len(plans)} 项，请识别截图或逐行补齐八项重点工作。")
            records = parse_records(self.records_editor.toPlainText(), self.month)
            if len(records) < KEY_PLAN_COUNT:
                raise ValueError(f"本月有 {len(records)} 条完成记录。请补齐真实登记，让八项各有至少一条。")
            if len(plans) > KEY_PLAN_COUNT:
                picker = _PlanSelectionDialog(plans, self)
                picker.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
                picker.accepted.connect(lambda: self._allocate(picker.selected_plans(), records))
                picker.open()
                return
            self._allocate(plans, records)
        except ValueError as exc:
            self.status.setText(str(exc))

    def _allocate(self, plans: list[PlanItem], records: list[Completion]):
        try:
            if len(plans) != KEY_PLAN_COUNT:
                raise ValueError("请选择八项重点工作。")
            self.plans_editor.setPlainText("\n".join(plan.label for plan in plans))
            self._request(
                allocation_messages(plans, records),
                lambda answer: self._accept_allocation(plans, records, answer),
                "正在分配完成记录到八项重点工作…",
            )
        except ValueError as exc:
            self.status.setText(str(exc))

    def _accept_allocation(self, plans: list[PlanItem], records: list[Completion], answer: dict):
        allocation = parse_allocation(len(records), answer)
        if allocation.empty_plans or None in allocation.targets or allocation.review:
            review = _AllocationReviewDialog(plans, records, allocation, self)
            review.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            review.accepted.connect(lambda: self._finish_allocation(plans, records, tuple(review.targets)))
            review.rejected.connect(lambda: self.status.setText("分配待核对，可补充记录后重新生成。"))
            review.open()
        else:
            self._finish_allocation(plans, records, allocation.targets)

    def _finish_allocation(self, plans: list[PlanItem], records: list[Completion], targets: tuple[int | None, ...]):
        try:
            self._show_result(plans, group_draft(plans, records, targets), len(records))
        except ValueError as exc:
            self.status.setText(str(exc))

    def _show_result(self, plans: list[PlanItem], bodies: list[str], count: int):
        self._plans = plans
        self._bodies = bodies
        self.result_list.clear()
        for plan in plans:
            self.result_list.addItem(plan.label)
        self.result_list.setCurrentRow(0)
        self._result_status = f"已将 {count} 条记录分到八项重点工作，可核对后逐项复制。"
        self.status.setText(self._result_status)
        self._show_page(1)

    def _select_row(self, row: int):
        item = self.result_list.item(row)
        if item is not None:
            self.result_heading.setText(item.text())
            self.result_editor.setPlainText(self._bodies[row])
            self.copy_button.setEnabled(bool(self.result_editor.toPlainText().strip()))

    def _edit_row(self):
        row = self.result_list.currentRow()
        text = self.result_editor.toPlainText()
        if 0 <= row < len(self._bodies):
            self._bodies[row] = text
        self.copy_button.setEnabled(bool(text.strip()))

    def _copy_current_row(self):
        QApplication.clipboard().setText(self.result_editor.toPlainText().strip())
        self.status.setText(f"已复制本行。{self._result_status}")

    def _apply(self):
        try:
            text = format_month_draft(self.month, self._plans, self._bodies)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        if self.apply_draft(text):
            self.accept()

    def _request(self, messages: list[dict], callback: Callable[[dict], None], progress: str):
        if self._reply is not None or self._workbuddy_task is not None or self._workbuddy_job is not None:
            return
        if self.config.provider == "workbuddy":
            self._start_workbuddy(messages, callback)
            return
        try:
            endpoint = self.config.chat_endpoint()
        except ValueError:
            if self._configure():
                self._request(messages, callback, progress)
            return
        reply = self._post(endpoint, self.config.api_key, {"model": self.config.model, "messages": messages})
        self._set_busy(True)
        self.status.setText(progress)
        reply.finished.connect(lambda: self._finish_request(reply, callback))
        self._timeout.start(_REQUEST_TIMEOUT_MS)

    def _post(self, url: str, token: str, payload: dict) -> QNetworkReply:
        request = QNetworkRequest(QUrl(url))
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        if token:
            request.setRawHeader(b"Authorization", f"Bearer {token}".encode("utf-8"))
        self._reply = self._network.post(request, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        return self._reply

    def _set_busy(self, busy: bool):
        self.inputs.setEnabled(not busy)
        self.generate_button.setEnabled(not busy)
        self.stop_button.setVisible(busy)

    def _finish_request(self, reply: QNetworkReply, callback: Callable[[dict], None]):
        if reply is not self._reply:
            return
        self._reply = None
        self._timeout.stop()
        self._set_busy(False)
        try:
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            if status != 200 or reply.error() != QNetworkReply.NetworkError.NoError:
                message = {
                    400: "接口拒绝请求，请确认模型支持图片输入和聊天补全。",
                    401: "模型服务鉴权失败，请在模型设置中核对 API Key。",
                    403: "模型服务拒绝访问，请核对 API Key 和模型权限。",
                    404: "未找到接口或模型，请核对 API 地址和模型 ID。",
                    429: "模型请求已达限额，请稍后重试或检查服务额度。",
                }.get(status)
                if message is None:
                    message = (f"模型接口返回 HTTP {status}，请核对模型设置后重试。"
                               if status else "未连接到模型服务，请检查网络和 API 地址。")
                raise ValueError(message)
            callback(model_answer(bytes(reply.readAll())))
        except ValueError as exc:
            self.status.setText(str(exc))
        finally:
            reply.deleteLater()

    def _start_workbuddy(self, messages: list[dict], callback: Callable[[dict], None]):
        if not self.config.workbuddy_token:
            self._start_workbuddy_cli(messages, callback)
            return
        if installed_workbuddy() is None:
            raise ValueError("本机未检测到 WorkBuddy。请打开已安装的 WorkBuddy，或在模型设置中选择 API。")
        try:
            task = WorkBuddyTask(messages)
        except OSError:
            raise ValueError("无法创建 WorkBuddy 临时任务，请检查本机临时目录。") from None
        self._workbuddy_task = task
        self._accept_workbuddy_result = callback
        self._set_busy(True)
        self._workbuddy_poll.start()
        self._timeout.start(_WORKBUDDY_TIMEOUT_MS)
        reply = self._post(WORKBUDDY_ASSISTANT_URL, self.config.workbuddy_token,
                           {"content": task.prompt, "msg_type": "text"})
        reply.finished.connect(lambda: self._workbuddy_dispatched(reply))
        self.status.setText("正在发送任务到 WorkBuddy…")

    def _start_workbuddy_cli(self, messages: list[dict], callback: Callable[[dict], None]):
        command = workbuddy_cli.find_command(self.config.workbuddy_cli)
        payload = workbuddy_cli.encode_input(messages)
        try:
            self._workbuddy_job = workbuddy_cli.LocalTask(command, payload)
        except OSError:
            raise ValueError("无法创建 WorkBuddy 临时目录，请检查磁盘空间和目录权限。") from None
        self.destroyed.connect(self._workbuddy_job.close)
        self._accept_workbuddy_result = callback
        self._set_busy(True)
        self.status.setText("正在通过本机 WorkBuddy 自动生成，请稍候…")
        self._workbuddy_poll.start()
        self._timeout.start(_WORKBUDDY_TIMEOUT_MS)

    def _workbuddy_dispatched(self, reply: QNetworkReply):
        if reply is not self._reply:
            return
        self._reply = None
        try:
            payload = json.loads(bytes(reply.readAll()))
            if (reply.error() != QNetworkReply.NetworkError.NoError
                    or payload.get("code") != 0 or not payload.get("data", {}).get("message_id")):
                raise ValueError
        except (ValueError, AttributeError):
            self._abort_request()
            self.status.setText("WorkBuddy 自动发送失败，请检查授权令牌后重试，或切换 API。输入已保留。")
        else:
            self.status.setText("任务已发送到已关联的 WorkBuddy，正在等待本机结果…")
        finally:
            reply.deleteLater()

    def _read_workbuddy_result(self):
        task = self._workbuddy_job or self._workbuddy_task
        if task is None:
            return
        try:
            answer = task.read_result()
        except ValueError as exc:
            if self._workbuddy_job is not None:
                self._abort_request()
                self.status.setText(str(exc))
            else:
                self.status.setText("正在等待 WorkBuddy 写入完整结果…")
            return
        if answer is None:
            return
        callback = self._accept_workbuddy_result
        self._abort_request()
        try:
            if callback is not None:
                callback(answer)
        except ValueError as exc:
            self.status.setText(str(exc))

    def _abort_request(self):
        self._timeout.stop()
        self._workbuddy_poll.stop()
        job, self._workbuddy_job = self._workbuddy_job, None
        if job is not None:
            self.destroyed.disconnect(job.close)
            job.close()
        reply, self._reply = self._reply, None
        if reply is not None:
            reply.abort()
            reply.deleteLater()
        if self._workbuddy_task is not None:
            self._workbuddy_task.close()
            self._workbuddy_task = None
        self._accept_workbuddy_result = None
        self._set_busy(False)

    def _stop_request(self):
        self._abort_request()
        self.status.setText("已停止等待，输入已保留。")

    def _request_timed_out(self):
        self._abort_request()
        self.status.setText("模型响应超时，输入已保留，可以重试。")

    def done(self, result: int):
        self._abort_request()
        super().done(result)
