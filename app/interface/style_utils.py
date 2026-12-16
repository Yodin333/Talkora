"""Small helpers shared by UI components and pages."""

from __future__ import annotations

from PySide6.QtWidgets import QLayout, QWidget


def repolish(widget: QWidget) -> None:
    """Re-apply the stylesheet after changing a dynamic property."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def clear_layout(layout: QLayout) -> None:
    """Remove and delete every widget/item from a layout (keeps the layout)."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        else:
            child_layout = item.layout()
            if child_layout is not None:
                clear_layout(child_layout)


def set_chip(label, tone: str) -> None:
    """Apply a chip tone to a QLabel and refresh its style."""
    label.setProperty("chip", tone)
    repolish(label)
