"""Self-contained SVG snapshots of versioned experiment results."""

from functools import lru_cache
from io import StringIO
from pathlib import Path
from threading import Lock
from uuid import UUID
from xml.etree import ElementTree as ET

from matplotlib.backends.backend_agg import RendererAgg
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties, fontManager
from matplotlib.patches import Rectangle
from matplotlib.text import Text
from matplotlib.textpath import TextToPath
from PIL import Image, ImageOps

_lock = Lock()
_WIDTH = 10
_COLOR = "#24364b"
_MUTED = "#53637b"
_SVG = "http://www.w3.org/2000/svg"


def _clean(value):
    # XML 1.0 excludes control characters and unpaired Unicode surrogates.
    return "".join(c if c in "\t\n\r" or 0x20 <= ord(c) <= 0xD7FF
                   or 0xE000 <= ord(c) <= 0xFFFD or 0x10000 <= ord(c) <= 0x10FFFF
                   else "\ufffd" for c in str(value))


def _wrap(value, width):
    lines = []
    for paragraph in _clean(value).expandtabs(4).split("\n"):
        line, length = "", 0
        for char in paragraph:
            size = _character_width(char)
            if length + size > width:
                lines.append(line)
                line, length = "", 0
            line += char
            length += size
        lines.append(line)
    return lines


@lru_cache(maxsize=1)
def _fonts():
    available = {font.name for font in fontManager.ttflist}
    names = [name for name in ("Noto Sans CJK SC", "Noto Sans CJK JP", "PingFang SC",
                               "Arial Unicode MS", "Heiti TC", "WenQuanYi Micro Hei", "DejaVu Sans")
             if name in available]
    return FontProperties(family=names or ["DejaVu Sans"])


@lru_cache(maxsize=8192)
def _character_width(char):
    return TextToPath().get_text_width_height_descent(char, _fonts(), ismath=False)[0] / 5


def _text(figure, x, y, text, size=11, color=_COLOR, linespacing=1.2, **kwargs):
    return figure.text(x / _WIDTH, y / figure.get_figheight(), _clean(text),
                       fontsize=size, color=color, fontproperties=_fonts(),
                       parse_math=False, usetex=False, va="top", linespacing=linespacing, **kwargs)


def _text_height(text, size, linespacing=1.2):
    figure = Figure(dpi=72)
    artist = _text(figure, 0, 0, text, size=size, linespacing=linespacing)
    return artist.get_window_extent(RendererAgg(1, 1, 72)).height / 72


def _display(value):
    if value is None:
        return "N/A"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _size(size):
    if size is None:
        return "Size unavailable"
    for suffix in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or suffix == "GiB":
            return f"{size:g} {suffix}"
        size /= 1024


def _body_lines(result):
    payload, kind = result["payload"], result["kind"]
    lines = []
    if kind == "metrics":
        values = list(payload["values"].items())
        for name, value in values[:50]:
            unit = payload.get("units", {}).get(name, "")
            direction = {"maximize": "↑ maximize", "minimize": "↓ minimize", "none": ""}.get(
                payload.get("directions", {}).get(name, "none"), "")
            lines.extend(_wrap(f"{name}: {_display(value)} {unit}  {direction}".rstrip(), 105))
        if len(values) > 50:
            lines.append(f"Excerpt: 50 of {len(values)} metrics. Full values are available in the result.")
        if not values:
            lines.append("No metric values")
    elif kind == "text":
        all_lines = _wrap(payload["text"], 112)
        lines = all_lines[:45]
        if len(all_lines) > 45:
            lines += ["", f"Excerpt: 45 of {len(all_lines)} wrapped lines; "
                      f"{len(payload['text'])} characters total. Full text is available in the result."]
        if not payload["text"]:
            lines = ["Empty text"]
    elif kind == "file":
        artifact = payload.get("artifact", {})
        lines = _wrap(artifact.get("name") or payload["artifact_id"], 105)
        lines += [_size(artifact.get("size")), _clean(artifact.get("mime") or "File attachment")]
        lines += _wrap(payload.get("caption", ""), 105)
    return lines


def _table_layout(payload):
    columns, rows = payload["columns"][:8], payload["rows"][:18]
    if not columns:
        return [], 0
    cell_width = max(8, int(9.2 / len(columns) * 12))
    cells = [[column.get("label") or column["key"] for column in columns]]
    cells += [[_display(row.get(column["key"])) for column in columns] for row in rows]
    layout, abbreviated = [], 0
    for cells_row in cells:
        wrapped = [_wrap(cell, cell_width) for cell in cells_row]
        abbreviated += sum(len(cell) > 3 for cell in wrapped)
        visible = ["\n".join(cell[:2] + [cell[2] + " …"] if len(cell) > 3 else cell)
                   for cell in wrapped]
        height = max(_text_height(cell, 9) for cell in visible) + .16
        layout.append((visible, height))
    return layout, abbreviated


def _table(figure, payload, top, layout, abbreviated):
    columns, rows = payload["columns"], payload["rows"]
    count = min(8, len(columns))
    if not count:
        _text(figure, .4, top, "Empty table")
        return
    width = 9.2 / count
    for row_index, (cells, height) in enumerate(layout):
        figure.add_artist(Rectangle(
            (.4 / _WIDTH, (top - height) / figure.get_figheight()),
            9.2 / _WIDTH, height / figure.get_figheight(),
            transform=figure.transFigure, facecolor="#e8edf3" if row_index == 0 else
            ("#f4f6f9" if row_index % 2 else "white"), edgecolor="none", zorder=0))
        for index, cell in enumerate(cells):
            _text(figure, .46 + index * width, top - .06, cell, size=9)
        top -= height
    note = f"Rows: {min(18, len(rows))} of {len(rows)}. Columns: {count} of {len(columns)}."
    if len(rows) > 18 or count < len(columns) or abbreviated:
        note = "Excerpt. " + note + f" Abbreviated cells: {abbreviated}. Full table is available in the result."
    _text(figure, .4, top - .16, "\n".join(_wrap(note, 115)), size=9, color=_MUTED)


def _chart(figure, payload, top):
    series = payload["series"]
    legend_height = .32 * ((len(series) + 2) // 3)
    bottom = .85 + legend_height
    axes = figure.add_axes([.11, bottom / figure.get_figheight(), .84,
                            (top - bottom - .1) / figure.get_figheight()])
    categorical = any(isinstance(point["x"], str) for item in series for point in item["points"])
    categories = list(dict.fromkeys(str(point["x"]) for item in series for point in item["points"]))
    positions = {value: index for index, value in enumerate(categories)}
    numeric_x = sorted({point["x"] for item in series for point in item["points"]}) if not categorical else []
    spacing = min((b - a for a, b in zip(numeric_x, numeric_x[1:])), default=1)
    width = .8 * spacing / max(1, len(series))
    for index, item in enumerate(series):
        xs = [positions[str(point["x"])] if categorical else point["x"] for point in item["points"]]
        ys = [float("nan") if point["y"] is None else point["y"] for point in item["points"]]
        label = "\n".join(_wrap(item["name"], 36))
        if payload["chart_type"] == "line":
            axes.plot(xs, ys, marker="o" if len(xs) <= 50 else None, label=label)
        elif payload["chart_type"] == "scatter":
            axes.scatter(xs, ys, label=label)
        else:
            offset = (index - (len(series) - 1) / 2) * width
            axes.bar([x + offset for x in xs], ys, width=width, label=label)
    if categorical:
        # Keep all points, but bound tick labels for large categorical sequences.
        step = max(1, (len(categories) + 11) // 12)
        indices = list(range(0, len(categories), step))
        axes.set_xticks(indices, ["\n".join(_wrap(categories[i], 16)) for i in indices])
    axes.set_xlabel(_clean(payload.get("x_label", "")))
    axes.set_ylabel(_clean(payload.get("y_label", "")))
    axes.grid(axis="y", alpha=.2)
    if series:
        axes.legend(loc="upper center", bbox_to_anchor=(.5, -.22), ncols=min(3, len(series)),
                    prop=_fonts(), fontsize=9)
    for artist in axes.findobj(Text):
        artist.set_fontproperties(_fonts())
        artist.set_parse_math(False)
        artist.set_usetex(False)


def render_result(result: dict, artifact_directory: Path) -> str:
    """Render a validated result; attachment authorization belongs to the API."""
    with _lock:
        kind, payload = result["kind"], result["payload"]
        if kind not in {"metrics", "table", "chart", "text", "image", "file"}:
            raise ValueError(f"Unsupported result kind: {kind}")
        title = _wrap(result["title"], 78)
        title_height = _text_height("\n".join(title), 16)
        header = .45 + title_height + .35
        lines = _body_lines(result)
        if kind == "table":
            table_layout, abbreviated = _table_layout(payload)
            body = max(1.2, sum(height for _, height in table_layout) + .8)
        elif kind == "chart":
            body = 4.8 + .32 * ((len(payload["series"]) + 2) // 3)
        elif kind == "image":
            caption = _wrap(payload.get("caption", ""), 110)
            body = 5.2 + _text_height("\n".join(caption), 10)
        else:
            body = max(1.2, _text_height("\n".join(lines), 11, linespacing=1.38) + .4)
        figure = Figure(figsize=(_WIDTH, header + body), dpi=72, facecolor="white")
        top = figure.get_figheight() - .3
        _text(figure, .4, top, "\n".join(title), size=16)
        top -= title_height + .12
        details = " · ".join(str(value) for value in (
            kind, f"Revision {result['revision']}" if result.get("revision") is not None else None,
            result.get("status"), result.get("created_at")) if value is not None)
        _text(figure, .4, top, details, size=9, color=_MUTED)
        top -= .4
        if kind == "table":
            _table(figure, payload, top, table_layout, abbreviated)
        elif kind == "chart":
            _chart(figure, payload, top)
        elif kind == "image":
            path = artifact_directory / str(UUID(payload["artifact_id"]))
            with Image.open(path, formats=["PNG", "JPEG"]) as original:
                picture = ImageOps.exif_transpose(original)
                picture.thumbnail((1800, 1200))
                axes = figure.add_axes([.04, (top - 4.8) / figure.get_figheight(), .92,
                                        4.8 / figure.get_figheight()])
                axes.imshow(picture)
                axes.set_axis_off()
                _text(figure, .4, top - 4.95, "\n".join(caption), size=10)
        else:
            _text(figure, .4, top, "\n".join(lines), size=11, linespacing=1.38)
        target = StringIO()
        figure.savefig(target, format="svg", metadata={"Date": None})
        root = ET.fromstring(target.getvalue())
        ET.SubElement(root, f"{{{_SVG}}}title").text = _clean(result["title"])
        ET.SubElement(root, f"{{{_SVG}}}desc").text = _clean(details)
        ET.register_namespace("", _SVG)
        ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
        return ET.tostring(root, encoding="unicode")
