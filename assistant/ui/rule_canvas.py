# 可拖动、可连线的规则画布。
# 交互：四类节点从左侧面板拖进来；拖节点改位置；从右侧输出口拖到别的节点左侧输入口 = 连线，
#      连线会真的写回 emits / when；滚轮缩放、中键平移、搜索高亮、右键菜单。
from PySide6.QtCore import (QMimeData, QPointF, QRectF, QSize, Qt, Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF,
                           QTransform)
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsObject, QGraphicsPathItem,
                               QGraphicsScene, QGraphicsView, QListWidget, QListWidgetItem, QMenu)

from .. import rule_graph as rg
from ..palette import color as pc

NODE_W, NODE_H = 268, 124
PORT_R = 7
MIME_KIND = "application/x-rule-node-kind"


class NodeItem(QGraphicsObject):
    """一个规则 = 一个节点。位置变化、双击编辑、右键都交给场景处理。"""

    def __init__(self, node, issues=None):
        super().__init__()
        self.node = node
        self.issues = issues or []
        self.setFlag(QGraphicsItem.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        self.setAcceptHoverEvents(True)
        self.setPos(node.get("x", 0), node.get("y", 0))
        self.setZValue(2)
        self._font = QFont("Microsoft YaHei UI", 9)
        self._title_font = QFont("Microsoft YaHei UI", 10)
        self._title_font.setBold(True)
        self.setToolTip(self._tooltip())

    def _tooltip(self):
        lines = [self.node["name"], rg.TRIGGERS[self.node["trigger"]]["label"],
                 rg.describe_node(self.node), "双击：查看 / 修改这条规则的配置"]
        for issue in self.issues:
            lines.append(f"[{issue['level']}] {issue['message']}")
        return "\n".join(lines)

    def boundingRect(self):
        return QRectF(-PORT_R - 2, -2, NODE_W + 2 * PORT_R + 4, NODE_H + 4)

    def in_port(self):
        return QPointF(self.x(), self.y() + NODE_H / 2)

    def out_port(self):
        return QPointF(self.x() + NODE_W, self.y() + NODE_H / 2)

    def out_port_hit(self, pos):
        return abs(pos.x() - NODE_W) < PORT_R * 3 and abs(pos.y() - NODE_H / 2) < PORT_R * 3

    def in_port_hit(self, pos):
        return abs(pos.x()) < PORT_R * 3 and abs(pos.y() - NODE_H / 2) < PORT_R * 3

    def paint(self, painter, option, widget=None):
        node = self.node
        color = QColor(rg.TRIGGERS.get(node["trigger"], rg.TRIGGERS["event"])["color"])
        selected = self.isSelected()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(0, 0, NODE_W, NODE_H)
        path = QPainterPath()
        path.addRoundedRect(rect, 8, 8)
        painter.setPen(QPen(pc("node.selected") if selected else pc("node.border"), 2 if selected else 1))
        painter.setBrush(QBrush(pc("node.surface")))
        painter.drawPath(path)
        # 顶部色条：触发类型即颜色
        header = QPainterPath()
        header.addRoundedRect(QRectF(0, 0, NODE_W, 30), 8, 8)
        header.addRect(QRectF(0, 22, NODE_W, 8))
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.NoPen)
        painter.drawPath(header)
        painter.setFont(self._title_font)
        painter.setPen(QPen(pc("node.header.text")))
        name = node["name"]
        painter.drawText(QRectF(10, 4, NODE_W - 78, 22), Qt.AlignVCenter | Qt.AlignLeft,
                         name if len(name) < 18 else name[:17] + "…")
        painter.setFont(QFont("Microsoft YaHei UI", 8))
        painter.drawText(QRectF(NODE_W - 66, 4, 58, 22), Qt.AlignVCenter | Qt.AlignRight,
                         rg.TRIGGERS[node["trigger"]]["label"])
        # 正文：接什么 → 交给谁 → 发什么 → 并发徽标
        painter.setFont(self._font)
        painter.setPen(QPen(pc("node.text")))
        painter.drawText(QRectF(10, 36, NODE_W - 20, NODE_H - 44),
                         Qt.TextWordWrap | Qt.AlignTop, rg.describe_node(node))
        # 校验徽标
        errors = [i for i in self.issues if i["level"] == "error"]
        warns = [i for i in self.issues if i["level"] == "warn"]
        if errors or warns:
            badge_color = pc("badge.error") if errors else pc("badge.warn")
            painter.setBrush(QBrush(badge_color))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QRectF(NODE_W - 24, NODE_H - 24, 16, 16))
            painter.setPen(QPen(pc("node.header.text")))
            painter.setFont(QFont("Microsoft YaHei UI", 8))
            painter.drawText(QRectF(NODE_W - 24, NODE_H - 24, 16, 16), Qt.AlignCenter,
                             str(len(errors) + len(warns)))
        # 输入 / 输出端口
        for center in (QPointF(0, NODE_H / 2), QPointF(NODE_W, NODE_H / 2)):
            painter.setBrush(QBrush(pc("node.surface")))
            painter.setPen(QPen(color, 2))
            painter.drawEllipse(center, PORT_R, PORT_R)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            scene = self.scene()
            if scene is not None and hasattr(scene, "on_node_moved"):
                scene.on_node_moved(self)
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, event):
        scene = self.scene()
        if scene is not None:
            scene.editRequested.emit(self.node["id"])
        event.accept()

    def contextMenuEvent(self, event):
        scene = self.scene()
        if scene is not None:
            scene.show_node_menu(self, event.screenPos())
        event.accept()


class EdgeItem(QGraphicsItem):
    def __init__(self, start, end, label, return_y=None):
        super().__init__()
        self.loop = return_y is not None
        self.setZValue(1)
        self._font = QFont("Microsoft YaHei UI", 8)
        sx, sy, ex, ey = start.x(), start.y(), end.x(), end.y()
        self._path = QPainterPath(start)
        if self.loop:
            # 从卡片两侧的空隙绕到上方，箭头仍从左边进入目标。
            radius = 8
            right, left = sx + 24, ex - 24
            self._path.lineTo(right - radius, sy)
            self._path.quadTo(right, sy, right, sy - radius)
            self._path.lineTo(right, return_y + radius)
            self._path.quadTo(right, return_y, right - radius, return_y)
            self._path.lineTo(left + radius, return_y)
            self._path.quadTo(left, return_y, left, return_y + radius)
            self._path.lineTo(left, ey - radius)
            self._path.quadTo(left, ey, left + radius, ey)
            self._path.lineTo(end)
            label_y = return_y - 10
        else:
            dx = max(60, abs(ex - sx) * 0.45)
            self._path.cubicTo(QPointF(sx + dx, sy), QPointF(ex - dx, ey), end)
            label_y = (sy + ey) / 2 - 10
        self._arrow = QPolygonF([end, QPointF(ex - 9, ey - 4.5), QPointF(ex - 9, ey + 4.5)])
        metrics = QFontMetricsF(self._font)
        self._text = metrics.elidedText(label, Qt.ElideRight, 176)
        width = metrics.horizontalAdvance(self._text) + 14
        height = metrics.height() + 4
        self._box = QRectF((sx + ex - width) / 2, label_y - height / 2, width, height)
        self._bounds = self._path.boundingRect().united(self._arrow.boundingRect()).united(self._box)

    def boundingRect(self):
        return self._bounds.adjusted(-2, -2, 2, 2)

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QPainter.Antialiasing)
        color = pc("edge.loop") if self.loop else pc("edge.normal")
        pen = QPen(color, 1.8)
        if self.loop:
            pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(self._path)
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.NoPen)
        painter.drawPolygon(self._arrow)
        painter.setBrush(QBrush(pc("edge.label.bg.loop") if self.loop else pc("edge.label.bg")))
        painter.setPen(QPen(pc("edge.label.border.loop") if self.loop else pc("edge.label.border")))
        painter.drawRoundedRect(self._box, 4, 4)
        painter.setPen(QPen(pc("edge.label.text.loop") if self.loop else pc("edge.label.text")))
        painter.setFont(self._font)
        painter.drawText(self._box, Qt.AlignCenter, self._text)


class RuleScene(QGraphicsScene):
    nodeMoved = Signal(str, float, float)
    editRequested = Signal(str)
    linkMade = Signal(str, str)
    nodeDropped = Signal(str, QPointF)
    nodeSelected = Signal(str)
    actionRequested = Signal(str, str)  # node_id, action

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setBackgroundBrush(QBrush(pc("canvas.bg")))
        self.node_items = {}
        self.edge_items = []
        self.graph = None
        self._issues = []
        self._link_from = None
        self._link_line = None
        self._filter = ""
        self._dirty_edges = False

    # —— 建图 ——
    def set_graph(self, graph, issues=None):
        self.clear()
        self.node_items = {}
        self.edge_items = []
        self._dirty_edges = False
        self.graph = graph
        self._issues = issues or []
        by_node = {}
        for issue in self._issues:
            by_node.setdefault(issue["node"], []).append(issue)
        for node in graph["nodes"]:
            item = NodeItem(node, by_node.get(node["id"]))
            self.addItem(item)
            self.node_items[node["id"]] = item
        loop_tops = {}
        for cycle in graph.get("loops") or []:
            top = min(self.node_items[nid].y() for nid in cycle)
            for pair in zip(cycle, cycle[1:]):
                loop_tops[pair] = min(top, loop_tops.get(pair, top))
        for edge in graph["edges"]:
            src, dst = self.node_items.get(edge["from"]), self.node_items.get(edge["to"])
            if src and dst:
                start, end = src.out_port(), dst.in_port()
                top = loop_tops.get((edge["from"], edge["to"]))
                return_y = top - 32 if top is not None and end.x() <= start.x() else None
                item = EdgeItem(start, end, edge["label"], return_y)
                self.addItem(item)
                self.edge_items.append((item, src, dst))
        self.apply_filter()

    def set_issues(self, issues):
        self._issues = issues or []
        by_node = {}
        for issue in self._issues:
            by_node.setdefault(issue["node"], []).append(issue)
        for nid, item in self.node_items.items():
            item.issues = by_node.get(nid, [])
            item.setToolTip(item._tooltip())
            item.update()

    def apply_filter(self):
        query = self._filter.lower()
        for item in self.node_items.values():
            node = item.node
            ok = not query or query in " ".join([
                node["name"], node.get("to", ""), rg.describe_node(node),
                str(node.get("when") or {}), str(node.get("emits") or {})]).lower()
            item.setVisible(ok)
        for edge, src, dst in self.edge_items:
            edge.setVisible(not self._dirty_edges and src.isVisible() and dst.isVisible())

    def set_filter(self, text):
        self._filter = (text or "").strip()
        self.apply_filter()

    def rebuild_edges(self):
        """节点拖动结束后重建连线，保留选中状态。"""
        if not self.graph:
            return
        selected = [nid for nid, item in self.node_items.items() if item.isSelected()]
        self.set_graph(self.graph, self._issues)
        for nid in selected:
            if nid in self.node_items:
                self.node_items[nid].setSelected(True)

    def on_node_moved(self, item):
        item.node["x"], item.node["y"] = item.x(), item.y()
        self.nodeMoved.emit(item.node["id"], item.x(), item.y())
        self._dirty_edges = True
        # 拖动时实时挪动已有连线端点
        for edge, _, _ in self.edge_items:
            edge.hide()

    # —— 连线交互 ——
    def mousePressEvent(self, event):
        item = self.itemAt(event.scenePos(), QTransform())
        if isinstance(item, NodeItem) and item.out_port_hit(item.mapFromScene(event.scenePos())):
            self._link_from = item
            self._link_line = QGraphicsPathItem()
            self._link_line.setPen(QPen(pc("link.draft"), 2, Qt.DashLine))
            self._link_line.setZValue(5)
            self.addItem(self._link_line)
            self._update_link_line(event.scenePos())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._link_from:
            self._update_link_line(event.scenePos())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def _update_link_line(self, pos):
        if not self._link_line or not self._link_from:
            return
        start = self._link_from.out_port()
        path = QPainterPath(start)
        path.quadTo(QPointF((start.x() + pos.x()) / 2, min(start.y(), pos.y()) - 40), pos)
        self._link_line.setPath(path)

    def mouseReleaseEvent(self, event):
        if self._link_from:
            target = None
            for item in self.items(event.scenePos()):
                if isinstance(item, NodeItem) and item is not self._link_from:
                    if item.in_port_hit(item.mapFromScene(event.scenePos())) or \
                       QRectF(item.x(), item.y(), NODE_W, NODE_H).contains(event.scenePos()):
                        target = item
                        break
            if target:
                self.linkMade.emit(self._link_from.node["id"], target.node["id"])
            self.removeItem(self._link_line)
            self._link_line, self._link_from = None, None
            event.accept()
            return
        if self._dirty_edges:
            self._dirty_edges = False
            self.rebuild_edges()
        super().mouseReleaseEvent(event)

    # —— 拖入新节点 ——
    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME_KIND):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(MIME_KIND):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasFormat(MIME_KIND):
            kind = bytes(event.mimeData().data(MIME_KIND)).decode("utf-8")
            self.nodeDropped.emit(kind, event.scenePos())
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    # —— 菜单与定位 ——
    def show_node_menu(self, item, screen_pos):
        menu = QMenu()
        for label, action in [("编辑节点", "edit"), ("复制节点", "duplicate"),
                              ("删除节点", "delete"), ("试跑这条", "preview"),
                              ("暂停 / 恢复", "pause"), ("查看最近轮次", "runs")]:
            entry = menu.addAction(label)
            entry.triggered.connect(lambda _=False, a=action, nid=item.node["id"]:
                                    self.actionRequested.emit(nid, a))
        menu.exec(screen_pos)

    def focus_node(self, name):
        for nid, item in self.node_items.items():
            if item.node["name"] == name:
                self.clearSelection()
                item.setSelected(True)
                self.nodeSelected.emit(nid)
                return item
        return None


class RuleCanvas(QGraphicsView):
    """画布视图：滚轮缩放、中键平移、把左侧面板的四类节点接进来。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = RuleScene(self)
        self.setScene(self.scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setMinimumHeight(360)
        self._panning = False
        self._pan_start = None
        self._scale = 1.0
        self._min_scale = 0.35

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self._scale = max(self._min_scale, min(2.2, self._scale * factor))
        self.setTransform(QTransform().scale(self._scale, self._scale))

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._panning, self._pan_start = True, event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._panning and self._pan_start is not None:
            delta = event.pos() - self._pan_start
            self._pan_start = event.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def fit_all(self):
        rect = QRectF()
        for item in self.scene.items():
            if item.isVisible():
                rect = rect.united(item.sceneBoundingRect())
        if rect.isEmpty():
            return
        available = self.viewport().rect().adjusted(20, 20, -20, -20)
        if available.isEmpty():
            return
        self._scale = min(1.0, available.width() / rect.width(), available.height() / rect.height())
        self._min_scale = min(0.35, self._scale)
        self.setTransform(QTransform().scale(self._scale, self._scale))
        self.centerOn(rect.center())

    def focus_node(self, name):
        item = self.scene.focus_node(name)
        if item:
            self.centerOn(item)
        return item


class NodePalette(QListWidget):
    """左侧可拖出四类协议节点的面板。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(152)
        self.setDragEnabled(True)
        self.setToolTip("按住拖到画布上，就新建一个对应类型的规则节点")
        for kind, info in rg.KINDS.items():
            item = QListWidgetItem(f"{info['label']}  ·  {rg.TRIGGERS.get(kind, rg.TRIGGERS['event'])['icon']}")
            item.setData(Qt.UserRole, kind)
            item.setData(Qt.ToolTipRole, info["hint"])
            item.setSizeHint(QSize(140, 34))
            self.addItem(item)

    def mimeData(self, items):
        mime = QMimeData()
        if items:
            kind = str(items[0].data(Qt.UserRole))
            mime.setData(MIME_KIND, kind.encode("utf-8"))
            mime.setText(kind)
        return mime
