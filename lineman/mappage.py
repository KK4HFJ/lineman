"""The Map page: your routers and switches, and the cables between them."""
from collections import defaultdict

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGraphicsItem, QGraphicsScene, QGraphicsSimpleTextItem,
                               QGraphicsView, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QSplitter, QVBoxLayout, QWidget)

from . import answers, gear, net, work

W, H = 176, 58


class Node(QGraphicsItem):
    def __init__(self, n, sub, moved):
        super().__init__()
        self.n, self.sub, self.moved, self.links = n, sub, moved, []
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsMovable | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setZValue(2)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("\n".join(x for x in (n["name"], n["ip"], n["about"], sub, n["error"],
                                              "" if n["read"] else "Reported by a neighbor. Add it to the list to see its own links.") if x))

    def boundingRect(self):
        return QRectF(-W / 2 - 2, -H / 2 - 2, W + 4, H + 4)

    def paint(self, p, *_):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = self.scene().dark
        edge = QColor("#d08700" if self.n["error"] else "#1a66c2" if self.n["read"] else "#8a8f94")
        p.setPen(QPen(edge, 2, Qt.PenStyle.SolidLine if self.n["read"] else Qt.PenStyle.DashLine))
        p.setBrush(QColor("#22303d" if dark else "#eef5fd") if self.n["read"] else QColor("#2a2c2e" if dark else "#f6f6f6"))
        p.drawRoundedRect(QRectF(-W / 2, -H / 2, W, H), 7, 7)
        p.setPen(QColor("#f2f2f2" if dark else "#15181b"))
        lines = [(self.n["name"], True), (self.n["ip"], False), (self.sub, False)]
        lines = [x for x in lines if x[0]]
        if lines and len(lines) > 1 and lines[0][0] == lines[1][0]:
            lines.pop(1)
        top = -len(lines) * 8.5
        for i, (text, bold) in enumerate(lines):
            f = QFont(p.font())
            f.setPixelSize(13 if bold else 11)
            f.setBold(bold)
            p.setFont(f)
            r = QRectF(-W / 2 + 8, top + i * 17, W - 16, 17)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(r.width())))

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            for x in self.links:
                x.place()
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self.moved()


class Link:
    """A cable with its port name near each end. Several between the same two boxes fan out."""

    def __init__(self, scene, a, b, a_port, b_port, offset, extra=0):
        self.a, self.b, self.offset, self.extra = a, b, offset, extra
        ink = QColor("#9fb4c8" if scene.dark else "#5b6b7a")
        self.line = scene.addLine(0, 0, 0, 0, QPen(ink, 2))
        self.ends = []
        for text in (a_port, b_port):
            t = QGraphicsSimpleTextItem(text)
            f = QFont()
            f.setPixelSize(10)
            t.setFont(f)
            t.setBrush(QBrush(QColor("#dfe7ee" if scene.dark else "#2b3640")))
            back = scene.addRect(QRectF(), QPen(Qt.PenStyle.NoPen), QBrush(scene.paper))
            back.setZValue(1)
            t.setZValue(1.5)
            scene.addItem(t)
            self.ends.append((t, back))
        a.links.append(self)
        b.links.append(self)
        self.place()

    def place(self):
        a, b = self.a.pos(), self.b.pos()
        d = b - a
        far = max(1.0, (d.x() ** 2 + d.y() ** 2) ** 0.5)
        side = QPointF(-d.y() / far, d.x() / far) * self.offset
        self.line.setLine(a.x() + side.x(), a.y() + side.y(), b.x() + side.x(), b.y() + side.y())
        for (t, back), frm, way, side in ((self.ends[0], a, d, side), (self.ends[1], b, -d, side)):
            # Where this line leaves the box, and a little farther
            u, v = way.x() / far, way.y() / far
            out = min((W / 2 - side.x() * (1 if u > 0 else -1)) / max(abs(u), 1e-6), (H / 2 - side.y() * (1 if v > 0 else -1)) / max(abs(v), 1e-6))
            out += (9 + self.extra) / max(abs(v), 0.35)
            frm = frm + side
            r = t.boundingRect()
            spot = frm + way / far * min(out, far * 0.45)
            t.setPos(spot - r.center())
            back.setRect(r.translated(t.pos()).adjusted(-2, 0, 2, 0) if t.text() else QRectF())


class View(QGraphicsView):
    def __init__(self):
        super().__init__()
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)

    def wheelEvent(self, e):
        k = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        if 0.15 < self.transform().m11() * k < 4:
            self.scale(k, k)


def layout(nodes, links, first):
    """{id: (x, y)}: rows by distance from the first router, each box near what it connects to."""
    near = defaultdict(set)
    for x in links:
        near[x["a"]].add(x["b"])
        near[x["b"]].add(x["a"])
    left, spots, y0 = {n["id"] for n in nodes}, {}, 0
    while left:
        root = first if first in left else max(sorted(left), key=lambda i: len(near[i]))
        rows, seen = [[root]], {root}
        while row := sorted({m for i in rows[-1] for m in near[i]} - seen):
            seen |= set(row)
            above = {i: k - (len(rows[-1]) - 1) / 2 for k, i in enumerate(rows[-1])}
            row.sort(key=lambda i: (lambda v: sum(v) / len(v))([above[m] for m in near[i] if m in above]))
            rows.append(row)
        for r in rows:
            for part in range(0, len(r), 9):              # a very wide row wraps
                some = r[part:part + 9]
                for k, i in enumerate(some):
                    spots[i] = ((k - (len(some) - 1) / 2) * (W + 46), y0)
                y0 += H + 92
        left -= seen
    return spots


class AddGear(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Add a router or switch")
        self.ip, self.name, self.key = QLineEdit(placeholderText="10.1.0.1"), QLineEdit(placeholderText="from the device itself"), QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("public")
        form = QFormLayout(self)
        form.addRow("Address", self.ip)
        form.addRow("Your name for it", self.name)
        form.addRow("SNMP community", self.key)
        note = QLabel("Use a read-only community (SNMP v1 or v2c). Lineman only reads, and never changes a setting. The community is kept in "
                      "this computer's own password store. SNMP v1 and v2c send it unencrypted.")
        note.setWordWrap(True)
        form.addRow(note)
        ok = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok.accepted.connect(self.accept)
        ok.rejected.connect(self.reject)
        form.addRow(ok)
        self.resize(430, 0)


class MapPage(QWidget):
    def __init__(self, store, log=lambda text: None):
        super().__init__()
        self.store, self.nodes, self.log = store, {}, log
        self.list = QListWidget()
        self.list.setSpacing(3)
        self.list.currentItemChanged.connect(lambda *_: self.tell())
        self.about = QLabel(wordWrap=True)
        self.about.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.about.setTextFormat(Qt.TextFormat.PlainText)
        add, self.gone, self.again = QPushButton("Add…"), QPushButton("Remove"), QPushButton("Read all now")
        add.clicked.connect(self.add)
        self.gone.clicked.connect(self.remove)
        self.again.clicked.connect(self.read_all)
        row = QHBoxLayout()
        for b in (add, self.gone, self.again):
            row.addWidget(b)
        side = QWidget()
        box = QVBoxLayout(side)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(QLabel("Routers and switches"))
        box.addWidget(self.list, 1)
        box.addWidget(self.about)
        box.addLayout(row)
        self.view = View()
        tidy, fit, save = QPushButton("Tidy up"), QPushButton("Fit"), QPushButton("Save picture…")
        tidy.clicked.connect(self.tidy)
        fit.clicked.connect(self.fit)
        save.clicked.connect(self.picture)
        self.hint = QLabel()
        bar = QHBoxLayout()
        bar.addWidget(self.hint, 1)
        for b in (tidy, fit, save):
            bar.addWidget(b)
        right = QWidget()
        box = QVBoxLayout(right)
        box.setContentsMargins(0, 0, 0, 0)
        box.addLayout(bar)
        box.addWidget(self.view, 1)
        split = QSplitter()
        split.addWidget(side)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([270, 800])
        QVBoxLayout(self).addWidget(split)
        self.reload()

    def reload(self):
        rows, here = self.store.gear(), self.list.currentItem()
        here = here.data(Qt.ItemDataRole.UserRole) if here else None
        self.list.blockSignals(True)
        self.list.clear()
        for g in rows:
            state = "couldn't be read" if g["error"] else f"read {answers.ago(g['read'])}" if g["read"] else "not read yet"
            it = QListWidgetItem(f"{g['name']}\n{g['ip']}, {state}" if g["name"] != g["ip"] else f"{g['ip']}\n{state}")
            it.setData(Qt.ItemDataRole.UserRole, g["ip"])
            self.list.addItem(it)
            if g["ip"] == here:
                self.list.setCurrentItem(it)
        if self.list.currentItem() is None and rows:      # show what is wrong without a click
            self.list.setCurrentRow(next((i for i, g in enumerate(rows) if g["error"]), 0))
        self.list.blockSignals(False)
        self.tell()
        self.draw()

    def picked(self):
        it = self.list.currentItem()
        return next((g for g in self.store.gear() if it and g["ip"] == it.data(Qt.ItemDataRole.UserRole)), None)

    def tell(self):
        g = self.picked()
        self.gone.setEnabled(bool(g))
        if not g:
            self.about.setText("")
        elif g["error"]:
            self.about.setText(g["error"])
        elif g["data"]:
            d = g["data"]
            self.about.setText(f"{d['system']['description'][:160]}\n{len(d['interfaces'])} interfaces, {sum(i['up'] for i in d['interfaces'])} up. "
                               f"{answers.count(len(d['neighbors']), 'neighbor')}, {len(d['arp'])} addresses, {len(d['macs'])} MACs known.")
        else:
            self.about.setText("Not read yet.")

    def draw(self):
        nodes, links = gear.network_map(self.store)
        scene = QGraphicsScene(self)
        scene.paper = self.palette().base().color()
        scene.dark = scene.paper.lightness() < 128
        scene.setBackgroundBrush(scene.paper)
        self.hint.setText("Drag the boxes where you like them. Lineman remembers." if nodes else
                          "Add your router or a switch on the left. With LLDP or CDP on, each one says what it is connected to.")
        kept, self.nodes = self.store.pref("map") or {}, {}
        auto = layout(nodes, links, net.gateway())
        rows = {g["ip"]: g for g in self.store.gear()}
        for n in nodes:
            behind = gear.networks_behind(self.store, rows[n["id"]]) if n["id"] in rows else []
            sub = ", ".join(f"VLAN {x['vlan']}" if x["vlan"] else x["name"] or x["cidr"] for x in behind[:4]) + (" …" if len(behind) > 4 else "")
            it = self.nodes[n["id"]] = Node(n, sub, self.keep)
            it.setPos(*kept.get(n["id"], auto[n["id"]]))
            scene.addItem(it)
        pairs = defaultdict(list)
        for x in links:
            pairs[tuple(sorted((x["a"], x["b"])))].append(x)
        for many in pairs.values():
            for k, x in enumerate(many):
                away = (k - (len(many) - 1) / 2) * 30 * (1 if x["a"] < x["b"] else -1)
                Link(scene, self.nodes[x["a"]], self.nodes[x["b"]], x["a_port"], x["b_port"], away, 14 * (k % 2))
        self.view.setScene(scene)
        self.fit()

    def fit(self):
        if self.nodes:
            r = self.view.scene().itemsBoundingRect().adjusted(-30, -30, 30, 30)
            self.view.setSceneRect(r)
            self.view.fitInView(r, Qt.AspectRatioMode.KeepAspectRatio)
            if self.view.transform().m11() > 1.2:
                self.view.resetTransform()
                self.view.scale(1.2, 1.2)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()

    def showEvent(self, e):
        super().showEvent(e)
        self.fit()

    def keep(self):
        self.store.pref("map", {i: [n.x(), n.y()] for i, n in self.nodes.items()})

    def tidy(self):
        self.store.pref("map", {})
        self.draw()

    def add(self):
        d = AddGear(self)
        if d.exec():
            try:
                ip = net.resolve(d.ip.text())
                if d.key.text():
                    gear.remember(ip, d.key.text())
                self.store.save_gear(ip, d.name.text())
            except net.Problem as e:
                QMessageBox.warning(self, "Lineman", str(e))
                return
            self.reload()
            self.hint.setText(f"Reading {ip}…")
            self.log(f"Reading {ip} over SNMP")

            def end(result):
                self.log(f"{ip}: {result if isinstance(result, Exception) else 'read'}")
                self.reload()
            work.run(lambda: gear.read(self.store, ip), end, end)

    def remove(self):
        g = self.picked()
        self.store.remove_gear(g["ip"])
        gear.forget(g["ip"])
        self.reload()

    def read_all(self):
        self.again.setEnabled(False)
        self.hint.setText("Reading…")
        self.log("Reading all routers and switches over SNMP")

        def end(_):
            for g in self.store.gear():
                self.log(f"{g['name']}: {g['error'] or 'read'}")
            self.again.setEnabled(True)
            self.reload()
        work.run(lambda: gear.refresh(self.store, 0), end, end)

    def picture(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save the map", "network-map.png", "Picture (*.png)")
        if path and self.nodes:
            r = self.view.scene().itemsBoundingRect().adjusted(-30, -30, 30, 30)
            img = QImage((r.size() * 2).toSize(), QImage.Format.Format_RGB32)
            img.fill(self.view.scene().paper)
            p = QPainter(img)
            self.view.scene().render(p, QRectF(img.rect()), r)
            p.end()
            if not img.save(path):
                QMessageBox.warning(self, "Lineman", f"The picture couldn't be saved to {path}.")
